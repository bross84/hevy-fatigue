"""Host AI chat system prompt text (#146).

Moved unchanged out of main.py. main.py builds the diagnostics snapshot and passes it
in with today's date; this module formats it and reads the last three host sessions.
"""
from datetime import date as date_type

from sqlalchemy import func
from sqlalchemy.orm import Session

import database as host_database
import srpe_modifier
from database import WorkoutLog, WorkoutSession


def build(snapshot: dict, db: Session, today_date: date_type) -> str:
    """The AI chat system prompt from a diagnostics snapshot plus the last three sessions."""

    def _fmt_text(value: object) -> str:
        if value is None:
            return "N/A"
        text = str(value).strip()
        return text if text else "N/A"

    def _fmt_num(value: object, decimals: int = 2) -> str:
        if value is None:
            return "N/A"
        if isinstance(value, (int, float)):
            return f"{value:.{decimals}f}"
        return _fmt_text(value)

    def _fmt_metric(value: object, decimals: int = 1) -> str:
        if value is None:
            return "N/A"
        if isinstance(value, (int, float)):
            n = float(value)
            if abs(n - round(n)) < 1e-9:
                return f"{int(round(n)):,}"
            return f"{n:,.{decimals}f}".rstrip("0").rstrip(".")
        return _fmt_text(value)

    combined = snapshot.get("combined_score", {})
    subjective = snapshot.get("subjective_breakdown", {})
    subjective_raw = subjective.get("raw", {})
    soreness = subjective_raw.get("soreness", {})
    objective = snapshot.get("objective_breakdown", {})
    training = snapshot.get("training_load", {})
    joint = snapshot.get("joint_advisory", {})
    joint_raw = joint.get("raw", {})
    joint_state = joint.get("state", {})

    def _joint_state_level(state_value: object) -> str:
        if isinstance(state_value, dict):
            return _fmt_text(state_value.get("level"))
        return _fmt_text(state_value)

    lines = [
        "You are an S&C assistant helping interpret this athlete snapshot.",
        f"Date: {_fmt_text(snapshot.get('date', str(today_date)))}",
        "",
        "SCALE REFERENCE (critical for correct interpretation):",
        "",
        "All subjective inputs use the same scale:",
        "- 0 = none / fully recovered / no issue",
        "- 1 = minimal / slight",
        "- 2 = moderate / normal training fatigue (expected, not concerning)",
        "- 3 = elevated / approaching caution territory",
        "- 4 = severe / injury risk / do not train through this",
        "",
        "This applies to: Tiredness, Perceived Recovery, all Soreness fields, and Joint Health.",
        "A score of 1 means minimal fatigue or soreness - nearly fresh.",
        "A score of 2 is normal post-training state - not a red flag.",
        "Interpret daily ratings with the shared recommendation and monitoring status; a low rating today does not erase earlier fatigue.",
        "",
        "Combined Score and Subjective Score: 0 = fully fresh/recovered, 20 = maximum fatigue.",
        "",
        "Objective Score: 0-20, neutral indicator of recent training volume relative to your 6-month weekly baseline.",
        "- 0 = little to no recent training",
        "- 10 = training at your historical average",
        "- 20 = training at 2x or more your historical average",
        "This is NOT a readiness score. High does not mean recovered, low does not mean fatigued.",
        "It contributes only 20% to the Combined Score - use it as load context, not a recovery signal.",
        "",
        "TSB: positive = more fitness than fatigue (favorable for performance), negative = more fatigue than fitness (caution).",
        "Volume Ratio: 1.0 = at baseline, >1.0 = above normal load, <1.0 = below normal load.",
        "",
        f"Recommendation: {snapshot['recommendation_v2']['training_state_label']}",
        f"Recommendation context: {snapshot['recommendation_v2']['training_state_detail']}",
        "When recommendation data is insufficient, say Continue Training as Normal; do not infer an increase or decrease from missing observations.",
        "Recovery memory allows worsening immediately, but requires confirmation before increasing training.",
        "Scores:",
        f"Combined Score: {_fmt_num(combined.get('combined_score'))}",
        f"Subjective Score: {_fmt_num(combined.get('subjective_score'))}",
        f"Objective Score: {_fmt_num(combined.get('objective_score'))}",
        "",
        "Check-in Details:",
    ]

    if snapshot.get("checkin_exists"):
        lines.extend([
            f"Tiredness: {_fmt_text(subjective_raw.get('tiredness'))}",
            f"Perceived Recovery: {_fmt_text(subjective_raw.get('perceived_recovery'))}",
            f"Sore Quad: {_fmt_text(soreness.get('sore_quad_dom'))}",
            f"Sore Posterior: {_fmt_text(soreness.get('sore_posterior'))}",
            f"Sore Upper Push: {_fmt_text(soreness.get('sore_upper_push'))}",
            f"Sore Upper Pull: {_fmt_text(soreness.get('sore_upper_pull'))}",
            f"Sore Arms: {_fmt_text(soreness.get('sore_arms'))}",
            f"Joint Upper Raw: {_fmt_text(subjective_raw.get('joint_upper'))}",
            f"Joint Lower Raw: {_fmt_text(subjective_raw.get('joint_lower'))}",
        ])
    else:
        lines.append("No check-in recorded for today")

    lines.extend([
        "",
        "Joint Advisory:",
        f"Upper Raw: {_fmt_text(joint_raw.get('upper'))}",
        f"Lower Raw: {_fmt_text(joint_raw.get('lower'))}",
        f"Upper State: {_joint_state_level(joint_state.get('upper'))}",
        f"Lower State: {_joint_state_level(joint_state.get('lower'))}",
        "",
        "Training Load:",
        f"ATL: {_fmt_num(training.get('atl'))}",
        f"CTL: {_fmt_num(training.get('ctl'))}",
        f"TSB: {_fmt_num(training.get('tsb'))}",
        "",
        "Volume Baseline:",
        f"7-day Load Volume: {_fmt_num(objective.get('seven_day_load_volume'))}",
        f"6-month Weekly Avg Load Volume: {_fmt_num(objective.get('six_month_weekly_avg_load_volume'))}",
        f"Volume Ratio: {_fmt_num(objective.get('ratio'), 4)}",
        "",
        "Last 3 Sessions:",
    ])

    recent_sessions = (
        db.query(WorkoutSession)
        .filter(WorkoutSession.workout_date.isnot(None))
        .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
        .limit(3)
        .all()
    )

    if not recent_sessions:
        lines.append("No recent sessions found")
    else:
        for session in recent_sessions:
            # No session-type label (#200): the coach reads the sets, RPEs and check-ins.
            duration_display = (
                f"{int(session.duration_minutes)}min"
                if session.duration_minutes is not None
                else "N/A"
            )

            feel = srpe_modifier.session_adjustment(db, host_database, session)
            lines.append(
                f"- {_fmt_text(session.workout_date)} | "
                f"{_fmt_text(session.workout_title)} | "
                f"{duration_display} | "
                f"sRPE: {_fmt_num(session.srpe, 1)}"
                + (f" | {feel['note']}" if feel and feel.get('note') else "")
            )

            exercise_rows = (
                db.query(
                    WorkoutLog.exercise_title.label("exercise_title"),
                    func.count(WorkoutLog.id).label("set_count"),
                    func.coalesce(func.sum(WorkoutLog.reps), 0).label("total_reps"),
                    func.coalesce(
                        func.sum(
                            func.coalesce(WorkoutLog.weight_lbs, 0.0) *
                            func.coalesce(WorkoutLog.reps, 0)
                        ),
                        0.0,
                    ).label("total_volume"),
                    func.max(WorkoutLog.weight_lbs).label("top_weight"),
                    func.avg(func.coalesce(WorkoutLog.rpe, WorkoutLog.exact_rpe)).label("avg_rpe"),
                    func.min(WorkoutLog.id).label("first_log_id"),
                )
                .filter(WorkoutLog.workout_id == session.hevy_workout_id)
                .group_by(WorkoutLog.exercise_title)
                .order_by(func.min(WorkoutLog.id))
                .all()
            )

            if not exercise_rows:
                lines.append("  No exercise detail available")
                continue

            for row in exercise_rows:
                detail = (
                    f"  {_fmt_text(row.exercise_title)}: "
                    f"{int(row.set_count or 0)} sets, "
                    f"{int(row.total_reps or 0)} reps, "
                    f"{_fmt_metric(row.total_volume)} lbs volume, "
                    f"top {_fmt_metric(row.top_weight)} lbs"
                )
                if row.avg_rpe is not None:
                    detail += f", avg RPE {_fmt_num(row.avg_rpe, 1)}"
                lines.append(detail)

    return "\n".join(lines)
