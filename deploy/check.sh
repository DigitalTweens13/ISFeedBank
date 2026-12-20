#!/bin/sh
set -eu
cd "$(dirname "$0")"
. ./env.sh
# Broker unit tests use the team's fake transport and its own credentials.
unset RABBITMQ_HOST RABBITMQ_USER RABBITMQ_PASSWORD RABBITMQ_PORT RABBITMQ_VHOST ISFEED_DB ISFEED_API
for suite in "$TEAM/BECode/BE_Daev_Sprint3/tests" "$TEAM/BGCode/tests" "$TEAM/DQCode/DQ_Zatsepina_Sprint3/tests" "$TEAM/MLCode/tests"; do
  python -m pytest -p no:cacheprovider -q "$suite"
done
python -m pytest -p no:cacheprovider -q "$TEAM"/MLCode/verification/worker_checks.py "$TEAM"/MLCode/verification/test_metrics.py "$TEAM"/MLCode/verification/test_case_access.py
(cd "$TEAM/FECode/web" && node_modules/.bin/tsc --noEmit && npm test && cd mobile && node_modules/.bin/tsc --noEmit)
