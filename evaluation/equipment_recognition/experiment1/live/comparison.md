# Equipment recognition — modes side by side

| mode | coverage | scored | TP | FP | FN | precision | recall | false on negatives | valid exercises lost (beg / int) | wrongly unlocked (beg / int) | correction burden (total, mean) | latency p50 / p95 (end to end) | cost per photo (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| roboflow | full | 6 | 1 | 2 | 13 | 0.333 | 0.071 | 0 | 280 / 460 | 2 / 2 | 16, 2.67 | 428 / 8625 | n/a |
| roboflow | shared | 6 | 1 | 2 | 1 | 0.333 | 0.500 | 2 | 2 / 2 | 2 / 2 | 4, 0.67 | 428 / 8625 | n/a |
| vision | full | 6 | 11 | 2 | 3 | 0.846 | 0.786 | 0 | 86 / 159 | 28 / 34 | 5, 0.83 | 2044 / 7395 | 0.000310 |
| vision | shared | 6 | 2 | 0 | 0 | 1.000 | 1.000 | 0 | 0 / 0 | 0 / 0 | 0, 0.00 | 2044 / 7395 | 0.000310 |
| both | full | 6 | 11 | 3 | 3 | 0.786 | 0.786 | 0 | 86 / 159 | 28 / 34 | 8, 1.33 | 2548 / 16020 | 0.000310 |
| both | shared | 6 | 2 | 2 | 0 | 0.500 | 1.000 | 2 | 0 / 0 | 0 / 0 | 4, 0.67 | 2548 / 16020 | 0.000310 |

Shared coverage scores both recognisers on the detector's own classes only; full coverage is what the app can use (all catalog equipment).
