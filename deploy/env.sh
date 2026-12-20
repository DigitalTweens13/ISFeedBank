export W="$PWD"
export PATH="$W/.runtime/otp/bin:$W/.runtime/venv/bin:$PATH"
export TEAM="$(cd "$W/../src/individual" && pwd)"
export ISFEED_WEB_DIST="$TEAM/FECode/web/dist"
export PYTHONPATH="$W:$TEAM/BECode/BE_Daev_Sprint3:$TEAM/DQCode/DQ_Zatsepina_Sprint3:$TEAM/BGCode:$TEAM/MLCode:$TEAM/DACode:$TEAM/../../docs"
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false
export SENTIMENT_ENCODER="$W/.runtime/sentiment" TOPIC_ENCODER="$W/.runtime/topic" HF_HOME="$W/.run/hf"
# The original 16-record scenario stays in its own SQLite file.
export ISFEED_DB="$W/.run/data.sqlite"
if [ -f "$W/.run/sravni.sqlite" ] && [ "${ISFEED_SCENARIO:-}" != "control" ]; then
    export ISFEED_DB="$W/.run/sravni.sqlite"
fi
export ISFEED_API=http://127.0.0.1:4180/api/v1
export RABBITMQ_HOST=127.0.0.1 RABBITMQ_PORT=5693 RABBITMQ_USER=guest RABBITMQ_PASSWORD=guest RABBITMQ_VHOST=/
mkdir -p .run/rabbit
