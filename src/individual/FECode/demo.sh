#!/bin/sh
# Run only in a Codespace or on a designated remote host.
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p .run
if [ -n "${CODESPACE_NAME:-}" ]; then
    host="$CODESPACE_NAME-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
    set -- -f compose.yaml -f compose.demo.yaml
else
    host="${1:?Pass a DNS name pointing to your server, without https://}"
    set -- -f compose.yaml -f compose.demo.yaml -f compose.https.yaml
fi
case "$host" in
    *[!A-Za-z0-9.-]*|.*|*..*|*.) echo "Проверьте имя сервера"; exit 1 ;;
esac
export DEMO_ORIGIN="https://$host"
if [ ! -s .run/demo.env ]; then
    {
        printf 'DEMO_PASSWORD=%s\n' "$(openssl rand -hex 16)"
        printf 'DB_PASSWORD=%s\n' "$(openssl rand -hex 24)"
        printf 'BROKER_PASSWORD=%s\n' "$(openssl rand -hex 24)"
    } >.run/demo.env
fi
export INITIAL_DATA=example
dc() { docker compose -p isfeedbank-demo --env-file .run/demo.env "$@"; }
dc "$@" config -q
dc "$@" up --build -d
printf 'Ждём разметку и назначение владельцев'
for i in $(seq 1 180); do
    result=$(dc "$@" exec -T db psql -U panel -d feedback -Atc "SELECT
        (SELECT count(*) FROM panel.reviews WHERE status='completed')>=16
        AND EXISTS(SELECT 1 FROM feedback_case WHERE owner_id IS NOT NULL)
        AND NOT EXISTS(SELECT 1 FROM feedback_case WHERE owner_id IS NULL)" 2>/dev/null || true)
    if [ "$result" = t ] && dc "$@" exec -T gateway python -c "import httpx; assert 'Доступ к демонстрации' in httpx.get('http://127.0.0.1:8080/panel/').text" && dc "$@" ps --status running --services | grep -qx worker; then
        printf '\nСтенд готов. %s/panel/\n' "$DEMO_ORIGIN"
        printf 'Пароль в .run/demo.env. Показать только пароль можно командой\n'
        echo "sed -n 's/^DEMO_PASSWORD=//p' .run/demo.env"
        if [ -n "${CODESPACE_NAME:-}" ]; then
            echo 'В Ports сделайте публичным только 8080, если решили поделиться стендом.'
        fi
        exit 0
    fi
    printf '.'
    sleep 5
done
printf '\nРазметка ещё не завершена. Проверьте docker logs isfeedbank-demo-worker-1\n'
exit 1
