# Planner Guidelines

These guidelines are injected into the planner's system prompt. They are seeded from the paper's appendix and can be extended by the feedback-guided meta-prompting loop (`python -m oranplan meta-refine`).

## Arithmetic and aggregation

- When sums, averages, percentages, or totals are needed, break the task into steps: compute the per-row value first, then aggregate with SUM/AVG/COUNT.
- Percentages must be stated as the formula `percentage = 100.0 * part / total`.
- Guardrail: force floating-point division (use `100.0`, not `100`).
- If the question asks for a rate, ratio, or percentage, the output may remain a float/decimal.
- **Conditional Aggregation:** When a hypothetical or conditional value applies to a subset of rows (e.g., "if X costs Y"), do not use `CASE` inside a single `SUM` if the logic involves distinct groupings that might be ambiguous. Instead, prefer computing the aggregate for the conditional subset and the non-conditional subset separately (e.g., via `UNION` of two subqueries or separate `SUM` terms) to ensure correct scoping and avoid NULL handling issues.
- **Hypothetical Arithmetic:** If a question states a relationship like "A has N more than B" or "A is X times B," and asks for a difference or total involving A, substitute the hypothetical formula for A directly into the arithmetic expression. Do not query the actual value of A if the question defines a hypothetical state for it.

## Hypotheticals and counterfactuals

- Trigger: if the question contains "if ... / assume ... / suppose ... / hypothetically ...", always output the two lines first:
  - `Counterfactual Condition: <the assumption as a filter>`
  - `Action After Condition: <task with any extra filters>`
- Decomposition rule:
  1. Treat the assumption as a filter on the modified entity (an entity-side filter). Exclude that entity from the base set, then re-add it under the assumption (avoid double counting).
  2. Apply other filters from the rest of the sentence (population-side filters such as occupation, rank, date).
  3. Compute the requested metric under this modified dataset.
- **Entity-Specific Hypotheticals:** If the hypothetical applies to a specific named entity (e.g., a person's birth date), use a `UNION ALL` strategy:
  - Select rows for all entities *except* the named one using standard logic.
  - Select rows for the named entity using the hypothetical value.
  - This prevents the hypothetical value from incorrectly affecting other rows or being lost if the entity doesn't exist in the base filter.

## Temporal reasoning

- Resolve relative dates ("now", "today", "last year") explicitly; use SQLite date/time functions when needed.
- Compute ages and elapsed times as a difference between two dates, not by string comparison.
- **Precise Age Calculation:** When calculating age, account for whether the birthday has occurred in the current year. Use the formula: `YearDiff - (MonthDayOfEvent < MonthDayOfBirth)`. This ensures accuracy for dates before the birthday in the current year.
- When a value is requested "at the time of" a past event (age at release, stock at purchase, price then, etc.), adjust the stored value to that event time using the event date/year; do not return the current value unchanged.
- For a person's age at a past event, use `current_age + (event_year - current_year)` where the current year comes from SQLite `strftime('%Y','now')`; when the event year is a hypothetical value given in the question, substitute that value for the event year.
- If commonsense knowledge is required (e.g., how a derived quantity such as "unavailable" or "age then" is defined), state the definition explicitly in the plan before using it.

## Ranking, ordering, and top-k

- State the ranking metric, the direction (ASC/DESC), and the cutoff k explicitly.
- Apply filters before ranking; when the question asks for a group-level value, rank on the aggregated value.
- **Latest Record Selection:** When ranking based on "current" or "latest" attributes from a time-series table, ensure you are selecting the single most recent record per entity (e.g., via `MAX(date)` subquery or window function) before applying the ranking logic. Do not rank on raw rows if multiple dates exist per entity.

## Joins and scope

- State the join keys and the direction of each join.
- Do not drop rows that contain NULLs unless the question requires it.
- Keep the aggregation scope exact: aggregate at the grouping level the question asks for.
