"""One workout session's detail for the Workouts session log (#146).

Moved unchanged out of the /api/workout-sessions/{id} route in main.py, which still finds the
session (404 when missing) and passes the conditioning scaling-factor reader in.
"""
from sqlalchemy.orm import Session

import bodyweight_load
import database as host_database
import session_scoring
import srpe_modifier
import training_integration
from database import ExerciseMapping, WorkoutLog
from rpe_table import calculate_e1rm, get_set_central_stress, get_set_peripheral_stress


def build(db: Session, session_row, *, conditioning_scale) -> dict:
    """The session, its sets, exercises and stress; conditioning_scale(db) reads the scaling factor."""
    hevy_workout_id = session_row.hevy_workout_id
    # In the order they were done (#198): each import rewrites a workout's sets in Hevy's order.
    workout_sets = (
        db.query(WorkoutLog)
        .filter(WorkoutLog.workout_id == hevy_workout_id)
        .order_by(WorkoutLog.id.asc())
        .all()
    )

    # Pull-ups, chin-ups and dips count body weight in volume and estimated max (#392); stress never does.
    loads = bodyweight_load.current(db)
    body_weight = None
    total_volume = 0.0
    rpe_values = []
    exercise_rollup = {}
    set_rows = []
    for s in workout_sets:
        weight = float(s.weight_lbs or 0)
        reps = int(s.reps or 0)
        e1rm = s.estimated_1rm
        counted = None
        if loads.applies(s.exercise_title, s.exercise_id):
            body_weight = loads.state(session_row.workout_date, hevy_workout_id)
            counted = loads.load(s.exercise_title, s.weight_lbs, session_row.workout_date, hevy_workout_id,
                                 s.exercise_id)
        if counted is not None:
            weight = counted
            e1rm = calculate_e1rm(counted, reps, s.rpe, s.rir)
        set_volume = weight * reps
        total_volume += set_volume
        rpe = session_scoring.effective_rpe(s)
        if rpe is not None:
            rpe_values.append(float(rpe))

        title = s.exercise_title or "Unknown exercise"
        agg = exercise_rollup.setdefault(title, {
            "exercise_title": title,
            "exercise_id": s.exercise_id,
            "notes": s.notes,
            "set_count": 0,
            "total_reps": 0,
            "total_volume": 0.0,
            "top_weight": 0.0,
            "top_e1rm": None,
            "rpe_values": [],
            "bodyweight_applies": loads.applies(s.exercise_title, s.exercise_id),
            "bodyweight_lbs": None,
        })
        if counted is not None:
            agg["bodyweight_lbs"] = round(body_weight["weight_lbs"], 1)
        agg["set_count"] += 1
        agg["total_reps"] += reps
        agg["total_volume"] += set_volume
        agg["top_weight"] = max(float(agg["top_weight"]), weight)
        if e1rm is not None:
            agg["top_e1rm"] = max(float(e1rm), agg["top_e1rm"] or 0.0)
        if rpe is not None:
            agg["rpe_values"].append(float(rpe))

        set_rows.append({
            "id": s.id,
            "exercise_title": title,
            "set_number": s.set_number,
            "weight_lbs": s.weight_lbs,
            "reps": s.reps,
            "rpe": rpe,
            "rir": s.rir,
            "notes": s.notes,
        })

    exercises = []
    for title in exercise_rollup:  # first-done order, not alphabetical (#198)
        agg = exercise_rollup[title]
        avg_rpe = None
        if agg["rpe_values"]:
            avg_rpe = round(sum(agg["rpe_values"]) / len(agg["rpe_values"]), 1)
        exercises.append({
            "exercise_title": agg["exercise_title"],
            "exercise_id": agg["exercise_id"],
            "notes": agg["notes"],
            "set_count": agg["set_count"],
            "total_reps": agg["total_reps"],
            "total_volume": round(float(agg["total_volume"]), 0),
            "top_weight": round(float(agg["top_weight"]), 1),
            "top_e1rm": None if agg["top_e1rm"] is None else round(agg["top_e1rm"], 1),
            "avg_rpe": avg_rpe,
            "bodyweight_applies": agg["bodyweight_applies"],
            "bodyweight_lbs": agg["bodyweight_lbs"],
        })

    detail_type = "pending" if session_row.verification_status == "pending" else session_row.modality
    stress_sets = workout_sets
    labels_start = session_scoring.start_date(db, host_database)
    by_content = session_scoring.applies(session_row.workout_date, labels_start)
    bodyweight = by_content and session_scoring.applies(
        session_row.workout_date,
        session_scoring.start_date(db, host_database, session_scoring.BODYWEIGHT_START_SETTING))
    if by_content:
        # Labels retired (#200): the session's own sets decide how it is shown and scored.
        cond = session_scoring.conditioning_titles(db, host_database, {s.exercise_title for s in workout_sets})
        lifting = [s for s in workout_sets if session_scoring.is_lifting(s, cond)]
        if lifting:
            detail_type = "strength"
            stress_sets = [s for s in lifting if session_scoring.is_scored(s, bodyweight)]
        else:
            titles = {s.exercise_title for s in workout_sets if s.exercise_title}
            maps = db.query(ExerciseMapping).filter(ExerciseMapping.exercise_title.in_(titles)).all() if titles else []
            detail_type = "conditioning" if session_scoring.pattern_split(maps) else "cardio"

    response = {
        "detail_type": detail_type,
        "session": {
            "hevy_workout_id": session_row.hevy_workout_id,
            "workout_date": str(session_row.workout_date),
            "workout_title": session_row.workout_title,
            "start_time": session_row.start_time,
            "end_time": session_row.end_time,
            "duration_minutes": session_row.duration_minutes,
            "modality": session_row.modality,
            "modality_confidence": session_row.modality_confidence,
            "modality_note": session_row.modality_note,
            "verification_status": session_row.verification_status,
            "verified_at": session_row.verified_at,
            "srpe": session_row.srpe,
            "needs_manual_duration": session_row.duration_minutes is None,
            "description": session_row.description,
            "source": session_row.source,
            **training_integration.backup_info([session_row.hevy_workout_id]).get(session_row.hevy_workout_id, {}),
        },
        "summary": {
            "set_count": len(workout_sets),
            "exercise_count": len(exercises),
            "volume": round(float(total_volume), 0),
            "avg_rpe": round(sum(rpe_values) / len(rpe_values), 1) if rpe_values else None,
        },
        "exercises": exercises,
        "bodyweight": body_weight,
        **({"scoring": session_scoring.session_summary(db, host_database, session_row, labels_start)} if by_content else {}),
    }

    if detail_type in {"strength", "hypertrophy"}:
        central = sum(
            get_set_central_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
            for s in stress_sets
        )
        peripheral = sum(
            get_set_peripheral_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
            for s in stress_sets
        )
        # Per exercise, from the same per-set scoring as the session totals: rated sets only, no session-RPE feel
        # adjustment, so the exercises' central stress can differ slightly from the session's.
        by_title = {}
        for s in stress_sets:
            c = get_set_central_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
            p = get_set_peripheral_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
            row = by_title.setdefault(s.exercise_title or "Unknown exercise", [0.0, 0.0, 0])
            row[0] += c
            row[1] += p
            row[2] += 1
        for ex in exercises:
            c, p, n = by_title.get(ex["exercise_title"], (0.0, 0.0, 0))
            ex["stress"] = {"rated_sets": n,
                            "central": round(c, 2) if n else None,
                            "peripheral": round(p, 2) if n else None,
                            "total": round(c + p, 2) if n else None}
        feel = srpe_modifier.session_adjustment(db, host_database, session_row)
        response["stress"] = {
            "central": round(central * (1 + (feel['pct'] if feel else 0.0)), 3),
            "peripheral": round(peripheral, 3),
        }
        # Session RPE feel check (#199): what changed whole-body stress, for the session note.
        response["srpe_adjustment"] = feel
        response["sets"] = set_rows

    elif detail_type == "conditioning":
        stress = None
        scaling_factor = conditioning_scale(db)
        if session_row.srpe is not None and session_row.duration_minutes is not None:
            raw = (session_row.srpe * session_row.duration_minutes) / scaling_factor
            avg_quad = avg_post = avg_push = avg_pull = 0.25
            avg_arms = 0.0
            session_titles = {s.exercise_title for s in workout_sets if s.exercise_title}
            if session_titles:
                maps = (
                    db.query(ExerciseMapping)
                    .filter(ExerciseMapping.exercise_title.in_(session_titles))
                    .all()
                )
                if maps:
                    n = len(maps)
                    avg_quad = sum(m.pct_quad_dom for m in maps) / n
                    avg_post = sum(m.pct_posterior for m in maps) / n
                    avg_push = sum(m.pct_upper_push for m in maps) / n
                    avg_pull = sum(m.pct_upper_pull for m in maps) / n
                    avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
            pct_c_weight = avg_quad**2 + avg_post**2 + avg_push**2 + avg_pull**2 + avg_arms**2
            pct_p_weight = avg_quad + avg_post + avg_push + avg_pull + avg_arms
            stress = {
                "raw": round(raw, 3),
                "central": round(raw * pct_c_weight, 3),
                "peripheral": round(raw * pct_p_weight, 3),
                "pattern_distribution": {
                    "knee": round(avg_quad, 3),
                    "hip": round(avg_post, 3),
                    "push": round(avg_push, 3),
                    "pull": round(avg_pull, 3),
                    "arms": round(avg_arms, 3),
                },
                "scaling_factor": scaling_factor,
            }
        response["stress"] = stress

    elif detail_type == "cardio":
        stress = None
        scaling_factor = conditioning_scale(db)
        if session_row.srpe is not None and session_row.duration_minutes is not None:
            raw = (session_row.srpe * session_row.duration_minutes) / scaling_factor
            stress = {
                "raw": round(raw, 3),
                "central": round(raw * 0.30, 3),
                "peripheral": round(raw * 0.70, 3),
                "scaling_factor": scaling_factor,
            }
        response["stress"] = stress

    else:
        response["pending_requirements"] = {
            "needs_manual_duration": session_row.duration_minutes is None,
            "needs_srpe": session_row.modality in {"conditioning", "cardio"},
            "modality": session_row.modality,
        }
        response["sets"] = set_rows

    return response
