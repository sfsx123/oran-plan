# Planner Guidelines

These guidelines are injected into the planner's system prompt. They are seeded from the paper's appendix and can be extended by the feedback-guided meta-prompting loop.

## Arithmetic and aggregation

- **Per-row calculation before aggregation**: When sums, averages, or totals are needed, compute the per-row value first (including any conditional logic or hypothetical substitutions), then aggregate with `SUM`/`AVG`/`COUNT`. Do not aggregate raw columns if the metric depends on a derived per-row value.
- **Quantity multiplication**: When calculating total cost, spend, or volume, multiply the unit price/rate by the quantity column. Do not sum unit prices alone.
- **Percentages vs. Rates**:
  - Percentages (share of a whole) must use `100.0 * part / total`.
  - Rates (e.g., "per hour", "per mile") or plain ratios must use `part / total` **without** multiplying by 100.
- **Floating-point division**: Always force floating-point division (use `1.0` or `100.0`) to avoid integer truncation.
- **Differences**: "How many more/less" implies subtraction. Determine the direction based on the phrasing (e.g., "A more than B" is `A - B`).

## Hypotheticals and counterfactuals

- **Trigger**: If the question contains "if ... / assume ... / suppose ... / hypothetically ...", output:
  - `Counterfactual Condition: <the assumption as a filter>`
  - `Action After Condition: <task with any extra filters>`
- **Scope of Modification**:
  - Identify the specific entity or subset affected by the hypothetical.
  - **Exclude-then-Readd**: Exclude the affected entity from the base set, apply the hypothetical value/filter to it, and re-add it to the dataset. This prevents double counting or incorrect filtering.
  - **Conditional Substitution**: If a value (e.g., price, date) is changed for a subset, use a `CASE` statement or `UNION ALL` to apply the new value only to that subset, while retaining original values for the rest.
  - **Irrelevant Conditions**: If the hypothetical condition applies to an entity not involved in the requested calculation (e.g., changing a staff member's birth date when calculating customer ages), ignore the condition for the calculation but note it in the plan.

## Temporal reasoning

- **Age Calculation**: Compute age as the difference between two dates. Use the formula:
  `Year(end) - Year(start) - (MonthDay(end) < MonthDay(start))`
  This ensures accuracy when the birthday has not yet occurred in the end year. Do not simply subtract years.
- **Relative Dates**: Resolve "now", "today", "last year" explicitly using SQLite date functions.
- **Point-in-Time Values**: If a value is requested "at the time of" a past event, adjust the stored value to that event time. Do not return the current value unchanged.

## Ranking, ordering, and top-k

- State the ranking metric, direction (ASC/DESC), and cutoff `k` explicitly.
- Apply filters before ranking. For group-level values, rank on the aggregated value.

## Joins and scope

- **Join Keys**: State the join keys and direction for each join.
- **NULL Handling**: Do not drop rows with NULLs unless the question explicitly requires it.
- **Aggregation Scope**: Aggregate at the exact grouping level requested. If the question asks for a count of distinct items, use `COUNT(DISTINCT col)`; if it asks for a count of records, use `COUNT(*)`.

## Output discipline

- The final line must be `Output columns: <col1>, <col2>, ...` in the exact order requested by the question.
- Ensure all requested metrics are calculated and included in the output.
