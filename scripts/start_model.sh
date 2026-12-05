#!/usr/bin/env bash
# Start a local vLLM server, waiting until a GPU has enough free memory.
set -euo pipefail
cd "$(dirname "$0")/.."

MODEL_PATH=${MODEL_PATH:-/home/liguoshen/MODELS/Qwen3.8-27B}
SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-Qwen3.8-27B}
PORT=${PORT:-8013}
TARGET_GPU=${TARGET_GPU:-auto}
REQUIRED_FREE_MIB=${REQUIRED_FREE_MIB:-60000}
GPU_MEM_UTIL=${GPU_MEM_UTIL:-0.76}
MAX_MODEL_LEN=${MAX_MODEL_LEN:-16384}
POLL_SECONDS=${POLL_SECONDS:-60}
MAX_WAIT_HOURS=${MAX_WAIT_HOURS:-0}
VLLM_PY=${VLLM_PY:-/data/share/conda_envs/vllm/bin/python}
LOG=${LOG:-logs/vllm.log}
WAIT_LOG=${WAIT_LOG:-logs/gpu_wait.log}
mkdir -p logs

log() { echo "[$(date '+%F %T')] $*" | tee -a "$WAIT_LOG"; }

server_up() { curl -fsS "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1; }

if server_up; then
  log "model already serving on port ${PORT}; reusing it"
  exit 0
fi

if ! command -v nvidia-smi >/dev/null 2>&1; then
  log "nvidia-smi not found; cannot wait for GPU memory"
  exit 1
fi

pick_gpu() {
  nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits |
    awk -F', *' -v want="$TARGET_GPU" '
      {gsub(/ /,"",$1); gsub(/ /,"",$2);
       if (want != "auto" && $1 != want) next;
       if ($2 + 0 > best) {best = $2 + 0; idx = $1}}
      END {if (idx != "") print idx, best}'
}

start_ts=$(date +%s)
while true; do
  read -r gpu free <<<"$(pick_gpu || true)"
  if [[ -z "${gpu:-}" ]]; then
    log "no GPU matched TARGET_GPU=${TARGET_GPU}; exiting"
    exit 1
  fi
  if (( free >= REQUIRED_FREE_MIB )); then
    log "GPU ${gpu} has ${free}MiB free (>= ${REQUIRED_FREE_MIB}MiB); launching vLLM"
    break
  fi
  log "GPU ${gpu} has ${free}MiB free (< ${REQUIRED_FREE_MIB}MiB); waiting ${POLL_SECONDS}s"
  if (( MAX_WAIT_HOURS > 0 )) && (( $(date +%s) - start_ts >= MAX_WAIT_HOURS * 3600 )); then
    log "waited ${MAX_WAIT_HOURS}h, giving up"
    exit 1
  fi
  sleep "$POLL_SECONDS"
done

export PATH="$(dirname "$VLLM_PY"):$PATH"
CUDA_VISIBLE_DEVICES="$gpu" nohup "$VLLM_PY" -m vllm.entrypoints.openai.api_server \
  --model "$MODEL_PATH" \
  --served-model-name "$SERVED_MODEL_NAME" \
  --host 127.0.0.1 \
  --port "$PORT" \
  --dtype bfloat16 \
  --max-model-len "$MAX_MODEL_LEN" \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --enforce-eager \
  --generation-config vllm \
  --gdn-prefill-backend triton \
  >"$LOG" 2>&1 &
echo $! > logs/vllm.pid
log "started vLLM pid $(cat logs/vllm.pid) on GPU ${gpu}, port ${PORT}"

for _ in $(seq 1 1800); do
  if server_up; then
    log "vLLM ready at http://127.0.0.1:${PORT}/v1"
    exit 0
  fi
  if ! kill -0 "$(cat logs/vllm.pid)" 2>/dev/null; then
    log "vLLM exited during startup; see ${LOG}"
    tail -n 40 "$LOG" >&2 || true
    exit 1
  fi
  sleep 2
done
log "timed out waiting for vLLM"
exit 1
