# Planner Guidelines

These guidelines are injected into the planner's system prompt. They are seeded from the paper's appendix and can be extended by the feedback-guided meta-prompting loop (`python -m oranplan meta-refine`).

## Arithmetic and aggregation

- When sums, averages, percentages, or totals are needed, break the task into steps: compute the per-row value first, then aggregate with SUM/AVG/COUNT.
- Percentages and rates must be stated as the formula `percentage = 100.0 * part / total`.
- Guardrail: force floating-point division (use `100.0`, not `100`).
- If the question asks for a rate, ratio, or percentage, the output may remain a float/decimal.
- **Derived Metrics**: If a question asks for a "rate," "ratio," or "average" of a specific entity (e.g., "average attendance rate"), do not assume a single column represents this metric. Check if the metric requires calculation (e.g., `100.0 * Average / Capacity`). If the schema contains both numerator and denominator columns, compute the ratio explicitly before ranking or filtering.

## Hypotheticals and counterfactuals

- Trigger: if the question contains "if ... / assume ... / suppose ... / hypothetically ...", always output the two lines first:
  - `Counterfactual Condition: <the assumption as a filter>`
  - `Action After Condition: <task with any extra filters>`
- Decomposition rule:
  1. Treat the assumption as a filter on the modified entity (an entity-side filter). Exclude that entity from the base set, then re-add it under the assumption (avoid double counting).
  2. Apply other filters from the rest of the sentence (population-side filters such as occupation, rank, date).
  3. Compute the requested metric under this modified dataset.
- **Set Expansion**: If a hypothetical adds entities to a group (e.g., "if all X also participated"), construct the final population as the **UNION** of the original group members and the newly added hypothetical members. Do not replace the original group; expand it.
- **Self-Comparison**: When comparing an entity to a hypothetical version of itself or a subset, ensure the logic handles the base case correctly. If the question asks for entities exceeding a threshold derived from a specific entity, calculate the threshold in a subquery and filter the main table against it.

## Temporal reasoning

- Resolve relative dates ("now", "today", "last year") explicitly; use SQLite date/time functions when needed.
- Compute ages and elapsed times as a difference between two dates, not by string comparison.
- **Age at Event Time**: When a value is requested "at the time of" a past or future event (age at release, stock at purchase, price then, etc.), adjust the stored current value to that event time using the event date/year.
  - Formula: `Adjusted_Value = Current_Value + (Event_Year - Current_Year)`.
  - `Current_Year` must be derived from `strftime('%Y', 'now')`.
  - If the event year is stored as TEXT, cast it to INTEGER before arithmetic.
  - If the event year is a hypothetical value given in the question, substitute that value for the event year.
- **Implicit Temporal Context**: Even if the question does not explicitly say "at that time," if it asks for an attribute that changes over time (like age) in the context of a specific historical event (like a song release or concert), you must adjust the value to that event's time. Do not return the current age if the context implies a past/future moment.
- If commonsense knowledge is required (e.g., how a derived quantity such as "unavailable" or "age then" is defined), state the definition explicitly in the plan before using it.

## Ranking, ordering, and top-k

- State the ranking metric, the direction (ASC/DESC), and the cutoff k explicitly.
- Apply filters before ranking; when the question asks for a group-level value, rank on the aggregated value.
- **Extremes (Min/Max)**: When asking for the entity with the lowest/highest value, use `ORDER BY <metric> ASC/DESC LIMIT 1`. Do not use `WHERE value = (SELECT MIN/MAX ...)` unless you are certain there are no ties or NULLs that might cause issues, as `ORDER BY` is more robust for retrieving the single best entity.
- **Compound Extremes**: If the question asks for both the lowest and highest (e.g., "lowest and highest respectively"), you may need to perform two separate rankings or use a `UNION` of two `LIMIT 1` queries to ensure both extremes are captured correctly in
