# OraPlan-SQL reproduction (planning-centric NL2SQL)

Reproduction framework for:

> **OraPlan-SQL: A Planning-Centric Framework for Complex Bilingual NL2SQL Reasoning**
> Marianne Menglin Liu, Sai Ashish Somayajula, et al. (Oracle AI), 2025
> arXiv:2510.23870

The paper's code is not public (the linked
`github.com/bluegitter/OraPlan-SQL` returns 404), so this project re-implements
the method from the paper and runs it with a **local `Qwen3.8-27B`** served by
vLLM instead of GPT-5.

## What is implemented

The paper decomposes NL2SQL into `f = f_sql ∘ f_plan`:

| Paper component | Code |
| --- | --- |
| Planner agent `f_plan: (Q, D) -> P` | `oranplan/planner.py`, `prompts/planner_system.txt` |
| SQL agent `f_sql: (P, D) -> S` | `oranplan/sql_agent.py`, `prompts/sql_agent_system.txt` |
| Schema retrieval (top-k schema elements) | `oranplan/retrieval.py::SchemaRetriever` |
| In-context examples for the SQL agent | `oranplan/retrieval.py::ICLRetriever` |
| Feedback-guided meta-prompting | `oranplan/meta_prompt.py`, `prompts/planner_guidelines.md` |
| Entity-linking guidelines (bilingual) | `prompts/entity_linking.md` |
| Diverse plans + majority voting over executions | `oranplan/pipeline.py` |
| Execution accuracy / validity (EX / VA) | `oranplan/execution.py`, `oranplan/evaluate.py` |

## Review-driven corrections

An external review of the first version identified measurement and leakage
issues. This version fixes them:

- **Archer EX (Algorithm 1)**: `oranplan/execution.py::archer_results_match`
  checks the gold SQL's outermost `ORDER BY` (row order required only then),
  allows consistent column permutations, and falls back to the paper's
  row/column frequency check for wide results. `reanalyze` re-scores saved
  predictions without model calls; `ex_archer` is now the primary metric and the
  legacy positional EX is kept for comparison.
- **Deduplication**: summaries deduplicate by question id (last record wins), and
  `--resume` retries records whose `selection` is `error`.
- **Failure export uses the winner's plan**: records store `selected_plan` and
  `selected_index`, so `export-failures` pairs the plan behind the selected SQL
  (not always `plans[0]`) and annotates a `failure_stage`
  (`invalid_sql`, `scoring_only`, `selection`, `planning_or_translation`).
- **No ICL answer leakage on train**: `--icl-exclude-db` removes all same-database
  examples (the current id is always excluded), so train-sample failures are
  collected under a genuinely cross-database condition.
- **Clean A/B/C/D ablation**: `--mode direct` (direct SQL), `--no-use-guidelines`,
  `--no-use-entity-linking`, `--no-sql-include-question`, and
  `--planner-guidelines` build the four conditions with one plan and one
  generation budget. `scripts/run_clean_experiments.sh` runs them.
- **Selection-policy re-analysis**: `reanalyze` also compares majority voting
  with "first candidate" and "first valid candidate" on the *same* saved
  candidates.
- **Language policy**: the planner prompt now explicitly requires English plans
  even for Chinese questions.
- **GPU wait**: `scripts/start_model.sh` polls `nvidia-smi` and waits until a GPU
  has `REQUIRED_FREE_MIB` (default 60 GiB) free. Embedding device `auto` picks a
  free GPU or falls back to CPU on OOM.

## Data

Archer: 414 train + 104 dev questions per language (EN/ZH) and 10 SQLite
databases. `dev` uses two databases that do **not** appear in `train`
(`concert_singer`, `world_1`), so ICL retrieval is genuinely cross-database.

Expected layout after `prepare`:

```
<data_dir>/
  en/{train,dev}.json
  zh/{train,dev}.json
  database/<db_id>/<db_id>.sqlite
```

`configs/default.json` points `data_dir` at
`/home/liguoshen/my_projects/data/archer`, where the zips already live.

## Quick start

```bash
cd /home/liguoshen/my_projects/oran-plan

# 1. Extract the zips in place (idempotent)
python3 scripts/prepare_data.py

# 2. Make sure the local model is serving (it is on 127.0.0.1:8013)
curl -s http://127.0.0.1:8013/v1/models

# 3. Full pipeline on a small dev subset first
python3 -m oranplan run --lang en --split dev --limit 5 --workers 2

# 4. Full English + Chinese dev
bash scripts/run_experiment.sh                 # LANGS="en zh" SPLIT=dev

# 5. Archer EX re-scoring of saved predictions (no GPU)
python3 -m oranplan reanalyze \
  --predictions runs/en-dev/predictions.jsonl --output-dir runs/en-dev/reanalysis

# 6. Clean A/B/C/D ablation (waits for GPU memory before starting the model)
bash scripts/run_clean_experiments.sh
```

Outputs go to `runs/<lang>-<split>/`:

- `predictions.jsonl` – plans, candidate SQL, executions, selected SQL, vote counts, per-question EX/VA
- `metrics.json`, `metrics.md` – overall, per-database and per-reasoning-type EX/VA
- `run_config.json` – exact configuration used

