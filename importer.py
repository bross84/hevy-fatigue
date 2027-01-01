from collections import defaultdict
import json
import re

import database
import host_archive
import session_scoring
import training_integration
from database import SessionLocal, WorkoutLog, WorkoutSession, ExerciseMapping, ExerciseCanonical, ExerciseConflict, AppSetting, SetWeightOverride, init_db
from hevy_client import HevyClient
from rpe_table import calculate_e1rm, seed_rpe_table
from exercise_classifier import classify_exercise, ensure_exercise_mapped
from datetime import datetime, timezone
from training.local_day import local_day
from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


CONDITIONING_TITLE_KEYWORDS = [
    "metcon", "wod", "amrap", "emom", "hiit",
    "conditioning", "cardio", "crossfit", "circuit",
    " con", "strongman",
]

STRENGTH_TITLE_KEYWORDS = [
    "me upper", "me lower", "max effort",
    " st",
]

HYPERTROPHY_TITLE_KEYWORDS = [
    "hypertrophy", "hyp", "bodybuilding",
    " hyp",
]

CARDIO_TITLE_KEYWORDS = [
    " car",
]

_MIXED_SESSION_NOTE = "Mixed session detected - consider splitting by modality"

_SRPE_TITLE_TAG_PATTERN = re.compile(r"@(?P<value>\d+(?:\.\d+)?)")
_IMPORT_CONTEXT_KEY = "importer_sync_context"
_LAST_SYNC_SETTING_KEY = "last_sync"
_PRESERVED_SESSIONS_SETTING_KEY = "full_sync_preserved_sessions"
_FULL_SYNC_ERROR_SETTING_KEY = "sync_full_error_state"
_AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT = 0.87


def logged_session_rpe(workout_id):
    """The whole-session RPE saved from the Log page's Finish box (#199), read-only, or None.

    Read from the training app's own database; a missing table or file means none.
    """
    if not workout_id:
        return None
    import sqlite3
    from contextlib import closing
    from training.config import database_path
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            row = conn.execute('SELECT rpe FROM session_rpe WHERE hevy_workout_id=?', (workout_id,)).fetchone()
    except (sqlite3.Error, OSError):
        return None
    return float(row[0]) if row else None


def logged_exact_rpes(workout_id):
    """(set_type, reps, rpe) for each set saved from the Log page, in order, read-only (#231).

    Read from the training app's own database; a missing table or file means none.
    """
    if not workout_id:
        return []
    import sqlite3
    from contextlib import closing
    from training.config import database_path
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            rows = conn.execute('SELECT set_type, reps, rpe FROM logged_sets WHERE hevy_workout_id=? ORDER BY id',
                                (workout_id,)).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [tuple(row) for row in rows]


def _same_set(logged, set_data):
    set_type, reps, _ = logged
    return (set_type or 'normal') == (set_data.get('type') or 'normal') and (reps or 0) == (set_data.get('reps') or 0)


def _fill_srpe_from_log(db, workout_id):
    """Give a session the Log's session RPE only when it has no sRPE; a dashboard value wins."""
    row = db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == workout_id).first()
    if row is None or row.srpe is not None:
        return
    value = logged_session_rpe(workout_id)
    if value is not None:
        row.srpe = value


def _extract_srpe_from_title(workout_title):
    """Extract first valid sRPE tag (@N or @N.N, 0..10) from title."""
    if not workout_title:
        return None
    match = _SRPE_TITLE_TAG_PATTERN.search(workout_title)
    if not match:
        return None
    try:
        srpe = float(match.group("value"))
    except (TypeError, ValueError):
        return None
    if 0.0 <= srpe <= 10.0:
        return srpe
    return None


