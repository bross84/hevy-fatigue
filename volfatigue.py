"""Vol-Fatigue Correlation summary: rolling stress, tonnage, set count and readiness (#146).

Moved unchanged out of the /api/volfatigue/summary route in main.py, which still parses the dates.
"""
from datetime import date as date_type, timedelta

from sqlalchemy.orm import Session

from database import DailyReadiness, WorkoutLog, WorkoutSession
from training_load import calculate_stress_scores


def summary(db: Session, start: date_type, end: date_type, *, subjective_fatigue, modalities,
            conditioning_scale: float, hyp_scale: float) -> dict:
    """Daily and rolling 7-day values from start to end; subjective_fatigue scores a check-in 0-1."""
    # Generate date spine for response
    date_spine = []
    current = start
    while current <= end:
        date_spine.append(current)
        current += timedelta(days=1)

    # Lookback window for rolling computation (need 6 prior days for 7-day window)
    lookback_start = start - timedelta(days=6)

    # Get all sessions in the extended window (lookback + main window)
    sessions = (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date >= lookback_start,
            WorkoutSession.workout_date <= end,
            WorkoutSession.modality.in_(modalities),
        )
        .all()
    )

    # Get all readiness entries in the extended window
    readiness_entries = (
        db.query(DailyReadiness)
        .filter(
            DailyReadiness.date >= lookback_start,
            DailyReadiness.date <= end,
        )
        .all()
    )

    # Build lookup dicts: per-day stress sums and readiness scores
    stress_by_date: dict[date_type, float] = {}
    session_count_by_date: dict[date_type, int] = {}
    readiness_by_date: dict[date_type, float] = {}
    tonnage_by_date: dict[date_type, float] = {}
    set_count_by_date: dict[date_type, int] = {}

    for session in sessions:
        date = session.workout_date
        session_count_by_date[date] = session_count_by_date.get(date, 0) + 1

    # The stress score already covers every session on a date, so score each date once.
    for date in session_count_by_date:
        scores = calculate_stress_scores(date, db, conditioning_scale=conditioning_scale,
                                         hyp_scale=hyp_scale)
        stress_by_date[date] = scores["central"] + scores["peripheral"]

    # Build readiness lookup (subjective_score on 0-20 scale)
    for entry in readiness_entries:
        subj = subjective_fatigue(entry)
        subjective_score = round(subj * 20.0, 2)
        readiness_by_date[entry.date] = subjective_score

    # Build raw tonnage and set count lookup by date (all modalities)
    tonnage_rows = (
        db.query(
            WorkoutLog.weight_lbs,
            WorkoutLog.reps,
            WorkoutSession.workout_date,
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .filter(
            WorkoutSession.workout_date >= lookback_start,
            WorkoutSession.workout_date <= end,
        )
        .all()
    )

    for weight_lbs, reps, workout_date in tonnage_rows:
        if workout_date not in tonnage_by_date:
            tonnage_by_date[workout_date] = 0.0
            set_count_by_date[workout_date] = 0

        tonnage_by_date[workout_date] += float(weight_lbs or 0.0) * int(reps or 0)
        set_count_by_date[workout_date] += 1

    # Build response data with rolling windows
    data = []
    for date in date_spine:
        # 7-day rolling window: current day + 6 prior days
        rolling_stress = 0.0
        readiness_values = []

        for i in range(7):
            check_date = date - timedelta(days=6 - i)
            rolling_stress += stress_by_date.get(check_date, 0.0)
            if check_date in readiness_by_date:
                readiness_values.append(readiness_by_date[check_date])

        rolling_tonnage = 0.0
        rolling_set_count = 0

        for i in range(7):
            check_date = date - timedelta(days=6 - i)
            rolling_tonnage += tonnage_by_date.get(check_date, 0.0)
            rolling_set_count += set_count_by_date.get(check_date, 0)

        # Compute rolling readiness (null if fewer than 3 days with data)
        if len(readiness_values) >= 3:
            rolling_readiness = round(sum(readiness_values) / len(readiness_values), 2)
        else:
            rolling_readiness = None

        # Session count for this specific date
        session_count = session_count_by_date.get(date, 0)

        data.append(
            {
                "date": str(date),
                "daily_tonnage": round(tonnage_by_date.get(date, 0.0), 1),
                "daily_stress": round(stress_by_date.get(date, 0.0), 1),
                "daily_set_count": set_count_by_date.get(date, 0),
                "rolling_stress": round(rolling_stress, 1),
                "rolling_tonnage": round(rolling_tonnage, 1),
                "rolling_set_count": rolling_set_count,
                "rolling_readiness": rolling_readiness,
                "session_count": session_count,
            }
        )

    return {
        "start_date": str(start),
        "end_date": str(end),
        "data": data,
    }
