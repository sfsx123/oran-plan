# Archer re-scoring

- Predictions: `/home/liguoshen/my_projects/oran-plan/runs/zh-dev/predictions.jsonl`
- Records: 104 (duplicates removed: 0)

| metric | value |
| --- | --- |
| Archer EX | **51.92%** (54/104) |
| Legacy positional EX | 48.08% (50/104) |
| Ordered positional EX | 46.15% |
| SQL validity | 100.0% (104/104) |

## Flips between legacy and Archer EX

- Total flips: 4 (Archer accepts: 4, Archer rejects: 0)

| id | db | gold ORDER BY | legacy | archer | question |
| --- | --- | --- | --- | --- | --- |
| zh-dev-0013 | concert_singer | False | False | True | 返回“Home Visits”音乐会20周年的时候它的参演歌手的年纪，同时给出参演歌手的名字。 |
| zh-dev-0025 | concert_singer | False | False | True | 请告诉我平均入座率最低和最高的场馆的名字以及它们各自举办过的音乐会数量。 |
| zh-dev-0026 | concert_singer | False | False | True | 假如盖菲尔德公园场馆的容量是汉普登公园场馆的十分之一，平均入座率最低和最高的场馆分别是哪个，它们分别开过几场音乐会？ |
| zh-dev-0027 | concert_singer | False | False | True | 假如盖菲尔德公园场馆的容量是汉普登公园场馆的十分之一，请告诉我平均入座率最低和最高的场馆的名字以及它们各自举办过的音乐会数量。 |

## Selection policy (multi-candidate runs)

- Questions with >1 candidate: 104
- majority vote correct: 54
- first candidate (any) correct: 42
- first valid candidate correct: 43

