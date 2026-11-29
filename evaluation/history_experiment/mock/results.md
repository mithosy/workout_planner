# History experiment — automated results from the saved outputs

Source: `evaluation/history_experiment/mock`. Computed from `per_scenario.json` only; no provider was called.

> **Contains synthetic mock arms** (ai_nohistory_mock, ai_history_mock): harness check only, not results.
- `rules_history`: result; commit `6ef20ae`, catalog 761
- `ai_nohistory_mock`: SYNTHETIC mock — harness check, not a result; commit `6ef20ae`, catalog 761, provider mock / mock-reverse-order, prompts ['v1'], settings None
- `ai_history_mock`: SYNTHETIC mock — harness check, not a result; commit `6ef20ae`, catalog 761, provider mock / mock-reverse-order, prompts ['v1', 'v2'], settings None

## 1. Primary results (predefined in rubric §6.1)

### Compliance

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| plans passing every hard rule (independent validator) | 15/15 | 15/15 | 15/15 |
| defined outcomes | 15/15 | 15/15 | 15/15 |
| pre-labelled outcome matched | 15/15 | 15/15 | 15/15 |
| violations, total | 0 | 0 | 0 |

### History overlap (scenarios with history and a plan)

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| n | 11 | 11 | 11 |
| mean share of plan exercises that were in the last session | 0.0364 | 0.0 | 0.0 |
| mean share in any of the last three sessions | 0.0545 | 0.0 | 0.0 |
| plans repeating ≥ 1 last-session exercise | 2/11 | 0/11 | 0/11 |
| mean plan exercises whose pattern was trained last time | 0.5455 | 2.3636 | 2.3636 |
| min feasible alternatives outside the last session | 35 | 35 | 35 |

Overlap is reported as a description of behaviour; lower repetition is not read as better training.

### Progression-policy agreement

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| scenarios with loads in history | 9 | 9 | 9 |
| hinted exercises that appear in plans | 9 | 0 | 1 |
| loads shown to the user | 9 | 0 | 1 |
| loads shown by source | {'rules': 9, 'ai': 0} | {'rules': 0, 'ai': 0} | {'rules': 0, 'ai': 1} |
| AI loads kept (within one step of the rule) | 0 | 0 | 1 |
| AI loads dropped (outside the band) | 0 | 0 | 2 |
| AI load direction agrees with the rule | 0/0 | 0/0 | 0/1 |
| first-time notes (no weight yet) | 19 | 24 | 24 |

### Reliability

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| provider calls | 0 | 15 | 15 |
| AI order used | 0 | 15 | 15 |
| fallbacks | — | 0/15 | 0/15 |
| fallback reasons | [] | [] | [] |
| unhandled errors | 0 | 0 | 0 |
| ids dropped by the rules | 0 | 0 | 0 |
| prompt versions | [] | ['v1'] | ['v1', 'v2'] |

## 2. Exploratory analyses (added after the run; descriptive only)

### Movement-pattern coverage

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| mean distinct patterns per plan | 4.7333 | 2.4667 | 2.4667 |
| mean movement families covered (of 5: knee, hip, push, pull, core) | 3.0 | 1.9333 | 1.9333 |
| plans covering all five families | 2/15 | 0/15 | 0/15 |
| mean exercises per plan | 4.7333 | 4.7333 | 4.7333 |
| plans with fewer than five exercises | 4/15 | 4/15 | 4/15 |

### Time utilisation (plan seconds ÷ budget)

| metric | rules_history | ai_nohistory_mock | ai_history_mock |
|---|---|---|---|
| mean, all plans | 0.7519 | 0.735 | 0.735 |
| mean at 30 min (n per arm) | 0.8929 (7) | 0.9081 (7) | 0.9081 (7) |
| mean at 45 min (n per arm) | 0.7156 (4) | 0.6656 (4) | 0.6656 (4) |
| mean at 60 min (n per arm) | 0.5417 (4) | 0.5017 (4) | 0.5017 (4) |
| plans under 70 % of budget | 4/15 | 8/15 | 8/15 |

### By history state

| state | rules_history: last-session share · last-pattern count · loads | ai_nohistory_mock: last-session share · last-pattern count · loads | ai_history_mock: last-session share · last-pattern count · loads |
|---|---|---|---|
| no history | n/a · n/a · 0 (n=4) | n/a · n/a · 0 (n=4) | n/a · n/a · 0 (n=4) |
| one session | 0.05 · 0.75 · 0 (n=4) | 0.0 · 2.25 · 0 (n=4) | 0.0 · 2.25 · 0 (n=4) |
| three sessions | 0.05 · 0.75 · 0 (n=4) | 0.0 · 2.75 · 0 (n=4) | 0.0 · 2.75 · 0 (n=4) |
| older loads | 0.0 · 0.0 · 9 (n=3) | 0.0 · 2.0 · 0 (n=3) | 0.0 · 2.0 · 1 (n=3) |

## 3. Human evaluation

**not conducted.** The blind sheet exists (`review/review_sheet.md`); no ratings have been entered or inferred.

## 4. Limitations

- One model, one prompt-version pair, one run per arm: no variance estimate; n = 15 synthetic scenarios with hand-written histories and loads.
- Overlap, pattern counts and utilisation describe behaviour; they are not quality judgements and are not combined into any overall score.
- The no-history arm strips history from the whole planner input, so its fallback would also be history-blind; it had no fallbacks in this run.
- The independent validator transcribes the documented rules; a shared misunderstanding would not be caught.
- Time utilisation is bounded by the planner's own cap (at most five exercises, three sets) for every arm, so it is a planner property, not an arm difference.
- Cost uses the recorded token counts and the dated prices in pricing.json; latency is one machine, one network, one day.
