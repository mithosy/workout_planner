# Workout Plan Anywhere design handoff

Prepared for Nayef on 18 November 2026. The latest reviewed design is prototype v3.

## Start here

Continue refining an AI workout planner that Nayef originally developed with Claude. He felt the existing app was too basic and its UX/UI did not reflect his original vision. He liked the new interactive prototype and iteratively refined its behavior. This package preserves that design direction and the latest requested changes.

Open `prototype.html` in a browser to explore the design. Edit `prototype-source.html` as the readable source of the prototype. The source is an HTML fragment containing its own CSS and JavaScript; the standalone file includes a preview wrapper and supporting runtime. For future edits, update the fragment and corresponding preview together, or move its interface into your own preview environment. Do not confuse the wrapper with application code.

The prototype uses sample workout history, simulated recommendations, local interaction state and placeholder exercise media. It is not connected to the real backend. No application source files were changed during this design work. The app repository is not included in this package.

## Suggested opening instruction for Claude

> Read START-HERE.md and inspect prototype-source.html and prototype.html. Continue the design of my Workout Plan Anywhere app from this latest prototype. I like its visual direction and want to refine it further. Preserve the agreed workflows, especially the set timer controls and expanding exercise-session details directly on the exercise history screen. Keep the separate workout history route too. Focus on design iteration for now, and clearly distinguish sample behavior from functionality that needs implementation in my existing app.

## Agreed experience

### Dashboard

- An easy-to-read dashboard shows the workout streak, active workout time today and this week with comparisons, the most recent workout and its location, and a suggested next workout location.
- Hover, tap or keyboard-focus a day in the chart to see its date, active minutes, rest minutes and workout count. Future days say “Not yet.”
- A prominent Start workout button leads to the user's saved locations.
- Location recommendations should ultimately use workout history, the user's longer-term goal and available equipment. The prototype only simulates this.
- General fitness is an illustrative default, not a goal Nayef has explicitly chosen. Explain a longer-term goal separately from today's focus, such as legs or cardio.

### Choosing today's workout

- Choose a saved location, then review a workout suggested from history and available equipment.
- Change the available time or choose a preset focus such as legs, mainly cardio or upper body to regenerate the plan.
- Reshuffle provides another option within the selected constraints.
- Starting the session leads through its exercises in order.

### Exercise player and timing

- Show a large looping exercise GIF or images, legible while the phone is placed some distance away. Media is currently a placeholder.
- Before an exercise, show a suggested weight or effort grounded in previous performance. Current examples are illustrative, not live AI advice.
- Start / Pause / Resume controls the current set's active timer. Paused time must not count as exercise time.
- Next completes the current set and begins a separate rest countdown. After rest, the next set waits for the user to press Start.
- Back allows redoing the previous set. In this prototype, it clears that set and any later attempt, including associated recorded rest, so time is not double-counted. This is the interpretation shown during the design review.
- Finish exercise ends the current exercise and opens a results review. It does not automatically end the whole workout.
- Record only sets actually timed; allow reps and weight to be corrected and capture how it felt. The final exercise leads to workout completion.
- Keep active time and rest time distinct in history and analytics.
- The 60-second rest shown in the prototype is a demonstration value, not a finalized training rule.

### Progress

The Progress tab has Overview, Workouts and Exercises views, with date-range selection.

- Overview shows activity totals, weekly active time, training locations, changes in recorded performance and encouragement.
- Encourage with observable milestones and progress checks. For example, three more sessions can reach a 15-workout milestone. Do not promise a specific physiological improvement after an arbitrary number of workouts.
- Workouts shows full workout history. Open a workout to see its location, date, active/rest time, exercises and expandable set details.
- Exercises lists recorded exercise types. Exercise names throughout the app open their history, including from plan and workout screens.
- Each exercise's page shows first, latest and best recorded performance, a progression chart and all sessions containing that exercise. Compare load alongside reps and effort; a percentage change in recorded load is not a measured percentage change in strength.

### Latest correction to preserve

Nayef explicitly requested this navigation behavior:

**Progress → Exercises → exercise → expand any session right there.**

The exercise page lists all sessions for that exercise. Each session expands inline to show its set details without navigating away. Multiple sessions can stay open for comparison. Selecting a chart point opens the matching session inline. Expanded-session state is retained during navigation.

The separate **Progress → Workouts → workout → exercise set details** route remains available and unchanged. These are two ways to reach the same recorded information. Do not restore the old behavior where selecting an exercise's session takes the user to the whole workout and forces another drill-down.

### Locations

