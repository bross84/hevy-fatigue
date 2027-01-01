"""Host training-stress maths: daily stress scores and ATL/CTL/TSB training load.

Moved out of main.py unchanged (#146). main.py keeps the routes, reads the
settings and passes today's date in, because the historical trial replay freezes
main.date_type. This module only reads workout rows through the session it is given.
"""
from datetime import date as date_type, timedelta

from sqlalchemy.orm import Session

import database as host_database
import session_scoring
import srpe_modifier
from database import ExerciseMapping, WorkoutLog, WorkoutSession
from rpe_table import get_set_central_stress, get_set_peripheral_stress


def calculate_stress_scores(
    target_date: date_type,
    db: Session,
    *,
    conditioning_scale: float = 29.0,
    hyp_scale: float = 29.0,
) -> dict:
    """
    Calculate central and peripheral stress for a given day across four pathways,
    plus per-pattern (knee/hip/push/pull) stress for Stage 5 EWMA inputs.

    Pathway 1 — Strength / Hypertrophy (per-set RPE math, unchanged):
        central_stress    = sum of (pct² × reps) — intensity-driven, reflects CNS fatigue
        peripheral_stress = sum of (pct  × reps) — volume-driven, reflects muscular fatigue
        pattern_stress[p] = sum of (central_i + peripheral_i) × pct_p  — per set

    Pathway 2 — Conditioning (verified sessions only):
        raw = (srpe × duration_minutes) / scaling_factor
        central   = raw × Σ avg_pct_i²
        peripheral = raw × Σ avg_pct_i
        pattern_stress[p] = raw × avg_pct_p   (per session)

    Pathway 3 — Cardio (verified sessions only):
        raw = (srpe × duration_minutes) / scaling_factor
        central   = raw × 0.30
        peripheral = raw × 0.70
        pattern_stress — zero (cardio has no pattern distribution)

    Pathway 4 — Hypertrophy sRPE fallback (verified sessions only):
        When >=50% of sets lack RPE and sRPE + duration exist, replace Pathway 1
        for the entire session using the conditioning formula and hyp_scale.

    Unverified conditioning/cardio sessions contribute zero stress (silent).
    Multiple sessions on the same date are summed.

    From the labels-retired start (#200, session_scoring.py) a day is scored by content instead:
    only rated lifting sets use Pathway 1 (unrated sets are left out), Pathway 4 is gone, and a
    session with no lifting sets uses Pathway 2 when its exercises have pattern mappings or
    Pathway 3 otherwise, once it has sRPE and duration. Labels and verification are ignored.
    From the bodyweight start (#392) a rated set with no weight is scored from RPE and reps alone.
    Returns {"central": float, "peripheral": float, "knee": float, "hip": float, "push": float, "pull": float,
    "arms": float}
    """
    HYP_FALLBACK_THRESHOLD = 0.50

    sets = db.query(WorkoutLog).filter(WorkoutLog.date == target_date).all()

    # ── Pathway 1: Strength / Hypertrophy ────────────────────────────────────
    # Backfill-safe conditioning exclusion:
    # prefer per-set snapshot flag, with ExerciseMapping fallback for legacy rows.
    exercise_titles = {s.exercise_title for s in sets if s.exercise_title}
    conditioning_titles = set()
    if exercise_titles:
        mapping_rows = (
            db.query(ExerciseMapping.exercise_title)
            .filter(
                ExerciseMapping.exercise_title.in_(exercise_titles),
                ExerciseMapping.is_conditioning,
            )
            .all()
        )
        conditioning_titles = {row.exercise_title for row in mapping_rows}

    working_sets = [
        s for s in sets
        if not (s.is_conditioning or s.exercise_title in conditioning_titles)
    ]

    by_content = session_scoring.applies(target_date, session_scoring.start_date(db, host_database))
    bodyweight = by_content and session_scoring.applies(
        target_date, session_scoring.start_date(db, host_database, session_scoring.BODYWEIGHT_START_SETTING))

    # Choose the HYP stress source before accumulating any per-set stress.
    # A qualifying fallback replaces the entire session, including sets with RPE.
    # Days scored by content have no Hypertrophy fallback (#200).
    hyp_sessions = [] if by_content else (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date == target_date,
            WorkoutSession.verification_status == "verified",
            WorkoutSession.srpe.isnot(None),
            WorkoutSession.duration_minutes.isnot(None),
            WorkoutSession.modality == "hypertrophy",
        )
        .all()
    )

    hyp_fallback_sessions = []
    for session in hyp_sessions:
        # Check per-set RPE coverage for this session's sets
        session_sets = [
            s for s in working_sets
            if s.workout_id == session.hevy_workout_id
        ]
        if not session_sets:
            # No sets found in working_sets for this session -
            # all sets may have been excluded as conditioning.
            # Still attempt fallback using all sets on the date
            # that match this workout_id.
            session_sets = [
                s for s in sets
                if s.workout_id == session.hevy_workout_id
            ]

        total_sets = len(session_sets)
        if total_sets == 0:
            continue

        missing_rpe = sum(
            1 for s in session_sets
            if s.rpe is None or s.rpe == 0.0
        )
        missing_ratio = missing_rpe / total_sets

        if missing_ratio < HYP_FALLBACK_THRESHOLD:
            # Sufficient RPE coverage: retain the per-set pathway.
            continue

        hyp_fallback_sessions.append((session, session_sets))

    hyp_fallback_ids = {session.hevy_workout_id for session, _ in hyp_fallback_sessions}

    # Fetch pct mappings for all working-set exercises in one query so pattern
    # stress can be accumulated in the same pass as central/peripheral.
    strength_titles = {s.exercise_title for s in working_sets if s.exercise_title}
    pct_map: dict = {}
    if strength_titles:
        pct_rows = (
            db.query(ExerciseMapping)
            .filter(ExerciseMapping.exercise_title.in_(strength_titles))
            .all()
        )
        pct_map = {m.exercise_title: m for m in pct_rows}

    central = peripheral = 0.0
    knee = hip = push = pull = arms = 0.0
    central_by_session: dict = {}

    for s in working_sets:
        if s.workout_id in hyp_fallback_ids:
            continue
        if by_content and not session_scoring.is_scored(s, bodyweight):
            continue  # Unrated lifting sets are left out, never estimated (#201).
        c = get_set_central_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
        p = get_set_peripheral_stress(s.weight_lbs, s.reps, session_scoring.effective_rpe(s), s.rir, s.exercise_title, db, bodyweight=bodyweight)
        central    += c
        peripheral += p
        central_by_session[s.workout_id] = central_by_session.get(s.workout_id, 0.0) + c
        m = pct_map.get(s.exercise_title)
        if m:
            ss = c + p
            knee += ss * (m.pct_quad_dom    or 0.0)
            hip  += ss * (m.pct_posterior   or 0.0)
            push += ss * (m.pct_upper_push  or 0.0)
            pull += ss * (m.pct_upper_pull  or 0.0)
            arms += ss * (m.pct_arms        or 0.0)

    # Session RPE feel check (#199): nudge each set-scored session's whole-body stress by at
    # most ±15% when it felt harder or easier than usual. Patterns and peripheral are untouched.
    if central_by_session:
        import database as _models
        rated = (db.query(WorkoutSession)
                 .filter(WorkoutSession.hevy_workout_id.in_(list(central_by_session)),
                         WorkoutSession.srpe.isnot(None))
                 .all())
        for session in rated:
            adjustment = srpe_modifier.session_adjustment(db, _models, session)
            if adjustment:
                central += central_by_session[session.hevy_workout_id] * adjustment['pct']

    # ── Pathways 2 & 3: Conditioning / Cardio ────────────────────────────────
    scaling_factor = conditioning_scale if conditioning_scale > 0.0 else 29.0

    if by_content:
        # Sessions with no lifting sets count once they have sRPE and minutes (#200). Lifting
        # sessions are never scored by minutes, even when every set was unrated.
        lifting_ids = {s.workout_id for s in working_sets}
        for session in (db.query(WorkoutSession)
                        .filter(WorkoutSession.workout_date == target_date,
                                WorkoutSession.srpe.isnot(None),
                                WorkoutSession.duration_minutes.isnot(None))
                        .all()):
            if session.hevy_workout_id in lifting_ids or not session.duration_minutes:
                continue
            raw = (session.srpe * session.duration_minutes) / scaling_factor
            titles = {s.exercise_title for s in sets if s.workout_id == session.hevy_workout_id and s.exercise_title}
            maps = (db.query(ExerciseMapping).filter(ExerciseMapping.exercise_title.in_(titles)).all()
                    if titles else [])
            split = session_scoring.pattern_split(maps)
            if split is None:
                # Plain cardio: whole-body only, as Pathway 3.
                central += raw * 0.30
                peripheral += raw * 0.70
                continue
            # A circuit: spread over its movements, as Pathway 2.
            central += raw * sum(v ** 2 for v in split.values())
            peripheral += raw * sum(split.values())
            knee += raw * split['knee']
            hip += raw * split['hip']
            push += raw * split['push']
            pull += raw * split['pull']
            arms += raw * split['arms']
        return {
            "central":    round(central,    3),
            "peripheral": round(peripheral, 3),
            "knee":       round(knee,       3),
            "hip":        round(hip,        3),
            "push":       round(push,       3),
            "pull":       round(pull,       3),
            "arms":       round(arms,       3),
        }

    cond_sessions = (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date == target_date,
            WorkoutSession.verification_status == "verified",
            WorkoutSession.srpe.isnot(None),
            WorkoutSession.duration_minutes.isnot(None),
            WorkoutSession.modality.in_(["conditioning", "cardio"]),
        )
        .all()
    )

    for session in cond_sessions:
        if session.srpe is None or session.duration_minutes is None:
            continue
        raw = (session.srpe * session.duration_minutes) / scaling_factor

        if session.modality == "conditioning":
            # Pathway 2: use average ExerciseMapping pcts from this session's sets.
            # central weight = Σ avg_pct_i²  (mirrors strength central formula)
            # peripheral weight = Σ avg_pct_i (mirrors strength peripheral formula)
            session_titles = {
                s.exercise_title
                for s in sets
                if s.workout_id == session.hevy_workout_id and s.exercise_title
            }
            pct_c_weight = 0.0
            pct_p_weight = 0.0
            avg_quad = avg_post = avg_push = avg_pull = avg_arms = 0.0
            if session_titles:
                maps = (
                    db.query(ExerciseMapping)
                    .filter(ExerciseMapping.exercise_title.in_(session_titles))
                    .all()
                )
                if maps:
                    n = len(maps)
                    avg_quad = sum(m.pct_quad_dom    for m in maps) / n
                    avg_post = sum(m.pct_posterior   for m in maps) / n
                    avg_push = sum(m.pct_upper_push  for m in maps) / n
                    avg_pull = sum(m.pct_upper_pull  for m in maps) / n
                    avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
                    pct_c_weight = avg_quad**2 + avg_post**2 + avg_push**2 + avg_pull**2 + avg_arms**2
                    pct_p_weight = avg_quad    + avg_post    + avg_push    + avg_pull    + avg_arms
            if pct_c_weight == 0.0 and pct_p_weight == 0.0:
                # Fallback: equal distribution across four patterns
                avg_quad = avg_post = avg_push = avg_pull = 0.25
                pct_c_weight = 4 * (0.25 ** 2)  # 0.25
                pct_p_weight = 4 *  0.25         # 1.0
            central    += raw * pct_c_weight
            peripheral += raw * pct_p_weight
            # Distribute conditioning stress to pattern buckets
            knee += raw * avg_quad
            hip  += raw * avg_post
            push += raw * avg_push
            pull += raw * avg_pull
            arms += raw * avg_arms

        else:
            # Pathway 3: Cardio — flat 30/70 split, no pattern distribution
            central    += raw * 0.30
            peripheral += raw * 0.70
            # Cardio contributes zero to pattern buckets

    # ── Pathway 4: Hypertrophy sRPE Fallback ─────────────────────────
    # Applies when a verified HYP session has sRPE + duration logged
    # but >=50% of its sets are missing RPE values.
    # Uses same formula as conditioning but with a separate scale factor.
    hyp_scaling_factor = hyp_scale if hyp_scale > 0.0 else 29.0

    for session, session_sets in hyp_fallback_sessions:
        # Fallback: sRPE x duration x (1 / hyp_scaling_factor)
        if session.srpe is None or session.duration_minutes is None:
            continue
        raw = (session.srpe * session.duration_minutes) / hyp_scaling_factor

        # Pattern distribution - same approach as conditioning Pathway 2.
        # Use average ExerciseMapping pcts from this session's sets.
        session_titles = {
            s.exercise_title for s in session_sets if s.exercise_title
        }
        avg_quad = avg_post = avg_push = avg_pull = avg_arms = 0.0
        pct_c_weight = pct_p_weight = 0.0

        if session_titles:
            maps = (
                db.query(ExerciseMapping)
                .filter(ExerciseMapping.exercise_title.in_(session_titles))
                .all()
            )
            if maps:
                n = len(maps)
                avg_quad = sum(m.pct_quad_dom   or 0.0 for m in maps) / n
                avg_post = sum(m.pct_posterior  or 0.0 for m in maps) / n
                avg_push = sum(m.pct_upper_push or 0.0 for m in maps) / n
                avg_pull = sum(m.pct_upper_pull or 0.0 for m in maps) / n
                avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
                pct_c_weight = (
                    avg_quad**2 + avg_post**2 +
                    avg_push**2 + avg_pull**2 + avg_arms**2
                )
                pct_p_weight = avg_quad + avg_post + avg_push + avg_pull + avg_arms

        if pct_c_weight == 0.0 and pct_p_weight == 0.0:
            # Fallback: equal distribution across four patterns
            avg_quad = avg_post = avg_push = avg_pull = 0.25
            pct_c_weight = 4 * (0.25 ** 2)
            pct_p_weight = 4 * 0.25

        central    += raw * pct_c_weight
        peripheral += raw * pct_p_weight
        knee += raw * avg_quad
        hip  += raw * avg_post
        push += raw * avg_push
        pull += raw * avg_pull
        arms += raw * avg_arms

    return {
        "central":    round(central,    3),
        "peripheral": round(peripheral, 3),
        "knee":       round(knee,       3),
        "hip":        round(hip,        3),
        "push":       round(push,       3),
        "pull":       round(pull,       3),
        "arms":       round(arms,       3),
    }


