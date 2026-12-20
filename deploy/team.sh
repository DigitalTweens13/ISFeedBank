#!/bin/bash
# Run from a checkout on the host. Read the initial dataset from stdin once.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
host=${1:?DNS name}
[[ "$host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]+$ ]] || exit 1
export DEMO_ORIGIN="https://$host"
secrets=${TEAM_ENV:?Provide an absolute TEAM_ENV path outside the checkout}
[[ $secrets == /* ]] || { echo "TEAM_ENV must be absolute"; exit 1; }
[[ ! -L $secrets ]] || { echo "TEAM_ENV cannot be a symbolic link"; exit 1; }
secrets="$(cd "$(dirname "$secrets")" && pwd -P)/$(basename "$secrets")"
root=$(cd .. && pwd -P)
[[ $secrets != "$root" && $secrets != "$root/"* ]] || { echo "Keep TEAM_ENV outside the checkout"; exit 1; }
if [[ ! -s "$secrets" ]]; then
    password=$(openssl rand -hex 16)
    db=$(openssl rand -hex 24)
    broker=$(openssl rand -hex 24)
    (set -C; printf 'DEMO_PASSWORD=%s\nDB_PASSWORD=%s\nBROKER_PASSWORD=%s\n' "$password" "$db" "$broker" > "$secrets")
fi
dc() { docker compose -p isfeedbank-team --env-file "$secrets" -f compose.yaml -f compose.demo.yaml -f compose.https.yaml -f compose.team.yaml "$@"; }
sql() { dc exec -T db psql -v ON_ERROR_STOP=1 -U panel -d feedback -Atc "$1" </dev/null; }
dc config -q </dev/null
dc build api gateway worker </dev/null
dc up -d --wait db cache broker </dev/null
if [[ -z $(sql "SELECT to_regclass('panel.dataset')") ]] || [[ -z $(sql "SELECT purpose FROM panel.dataset") ]]; then
    dc run --no-deps --rm -T api python -m app.archive restore
else
    [[ $(sql 'SELECT purpose FROM panel.dataset') == archive ]] || exit 1
    cat >/dev/null
fi
echo 'Отзывы, оценки по темам и обращения в PostgreSQL'
sql "SELECT (SELECT count(*) FROM public.review),(SELECT count(*) FROM public.review_topic),(SELECT count(*) FROM public.feedback_case)"
[[ $(sql 'SELECT count(*) FROM public.review') -ge "${MIN_REVIEWS:-1}" ]] || exit 1
dc up -d --wait api gateway worker
dc exec -T gateway python -c "import httpx; assert 'Вход в ISFeedBank' in httpx.get('http://127.0.0.1:8080/panel/').text"
dc up -d --wait https
