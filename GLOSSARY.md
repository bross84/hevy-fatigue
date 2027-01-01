# Hevy Fatigue

Training monitoring and logging around Hevy workouts: how much work was done, how the athlete responds, and what the AI coach is told about it.

## Language

**Stress index**:
A descriptive estimate of a movement session's training dose, from its working sets relative to an estimated max. It describes work done; it is not a recovery limit. On bodyweight exercises, pull-ups, dips and similar lifts count body weight and the rest use reps and RPE alone, and a set needs an RPE to count.
_Avoid_: SI score, fatigue, load

**Central stress**:
The mechanical, muscle-and-tendon part of the stress index, driven mostly by how heavy the sets are relative to the athlete's max.
_Avoid_: CNS fatigue

**Peripheral stress**:
The metabolic, muscle-fibre part of the stress index, driven by effort and reps.
_Avoid_: Volume load

**Typical session**:
The median stress index of a movement's sessions in the preceding eight weeks, with an 80–120% usual range around it.
_Avoid_: Normal, optimal zone

**Movement pattern**:
One of Knee, Hip, Push or Pull, the four groups every exercise is divided across.
_Avoid_: Body part (muscle group is a related but separate split — see Muscle group below)

**Exercise mapping**:
An exercise's percentage split across the four movement patterns, either auto-classified or confirmed by the athlete.
_Avoid_: Classification, tag

**Muscle group**:
One of the 10 groups recoverable volume judges by: Quads, Glutes, Hamstrings, Chest, Lats, Back (erectors, traps, rear delts), Shoulders (front and side delts), Biceps, Triceps, Calves. Separate from movement patterns, which still drive the daily check-in, Pattern Stress and the stress numbers.
_Avoid_: Movement pattern, body part

**Muscle split**:
An exercise's percentage split across the 10 muscle groups, shown on its mapping card next to its pattern split. Optional per exercise; with none saved, recoverable volume falls back to the exercise's stored Hevy muscles instead.
_Avoid_: Exercise mapping (that is the pattern split), classification

**Hard set**:
A working set (not a warm-up or conditioning) at RPE 7 or higher, credited to muscle groups by the exercise's muscle split. Recoverable volume counts these per muscle group over the last N training sessions.
_Avoid_: Working set (unqualified), top set