Resume an interrupted run with `--resume` (idempotent per question id).

## Configuration

Edit `configs/default.json` or override on the command line:

```bash
python3 -m oranplan run --lang zh --split dev \
  --model Qwen3.8-27B --base-url http://127.0.0.1:8013/v1 \
  --num-plans 3 --top-k-tables-planner 8 --top-k-tables-sql 5 \
  --top-k-icl 5 --workers 4
```

Key knobs mirror the paper: `num_plans` (diverse plans), `temperature_planner`
(0.7 in the paper), `temperature_sql` (0.0), `top_k_tables_*`,
`top_k_icl`, `sample_rows` (sample rows in the prompt), `expand_foreign_keys`.

## Retrieval backends

`retriever` selects how schema elements and ICL examples are ranked:

- `tfidf` (default): dependency-light word + character n-gram TF-IDF.
- `embedding`: local sentence embeddings via HuggingFace `transformers`.
  - English: `embedding_model_en` (default `bge-large-en-v1.5`, CLS pooling).
  - Chinese: `embedding_model_zh` (default
    `paraphrase-multilingual-mpnet-base-v2`, mean pooling).
  - The model's `1_Pooling/config.json` is honored; vectors are L2-normalized
    and cached under `cache/embeddings/<model>/<namespace>.npz`.

Embedding runs need `torch` + `transformers`. A ready environment is
`/data/share/conda_envs/vllm/bin/python`:

```bash
/data/share/conda_envs/vllm/bin/python -m oranplan run \
  --lang en --split dev --retriever embedding --embedding-device cuda:1 \
  --num-plans 3
```

Useful selectors:

- `--db <db_id>`: evaluate a single database.
- `--per-db <n>`: take the first `n` questions per database (for diverse
  meta-prompting samples).
- `--planner-guidelines <file-in-prompts/>`: swap the planner guidelines file.

Experiment drivers:

```bash
bash scripts/run_clean_experiments.sh  # Archer re-score + clean A/B/C/D (waits for GPU)
bash scripts/run_suite.sh              # retrieval/voting/temperature matrix (world_1)
bash scripts/run_post_suite.sh         # embedding-only + diverse-train meta-prompting
python3 -m oranplan reanalyze --predictions <pred.jsonl> --output-dir <dir>
python3 scripts/summarize_runs.py      # writes runs/RESULTS.md
```

## Metrics

- **Archer EX** (primary): execution match following Archer Algorithm 1. If the
  gold SQL has an outermost `ORDER BY`, row order must match; otherwise rows are
  compared as a multiset. Column permutations are allowed in both cases.
- **Legacy positional EX**: the previous order-insensitive, column-positional
  comparison (kept for continuity).
- **Ordered positional EX**: strict row order and column position (diagnostic).
- **VA**: fraction of selected SQL statements that execute without error.
- `reanalyze` also reports flips between legacy and Archer EX and compares
  first-any / first-valid / majority-vote selection on the same candidates.

## Feedback-guided meta-prompting loop

1. Run a split and export failed questions:

```bash
python3 -m oranplan export-failures \
  --predictions runs/en-dev/predictions.jsonl \
  --output runs/en-dev/failures.jsonl --mode ex
```

2. Fill the `feedback` field with human notes (optional but recommended).
3. Distill new guidelines and point the config at them:

```bash
python3 -m oranplan meta-refine \
  --failures runs/en-dev/failures.jsonl \
  --existing prompts/planner_guidelines.md \
  --output prompts/planner_guidelines.generated.md
```

4. Set `planner_guidelines` to `planner_guidelines.generated.md` in
   `configs/default.json`, then re-run. Iterate.

`prompts/planner_guidelines.md` is seeded with the paper's appendix rules
(arithmetic/aggregation and hypothetical/counterfactual) plus temporal, ranking,
join-scope and output-discipline rules. `prompts/entity_linking.md` encodes the
multilingual entity-variant strategy.

## Reproduction results (this machine)

Local `Qwen3.8-27B`, 16k context, thinking disabled. Full public dev splits,
re-scored offline with Archer Algorithm 1 (no model calls):

| split | n | Archer EX | legacy EX | VA |
| --- | --- | --- | --- | --- |
| EN dev | 104 | **53.85%** (56/104) | 52.88% | 99.04% |
| ZH dev | 104 | **51.92%** (54/104) | 48.08% | 100% |

Archer EX differs from the legacy metric by 1 question (EN) and 4 questions
(ZH); all flips are cases where Archer's column-permutation rule accepts an
otherwise-correct result. See `reports/en-dev-archer.md` and
`reports/zh-dev-archer.md`.

Selection policy on the same saved candidates (Archer-correct counts):

| split | n | majority vote | first candidate | first valid |
| --- | --- | --- | --- | --- |
| EN | 104 | 56 | 55 | 56 |
| ZH | 104 | 54 | 42 | 43 |

Majority voting is worth +1 question on EN and +11/+12 on ZH relative to
first-candidate selection, measured without re-sampling.

### Clean ablation (review protocol)

