#!/usr/bin/env bash
# Held-out experiment suite for the OraPlan-SQL reproduction.
#
# Protocol:
#   - guidelines are refined by meta-prompting on EN dev / concert_singer
#   - every run below is evaluated on EN dev / world_1 (held out from refinement)
#   - compares: TF-IDF vs embedding retrieval, and plan-count/temperature
set -uo pipefail
cd "$(dirname "$0")/.."

SYS_PY=${SYS_PY:-python3}
EMB_PY=${EMB_PY:-/data/share/conda_envs/vllm/bin/python}
DB=${DB:-world_1}
GEN=${GEN:-planner_guidelines.generated.md}
BASE=${BASE:-runs/suite}
WORKERS=${WORKERS:-4}
EMB_DEVICE=${EMB_DEVICE:-auto}
LIMIT_ARG=${LIMIT_ARG:-}
mkdir -p "$BASE" logs

log() { echo "[$(date '+%F %T')] $*" | tee -a logs/suite.log; }

ensure_server() {
  if curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1; then return 0; fi
  log "model server unreachable; restarting"
  REQUIRED_FREE_MIB=${REQUIRED_FREE_MIB:-60000} timeout 86400 bash scripts/start_model.sh >>logs/suite.server.log 2>&1 || true
  curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1
}

if [[ -n "$LIMIT_ARG" ]]; then LIMIT_ARGS=(--limit "$LIMIT_ARG"); else LIMIT_ARGS=(); fi

# Baseline: existing full EN run, restricted to the held-out database.
$SYS_PY - "$BASE" <<'PY' 2>&1 | tee -a logs/suite.log
import json, os, sys
sys.path.insert(0, ".")
from oranplan.evaluate import summarize, write_json, load_jsonl
records = [r for r in load_jsonl("runs/en-dev/predictions.jsonl") if r["db_id"] == "world_1"]
metrics = summarize(records)
write_json(os.path.join(sys.argv[1], "baseline-world1.json"), metrics)
print("BASELINE world_1 / seeded-tfidf-n3:", metrics["overall"])
PY

common=(--lang en --split dev --db "$DB" --planner-guidelines "$GEN" --workers "$WORKERS")
if [[ ${#LIMIT_ARGS[@]} -gt 0 ]]; then common+=("${LIMIT_ARGS[@]}"); fi

report() {
  local name=$1
  $SYS_PY -c "import json;m=json.load(open('$BASE/$name/metrics.json'));print(m['overall'])" 2>/dev/null || echo "n/a"
}

run_one() {
  local name=$1; shift
  ensure_server
  log "START $name"
  if "$@" >>"logs/suite.${name}.log" 2>&1; then
    log "DONE $name -> $(report "$name")"
    return 0
  fi
  log "FAIL $name, retrying with --resume"
  ensure_server
  if "$@" --resume >>"logs/suite.${name}.log" 2>&1; then
    log "DONE(retry) $name -> $(report "$name")"
  else
    log "FAIL(retry) $name"
  fi
}

run_one "world1-guidelines-tfidf-n3" \
  "$SYS_PY" -m oranplan run "${common[@]}" --retriever tfidf \
  --num-plans 3 --run-dir "$BASE/world1-guidelines-tfidf-n3"

run_one "world1-emb-n3" \
  "$EMB_PY" -m oranplan run "${common[@]}" --retriever embedding \
  --embedding-device "$EMB_DEVICE" --num-plans 3 --run-dir "$BASE/world1-emb-n3"

run_one "world1-emb-n1" \
  "$EMB_PY" -m oranplan run "${common[@]}" --retriever embedding \
  --embedding-device "$EMB_DEVICE" --num-plans 1 --run-dir "$BASE/world1-emb-n1"

run_one "world1-emb-n5" \
  "$EMB_PY" -m oranplan run "${common[@]}" --retriever embedding \
  --embedding-device "$EMB_DEVICE" --num-plans 5 --run-dir "$BASE/world1-emb-n5"

run_one "world1-emb-n3-temp10" \
  "$EMB_PY" -m oranplan run "${common[@]}" --retriever embedding \
  --embedding-device "$EMB_DEVICE" --num-plans 3 --temperature-planner 1.0 \
  --run-dir "$BASE/world1-emb-n3-temp10"

log "ALL SUITE RUNS FINISHED"
