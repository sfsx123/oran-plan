#!/usr/bin/env bash
# Clean experiment suite, following the external review:
#   0. re-score existing full dev predictions with Archer Algorithm 1 (no GPU)
#   1. collect planner failures on a CROSS-DATABASE train sample (no same-db ICL)
#   2. distill clean v3 guidelines from those failures
#   3. A/B/C/D ablation on full English dev, single plan, no original question
#   4. re-score every run with Archer EX and refresh runs/RESULTS.md
#
# Waits for GPU memory before starting the model.
set -uo pipefail
cd "$(dirname "$0")/.."

SYS_PY=${SYS_PY:-python3}
EMB_PY=${EMB_PY:-/data/share/conda_envs/vllm/bin/python}
BASE=${BASE:-runs/clean}
WORKERS=${WORKERS:-4}
REQUIRED_FREE_MIB=${REQUIRED_FREE_MIB:-60000}
mkdir -p "$BASE" logs

log() { echo "[$(date '+%F %T')] $*" | tee -a logs/clean.log; }

ensure_server() {
  if curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1; then return 0; fi
  log "model server unreachable; waiting for GPU memory and restarting"
  REQUIRED_FREE_MIB="$REQUIRED_FREE_MIB" MAX_WAIT_HOURS=${MAX_WAIT_HOURS:-12} \
    timeout 86400 bash scripts/start_model.sh >>logs/clean.server.log 2>&1 || true
  curl -fsS "http://127.0.0.1:8013/v1/models" >/dev/null 2>&1
}

report() {
  $SYS_PY -c "import json;m=json.load(open('$BASE/$1/metrics.json'));o=m['overall'];print('archer_ex=%s (%s/%s) legacy_ex=%s va=%s'%(o.get('ex_archer'),o.get('ex_archer_count'),o['n'],o['ex'],o['va']))" 2>/dev/null || echo "n/a"
}

has_error_records() {
  local path="$BASE/$1/predictions.jsonl"
  [[ -f "$path" ]] || return 1
  grep -q '"selection": "error"' "$path"
}

run_one() {
  local name=$1; shift
  ensure_server
  log "START $name"
  if "$@" >>"logs/clean.${name}.log" 2>&1 && ! has_error_records "$name"; then
    log "DONE $name -> $(report "$name")"
    return 0
  fi
  log "FAIL/partial $name, retrying with --resume"
  ensure_server
  if "$@" --resume >>"logs/clean.${name}.log" 2>&1 && ! has_error_records "$name"; then
    log "DONE(retry) $name -> $(report "$name")"
  else
    log "FAIL(retry) $name"
  fi
}

fixed=(--lang en --workers "$WORKERS" --retriever tfidf --num-plans 1
       --no-sql-include-question)

# 0) No-GPU re-scoring of the earlier full-dev runs.
log "re-score existing EN/ZH dev with Archer EX"
$SYS_PY -m oranplan reanalyze --predictions runs/en-dev/predictions.jsonl \
  --output-dir runs/en-dev/reanalysis >>logs/clean.reanalyze.log 2>&1 || log "EN reanalyze failed"
$SYS_PY -m oranplan reanalyze --predictions runs/zh-dev/predictions.jsonl \
  --output-dir runs/zh-dev/reanalysis >>logs/clean.reanalyze.log 2>&1 || log "ZH reanalyze failed"

# 1) Clean failure collection: train sample, cross-db ICL, seed guidelines.
run_one "train-seed-crossdb" \
  "$SYS_PY" -m oranplan run "${fixed[@]}" --split train --per-db 8 \
  --icl-exclude-db --use-guidelines --use-entity-linking \
  --planner-guidelines planner_guidelines.md \
  --run-dir "$BASE/train-seed-crossdb"

# 2) Export only planner-relevant failures and refine guidelines.
ensure_server
log "EXPORT planner failures + META-REFINE clean guidelines"
$SYS_PY -m oranplan export-failures \
  --predictions "$BASE/train-seed-crossdb/predictions.jsonl" \
  --output "$BASE/train-planner-failures.jsonl" --mode ex \
  --stages planning_or_translation >>logs/clean.metarefine.log 2>&1 || true
$SYS_PY -m oranplan meta-refine \
  --failures "$BASE/train-planner-failures.jsonl" \
  --existing prompts/planner_guidelines.md \
  --output prompts/planner_guidelines.clean.md \
  >>logs/clean.metarefine.log 2>&1 || log "meta-refine failed"

# 3) A/B/C/D ablation on the full English dev split.
run_one "dev-A-direct" \
  "$SYS_PY" -m oranplan run "${fixed[@]}" --split dev --mode direct \
  --run-dir "$BASE/dev-A-direct"

run_one "dev-B-minimal-planner" \
  "$SYS_PY" -m oranplan run "${fixed[@]}" --split dev --mode pipeline \
  --no-use-guidelines --no-use-entity-linking \
  --run-dir "$BASE/dev-B-minimal-planner"

run_one "dev-C-seed-rules" \
  "$SYS_PY" -m oranplan run "${fixed[@]}" --split dev --mode pipeline \
  --use-guidelines --use-entity-linking \
  --planner-guidelines planner_guidelines.md \
  --run-dir "$BASE/dev-C-seed-rules"

# Extra control: same as C but the SQL agent also sees the original question.
run_one "dev-E-seed-rules-with-question" \
  "$SYS_PY" -m oranplan run "${fixed[@]}" --split dev --mode pipeline \
  --use-guidelines --use-entity-linking --sql-include-question \
  --planner-guidelines planner_guidelines.md \
  --run-dir "$BASE/dev-E-seed-rules-with-question"

if [[ -f prompts/planner_guidelines.clean.md ]]; then
  run_one "dev-D-clean-refined" \
    "$SYS_PY" -m oranplan run "${fixed[@]}" --split dev --mode pipeline \
    --use-guidelines --use-entity-linking \
    --planner-guidelines planner_guidelines.clean.md \
    --run-dir "$BASE/dev-D-clean-refined"
else
  log "SKIP dev-D: prompts/planner_guidelines.clean.md was not produced"
fi

# 4) Re-score every new run and rebuild the comparison table.
for run in train-seed-crossdb dev-A-direct dev-B-minimal-planner dev-C-seed-rules dev-D-clean-refined dev-E-seed-rules-with-question; do
  if [[ -f "$BASE/$run/predictions.jsonl" ]]; then
    $SYS_PY -m oranplan reanalyze --predictions "$BASE/$run/predictions.jsonl" \
      --output-dir "$BASE/$run/reanalysis" >>logs/clean.reanalyze.log 2>&1 || true
  fi
done
$SYS_PY scripts/summarize_runs.py >>logs/clean.log 2>&1 || true
log "ALL CLEAN EXPERIMENTS FINISHED"