**Recoverable-volume status**:
Per muscle group, one of Recovering fine / Near your limit / Past your limit / Not enough data yet,
from fatigue signs (an e1RM drop, tiredness or poor recovery, a joint above its usual, soreness) in
its last two trained sessions. Provisional rules. Live session advice follows it (#339) and the AI
coach may propose from it (#341), but nothing changes without the athlete's own tap.
_Avoid_: Recovery score, readiness score

**Main muscle**:
The muscle(s) given a full working set by a lift's muscle split (the largest share; ties give more
than one). Half-credit muscles are never main muscles. Live session advice follows the main
muscle's recoverable-volume status (#339).
_Avoid_: Primary muscle, prime mover

**Turning point**:
A session where a muscle group's recoverable-volume status first becomes Past your limit, after
being anything else. It records that muscle's hard-set count (and counting method) at that moment;
repeating "Past your limit" at the next session is not a new turning point.
_Avoid_: Breakpoint, limit event

**MRV range**:
The lowest-to-highest hard-set count across a muscle group's turning points from the last 12
months, once it has 2 or more. Fewer than 2 turning points is "not enough data yet" - never a
formula or a population-norm estimate. Turning points counted under the all-sets fallback are kept
in a separate range, never mixed into this one. It is kept with the lifts it was found with, and is only
a rough guide when the muscle is now trained mostly with other lifts. The number shown before then is a
**Starting limit**, which is a separate thing.
_Avoid_: MRV estimate, recovery ceiling

**Starting limit**:
The most hard sets a week an athlete says or agrees a muscle can recover from, used until training shows its MRV
range. **Entered** means they typed their own number; **suggested** means they accepted one the app proposed from a
few questions and the usual limits for intermediate lifters. It is kept per week, as given, and converted to the
microcycle when shown. It never sets a status, and the muscle's MRV range replaces it.
_Avoid_: MRV range, estimated MRV, proven limit

**Pattern stress index**:
A movement's stress index divided across movement patterns by its exercise mapping and summed over rolling 7-day windows ending on the report date. It is never grouped by calendar week.
_Avoid_: Pattern Stress, weekly SI, calendar week

**Pattern Stress**:
The dashboard card showing each movement pattern's decaying training load alongside soreness and a gradual fatigue trend. A different quantity from the stress index.
_Avoid_: Stress index, pattern stress index

**Proven extra set**:
A set the athlete accepted from session advice, did, and recovered from (every muscle the lift
credits, half credit included, stayed Recovering fine) to the end of that microcycle. The AI coach
may propose writing one into the plan at its weekly call; nothing changes without the athlete's tap.
_Avoid_: Accepted set, optional set (that is the session-advice action, before it is proven)

**Limit-finding set**:
A set the weekly call proposes for a muscle that recovered fine all microcycle and whose lifts aren't
climbing, to find how much it can recover from.
_Avoid_: Proven extra set (that one was already accepted, done and recovered from)

**Limit search**:
The stretch of microcycles in which the weekly call keeps adding sets for one muscle, on the same main
lifts, until it goes past its limit.
_Avoid_: Volume ramp, test block

**Microcycle**:
One week of training days, completed in order at the athlete's own pace; one of the weeks of a plan. It is not a calendar week and has no fixed length in days. The app's Microcycles page holds these.
_Avoid_: Plan, calendar week

**Plan**:
A full training block, usually about six weeks, made of microcycles. The app does not group microcycles into plans yet (#187); until then a microcycle's Program, Cycle and Week numbers show which plan it belongs to.
_Avoid_: Microcycle, program (for one week)

**Skipped day**:
A microcycle day the athlete chose not to train. It counts as finished for plan progress but not as trained, and it never creates or changes a Hevy workout.
_Avoid_: Missed day, completed manually

**Break**:
4 or more calendar days in a row with no workout at all, logged or imported, immediately before today. Live session advice sets aside older over-target and declining-capacity evidence once a break is found, so only today's check-in can still reduce a set.
_Avoid_: Rest day, deload, layoff

**Opening review** (replaced by the weekly coaching call):
The AI Coach review that used to start by itself when the athlete confirmed the check-in for the first day of a microcycle. Saved ones still open; new ones no longer start automatically.
_Avoid_: Weekly review

**Closing review** (replaced by the weekly coaching call):
The AI Coach review of a finished microcycle that used to start at the first check-in after the last day. Saved ones still open; the weekly coaching call now does this look-back.
_Avoid_: End-of-week review, weekly review

**Progress status**:
A movement's label from comparing its estimated max over the last four weeks with the four weeks before: progressing, flat, declining, or insufficient evidence. It describes what the logs show; it does not say why, and it is not a recommendation to change the program.
_Avoid_: Stall, plateau, regression

**Proposal outcome**:
What happened after a plan proposal was saved: how far its draft microcycle got, whether the athlete edited it, and how the proposed movements' progress status compared before and after. It is a record, not a grade, and does not show that the proposal caused anything.
_Avoid_: Result, success, effectiveness

**Plan proposal**:
A week of training the AI coach suggests in a reply. It is advice until the athlete saves it as a draft microcycle.
_Avoid_: AI plan, recommendation

**Weekly coaching call**:
The one AI Coach session per finished microcycle, starting by itself on the Log page when the microcycle rolls over, whatever the calendar day, or at the next pre-training check-in. It reviews the microcycle that ended and lays out the next one for the athlete to accept, change, or run back unchanged. It replaced the opening and closing reviews (ADR 0002).
_Avoid_: Monday check-in, weekly review, end-of-week review

**Plan change**:
An edit to an existing microcycle that the AI coach suggests in a reply, shown day by day on a Suggested change card. It is advice until the athlete taps Accept, can be undone, and never touches trained or skipped days or sets weights.
_Avoid_: AI edit, auto-update, applied recommendation

**Run it back**:
The athlete's choice in a weekly coaching call to repeat the finished microcycle unchanged as the next, active one, without waiting for the coach. The button reads **Repeat this week**; "Run it back" was tried once as the label itself and dropped for reading like a review retry (2026-11-23).
_Avoid_: Repeat week, copy plan

**Week in review**:
The Dashboard card for the microcycle just finished: sessions, working sets, check-ins, stress vs. usual and lift trends, computed from logged data, never from the AI. Below it, Next week is the weekly coaching call's own conversation, embedded on the card permanently (2026-12-07) rather than a summary linking out to AI Coach: every turn shows inline, with a reply box the athlete can keep typing into once a call exists for the week (no box at all beforehand, since there is nothing yet to reply to), alongside Accept, Repeat this week, Undo and Try again.
_Avoid_: Weekly review (see Opening/Closing review above), weekly summary (the AI's own one-take-and-watch block inside a weekly coaching call reply, not this card), Talk it through (removed 2026-12-07 — the conversation is inline now, so there is nowhere left to go to)

**Draft microcycle**:
An inactive saved week, created from a plan proposal or by hand, that the athlete reviews and activates.
_Avoid_: Pending plan, AI-applied plan

**Record key**:
The ID that every local record of one workout is filed under. For workouts saved after ADR 0003 it is the save's `client_workout_id` (a UUID); for everything saved or imported before, it stays the Hevy workout ID. Columns still named `hevy_workout_id` hold it.
_Avoid_: Workout ID (unqualified), Hevy ID (it is only a Hevy ID for older workouts)

**Hevy link**:
The real Hevy workout ID stored next to a record key once Hevy has a copy. Only code that calls Hevy or matches Hevy's own history needs it.
_Avoid_: Remote ID

**Backup state**:
Where a workout's Hevy copy stands: `queued`, `sending`, `backed_up`, `needs_check`, `rejected` or `off` (writes disabled).
_Avoid_: Sync status, upload state

**Archived workout**:
A workout deleted in Hevy or here. It leaves lists, charts and stress, but a hidden copy is kept so it can be restored.
_Avoid_: Deleted workout, soft-deleted workout

## Two apps in one repo

The repo holds two applications served by one FastAPI host, each with its own files. Files at the repo root belong to the host; files in `training/` belong to the training app.

**Host app**:
Hevy Fatigue monitoring at the repo root: daily check-ins, Hevy imports, the dashboard, the AI Coach and its settings. Its files are `main.py`, `database.py` (SQLAlchemy, `DB_PATH`) and `hevy_client.py`.
_Avoid_: Backend, server (both apps run on the same server)

**Training app**:
The workout logger mounted at `/training`: the Log, Microcycles, Recent, Progress, Stress and RPE Charts pages. Its files are `training/app.py`, `training/storage.py` (stdlib sqlite3, `RACKBOOK_DB_PATH`) and `training/hevy_api.py`. The two databases are never merged.
_Avoid_: Logger backend, Logger container (it does not run on its own)

## Words that mean different things

**Daily fatigue**:
The host's whole-body readiness picture from check-ins and imported training load: the dashboard's Fatigue Trend, training state and daily recommendation.
_Avoid_: Fatigue (unqualified)

**Movement fatigue observations**:
The training app's per-movement trend rules in `training/fatigue.py` (TS trend tracker), with comparability checks in `fatigue_context.py` and reviewed workload links in `fatigue_relationships.py`. Descriptive only; they never change prescriptions.
_Avoid_: Fatigue score, daily fatigue

**Model trial**:
The optional blinded comparison of a shared performance model, in `training/fatigue_trial.py` with its `_legacy`, `_replay` and `_smoother` helpers. Frozen trial records are never regenerated.
_Avoid_: Fatigue model, daily fatigue

