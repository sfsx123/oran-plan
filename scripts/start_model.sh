#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

MODEL_PATH=${MODEL_PATH:-/home/liguoshen/MODELS/Qwen3.8-27B}
SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-Qwen3.8-27B}
PORT=${PORT:-8013}
GPU=${TARGET_GPU:-1}
VLLM_PY=${VLLM_PY:-/data/share/conda_envs/vllm/bin/python}
LOG=${LOG:-logs/vllm.log}
mkdir -p logs

if curl -fsS "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1; then
  echo "model already serving on port ${PORT}"
  exit 0
fi

export PATH="$(dirname "$VLLM_PY"):$PATH"
CUDA_VISIBLE_DEVICES="$GPU" nohup "$VLLM_PY" -m vllm.entrypoints.openai.api_server \
  --model "$MODEL_PATH" \
  --served-model-name "$SERVED_MODEL_NAME" \
  --host 127.0.0.1 \
  --port "$PORT" \
  --dtype bfloat16 \
  --max-model-len "${MAX_MODEL_LEN:-16384}" \
  --gpu-memory-utilization "${GPU_MEM_UTIL:-0.76}" \
  --enforce-eager \
  --generation-config vllm \
  --gdn-prefill-backend triton \
  >"$LOG" 2>&1 &
echo $! > logs/vllm.pid
echo "started vLLM pid $(cat logs/vllm.pid) on GPU ${GPU}, port ${PORT}"

for _ in $(seq 1 900); do
  if curl -fsS "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1; then
    echo "vLLM ready at http://127.0.0.1:${PORT}/v1"
    exit 0
  fi
  sleep 2
done
echo "timed out waiting for vLLM; see $LOG" >&2
exit 1