Full EN dev (104 questions), single plan, TF-IDF, SQL agent does **not** see the
original question (except E). D's rules are refined on a cross-database train
sample (`--icl-exclude-db`), so dev is unseen during refinement.

| condition | planner | guidelines | Archer EX | VA |
| --- | --- | --- | --- | --- |
| A | none (direct SQL) | — | 28.85% (30/104) | 97.12% |
| B | minimal (format only) | none | 24.04% (25/104) | 100% |
| C | minimal | paper appendix rules | **47.12%** (49/104) | 100% |
| D | minimal | refined from train failures | 39.42% (41/104) | 99.04% |
| E | same as C + SQL sees question | paper appendix rules | **48.08%** (50/104) | 98.08% |

- Minimal planning without rules is worse than direct SQL (A→B -4.81 pp).
- The explicit planner rules are the main driver (B→C **+23.08 pp**).
- Automatic refinement did not add value (C→D -7.70 pp); with n=104 the SE is
  ~4.9 pp, so this is suggestive rather than definitive.
- Showing the original question to the SQL agent gives +0.96 pp (+1 question).
- Leakage check: cross-database ICL scores **37.5%** (24/64) on the train sample
  versus 54.69% (35/64) with the old same-database ICL.

Details: `reports/clean-ablation.md`; generated rules:
`prompts/planner_guidelines.clean.md`.

Held-out study on EN dev / `world_1` (52 questions; guidelines refined on
`concert_singer`, so `world_1` is not used for refinement), Archer EX:

| variant | retrieval | guidelines | plans | temp | Archer EX % |
| --- | --- | --- | --- | --- | --- |
| baseline | tfidf | seeded | 3 | 0.7 | **50.00** |
| meta-refine v1 | tfidf | from concert_singer | 3 | 0.7 | 42.31 |
| embedding | bge-large-en | seeded | 3 | 0.7 | 48.08 |
| embedding | bge-large-en | v1 | 3 | 0.7 | 48.08 |
| embedding | bge-large-en | v2 (diverse train failures) | 3 | 0.7 | 48.08 |
| voting | bge-large-en | v1 | 1 | 0.7 | 44.23 |
| voting | bge-large-en | v1 | 5 | 0.7 | 48.08 |
| temperature | bge-large-en | v1 | 3 | 1.0 | 40.38 |

Observations:

- **Majority voting** is the clearest gain and is confirmed offline on the same
  candidates (no re-sampling): +1 EN, +11 ZH over first-candidate.
- **Embedding retrieval is neutral on Archer** because its schemas are tiny
  (3-13 tables); with `top_k_tables >= #tables` the schema retriever returns
  everything, so only ICL example selection changes.
- **Meta-prompting is sensitive**: guidelines distilled from one database
  (`concert_singer`) overfit another domain (`world_1`); diverse train failures
  removed the regression but did not beat the baseline. The clean v3
  cross-database loop and the A/B/C/D ablation are wired in
  `scripts/run_clean_experiments.sh` and write to `runs/clean/`.
- With 52 questions one question is ~1.9 pp; treat small differences as noise
  (binomial SE ~7 pp).

Note on the first version's training sample: it retrieved the current question
itself as the top-1 ICL example (64/64) because the train ICL index included the
same database. `--icl-exclude-db` fixes this; results from the old
`runs/post/train-sample-perdb8-n1` are therefore not directly comparable.

## Faithfulness notes / known limitations

- **Model**: the paper uses GPT-5. This reproduction targets the local
  `Qwen3.8-27B` (16k context, thinking disabled), so absolute EX will differ.
- **Retriever**: the paper uses an embedding retriever. This ships a
  dependency-light TF-IDF (word + character n-gram) retriever in the same
  interface; it works for English and Chinese offline. Swap
  `oranplan/retrieval.py` for an embedding index to match the paper more
  closely.
- **Splits**: only `train` and `dev` are public; the Archer 2025 **test** set is
  private. Reproduction targets the 104-question dev sets (the paper's ablation
  split). The released data here contains 10 databases (8 train + 2 dev) rather
  than the paper's 20.
- **SQL agent input**: the paper feeds the plan (and schema/ICL) to the SQL
  agent. The default here also includes the original question as reference
  (`sql_include_question: true`); the clean A/B/C/D ablation sets it to `false`
  so the comparison matches the paper's `(plan, schema) -> SQL` formulation.
- **Archer scorer version**: `archer_results_match` implements Algorithm 1 from
  the Archer paper appendix. The exact scorer used by the 2025 blind-test server
  is not public, so the re-scored numbers may still differ slightly from the
  official leaderboard.
- **Guideline leakage**: `prompts/planner_guidelines.md` is seeded with generic
  rules. When running the meta-prompting loop, derive guidelines on a held-out
  set that is disjoint from the split you report numbers on; otherwise the
  refinement leaks into the evaluation. `scripts/run_clean_experiments.sh`
  refines on train (cross-database ICL) and evaluates on dev.
- **Majority voting** groups candidates by normalized execution result and
  picks the largest group; ties break by generation order.
- **Prompt budget**: prompts are trimmed (drop ICL examples, then sample rows)
  to fit the 16k context window.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
