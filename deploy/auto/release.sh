#!/bin/bash
# Called only by the installed watcher after the GitHub Actions gate.
set -euo pipefail
umask 077
origin=$1
sha=$2
[[ $sha =~ ^[0-9a-f]{40}$ ]]
state=/var/lib/isfeedbank-auto
team=${TEAM_DIR:?}
export DEMO_ORIGIN MODEL_VOLUME CERT_VOLUME
exec 9>"$team/.deploy-lock"
flock -n 9 || exit 0
cd "$state"
current=$(cat current)
[[ $current =~ ^[0-9a-f]{40}$ ]]
[[ $current != "$sha" ]] || exit 0
[[ ! -e blocked-$sha ]] || { echo "Check failed release $sha before retrying"; exit 1; }
[[ -s $team/team.env ]]
# Keep successive versions separate. Never run git clean in a live checkout.
if [[ ! -d source/.git ]]; then git init -q source; fi
git -C source fetch -q --depth=1 --no-tags "$origin" refs/heads/main
[[ $(git -C source rev-parse FETCH_HEAD) == "$sha" ]] || exit 0
git -C source checkout -q --detach "$sha"
[[ -z $(git -C source status --porcelain --untracked-files=all) ]]
compose() {
    local path=$1
    shift
    docker compose -p "${build_project:-isfeedbank-team}" --env-file "$team/team.env" \
      -f "$path/compose.yaml" -f "$path/compose.demo.yaml" \
      -f "$path/compose.https.yaml" -f "$path/compose.team.yaml" "$@"
}
db() { docker exec -e PGOPTIONS="-c search_path=public" isfeedbank-team-db-1 psql -v ON_ERROR_STOP=1 -U panel -d feedback -Atc "$1"; }
[[ $(db "SELECT purpose FROM panel.dataset") == archive ]]
# A code rollback cannot reverse DDL. Leave pending migrations to an operator.
versions=$(db "SELECT version FROM public.da_schema_migration" | LC_ALL=C sort)
required=$(find source/src/individual/{DACode/migrations,BECode/BE_Daev_Sprint3/review_api/migrations} \
  -maxdepth 1 -name '[0-9]*.sql' -printf '%f\n' | LC_ALL=C sort)
if [[ -z $required || "$versions" != "$required" ]]; then
    echo "Migration list differs from PostgreSQL. Apply and verify migrations separately before release."
    exit 1
fi
# Never let BuildKit replace the only tag of a running container. With the
# containerd image store that can make its image ID unavailable for rollback.
services=(api gateway worker)
compose "$state/source/deploy" config -q
build_project=isfeedbank-candidate compose "$state/source/deploy" build "${services[@]}"
for svc in "${services[@]}"; do
    docker image inspect "isfeedbank-candidate-$svc:latest" >/dev/null
    image=$(docker inspect -f '{{.Image}}' "isfeedbank-team-$svc-1")
    if ! docker image inspect "$image" >/dev/null 2>&1; then
        # An operator may pre-stage a verified rebuild of this exact release.
        image="isfeedbank-recovery-$svc:$current"
        docker image inspect "$image" >/dev/null || {
            echo "Missing rollback image for $svc at $current. Keeping running containers."
            exit 1
        }
        echo "Using verified recovery tag for $svc at $current"
    fi
    docker tag "$image" "isfeedbank-previous-$svc:local"
done
promote() {
    local svc
    for svc in "${services[@]}"; do
        docker tag "isfeedbank-candidate-$svc:latest" "isfeedbank-team-$svc:latest" || return 1
    done
}
# No database, queue, cache or TLS container replacements during automatic updates.
up() {
    compose "$1" up -d --wait --wait-timeout 180 --no-build --pull never --no-deps "${services[@]}"
}
check() {
    local svc
    for svc in "${services[@]}"; do
        [[ $(docker inspect -f '{{.State.Running}}' "isfeedbank-team-$svc-1") == true ]] || return 1
    done
    docker exec isfeedbank-team-gateway-1 python -c \
      'import httpx; c=httpx.Client(base_url="http://api:4180", timeout=8); c.get("/health").raise_for_status(); assert "data-source" in c.get("/panel/").text; c.get("/panel/app.js").raise_for_status()' || return 1
    docker exec isfeedbank-team-broker-1 rabbitmqctl -q list_queues name consumers |
        awk '$1 == "reviews.labeling" && $2 > 0 {ok=1} END {exit !ok}' || return 1
    curl -fsS --max-time 10 --resolve "${DEMO_ORIGIN#https://}:443:127.0.0.1" \
      "$DEMO_ORIGIN/panel/" | grep -q 'action="/enter"' || return 1
    [[ $(curl -sS --max-time 10 --resolve "${DEMO_ORIGIN#https://}:443:127.0.0.1" \
      -o /dev/null -w '%{http_code}' "$DEMO_ORIGIN/api/v1/panel/snapshot") == 401 ]]
}
ready() {
    local i
    for i in {1..18}; do
        if check; then return 0; fi
        sleep 4
    done
    return 1
}
python3 /usr/local/lib/isfeedbank/watch.py --check "$sha"
if ! promote || ! up "$state/source/deploy" || ! ready; then
    touch "blocked-$sha"
    echo "Failed activation or smoke check, restoring application images. Database is unchanged by rollback."
    for svc in "${services[@]}"; do
        docker tag "isfeedbank-previous-$svc:local" "isfeedbank-team-$svc:latest"
    done
    up "$state/previous-compose"
    ready || { echo "Rollback failed health check"; exit 1; }
    echo "Previous release is healthy"
    exit 1
fi
cp source/deploy/compose*.yaml previous-compose/
printf '%s\n' "$sha" > current.new
mv current.new current
echo "Deployed main $sha"
