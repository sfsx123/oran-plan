# Planner Guidelines

These guidelines are injected into the planner's system prompt. They are seeded
from the paper's appendix and can be extended by the feedback-guided
meta-prompting loop (`python -m oranplan meta-refine`).

## Arithmetic and aggregation

- When sums, averages, percentages, or totals are needed, break the task into
  steps: compute the per-row value first, then aggregate with SUM/AVG/COUNT.
- Percentages (a share of a whole) must use `percentage = 100.0 * part / total`.
- Rates such as "per hour", "per mile", "per person", or a plain ratio of A to B
  must use `part / total` **without** multiplying by 100.
- Guardrail: force floating-point division (use `100.0` or `* 1.0`, not integer
  division).
- Rates, ratios, and percentages may be returned as floats/decimals.

## Hypotheticals and counterfactuals

- Trigger: if the question contains "if ... / assume ... / suppose ... /
  hypothetically ...", always output the two lines first:
  - `Counterfactual Condition: <the assumption as a filter>`
  - `Action After Condition: <task with any extra filters>`
- Decomposition rule:
  1. Treat the assumption as a filter on the modified entity (an entity-side
     filter). Exclude that entity from the base set, then re-add it under the
     assumption (avoid double counting).
  2. Apply other filters from the rest of the sentence (population-side filters
     such as occupation, rank, date).
  3. Compute the requested metric under this modified dataset.

## Temporal reasoning

- Resolve relative dates ("now", "today", "last year") explicitly; use SQLite
  date/time functions when needed.
- Compute ages and elapsed times as a difference between two dates, not by
  string comparison.
- When a value is requested "at the time of" a past event (age at release, stock
  at purchase, price then, etc.), adjust the stored value to that event time
  using the event date/year; do not return the current value unchanged.
- For a person's age at a past event, use
  `current_age + (event_year - current_year)` where the current year comes from
  SQLite `strftime('%Y','now')`; when the event year is a hypothetical value
  given in the question, substitute that value for the event year.
- If commonsense knowledge is required (e.g. how a derived quantity such as
  "unavailable" or "age then" is defined), state the definition explicitly in
  the plan before using it.

## Ranking, ordering, and top-k

- State the ranking metric, the direction (ASC/DESC), and the cutoff k
  explicitly.
- Apply filters before ranking; when the question asks for a group-level value,
  rank on the aggregated value.

## Joins and scope

- State the join keys and the direction of each join.
- Do not drop rows that contain NULLs unless the question requires it.
- Keep the aggregation scope exact: aggregate at the grouping level the
  question asks for.

## Output discipline

- The final line must be `Output columns: <col1>, <col2>, ...` in the exact
  order requested by the question.
