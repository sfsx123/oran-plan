# Clean A/B/C/D/E ablation — EN dev (104 questions)

Follows the external review's protocol. Fixed across conditions: single plan,
TF-IDF retrieval, same schema/ICL settings, same generation budget, and the SQL
agent does **not** see the original question (except condition E). Guidelines for
D are refined on a **cross-database** train sample (8 questions per database
over 8 databases, `--icl-exclude-db`), so dev is never seen during refinement.

| condition | planner | guidelines | SQL sees question | Archer EX | VA |
| --- | --- | --- | --- | --- | --- |
| A | none (direct SQL) | — | yes | 28.85% (30/104) | 97.12% |
| B | minimal (format only) | none | no | 24.04% (25/104) | 100% |
| C | minimal | paper appendix rules (seed) | no | 47.12% (49/104) | 100% |
| D | minimal | refined from train failures | no | 39.42% (41/104) | 99.04% |
| E | same as C | seed | yes | 48.08% (50/104) | 98.08% |

Deltas: A→B **-4.81 pp**, B→C **+23.08 pp**, C→D **-7.70 pp**, C→E **+0.96 pp**.

Findings:

- A minimal planner with no correction rules is worse than direct SQL (A→B
  negative): planning alone is not the source of the gain.
- The paper's explicit planner rules are the main driver (B→C, +23.1 pp).
- Automatic feedback-guided refinement did **not** add value here (C→D, -7.7 pp):
  the clean v3 rules are reasonable but conflict with / dilute the seed rules for
  this 27B model. With n=104 the standard error is ~4.9 pp, so C→D is suggestive
  (~1.6 SE) while A/B vs C is unambiguous.
- Letting the SQL agent see the original question gives a small gain (+1 question,
  +0.96 pp), at a slight validity cost.
- Train-sample leakage check: cross-database ICL gives **37.5%** (24/64) on the
  train sample versus **54.69%** (35/64) with the old same-database ICL. The old
  train number was inflated by retrieving the question's own gold SQL.

Generated rules: `prompts/planner_guidelines.clean.md`.
