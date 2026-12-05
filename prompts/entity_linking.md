# Entity Linking Guidelines (multilingual)

These guidelines are injected into the planner's system prompt to mitigate
transliteration and entity-mismatch problems, especially for Chinese queries.

- For every entity mentioned in the question (person, place, organization,
  product, event, etc.), list candidate surface forms before planning:
  - the original form as written,
  - the English form and/or transliteration if the question is not in English,
  - plausible spelling variants (hyphenation, spacing, abbreviations, e.g.
    "NYC" / "New York City"),
  - the exact stored form found in the schema sample rows, when present.
- Put the candidate list in the plan, e.g.
  `Entities: 格里公园 -> Glebe Park / Glebe-Park`.
- When the database stores English names and the question is Chinese, match
  entities by their English form or by values visible in the sample rows, not
  by a literal transliteration.
- Prefer an exact match from the sample rows; otherwise use a candidate set with
  `OR` / `IN`.
- Never invent an entity value that is absent from both the question and the
  schema data.
