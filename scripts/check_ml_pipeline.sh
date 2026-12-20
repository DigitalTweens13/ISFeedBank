#!/usr/bin/env bash
# Run from any directory. Only the container created below is stopped.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
individual="$root/src/individual"
ml="$individual/MLCode"
be="$individual/BECode/BE_Daev_Sprint3"
dq="$individual/DQCode/DQ_Zatsepina_Sprint3"
bg="$individual/BGCode"
python_bin="${ML_PYTHON:-python}"
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export PYTHONPATH="$dq:$bg:$be:$root/docs"
export SENTIMENT_ENCODER="${SENTIMENT_ENCODER:-$ml/verification/local_runs/open-v6-nine-trace/encoders/sentiment}"
export TOPIC_ENCODER="${TOPIC_ENCODER:-$ml/verification/local_runs/open-v6-nine-trace/encoders/topic}"
for model in "$SENTIMENT_ENCODER" "$TOPIC_ENCODER"; do
    if [[ "$model" != /* || ! -r "$model/model.safetensors" ]]; then
        echo "Expected absolute path to a local model. See docs/ml/worker.md" >&2
        exit 1
    fi
done

run_tests() {
    local module_dir="$1"
    shift
    (cd "$module_dir" && "$python_bin" -m pytest -q -p no:cacheprovider "$@")
}
run_tests "$be" tests/test_api.py tests/test_dq_integration.py
run_tests "$dq" tests
run_tests "$bg" tests
run_tests "$ml" tests review_annotation verification/test_metrics.py verification/worker_checks.py verification/test_case_access.py

export RABBITMQ_USER=feedback RABBITMQ_PASSWORD=feedback
container="$(docker run --rm -d -p 127.0.0.1::5672 \
    -e RABBITMQ_DEFAULT_USER=feedback -e RABBITMQ_DEFAULT_PASS=feedback rabbitmq:3.13-management)"
trap 'docker stop "$container" >/dev/null' EXIT
ISFEED_TEST_PORT="$(docker port "$container" 5672/tcp | cut -d: -f2)"
export ISFEED_TEST_PORT
cd "$ml"
"$python_bin" -m verification.live_worker
