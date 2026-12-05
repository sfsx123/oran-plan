#!/usr/bin/env bash
# Post-suite experiments:
#   A) embedding retrieval with the SEEDED guidelines (isolates retrieval)
#   B) meta-prompting on DIVERSE train failures -> v2 guidelines -> eval on world_1
set -uo pipefail
cd "$(dirname "$0")/.."

SYS_PY=${SYS_PY:-python3}
EMB_PY=${EMB_PY:-/data/share/conda_envs/vllm/bin/python}
BASE=${BASE:-runs/post}
WORKERS=${WORKERS:-4}
EMB_DEVICE=${EMB_DEVICE:-auto}
mkdir -p "$BASE" logs

log() { echo "[$(date '+%F %T')] $*" | tee -a logs/post_suite.log; }

ensure_server() {
  if curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1; then return 0; fi
  log "model server unreachable; restarting"
  REQUIRED_FREE_MIB=${REQUIRED_FREE_MIB:-60000} timeout 86400 bash scripts/start_model.sh >>logs/post_suite.server.log 2>&1 || true
  curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1
}

report() {
  $SYS_PY -c "import json;m=json.load(open('$BASE/$1/metrics.json'));print(m['overall'])" 2>/dev/null || echo "n/a"
}

run_one() {
  local name=$1; shift
  ensure_server
  log "START $name"
  if "$@" >>"logs/post_suite.${name}.log" 2>&1; then
    log "DONE $name -> $(report "$name")"
    return 0
  fi
  log "FAIL $name, retrying with --resume"
  ensure_server
  if "$@" --resume >>"logs/post_suite.${name}.log" 2>&1; then
    log "DONE(retry) $name -> $(report "$name")"
  else
    log "FAIL(retry) $name"
  fi
}

# A) embedding + seeded guidelines (isolate the retriever change)
run_one "world1-emb-seeded-n3" \
  "$EMB_PY" -m oranplan run --lang en --split dev --db world_1 --workers "$WORKERS" \
  --retriever embedding --embedding-device "$EMB_DEVICE" --num-plans 3 \
  --run-dir "$BASE/world1-emb-seeded-n3"

# B1) diverse failures from the train databases (8 per db, single plan)
run_one "train-sample-perdb8-n1" \
  "$SYS_PY" -m oranplan run --lang en --split train --per-db 8 --workers "$WORKERS" \
  --retriever tfidf --num-plans 1 --run-dir "$BASE/train-sample-perdb8-n1"

# B2) export failures + meta-refine into v2 guidelines
ensure_server
log "EXPORT failures + META-REFINE v2"
$SYS_PY -m oranplan export-failures \
  --predictions "$BASE/train-sample-perdb8-n1/predictions.jsonl" \
  --output "$BASE/train-failures.jsonl" --mode ex \
  >>logs/post_suite.metarefine.log 2>&1
$SYS_PY -m oranplan meta-refine \
  --failures "$BASE/train-failures.jsonl" \
  --existing prompts/planner_guidelines.md \
  --output prompts/planner_guidelines.v2.md \
  >>logs/post_suite.metarefine.log 2>&1
log "META-REFINE v2 -> $(tail -3 logs/post_suite.metarefine.log | tr '\n' ' ')"

# B3) evaluate v2 guidelines on the held-out dev database
run_one "world1-emb-v2-n3" \
  "$EMB_PY" -m oranplan run --lang en --split dev --db world_1 --workers "$WORKERS" \
  --retriever embedding --embedding-device "$EMB_DEVICE" \
  --planner-guidelines planner_guidelines.v2.md --num-plans 3 \
  --run-dir "$BASE/world1-emb-v2-n3"

$SYS_PY scripts/summarize_runs.py >>logs/post_suite.log 2>&1 || true
log "ALL POST-SUITE RUNS FINISHED"
