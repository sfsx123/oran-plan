# Archer re-scoring

- Predictions: `/home/liguoshen/my_projects/oran-plan/runs/en-dev/predictions.jsonl`
- Records: 104 (duplicates removed: 0)

| metric | value |
| --- | --- |
| Archer EX | **53.85%** (56/104) |
| Legacy positional EX | 52.88% (55/104) |
| Ordered positional EX | 49.04% |
| SQL validity | 99.04% (103/104) |

## Flips between legacy and Archer EX

- Total flips: 1 (Archer accepts: 1, Archer rejects: 0)

| id | db | gold ORDER BY | legacy | archer | question |
| --- | --- | --- | --- | --- | --- |
| en-dev-0026 | concert_singer | False | False | True | Suppose Gayfield Park stadium had a tenth of the capacity of Hampden Park stadium, which s |

## Selection policy (multi-candidate runs)

- Questions with >1 candidate: 104
- majority vote correct: 56
- first candidate (any) correct: 55
- first valid candidate correct: 56

