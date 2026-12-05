#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
SPLIT=${SPLIT:-dev}
LANGS=${LANGS:-"en zh"}
WORKERS=${WORKERS:-4}
NUM_PLANS=${NUM_PLANS:-3}

for lang in $LANGS; do
  run_dir="runs/${lang}-${SPLIT}"
  args=(--config configs/default.json --lang "$lang" --split "$SPLIT"
        --run-dir "$run_dir" --workers "$WORKERS" --num-plans "$NUM_PLANS")
  if [[ -n "${LIMIT:-}" ]]; then args+=(--limit "$LIMIT"); fi
  if [[ "${RESUME:-0}" == "1" ]]; then args+=(--resume); fi
  if [[ -n "${BASE_URL:-}" ]]; then args+=(--base-url "$BASE_URL"); fi
  if [[ -n "${MODEL:-}" ]]; then args+=(--model "$MODEL"); fi
  echo "== running $lang/$SPLIT =="
  "$PY" -m oranplan run "${args[@]}"
done
