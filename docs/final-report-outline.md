# Final report outline and submission checklist

This outline follows the course's **required report structure** (`Project Requirements.docx`):
title and team on the first page, an unnumbered Abstract, then five numbered sections in a fixed
order, **four pages maximum** for the main report. It is built from the evidence in this
repository only; every item points at a file, and anything not measured is marked
**not evaluated**. The owner writes the prose; this outline fixes the structure, the page budget
and the numbers.

An earlier version of this file used an eleven-section structure that did not match the course
requirements. It was replaced on 2026-11-10.

## A. Submission checklist

- [ ] One PDF (≤ 100 MB): main report ≤ 4 pages + optional appendices, formatted per section C
- [ ] **Clickable repository URL and exact commit hash inside section 4 of the report**:
      https://github.com/mithosy/workout_planner · commit `__________`
      (`git rev-parse HEAD` on `main` after the last merge)
- [ ] The repository at that commit matches the report (numbers, features, URLs)
- [ ] Repository accessible to the graders (currently **private**: invite graders or make it public)
- [ ] README at that commit has: team members and contributions, structure, prerequisites,
      installation, configuration, usage, testing, evaluation, exact commands, tested OS and Python
      version, required hardware, data/model/external-service access, paid API statement
- [ ] `run_evaluation.py --check` green in CI at that commit; fresh-clone check repeated on it
- [ ] No virtual environments, caches, passwords or API keys in the repository (CI hygiene job)
- [ ] Hosted URLs filled in if the backend is deployed (`docs/deployment.md` §6); otherwise the
      report says the app runs locally and the hosted frontend has no backend
- [ ] Uploaded before **30 Nov 2026 23:59 AoE = 1 Dec 2026 15:59 Dubai**
- [ ] Separate deliverable, not part of this PDF: the final presentation (15 % of the course)

## B. Report structure and page budget

Rough budget at the required formatting: about 500 words per page, less where a figure or table
sits. Essential explanations and main results must be in the main report, not only in appendices.

### First page, before section 1

- **Project title** — "AI Workout Planner: Workout Plan Anywhere"
- **Team members** — Nayef Alblooshi
- **Abstract** (unnumbered, ~120 words): the problem (too many small decisions before a workout);
  the solution (web app: location and equipment → time → rule-compliant plan → log → history;
  optional AI reranking that cannot bypass the rules); the main results (the numbers from
  section 3, plus an honest sentence on what was not evaluated).

### 1. Motivation and objectives (~0.5 page)

Required content: the problem, intended users, practical value, project objectives.

- Problem and value: `Project/AI Workout Planner - Nayef Alblooshi.pdf` §1–2.
- Intended users: the owner first; people who train in several places with different equipment.
- State objectives so that section 3 can test them:
  1. For any location, time budget and level, return a rule-compliant workout or an explicit
     refusal with a reason (never an invalid plan).
  2. Reduce pre-workout decisions: from the home screen to a started workout in one short flow.
  3. Record what was done and use recent history to vary the next plan.
  4. Make rule-based and AI-assisted planning comparable in a reproducible experiment.
  5. Usable from a laptop and a phone.

### 2. Architecture and implementation (~1.25 pages)

Required content: the implemented solution, **an architecture diagram**, main technologies and
design decisions, and **significant changes from the proposal**.

- **Figure 1 — architecture diagram**: export the Mermaid diagram in `docs/architecture.md`
  (GitHub renders it; screenshot it or paste the code into a Mermaid renderer). Caption ≥ 10 pt.
- Technologies: Next.js 16 + TypeScript, FastAPI + Pydantic + SQLAlchemy, SQLite, uv and npm
  lockfiles, GitHub Actions (`docs/architecture.md` → Decisions).
