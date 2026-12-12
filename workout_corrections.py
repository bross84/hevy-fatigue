"""Fixes to an already-imported workout: correct one set's weight, or pull one workout fresh from Hevy.

Service logic only; the routes in main.py call these. Imported sets live in the host database (workout_logs).
A weight typed here is kept in set_weight_overrides so a later import does not undo it, until Hevy itself
holds a different weight for that set.
"""
import logging

import training_integration
from database import SetWeightOverride, WorkoutLog, WorkoutSession
from hevy_client import HevyClient
from rpe_table import calculate_e1rm

logger = logging.getLogger(__name__)

KG_TO_LB = 2.20462
MAX_WEIGHT_LBS = 2000.0


class CorrectionError(Exception):
    """A correction that cannot be made; status is the HTTP status the route returns."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def edit_set_weight(db, workout_id, log_id, weight_lbs):
    """Set one imported set's weight (lbs) and re-score its estimated 1RM. Returns the updated set."""
    if weight_lbs is None or not 0 < weight_lbs <= MAX_WEIGHT_LBS:
        raise CorrectionError(f"Enter a weight above 0 and up to {int(MAX_WEIGHT_LBS)} lbs.")
    weight_lbs = round(float(weight_lbs), 2)

    session = db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == workout_id).first()
    if session is None:
        raise CorrectionError(f"Workout session {workout_id} not found", 404)
    if session.source == 'app':
        raise CorrectionError("This workout was saved in the training logger, so its weights are changed there, "
                              "not here.", 409)
    row = db.query(WorkoutLog).filter(WorkoutLog.id == log_id, WorkoutLog.workout_id == workout_id).first()
    if row is None:
        raise CorrectionError("That set was not found in this workout.", 404)

    existing = db.query(SetWeightOverride).filter(
        SetWeightOverride.workout_id == workout_id,
        SetWeightOverride.exercise_id == row.exercise_id,
        SetWeightOverride.set_number == row.set_number,
    ).first()
    if existing is not None:
        existing.weight_lbs = weight_lbs
    else:
        # What Hevy holds is the weight on the row now, before this correction.
        source_kg = round((row.weight_lbs or 0.0) / KG_TO_LB, 4)
        db.add(SetWeightOverride(workout_id=workout_id, exercise_id=row.exercise_id, set_number=row.set_number,
                                 weight_lbs=weight_lbs, source_weight_kg=source_kg))

    row.weight_lbs = weight_lbs
    row.estimated_1rm = calculate_e1rm(weight=weight_lbs, reps=row.reps, rpe=row.rpe, rir=row.rir,
                                       exercise_title=row.exercise_title, db=db)
    db.commit()
    return {"id": row.id, "weight_lbs": row.weight_lbs, "estimated_1rm": row.estimated_1rm}


def _weights(db, workout_id):
    rows = db.query(WorkoutLog).filter(WorkoutLog.workout_id == workout_id).order_by(WorkoutLog.id).all()
    return [(r.exercise_id, r.set_number, r.weight_lbs) for r in rows]


def refresh_from_hevy(db, workout_id, client=None):
    """Fetch one workout from Hevy and re-import it. Returns {'changed': bool, 'message': str}.

    The ordinary import rules apply: a workout this app saved or archived is handled per ADR 0003, and a
    weight corrected in the app stays until Hevy holds a different one."""
    import importer

    session = db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == workout_id).first()
    if session is None:
        raise CorrectionError(f"Workout session {workout_id} not found", 404)
    hevy_id = training_integration.hevy_id_for(workout_id)
    if not hevy_id:
        raise CorrectionError("Hevy has no copy of this workout yet.", 409)

    if client is None:
        client = HevyClient(api_key=importer._get_client_api_key(db))
    try:
        workout = client.get_workout(hevy_id)
    except (RuntimeError, PermissionError, ValueError) as exc:
        raise CorrectionError(f"Could not reach Hevy: {exc}", 502) from exc
    if workout is None:
        raise CorrectionError("Hevy no longer has this workout.", 404)
    if isinstance(workout.get("workout"), dict):  # some responses wrap the workout
        workout = workout["workout"]

    before = _weights(db, workout_id)
    prior = db.info.get(importer._IMPORT_CONTEXT_KEY)
    db.info[importer._IMPORT_CONTEXT_KEY] = {
        "client": client,
        "auto_verify_confidence_threshold": importer._get_auto_verify_confidence_threshold(db),
        "exercise_conditioning_cache": {},
        "stats": {"new_sets": 0, "skipped_workouts_missing_date": 0},
    }
    try:
        importer._process_workout(db, workout, importer.load_canonical_map(db))
        db.commit()
    except Exception:
        db.rollback()
        logger.error("Could not re-import one workout from Hevy")
        raise
    finally:
        if prior is None:
            db.info.pop(importer._IMPORT_CONTEXT_KEY, None)
        else:
            db.info[importer._IMPORT_CONTEXT_KEY] = prior

    changed = _weights(db, workout_id) != before
    return {"changed": changed,
            "message": "Pulled this workout from Hevy; the set weights changed." if changed
            else "Pulled this workout from Hevy. Its weights are the same as before, so Hevy still holds these numbers."}
