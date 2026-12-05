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
bash scripts/run_suite.sh        # retrieval/voting/temperature matrix (world_1)
bash scripts/run_post_suite.sh   # embedding-only + diverse-train meta-prompting
python3 scripts/summarize_runs.py  # writes runs/RESULTS.md
```

## Metrics

- **VA**: fraction of questions whose selected SQL executes without error.
- **EX**: fraction whose selected SQL result matches the gold SQL result
  (order-insensitive multiset with numeric tolerance). `ex_ordered` is also
  reported for diagnostics.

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

Local `Qwen3.8-27B`, 16k context, thinking disabled. Full public dev splits:

| split | n | EX % | VA % |
| --- | --- | --- | --- |
| EN dev | 104 | 52.88 | 99.04 |
| ZH dev | 104 | 48.08 | 100.0 |

Held-out study on EN dev / `world_1` (52 questions; guidelines refined on
`concert_singer`, so `world_1` is not used for refinement):

| variant | retrieval | guidelines | plans | temp | EX % |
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

- **Plan diversification / majority voting** gives the clearest gain here:
  `n=1` 44.23 -> `n=3` 48.08 (+3.85 pp). `n=5` does not improve over `n=3`,
  and raising planner temperature to 1.0 hurts.
- **Embedding retrieval is neutral on Archer** because its schemas are tiny
  (3-13 tables); with `top_k_tables >= #tables` the schema retriever returns
  everything, so only the ICL example selection changes.
- **Meta-prompting is sensitive**: guidelines distilled from one database
  (`concert_singer`) overfit and hurt another domain (`world_1`). Distilling
  from diverse train databases (8 per DB over 8 DBs) removed the regression but
  did not beat the baseline.
- With only 52 questions, one question is ~1.9 pp; treat small differences as
  noise (binomial SE ~7 pp).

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
  agent. This implementation also includes the original question as reference
  (`sql_include_question: true`); set it to `false` for the stricter paper
  setting.
- **Guideline leakage**: `prompts/planner_guidelines.md` is seeded with generic
  rules. When running the meta-prompting loop, derive guidelines on a held-out
  set that is disjoint from the split you report numbers on; otherwise the
  refinement leaks into the evaluation.
- **Majority voting** groups candidates by normalized execution result and
  picks the largest group; ties break by generation order.
- **Prompt budget**: prompts are trimmed (drop ICL examples, then sample rows)
  to fit the 16k context window.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
