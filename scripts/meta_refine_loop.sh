#!/usr/bin/env bash
# Feedback-guided meta-prompting loop (offline refinement of planner guidelines).
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
RUN_DIR=${RUN_DIR:-runs/en-dev}
FAILURES=${FAILURES:-$RUN_DIR/failures.jsonl}
OUTPUT=${OUTPUT:-prompts/planner_guidelines.generated.md}

"$PY" -m oranplan export-failures \
  --predictions "$RUN_DIR/predictions.jsonl" \
  --output "$FAILURES" \
  --mode "${MODE:-ex}"

echo "Edit $FAILURES and fill in the \"feedback\" field, then run:"
echo "  $PY -m oranplan meta-refine --failures $FAILURES \\"
echo "      --existing prompts/planner_guidelines.md --output $OUTPUT"
echo "Then point configs/default.json \"planner_guidelines\" at the new file."