- Component responsibilities and interfaces (grading: "clear component responsibilities,
  interfaces and justified design choices"): planner pipeline filter → order → select →
  prescribe → estimate → validate (`docs/planner-rules.md` §1–7); shared validator; AI adapter
  that only orders feasible ids, with fallback reasons (`planner-rules.md` §9); sessions and
  stats; access gate.
- Three or four design decisions with the reason, e.g. deterministic rules as the baseline, the
  model never prescribes, one validator for both modes, an independent validator for evaluation.
- How quality and safety are checked (instructor feedback): the validator's rules and the
  sources table (`planner-rules.md` §7 and §10). Use "rule-compliant", not "safe".
- **Significant changes from the proposal** (must be stated): equipment-photo recognition,
  exercise images, embedded YouTube videos with "another video", outdoor activities and calorie
  estimates were not built; equipment is ticked manually; the dashboard is one progress card
  (#15); the YouTube guide is a search link (#17); the main AI contribution is recommendation
  with rule checking instead of image recognition. Give the reason: instructor feedback on scope
  and on the missing evaluation of recognition.

### 3. Testing, evaluation and results (~1.25 pages)

Required content: methods, success criteria, main results, relevant comparisons.

- Methods: automated tests (`backend/tests/`, 348 at the time of writing), end-to-end journey on
  desktop and 375 px (`frontend/e2e/`), the frozen 40-scenario suite with pre-labelled outcomes
  (`evaluation/scenarios.json`), an independent validator (`evaluation/eval_validator.py`), the
  rubric committed before results (`evaluation/rubric.md`).
- Success criteria: the proposed targets in `evaluation/rubric.md` §1.
- **Table 1 — main results** (from `evaluation/results/*/summary.json`; keep the denominators):

  | Metric | Target | rules | hybrid (mock provider) |
  |---|---|---|---|
  | Hard-rule compliance of returned plans | 100 % | 33/33 | 33/33 |
  | Defined outcome, no unhandled error | 40/40 | 40/40 | 40/40 |
  | Feasible-case coverage | ≥ 90 % | 33/33 | 33/33 |
  | Refusals that were correct | all | 6/6 | 6/6 |
  | Injected AI failures that fell back to rules | all | — | 5/5, 0 violations |
  | Recommendation quality, human 1–5 rubric | mean ≥ 4 | **not yet scored** | **not yet scored** |
  | AI value added with a real model | positive | — | **not evaluated** |

- Comparison: rules vs hybrid on the same scenarios (`evaluation/comparison.md` §2). Say plainly
  that the hybrid arm used a mock provider, which shows integration and fallback only.
- One finding worth a sentence: the suite exposed two wrong refusals on tight budgets; the
  planner was fixed and the unchanged suite rerun (`comparison.md` §4).
- Tie results back to the objectives in section 1 (objective 1 ↔ rows 1–4; objective 3 ↔ history
  tests; objective 4 ↔ `--check` reproducibility; objective 5 ↔ the phone-width journey).
- Limitations in two sentences (`comparison.md` §7): synthetic scenarios, single rater, no
  clinical validation, no significance claim.
- **Before writing, decide these two, because they change this section:**
  score the rules-only plans with the rubric (possible today, no AI key needed), and run or do
  not run the live AI arm. Report whichever is true; do not leave a claim without a result.

### 4. Deliverables, setup and use (~0.5 page)

Required content: delivered software, **repository and submitted version**, brief setup overview
and main usage workflow, referring to the README for commands.

- Delivered: web app (frontend + API), tests, evaluation suite and results, documentation.
- **Repository:** https://github.com/mithosy/workout_planner (clickable) · **commit:** `__________`
- Hosted: frontend https://awp-frontend-orcin.vercel.app; backend URL if provisioned.
- Setup in three lines (backend `uv sync --locked` + `uvicorn`, frontend `npm ci` + `npm run dev`,
  optional `python -m app.seed`), then "see README → Installation / Usage".
- Main workflow in one sentence: Home → choose location and time → Generate → Start → log sets
  and a note → Finish → History.
- Paid services: none required; the Claude API is optional for hybrid mode.

### 5. Conclusion (~0.25 page)

What was achieved, the main findings from section 3, and one sentence on what remains
(live AI evaluation, human scoring, the deferred proposal features).

### Appendices (optional, excluded from the four pages, same formatting)

- A. Per-scenario results (`evaluation/results/rules/per_scenario.csv`)
- B. Human rubric (`evaluation/rubric.md` §2–3)
- C. Rule sources table (`docs/planner-rules.md` §10)
- D. API table (README → API reference) and two or three screenshots (home, logging, progress)

## C. Formatting checklist (from the course requirements)

| Element | Required |
|---|---|
| Page | A4, single column, 2.5 cm margins on all sides |
| Body text and abstract | Times New Roman 12 pt, justified |
| Line spacing | 1.15 |
| Paragraph spacing | 0 pt before, 6 pt after; no first-line indent, no extra blank lines |
| Project title | 16 pt, bold, centred |
| Team members | 12 pt, centred, below the title |
| Main section headings | 14 pt, bold, left-aligned |
| Subsection headings | 12 pt, bold, left-aligned |
| Spacing around headings | 12 pt before, 6 pt after |
| Tables and figure captions | Times New Roman, at least 10 pt, single-spaced |
| Code snippets | monospace, at least 10 pt, single-spaced |
| Page numbers | bottom right |
| First page | title, team members and abstract; no separate cover page |
| Length | main report ≤ 4 pages including abstract and conclusion |

## D. How the report maps to the grading criteria

| Criterion | Weight | Where it is earned |
|---|---|---|
| Architecture and design | 20 % | Section 2: diagram, component responsibilities, justified decisions, changes from the proposal |
| Implementation, code quality and documentation | 30 % | The repository itself (working features, tests, README, docs); section 4 points to it |
| Testing and evaluation | 30 % | Section 3: methods, criteria, Table 1, comparison; no claim without a result |
| Reproducibility, ease of setup and use | 10 % | README commands, `--check`, fresh-clone verification; section 4 |
| Clarity, specificity and formatting | 10 % | Sections in the required order, section C formatting, ≤ 4 pages |

## E. Source notes

- The file `Project Proposal.pptx` contains unrelated *Portable Meeting Transcriber* slides and
  was not used. The real plan presentation (`workout_planner_presentation.pptx`, provided by the
  owner on 2026-11-10, seven slides plus a UI mockup) matches the proposal PDF and was used for
  the gap review that led to #15 and #17.
- Instructor feedback on the proposal asked for: an evaluation of equipment recognition (the
  feature was dropped, state it), measurable metrics and test sets (section 3), an explanation of
  how workouts are generated and how quality and safety are checked (section 2), and fewer
  features (changes from the proposal).
