#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
api="${API_URL:-http://127.0.0.1:8000}/api/v1"

send_fixture() {
    curl -fsS -X "$1" -H 'Content-Type: application/json' --data-binary "@$3" "$api/$2"
    printf '\n'
}

send_fixture POST reviews review.json
curl -fsS "$api/jobs?status=queued&limit=10"
printf '\n'
curl -fsS "$api/jobs/example-1/review"
printf '\n'
send_fixture PUT jobs/example-1/fragments fragments.json
curl -fsS "$api/jobs/example-1/fragments"
printf '\n'
send_fixture PUT jobs/example-1/assignments assignments.json
curl -fsS "$api/jobs/example-1"
printf '\n'

send_fixture POST reviews previous-review.json
send_fixture PUT jobs/example-2/fragments previous-fragments.json
send_fixture PUT jobs/example-2/assignments previous-assignments.json

curl -fsS "$api/analytics/dashboard?date_from=2026-06-20&date_to=2026-06-20&topic_id=transfers" |
    python3 -c 'import json, sys; actual = json.load(sys.stdin); expected = json.load(open("analytics.json")); assert actual == expected, actual; print(json.dumps(actual, indent=2))'
