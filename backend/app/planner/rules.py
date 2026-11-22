"""Documented planner constants. See docs/planner-rules.md. These are project rules, not
medically certified limits (brief §4)."""

from app.catalog.schema import Level, Pattern

MIN_MINUTES, MAX_MINUTES = 10, 90
TIME_PRESETS = (15, 20, 30, 45, 60)

# --- time model (seconds) ---
WARM_UP_MINUTES = 3  # fixed allowance; a mobility/conditioning exercise is suggested if feasible
TRANSITION_SECONDS = 60  # setup + moving to the next exercise, per exercise
REST_SECONDS = {Level.beginner: 60, Level.intermediate: 75}  # between sets
SECONDS_PER_REP = {"compound": 4, "isolation": 3}  # by source mechanic; None → compound
HOLD_SECONDS = {Level.beginner: 30, Level.intermediate: 45}  # static exercises (force == static)

# --- prescription ---
DEFAULT_SETS = 3
REDUCED_SETS = 2  # fallback when the budget is tight
REPS = {Level.beginner: 10, Level.intermediate: 12}
CORE_REPS = {Level.beginner: 12, Level.intermediate: 15}

# --- volume bounds enforced by the validator ---
MIN_EXERCISES, MAX_EXERCISES = 3, 5
MIN_SETS, MAX_SETS = 2, 4
MIN_REPS, MAX_REPS = 5, 20
MIN_HOLD, MAX_HOLD = 15, 60
MAX_TOTAL_SETS = 18  # 5 exercises x 4 sets would be 20; the cap keeps total volume conservative

# --- experience ---
USER_LEVELS = (Level.beginner, Level.intermediate)
LEVEL_ALLOWS = {
    Level.beginner: {Level.beginner},
    Level.intermediate: {Level.beginner, Level.intermediate},
}  # expert-tagged exercises are never prescribed

# --- selection ---
HISTORY_WINDOW = 3  # most recent completed sessions considered
PATTERN_PRIORITY = [
    Pattern.squat,
    Pattern.push_horizontal,
    Pattern.pull_horizontal,
    Pattern.pull_vertical,  # #46: pull-ups and chin-ups, when a pull-up bar is available
    Pattern.hinge,
    Pattern.core,
    Pattern.lunge,
    Pattern.push_vertical,
    Pattern.arms,
    Pattern.shoulders,
    Pattern.calves,
    Pattern.neck,  # #53: an accessory block, always placed last and capped per session
]
WARM_UP_PATTERNS = {Pattern.mobility, Pattern.conditioning}
# #54: cardio is prescribed as a duration, never as sets and reps (docs/planner-rules.md §13)
CARDIO_PATTERNS = {Pattern.cardio}
CARDIO_SESSION_MIN_MINUTES = 5  # a cardio session shorter than this is refused
CARDIO_SESSION_MAX_MINUTES = 60  # one steady-state block is never longer than this
CARDIO_BLOCK_MIN_MINUTES = 5  # a cardio finisher after strength: at least this long …
CARDIO_BLOCK_MAX_MINUTES = 10  # … and at most this long
CARDIO_BLOCK_MIN_BUDGET = 30  # a finisher is only added to a session of at least this many minutes
# #53: patterns that close the session (chosen last, after every other pattern, and listed last)
ACCESSORY_PATTERNS = {Pattern.neck}
NECK_MAX_PER_PLAN = 1  # at most one neck exercise in a session

# scoring weights (documented in docs/planner-rules.md)
SCORE_COMPOUND = 0.5
SCORE_LEVEL_MATCH = 0.2
PENALTY_LAST_SESSION = -1.0
PENALTY_OLDER_SESSION = -0.5
PENALTY_PATTERN_LAST_SESSION = -0.3
