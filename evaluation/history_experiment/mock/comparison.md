# History experiment — arms side by side

> **Contains MOCK arms**: harness check only; mock rows are not results.

| arm | plans / no_plans | violations | expected matched | AI used / fallback (rate) | overlap last · window (n) | repeated last patterns | hinted / loads shown | AI loads kept / dropped | direction agree / disagree | latency p50 / p95 ms | tokens in / out |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rules_history | 15 / 0 | 0 | 15/15 | — | 0.0364 · 0.0545 (11) | 0.5455 | 9 / 9 | 0 / 0 | 0 / 0 | — | — |
| ai_nohistory_mock (mock) | 15 / 0 | 0 | 15/15 | 15 / 0 (0.0) | 0.0 · 0.0 (11) | 2.3636 | 0 / 0 | 0 / 0 | 0 / 0 | — | — |
| ai_history_mock (mock) | 15 / 0 | 0 | 15/15 | 15 / 0 (0.0) | 0.0 · 0.0 (11) | 2.3636 | 1 / 1 | 1 / 2 | 0 / 1 | — | — |

Overlap = share of plan exercises that were in the most recent session (last) or in any of the last three (window), over scenarios with history and a plan; lower is better only where alternatives existed (per scenario in per_scenario.json → history). Direction = whether an AI load moved the same way as the rule relative to the last working weight.