def _parse_hevy_datetime(raw_value):
    if not raw_value:
        return None
    try:
        parsed = datetime.fromisoformat(raw_value.replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _compute_duration_minutes(start_dt, end_dt):
    if not start_dt or not end_dt:
        return None
    duration_minutes = int((end_dt - start_dt).total_seconds() / 60)
    if duration_minutes <= 0 or duration_minutes > 480:
        return None
    return duration_minutes


def _infer_modality_from_exercises(workout_title, exercises, conditioning_cache):
    title = (workout_title or "").lower()
    cardio_title_keywords = ["run", "running", "jog", "cardio", "ride", "cycling", "bike", "row", "rowing"]
    has_cardio_title_hint = any(keyword in title for keyword in cardio_title_keywords)

    conditioning_sets = 0
    strength_sets = 0
    reps_values = []

    for exercise in exercises:
        ex_title = exercise.get('title')
        is_conditioning = conditioning_cache.get(ex_title, False)

        for set_data in exercise.get('sets', []):
            if set_data.get('type') == 'warmup':
                continue
            if is_conditioning:
                conditioning_sets += 1
            else:
                strength_sets += 1
                reps = set_data.get('reps')
                if reps is not None:
                    try:
                        reps_values.append(int(reps))
                    except (TypeError, ValueError):
                        pass

    total_sets = conditioning_sets + strength_sets
    if total_sets == 0:
        if has_cardio_title_hint:
            return "cardio", 0.60
        return "strength", 0.50

    conditioning_ratio = conditioning_sets / total_sets
    if conditioning_ratio >= 0.70:
        modality = "cardio" if has_cardio_title_hint else "conditioning"
        confidence = round(min(0.99, 0.70 + conditioning_ratio * 0.25), 2)
        return modality, confidence

    if reps_values:
        avg_reps = sum(reps_values) / len(reps_values)
    else:
        avg_reps = 8.0

    if avg_reps <= 6.5:
        return "strength", 0.85
    if avg_reps >= 10.0:
        return "hypertrophy", 0.82
    return "hypertrophy", 0.70


def _infer_modality_from_title(workout_title):
    title = (workout_title or "").lower()
    modality_order = [
        ("conditioning", CONDITIONING_TITLE_KEYWORDS),
        ("strength", STRENGTH_TITLE_KEYWORDS),
        ("hypertrophy", HYPERTROPHY_TITLE_KEYWORDS),
        ("cardio", CARDIO_TITLE_KEYWORDS),
    ]
    first_match_order = []
    modality_matches = {}
    for modality, keywords in modality_order:
        indices = []
        for kw in keywords:
            idx = title.find(kw)
            if idx != -1:
                indices.append(idx)
        if indices:
            first_match_order.append((min(indices), modality))
            modality_matches[modality] = len(indices)
        else:
            modality_matches[modality] = 0

    active = [modality for modality, count in modality_matches.items() if count > 0]

    # A valid @sRPE title tag is treated as a conditioning signal when no
    # explicit modality keywords/codes are present.
    if _extract_srpe_from_title(workout_title) is not None and not active:
        return "conditioning", 0.95, None

    if not active:
        return None, None, None

    if "+" in title:
        dominant = min(first_match_order, key=lambda m: m[0])[1]
        return dominant, 0.70, _MIXED_SESSION_NOTE

    if len(active) == 1:
        return active[0], 0.95, None

    # Mixed titles are forced to pending confidence by design.
    priority = {"conditioning": 3, "strength": 2, "hypertrophy": 1}
    dominant = max(
        active,
        key=lambda modality: (modality_matches[modality], priority[modality]),
    )
    return dominant, 0.70, _MIXED_SESSION_NOTE


def _infer_modality(workout_title, exercises, conditioning_cache):
    title_modality, title_confidence, title_note = _infer_modality_from_title(workout_title)
    if title_modality is not None:
        return title_modality, title_confidence, title_note

    modality, confidence = _infer_modality_from_exercises(
        workout_title=workout_title,
        exercises=exercises,
        conditioning_cache=conditioning_cache,
    )
    return modality, confidence, None


def _build_exercises_from_logs(workout_logs):
    exercises_by_title = defaultdict(list)
    for log_row in workout_logs:
        title = log_row.exercise_title
        if not title:
            continue
        exercises_by_title[title].append({
            "type": "normal",
            "reps": log_row.reps,
        })

    return [
        {"title": title, "sets": sets}
        for title, sets in exercises_by_title.items()
    ]


def _resolve_conditioning_from_current_classifier(exercise_title, db, mapping_cache):
    if exercise_title in mapping_cache:
        return mapping_cache[exercise_title]

    mapping = db.query(ExerciseMapping).filter(
        ExerciseMapping.exercise_title == exercise_title
    ).first()

    if mapping and mapping.source == "user":
        is_conditioning = bool(mapping.is_conditioning)
    else:
        is_conditioning = bool(classify_exercise(exercise_title)["is_conditioning"])

    mapping_cache[exercise_title] = is_conditioning
    return is_conditioning


def _get_setting_value(db, key: str) -> str | None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row else None


def _set_setting_value(db, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def _session_user_fields(row) -> dict:
    """Fields a person may have typed in or confirmed for one session.

    Every session keeps its status and sRPE. A verified session also keeps the
    modality and duration that were confirmed, so a rebuild cannot replace them
    with fresh guesses."""
    fields = {
        "verification_status": row.verification_status,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "srpe": row.srpe,
    }
    if row.verification_status == "verified":
        fields.update({
            "modality": row.modality,
            "modality_confidence": row.modality_confidence,
            "modality_note": row.modality_note,
            "duration_minutes": row.duration_minutes,
        })
    return fields


def _stored_preserved_session_fields(db) -> dict:
    raw = _get_setting_value(db, _PRESERVED_SESSIONS_SETTING_KEY)
    if not raw:
        return {}
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def collect_preserved_session_fields(db) -> dict:
    """Current sessions' user fields. A snapshot that an earlier version saved
    before an unfinished full sync takes priority (those rows were rebuilt with
    defaults, so the stored copy is the real one)."""
    current = {
        row.hevy_workout_id: _session_user_fields(row)
        for row in db.query(WorkoutSession).all()
        if row.hevy_workout_id
    }
    current.update(_stored_preserved_session_fields(db))
    return current


def _restore_session_user_fields(db, preserved: dict) -> None:
    if not preserved:
        return
    rebuilt = (
        db.query(WorkoutSession)
        .filter(WorkoutSession.hevy_workout_id.in_(list(preserved.keys())))
        .all()
    )
    for session in rebuilt:
        fields = preserved.get(session.hevy_workout_id) or {}
        for name, value in fields.items():
            if name == "verified_at":
                value = datetime.fromisoformat(value) if value else None
            setattr(session, name, value)


def _get_auto_verify_confidence_threshold(db) -> float:
    raw = _get_setting_value(db, "auto_verify_confidence_threshold")
    if raw is None:
        return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT
    if 0.50 <= value <= 1.00:
        return value
    return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT


def _get_client_api_key(db) -> str | None:
    api_key = db.info.get("hevy_api_key")
    if api_key:
        return api_key

    from credentials import get_db_api_key
    return get_db_api_key(db)


def load_canonical_map(db) -> dict[str, str]:
    return {
        row.exercise_id: row.canonical_title
        for row in db.query(ExerciseCanonical).all()
        if row.exercise_id
    }


def _resolve_canonical_title(db, canonical_map: dict[str, str], exercise_id, fallback_title):
    if not exercise_id:
        return fallback_title

    # Query canonical on each exercise instance so edits made during a long sync
    # are visible immediately instead of waiting for the next import run.
    canonical_row = (
        db.query(ExerciseCanonical.canonical_title)
        .filter(ExerciseCanonical.exercise_id == exercise_id)
        .first()
    )
    if canonical_row and canonical_row[0]:
        canonical_title = canonical_row[0]
        canonical_map[exercise_id] = canonical_title
        return canonical_title

    return canonical_map.get(exercise_id, fallback_title)


def _get_import_context(db) -> dict:
    context = db.info.get(_IMPORT_CONTEXT_KEY)
    if context is None:
        raise RuntimeError("Importer context has not been initialized.")
    return context


def _process_workout(db, workout, canonical_map):
    """Import one Hevy workout. Workouts this app saved, or archived, are handled per ADR 0003: an echo of our own
    backup is skipped, a Hevy edit is accepted unless the server has unsent changes (server wins), and an archived
    workout stays archived."""
    hevy_id = workout.get('id')
    if hevy_id and training_integration.host_archived(db, hevy_id):
        return
    action, key = training_integration.hevy_decision(workout)
    if action in ('archived', 'echo', 'server_wins', 'pending_match'):
        return
    if action == 'accepted':
        apply_workout(db, workout, canonical_map, workout_key=key, source='app')
        return
    apply_workout(db, workout, canonical_map, workout_key=hevy_id, source='hevy')


def apply_workout(db, workout, canonical_map, *, workout_key, source):
    """Write one workout's session and working sets under workout_key (the record key; a Hevy ID for imports)."""
    context = _get_import_context(db)
    auto_verify_confidence_threshold = context["auto_verify_confidence_threshold"]
    exercise_conditioning_cache = context["exercise_conditioning_cache"]
    stats = context["stats"]

    workout_id = workout_key
    workout_title = workout.get('title')
    raw_start = workout.get('start_time')
    raw_end = workout.get('end_time')
    start_dt = _parse_hevy_datetime(raw_start)
    end_dt = _parse_hevy_datetime(raw_end)
    raw_date = raw_start

    # start_time is required for WorkoutLog.date (NOT NULL); skip invalid payloads.
    if not raw_date:
        stats["skipped_workouts_missing_date"] += 1
        return
    try:
        # The athlete's local training day under TZ, shared with the logger and the AI evidence.
        workout_date = local_day(raw_date)
        if workout_date is None:
            raise ValueError(raw_date)
    except ValueError:
        stats["skipped_workouts_missing_date"] += 1
        return

    exercises = workout.get('exercises', [])

    for exercise in exercises:
        title = exercise.get('title')

        # Auto-classify exercise if not already in the mapping table
        ensure_exercise_mapped(title, db)

        if title in exercise_conditioning_cache:
            continue

        mapping = db.query(ExerciseMapping).filter(
            ExerciseMapping.exercise_title == title
        ).first()
        is_conditioning = bool(mapping.is_conditioning) if mapping else False
        exercise_conditioning_cache[title] = is_conditioning

    modality, modality_confidence, modality_note = _infer_modality(
        workout_title=workout_title,
        exercises=exercises,
        conditioning_cache=exercise_conditioning_cache,
    )
    duration_minutes = _compute_duration_minutes(start_dt, end_dt)
    description = (workout.get('description') or '').strip() or None  # Hevy's workout note (#198)
    if session_scoring.applies(workout_date, session_scoring.start_date(db, database)):
        # Labels retired (#200): no verification step and no @N title tags. Marking the session
        # verified keeps it in exercise metrics, which read verified sessions only.
        srpe_from_title = None
        verification_status, verified_at = "verified", datetime.utcnow()
    else:
        srpe_from_title = _extract_srpe_from_title(workout_title)
        verification_status, verified_at = _resolve_verification(
            modality=modality,
            confidence=modality_confidence,
            duration_minutes=duration_minutes,
            auto_verify_confidence_threshold=auto_verify_confidence_threshold,
            srpe=srpe_from_title,
            srpe_from_title=srpe_from_title is not None,
        )

    existing_session = (
        db.query(WorkoutSession)
        .filter(WorkoutSession.hevy_workout_id == workout_id)
        .first()
    )

    if existing_session and existing_session.verification_status == "verified":
        session_stmt = sqlite_insert(WorkoutSession).values(
            hevy_workout_id=workout_id,
            workout_date=workout_date,
            workout_title=workout_title,
            start_time=start_dt,
            end_time=end_dt,
            duration_minutes=duration_minutes,
            modality=existing_session.modality,
            modality_confidence=existing_session.modality_confidence,
            modality_note=existing_session.modality_note,
            verification_status=existing_session.verification_status,
            verified_at=existing_session.verified_at,
            srpe=existing_session.srpe,
            description=description,
            source=source,
            updated_at=datetime.utcnow(),
        ).on_conflict_do_update(
            index_elements=[WorkoutSession.hevy_workout_id],
            set_={
                "workout_date": workout_date,
                "workout_title": workout_title,
                "start_time": start_dt,
                "end_time": end_dt,
                "duration_minutes": duration_minutes,
                "description": description,
                "source": source,
                "updated_at": datetime.utcnow(),
            },
        )
    else:
        session_stmt = sqlite_insert(WorkoutSession).values(
            hevy_workout_id=workout_id,
            workout_date=workout_date,
            workout_title=workout_title,
            start_time=start_dt,
            end_time=end_dt,
            duration_minutes=duration_minutes,
            modality=modality,
            modality_confidence=modality_confidence,
            modality_note=modality_note,
            verification_status=verification_status,
            verified_at=verified_at,
            srpe=srpe_from_title,
            description=description,
            source=source,
            updated_at=datetime.utcnow(),
        ).on_conflict_do_update(
            index_elements=[WorkoutSession.hevy_workout_id],
            set_={
                "workout_date": workout_date,
                "workout_title": workout_title,
                "start_time": start_dt,
                "end_time": end_dt,
                "duration_minutes": duration_minutes,
                "modality": modality,
                "modality_confidence": modality_confidence,
                "modality_note": modality_note,
                "verification_status": verification_status,
                "verified_at": verified_at,
                "srpe": existing_session.srpe if existing_session and existing_session.srpe is not None else srpe_from_title,
                "description": description,
                "source": source,
                "updated_at": datetime.utcnow(),
            },
        )
    db.execute(session_stmt)
    _fill_srpe_from_log(db, workout_id)
    db.query(WorkoutLog).filter(WorkoutLog.workout_id == workout_id).delete(
        synchronize_session=False
    )
    # Weights corrected in the app stay corrected until Hevy itself holds a different weight for that set.
    overrides = {
        (o.exercise_id, o.set_number): o
        for o in db.query(SetWeightOverride).filter(SetWeightOverride.workout_id == workout_id).all()
    }
    # RPEs Hevy cannot store, matched to sets by position across the whole workout, warm-ups included (#231).
    logged = []
    if session_scoring.applies(workout_date, session_scoring.start_date(
            db, database, session_scoring.EXACT_RPE_START_SETTING)):
        logged = logged_exact_rpes(workout_id)
        if len(logged) != sum(len(exercise.get('sets', [])) for exercise in exercises):
            logged = []
    position = -1
    for exercise in exercises:
        exercise_id = exercise.get('exercise_template_id')
        title = _resolve_canonical_title(
            db=db,
            canonical_map=canonical_map,
            exercise_id=exercise_id,
            fallback_title=exercise.get('title'),
        )

        is_conditioning = exercise_conditioning_cache.get(exercise.get('title'), False)
        exercise_notes = (exercise.get('notes') or '').strip() or None  # shown in the Session Log (#198)

        for set_data in exercise.get('sets', []):
            position += 1
            if set_data.get('type') == 'warmup':
                continue  # Skip warmup sets — working sets only

            set_number = set_data.get('index')
            weight_kg = set_data.get('weight_kg') or 0.0
            reps = set_data.get('reps') or 0
            rpe = set_data.get('rpe')
            rir = set_data.get('rir')  # Reps in Reserve — Hevy may expose this field
            exact_rpe = None
            if rpe is None and logged and _same_set(logged[position], set_data):
                value = logged[position][2]
                if value is not None and value > 0:
                    exact_rpe = value

            weight_lbs = round(weight_kg * 2.20462, 2) if weight_kg else None
            override = overrides.get((exercise_id, set_number))
            if override is not None:
                if abs(override.source_weight_kg - weight_kg) < 0.01:
                    weight_lbs = override.weight_lbs
                else:
                    db.delete(override)  # Hevy was corrected too, so Hevy is right again

            # Calculate e1RM using full fallback hierarchy:
            # RPE/RIR table → history inference → Wendler
            e1rm = calculate_e1rm(
                weight=weight_lbs,
                reps=reps,
                rpe=rpe,
                rir=rir,
                exercise_title=title,
                db=db
            )

            # Upsert set rows with the canonicalized title when available.
            stmt = sqlite_insert(WorkoutLog).values(
                date=workout_date,
                workout_id=workout_id,
                workout_title=workout_title,
                exercise_id=exercise_id,
                exercise_title=title,
                set_number=set_number,
                weight_lbs=weight_lbs,
                reps=reps,
                rpe=rpe,
                rir=rir,
                exact_rpe=exact_rpe,
                estimated_1rm=e1rm,
                is_conditioning=is_conditioning,
                notes=exercise_notes,
            ).on_conflict_do_update(
                index_elements=[
                    WorkoutLog.workout_id,
                    WorkoutLog.exercise_id,
                    WorkoutLog.set_number,
                ],
                set_={
                    "exercise_title": title,
                    "workout_title": workout_title,
                    "notes": exercise_notes,
                },
            )
            result = db.execute(stmt)
            if result.rowcount:
                stats["new_sets"] += 1


def apply_local_workout(db, workout, *, workout_key, canonical_map=None):
    """Write a workout saved on this server to the dashboard tables, without any Hevy client (ADR 0003)."""
    prior = db.info.get(_IMPORT_CONTEXT_KEY)
    db.info[_IMPORT_CONTEXT_KEY] = {
        "client": None,
        "auto_verify_confidence_threshold": _get_auto_verify_confidence_threshold(db),
        "exercise_conditioning_cache": {},
        "stats": {"new_sets": 0, "skipped_workouts_missing_date": 0},
    }
    try:
        apply_workout(db, workout, canonical_map if canonical_map is not None else load_canonical_map(db),
                      workout_key=workout_key, source='app')
    finally:
        if prior is None:
            db.info.pop(_IMPORT_CONTEXT_KEY, None)
        else:
            db.info[_IMPORT_CONTEXT_KEY] = prior


def reclassify_existing_sessions(db, force_all=False):
    init_db()
    session_query = db.query(WorkoutSession).order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
    session_rows = session_query.all()

    workout_ids = [row.hevy_workout_id for row in session_rows]
    workout_logs = []
    if workout_ids:
        workout_logs = (
            db.query(WorkoutLog)
            .filter(WorkoutLog.workout_id.in_(workout_ids))
            .order_by(WorkoutLog.workout_id.asc(), WorkoutLog.exercise_title.asc(), WorkoutLog.set_number.asc())
            .all()
        )

    logs_by_workout_id = defaultdict(list)
    for log_row in workout_logs:
        logs_by_workout_id[log_row.workout_id].append(log_row)

    conditioning_cache = {}
    reclassified_count = 0
    skipped_verified_count = 0

    for session_row in session_rows:
        if session_row.verification_status == "verified" and not force_all:
            skipped_verified_count += 1
            continue

        session_logs = logs_by_workout_id.get(session_row.hevy_workout_id, [])
        exercises = _build_exercises_from_logs(session_logs)
        for exercise in exercises:
            title = exercise.get("title")
            if not title:
                continue
            conditioning_cache[title] = _resolve_conditioning_from_current_classifier(
                title,
                db,
                conditioning_cache,
            )

        modality, confidence, note = _infer_modality(
            workout_title=session_row.workout_title,
            exercises=exercises,
            conditioning_cache=conditioning_cache,
        )
        session_row.modality = modality
        session_row.modality_confidence = confidence
        session_row.modality_note = note
        session_row.updated_at = datetime.utcnow()
        reclassified_count += 1

    db.commit()
    return {
        "reclassified_sessions": reclassified_count,
        "skipped_verified_sessions": skipped_verified_count,
    }


def _resolve_verification(
    modality,
    confidence,
    duration_minutes,
    auto_verify_confidence_threshold=0.87,
    srpe=None,
    srpe_from_title=False,
):
    if duration_minutes is None:
        return "pending", None

    if (
        modality in {"conditioning", "cardio"}
        and srpe is not None
        and srpe_from_title
        and confidence >= auto_verify_confidence_threshold
    ):
        return "verified", datetime.utcnow()

    if modality in {"strength", "hypertrophy"} and confidence >= auto_verify_confidence_threshold:
        return "verified", datetime.utcnow()

    return "pending", None


def detect_exercise_conflicts(db):
    candidate_rows = (
        db.query(WorkoutLog.exercise_id)
        .filter(WorkoutLog.exercise_id.isnot(None))
        .group_by(WorkoutLog.exercise_id)
        .having(func.count(func.distinct(WorkoutLog.exercise_title)) > 1)
        .all()
    )
    candidate_ids = [row.exercise_id for row in candidate_rows if row.exercise_id]
    if not candidate_ids:
        return

    canonical_ids = {
        row.exercise_id
        for row in db.query(ExerciseCanonical.exercise_id)
        .filter(ExerciseCanonical.exercise_id.in_(candidate_ids))
        .all()
    }
    unresolved_ids = {
        row.exercise_id
        for row in db.query(ExerciseConflict.exercise_id)
        .filter(
            ExerciseConflict.exercise_id.in_(candidate_ids),
            ExerciseConflict.resolved == False,
        )
        .all()
    }

    for exercise_id in candidate_ids:
        if exercise_id in canonical_ids or exercise_id in unresolved_ids:
            continue

        newest = (
            db.query(WorkoutLog.exercise_title)
            .filter(WorkoutLog.exercise_id == exercise_id)
            .order_by(WorkoutLog.date.desc(), WorkoutLog.id.desc())
            .first()
        )
        oldest = (
            db.query(WorkoutLog.exercise_title)
            .filter(WorkoutLog.exercise_id == exercise_id)
            .order_by(WorkoutLog.date.asc(), WorkoutLog.id.asc())
            .first()
        )
        hevy_title = newest[0] if newest else None
        stored_title = oldest[0] if oldest else None
        if not hevy_title or not stored_title:
            continue

        stmt = sqlite_insert(ExerciseConflict).values(
            exercise_id=exercise_id,
            hevy_title=hevy_title,
            stored_title=stored_title,
            detected_at=datetime.utcnow(),
            resolved=False,
            resolved_at=None,
        ).on_conflict_do_update(
            index_elements=[ExerciseConflict.exercise_id],
            set_={
                "hevy_title": hevy_title,
                "stored_title": stored_title,
                "detected_at": datetime.utcnow(),
                "resolved": False,
                "resolved_at": None,
            },
        )
        db.execute(stmt)

def _fetch_full_history(db, client):
    """Read everything from Hevy before any change. Returns (workouts, gone): gone holds the keys of workouts here
    that Hevy confirms it no longer has. Any Hevy error is raised, so the caller has changed nothing yet."""
    workouts, page = [], 1
    while True:
        data = client.get_workouts(page)
        workouts.extend(data.get('workouts', []))
        if page >= data.get('page_count', 1):
            break
        page += 1
    listed = {w.get('id') for w in workouts}
    gone = set()
    for key, source in db.query(WorkoutSession.hevy_workout_id, WorkoutSession.source).all():
        # Restored after a Hevy delete, still in Hevy, or filed under this app's own key: nothing to ask.
        if source == 'hevy_deleted' or key in listed or training_integration.hevy_id_for(key) != key:
            continue
        found = client.get_workout(key)  # None only when Hevy answers 404; the list can miss one while paging
        if found is None:
            gone.add(key)
        else:
            workouts.append(found['workout'] if isinstance(found.get('workout'), dict) else found)
    return workouts, gone


def initial_import(db, canonical_map):
    """Rebuild every imported workout from Hevy in one transaction. A workout that was here before and was not
    rebuilt is put back, and archived if Hevy confirmed the delete (ADR 0003): nothing disappears silently."""
    context = _get_import_context(db)
    started_at = datetime.utcnow().isoformat()  # changes made in Hevy during the download reach the next sync
    workouts, gone = _fetch_full_history(db, context["client"])

    preserved_session_state = collect_preserved_session_fields(db)
    before = host_archive.snapshot_all(db)

    db.query(WorkoutLog).delete(synchronize_session=False)
    db.query(WorkoutSession).delete(synchronize_session=False)
    db.query(ExerciseMapping).filter(
        ExerciseMapping.source == "auto",
        ExerciseMapping.is_reviewed == False,
    ).delete(synchronize_session=False)

    for workout in workouts:
        _process_workout(db, workout, canonical_map)
    # The wipe removed workouts saved here that Hevy does not have yet; the server copy wins (ADR 0003).
    training_integration.replay_local_workouts(db, canonical_map)
    _restore_session_user_fields(db, preserved_session_state)

    rebuilt = {key for (key,) in db.query(WorkoutSession.hevy_workout_id).all()}
    for key, saved in before.items():
        if key in rebuilt:
            continue
        host_archive.put_back(db, saved)
        for log in saved['logs']:
            if log['exercise_title']:
                ensure_exercise_mapped(log['exercise_title'], db)
        if key in gone:
            training_integration.hevy_deleted(db, key)

    db.query(AppSetting).filter(
        AppSetting.key.in_([_PRESERVED_SESSIONS_SETTING_KEY, _FULL_SYNC_ERROR_SETTING_KEY])
    ).delete(synchronize_session=False)
    _set_setting_value(db, _LAST_SYNC_SETTING_KEY, started_at)
    detect_exercise_conflicts(db)
    db.commit()


def incremental_sync(db, last_sync: str, canonical_map):
    context = _get_import_context(db)
    client = context["client"]

    page = 1
    while True:
        data = client.get_workout_events(since=last_sync, page=page)
        events = data.get("events", [])
        page_count = data.get("page_count", 0)

        for event in events:
            event_type = event.get("type")
            if event_type == "deleted":
                workout_id = event.get("id")
                if workout_id is None:
                    continue
                # ADR 0003: a deleted workout is archived (restorable), never just removed.
                training_integration.hevy_deleted(db, workout_id)
            elif event_type == "updated":
                workout = event.get("workout")
                if workout:
                    _process_workout(db, workout, canonical_map)

        db.commit()

        if page >= page_count:
            break
        page += 1

    _set_setting_value(db, _LAST_SYNC_SETTING_KEY, datetime.utcnow().isoformat())
    detect_exercise_conflicts(db)
    db.commit()


def import_hevy_data(db, full=False):
    init_db()  # Ensure tables exist before we try to use them
    client = HevyClient(api_key=_get_client_api_key(db))
    prior_context = db.info.get(_IMPORT_CONTEXT_KEY)
    context = {
        "client": client,
        "auto_verify_confidence_threshold": _get_auto_verify_confidence_threshold(db),
        "exercise_conditioning_cache": {},
        "stats": {
            "new_sets": 0,
            "skipped_workouts_missing_date": 0,
        },
    }
    db.info[_IMPORT_CONTEXT_KEY] = context
    try:
        seed_rpe_table(db)  # Seed RPE chart if not already done

        canonical_map = load_canonical_map(db)

        if not client.test_connection():
            print("❌ Could not connect to Hevy API. Check your API key.")
            return {"new_sets": 0, "error": "Could not connect to Hevy API. Check your API key."}

        last_sync = _get_setting_value(db, _LAST_SYNC_SETTING_KEY)
        if full or last_sync is None:
            initial_import(db, canonical_map)
        else:
            incremental_sync(db, last_sync, canonical_map)

        stats = dict(context["stats"])
        print(f"✅ Import complete. {stats['new_sets']} new sets added.")
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        if prior_context is None:
            db.info.pop(_IMPORT_CONTEXT_KEY, None)
        else:
            db.info[_IMPORT_CONTEXT_KEY] = prior_context

if __name__ == "__main__":
    db = SessionLocal()
    try:
        import_hevy_data(db)
    finally:
        db.close()