- The Locations navigation tab is a management screen, distinct from the location picker in the Start workout flow.
- Add new locations and edit their names and available equipment.
- Equipment choices should affect eligible exercises. Bodyweight is always available.
- Validate blank and duplicate names and retain selected equipment when editing.

## Visual direction to retain

Mobile-first, calm green accents, warm neutral surfaces, clear typography, generous spacing and prominent actions. Light and dark appearances are supported. Nayef liked this direction; no alternative visual theme has been requested.

Keep implementation terms such as reranking, validator status and fallback diagnostics out of the main workout flow. Use plain language and make the current exercise, set, timer and next action easy to identify.

## Existing application context

The separate project uses a Next.js/React TypeScript frontend, FastAPI Python backend and SQLite database. It already has locations, an exercise catalog, rule-based workout generation with optional AI reranking, set logging and basic history/statistics.

At the time of source review, generation used recent exercise IDs but did not consume recorded weights, effort or notes. It supported general strength; real cardio planning, performance-based recommendations, exercise media and per-set active/rest timing require further implementation. The prototype does not prove those capabilities exist in the app.

On Nayef's Mac, the app source is at:

`/Users/nayef/After Work Games Dropbox/Nayef Al Baloushi/My PCs/Personal Files/MBZUAI/2026/Fall/Software Engineering and Programming/Project/workout_planner`

Nearby source documents include the original proposal PDF, instructor feedback and course requirements. The existing `docs/IMPLEMENTATION_BRIEF.md` describes an earlier deliberately reduced MVP. The later design requirements above reflect Nayef's subsequent direction; reconcile them explicitly when moving from prototype to implementation.

## Prototype limits and verification

- The sample date is 18 November 2026. Twelve synthetic workouts support the history examples.
- Recommendations and reshuffling are local demonstrations, not calls to an AI service.
- Historical sample sets repeat exercise-level values; real per-set variations need the actual logged data. Missing historical timing is explicitly labeled as not recorded.
- Newly completed prototype workouts and custom locations are demo state, not records written to the application database. Reload persistence depends on the preview runtime/browser.
- Exercise GIFs, real media sourcing, production recommendations and background/mobile timer reliability remain implementation work.
- The source uses optional `window.openai.widgetState` / `setWidgetState` integration. The standalone wrapper supplies fallback state support. External supporting resources may require internet access.

Checks completed on the prototype included daily hover/tap details, history navigation, first/latest comparisons, adding/editing locations, duplicate validation, equipment filtering, Start/Pause/Resume, separate rest, Back clearing time, completion, and narrow layouts. The latest change was checked for inline session expansion/collapse, multiple open sessions, chart-to-session expansion, keyboard use, retained open state and preservation of the original workout route. These are prototype checks, not certification of the real application.

## Revision v4 — 19 November 2026 (Claude, in the app repository)

The handoff now lives in the app repository at `docs/design/handoff/`. `prototype-source.html` remains the
editable fragment; `prototype.html` is rebuilt from it by re-escaping the fragment into the wrapper's `srcdoc`.

Refinements made in v4, all inside the prototype (still sample behaviour, nothing implemented in the app):

- Dashboard numbers are whole minutes again after a prototype workout is saved (they showed raw decimals such
  as `70.0854 min`), and the week comparison says "more" or "less" correctly.
- Progress → Overview: "A change worth noticing" is a three-column first → latest comparison (load, sets × reps,
  effort) instead of one dense sentence, with the caution that a change in recorded load is not a measured change
  in strength. The "Explore all your workouts" button no longer wraps its arrow onto a second line.
- Sessions logged in the prototype record a felt rating ("about right") rather than a 1–10 effort; history now
  says "felt about right" instead of "effort —/10" wherever a session is summarised (exercise page cards and
  session list, workout detail, set tables).
- Exercise player: once the rest countdown ends the label reads "Rest done · ready for set N" instead of the
  generic "Ready when you are". The media placeholder no longer duplicates the exercise-history link that the
  title already provides.
- Session overview: the current exercise reads "In progress" once a set has been timed, and there is now a way
  out of a session: "End workout here" saves the completed exercises and opens the completion screen; when nothing
  has been recorded yet it reads "Leave without saving" and returns to Today. Sets timed on the current, unfinished
  exercise are not kept; the helper text says so.
- Locations: an existing location can be removed from its editor (two-step inline confirmation; the last
  remaining location cannot be removed). Past workouts at that location stay in history.
- Copy: "1 set" instead of "1 sets" on the completion screen.

Known sample limitations left as they were: the streak and the "last session was upper body" plan subtitle are
hard-coded; the Suggested plan is always the lower-body set; exercise lists sort alphabetically; there is no
end-of-rest sound or vibration cue (an implementation concern for the real app).