def compute(
    days: int,
    db: Session,
    *,
    conditioning_scale: float,
    hyp_scale: float,
    included_through: date_type,
    today: date_type,
) -> tuple[list[dict], float, float, dict, dict]:
    """
    Calculate ATL, CTL, and TSB for each day using exponentially weighted
    moving averages of the combined daily stress score (central + peripheral).

    ATL (Acute Training Load)   — 7-day EWMA  — short-term fatigue
    CTL (Chronic Training Load) — 42-day EWMA — long-term fitness baseline (Allen 2019 / TrainingPeaks standard)
    TSB (Training Stress Balance) = CTL - ATL  — positive = fresh, negative = fatigued

    Also computes four parallel pattern EWMAs (knee/hip/push/pull) using the
    same k values, sourced from calculate_stress_scores pattern breakdown.
    Pattern loads are included in each history item as "pattern_loads".
    """
    k_atl = 2 / (7  + 1)   # ≈ 0.250
    k_ctl = 2 / (42 + 1)   # ≈ 0.046

    # Pull enough history for CTL to converge (at least 90 days behind)
    lookback = max(days + 150, 180)
    from_date = today - timedelta(days=lookback)

    # Get every distinct workout date in the lookback window
    workout_dates = (
        db.query(WorkoutLog.date)
        .filter(WorkoutLog.date >= from_date)
        .distinct()
        .order_by(WorkoutLog.date)
        .all()
    )

    # Build dicts of date → combined stress and date → pattern stress
    stress_by_date: dict = {}
    pattern_stress_by_date: dict = {}
    pattern_tonnage_by_date: dict = {}
    for row in workout_dates:
        scores = calculate_stress_scores(
            row.date,
            db,
            conditioning_scale=conditioning_scale,
            hyp_scale=hyp_scale,
        )
        stress_by_date[row.date] = scores["central"] + scores["peripheral"]
        pattern_stress_by_date[row.date] = {
            "knee": scores["knee"],
            "hip":  scores["hip"],
            "push": scores["push"],
            "pull": scores["pull"],
            "arms": scores["arms"],
        }

    # Build per-pattern tonnage per day
    tonnage_rows = (
        db.query(
            WorkoutLog.weight_lbs,
            WorkoutLog.reps,
            WorkoutLog.exercise_title,
            WorkoutSession.workout_date,
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .filter(
            WorkoutSession.workout_date >= from_date,
            WorkoutSession.workout_date <= today,
        )
        .all()
    )

    exercise_titles = list({r.exercise_title for r in tonnage_rows if r.exercise_title})
    mapping_rows = (
        db.query(ExerciseMapping)
        .filter(ExerciseMapping.exercise_title.in_(exercise_titles))
        .all()
    ) if exercise_titles else []
    mapping_dict = {m.exercise_title: m for m in mapping_rows}

    for weight_lbs, reps, exercise_title, workout_date in tonnage_rows:
        raw_tonnage = float(weight_lbs or 0.0) * int(reps or 0)
        if raw_tonnage <= 0:
            continue
        m = mapping_dict.get(exercise_title)
        arms = 0.0
        if m is None:
            quad = post = push = pull = 0.25
        else:
            total = ((m.pct_quad_dom or 0.0) + (m.pct_posterior or 0.0) + (m.pct_upper_push or 0.0)
                     + (m.pct_upper_pull or 0.0) + (m.pct_arms or 0.0))
            if total <= 0:
                quad = post = push = pull = 0.25
            else:
                quad = (m.pct_quad_dom    or 0.0) / total
                post = (m.pct_posterior   or 0.0) / total
                push = (m.pct_upper_push  or 0.0) / total
                pull = (m.pct_upper_pull  or 0.0) / total
                arms = (m.pct_arms        or 0.0) / total

        if workout_date not in pattern_tonnage_by_date:
            pattern_tonnage_by_date[workout_date] = {"knee": 0.0, "hip": 0.0, "push": 0.0, "pull": 0.0, "arms": 0.0}

        pattern_tonnage_by_date[workout_date]["knee"] += raw_tonnage * quad
        pattern_tonnage_by_date[workout_date]["hip"]  += raw_tonnage * post
        pattern_tonnage_by_date[workout_date]["push"] += raw_tonnage * push
        pattern_tonnage_by_date[workout_date]["pull"] += raw_tonnage * pull
        pattern_tonnage_by_date[workout_date]["arms"] += raw_tonnage * arms

    _PATTERNS = ("knee", "hip", "push", "pull", "arms")

    # Walk day-by-day applying EWMA
    atl, ctl = 0.0, 0.0
    atl_max, ctl_max = 0.0, 0.0
    p_atl = {p: 0.0 for p in _PATTERNS}
    p_ton_atl = {p: 0.0 for p in _PATTERNS}
    p_ctl = {p: 0.0 for p in _PATTERNS}
    results = []
    start = from_date
    end   = today
    current = start
    cutoff  = today - timedelta(days=days - 1)

    while current <= end:
        # Morning monitoring uses completed days; missing check-ins never erase training.
        locked_in = current <= included_through
        stress = stress_by_date.get(current, 0.0) if locked_in else 0.0
        p_stress = pattern_stress_by_date.get(current, {p: 0.0 for p in _PATTERNS}) if locked_in else {p: 0.0 for p in _PATTERNS}

        atl = stress * k_atl + atl * (1 - k_atl)
        ctl = stress * k_ctl + ctl * (1 - k_ctl)
        tsb = ctl - atl

        for p in _PATTERNS:
            ps = p_stress.get(p, 0.0)
            p_atl[p] = ps * k_atl + p_atl[p] * (1 - k_atl)
            p_ctl[p] = ps * k_ctl + p_ctl[p] * (1 - k_ctl)

        p_ton = pattern_tonnage_by_date.get(current, {p: 0.0 for p in _PATTERNS})
        for p in _PATTERNS:
            pt = p_ton.get(p, 0.0)
            p_ton_atl[p] = pt * k_atl + p_ton_atl[p] * (1 - k_atl)

        # Track full-lookback maxima for normalization (not just the display window)
        if atl > atl_max:
            atl_max = atl
        if ctl > ctl_max:
            ctl_max = ctl

        if current >= cutoff:
            results.append({
                "date":       str(current),
                "atl":        round(atl, 2),
                "ctl":        round(ctl, 2),
                "tsb":        round(tsb, 2),
                "stress":     round(stress, 2),
                "pattern_loads": {
                    p: {
                        "stress":  p_stress.get(p, 0.0),
                        "atl":     round(p_atl[p], 6),
                        "ctl":     round(p_ctl[p], 6),
                        "tsb":     round(p_ctl[p] - p_atl[p], 3),
                        "ton_atl": round(p_ton_atl[p], 1),
                    }
                    for p in _PATTERNS
                },
            })
        current += timedelta(days=1)

    return results, max(atl_max, 1.0), max(ctl_max, 1.0), stress_by_date, pattern_stress_by_date
