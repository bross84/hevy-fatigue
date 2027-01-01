"""Scoring sessions from what they contain instead of a session-type label (#200, #201).

From the day this version first starts (app setting `session_labels_retired_start`):
- A lifting set is a set whose exercise is not a conditioning exercise. Only rated lifting sets
  (an RPE, or an RIR) add stress; unrated ones are left out and counted as "not scored". There
  is no Hypertrophy fallback and no estimate from a recent best or the Wendler formula.
- A session with no lifting sets (run, ride, class, circuit) counts as session RPE x minutes
  once it has both; until then it is not counted. Its exercises' knee/hip/push/pull mappings
  spread the stress when they have any; otherwise it is whole-body only (cardio split).
- Verification and the modality label no longer matter for these days.
- From the day `bodyweight_sets_start` (#392), a rated set with no weight adds stress from its
  RPE and reps alone. One the RPE chart cannot read (timed, or more than 30 reps) is not scored.
- From the day `exact_rpe_start` (#231), a set saved in the app with an RPE that Hevy cannot store
  (below 6, or 6.5) is rated at that exact value, held in `exact_rpe`. It counts toward stress and
  average RPE only, never estimated maxes, the session RPE feel check or Hevy.
Days before the start keep the label-based rules, so their stored numbers never change.
"""
from datetime import date, datetime

from rpe_table import lookup_percentage
from srpe_modifier import set_rpe

START_SETTING = 'session_labels_retired_start'
BODYWEIGHT_START_SETTING = 'bodyweight_sets_start'
EXACT_RPE_START_SETTING = 'exact_rpe_start'


def start_date(db, models, key=START_SETTING):
    row = db.query(models.AppSetting).filter(models.AppSetting.key == key).first()
    if row is None or not row.value:
        return None
    try:
        return date.fromisoformat(row.value)
    except ValueError:
        return None


def applies(day, start):
    """True when `day` is scored by content (on or after the start)."""
    return start is not None and day is not None and day >= start


def is_lifting(row, conditioning_titles=frozenset()):
    return not (row.is_conditioning or row.exercise_title in conditioning_titles)


def effective_rpe(row):
    """The RPE that stress and average RPE use: the imported one, else the logger's exact one (#231)."""
    return row.rpe if row.rpe is not None else getattr(row, 'exact_rpe', None)


def is_rated(row):
    if set_rpe(row) is not None:
        return True
    return row.rpe is None and (getattr(row, 'exact_rpe', None) or 0) > 0


def is_scored(row, bodyweight):
    """True when a lifting set adds stress. `bodyweight` says whether sets with no weight are scored on this day (#392)."""
    if not is_rated(row):
        return False
    if row.weight_lbs or not bodyweight:
        return True
    rpe = set_rpe(row)
    if rpe is None:
        rpe = effective_rpe(row)
    return bool(lookup_percentage(rpe, row.reps))


def conditioning_titles(db, models, titles):
    """Exercise titles mapped as conditioning, for rows saved before the per-set flag existed."""
    titles = {t for t in titles if t}
    if not titles:
        return set()
    rows = (db.query(models.ExerciseMapping.exercise_title)
            .filter(models.ExerciseMapping.exercise_title.in_(titles), models.ExerciseMapping.is_conditioning)
            .all())
    return {row.exercise_title for row in rows}


def set_counts(rows, cond_titles=frozenset(), bodyweight=False):
    lifting = [row for row in rows if is_lifting(row, cond_titles)]
    scored = sum(1 for row in lifting if is_scored(row, bodyweight))
    return {'lifting_sets': len(lifting), 'scored_sets': scored, 'unscored_sets': len(lifting) - scored,
            'unscored_no_rpe': sum(1 for row in lifting if not is_rated(row))}


def pattern_split(maps):
    """Average knee/hip/push/pull/arms shares of a no-lifting session's exercises, or None for plain
    cardio (no mapping, or mappings with no pattern share at all)."""
    if not maps:
        return None
    n = len(maps)
    quad = sum(m.pct_quad_dom or 0.0 for m in maps) / n
    post = sum(m.pct_posterior or 0.0 for m in maps) / n
    push = sum(m.pct_upper_push or 0.0 for m in maps) / n
    pull = sum(m.pct_upper_pull or 0.0 for m in maps) / n
    arms = sum(getattr(m, 'pct_arms', 0.0) or 0.0 for m in maps) / n
    if quad + post + push + pull + arms <= 0.0:
        return None
    return {'knee': quad, 'hip': post, 'push': push, 'pull': pull, 'arms': arms}


def verify_retired_days(db, models):
    """Mark sessions from the start onwards verified, so ones imported as pending before this
    version started still reach exercise metrics (which read verified sessions only). Idempotent;
    earlier days are untouched. Returns how many sessions changed."""
    start = start_date(db, models)
    if start is None:
        return 0
    pending = (db.query(models.WorkoutSession)
               .filter(models.WorkoutSession.workout_date >= start,
                       models.WorkoutSession.verification_status == 'pending')
               .all())
    now = datetime.utcnow()
    for session in pending:
        session.verification_status = 'verified'
        session.verified_at = now
    return len(pending)


def session_summary(db, models, session, start):
    """How a session is counted, for the Session Log: 'sets', 'srpe_minutes', 'not_counted', or
    'before_change' (scored by the older label rules), with its set counts."""
    rows = db.query(models.WorkoutLog).filter(models.WorkoutLog.workout_id == session.hevy_workout_id).all()
    bodyweight = applies(session.workout_date, start_date(db, models, BODYWEIGHT_START_SETTING))
    counts = set_counts(rows, conditioning_titles(db, models, {r.exercise_title for r in rows}), bodyweight)
    if not applies(session.workout_date, start):
        scored_by = 'before_change'
    elif counts['lifting_sets']:
        scored_by = 'sets'
    elif session.srpe is not None and session.duration_minutes:
        scored_by = 'srpe_minutes'
    else:
        scored_by = 'not_counted'
    return {**counts, 'scored_by': scored_by}
