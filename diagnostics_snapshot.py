"""Host diagnostics snapshot layout (#146).

Moved unchanged out of main.py. main.py gathers today's load, check-in, daily
recommendation, calibration, recommendation and recent sessions; this module does the
check-in arithmetic and lays out the snapshot. It reads nothing itself.
"""


def assemble(
    *,
    today_date,
    today: dict,
    checkin,
    subjective_fatigue,
    daily: dict,
    calibration: dict,
    calibration_defaults: dict,
    recommendation_v2: dict,
    recent_sessions: list,
) -> dict:
    """The /api/diagnostics/snapshot body. subjective_fatigue is None without a check-in."""
    tiredness_raw = checkin.tiredness if checkin else None
    recovery_raw = checkin.perceived_recovery if checkin else None
    soreness_components = {
        "sore_quad_dom": checkin.sore_quad_dom if checkin else None,
        "sore_posterior": checkin.sore_posterior if checkin else None,
        "sore_upper_push": checkin.sore_upper_push if checkin else None,
        "sore_upper_pull": checkin.sore_upper_pull if checkin else None,
        "sore_arms": checkin.sore_arms if checkin else None,
    }
    soreness_total_raw = (
        (
            (checkin.sore_quad_dom or 0)
            + (checkin.sore_posterior or 0)
            + (checkin.sore_upper_push or 0)
            + (checkin.sore_upper_pull or 0)
        )
        if checkin
        else None
    )
    soreness_avg_raw = (
        (
            (checkin.sore_quad_dom or 0)
            + (checkin.sore_posterior or 0)
            + (checkin.sore_upper_push or 0)
            + (checkin.sore_upper_pull or 0)
        ) / 4.0
        if checkin
        else None
    )

    if checkin:
        tiredness_contribution = round(0.45 * ((checkin.tiredness or 0) / 4.0) * 20.0, 3)
        recovery_contribution = round(0.30 * ((checkin.perceived_recovery or 0) / 4.0) * 20.0, 3)
        soreness_contribution = round(
            0.25
            * (
                (
                    (checkin.sore_quad_dom or 0)
                    + (checkin.sore_posterior or 0)
                    + (checkin.sore_upper_push or 0)
                    + (checkin.sore_upper_pull or 0)
                ) / 16.0
            )
            * 20.0,
            3,
        )
        subjective_score_from_checkin = round(subjective_fatigue * 20.0, 2)
    else:
        tiredness_contribution = None
        recovery_contribution = None
        soreness_contribution = None
        subjective_score_from_checkin = None

    subjective_score_effective = daily["subjective_score"]
    seven_day_load_volume = daily["seven_day_volume"]
    six_month_weekly_avg_load_volume = daily["baseline_weekly_volume"]
    objective_ratio = (seven_day_load_volume / six_month_weekly_avg_load_volume
                       if six_month_weekly_avg_load_volume > 0 else None)
    objective_score = daily["objective_score"]
    combined_score = daily["combined_score"]


    return {
        "date": str(today_date),
        "checkin_exists": bool(checkin),
        "recommendation_v2": recommendation_v2,
        "score_source": "smoothed_checkin" if daily["data_sufficient"] else "insufficient_data",
        "subjective_breakdown": {
            "formula": "((0.45 × tiredness/4) + (0.30 × perceived_recovery/4) + (0.25 × soreness_total/16)) × 20",
            "raw": {
                "tiredness": tiredness_raw,
                "perceived_recovery": recovery_raw,
                "soreness": soreness_components,
                "soreness_total": soreness_total_raw,
                "soreness_avg": round(soreness_avg_raw, 3) if soreness_avg_raw is not None else None,
                "joint_upper": checkin.joint_upper if checkin else None,
                "joint_lower": checkin.joint_lower if checkin else None,
            },
            "weighted_contributions": {
                "tiredness": tiredness_contribution,
                "perceived_recovery": recovery_contribution,
                "soreness_avg": soreness_contribution,
            },
            "subjective_score_from_checkin": subjective_score_from_checkin,
            "subjective_score_effective": subjective_score_effective,
        },
        "objective_breakdown": {
            "seven_day_load_volume": seven_day_load_volume,
            "six_month_weekly_avg_load_volume": six_month_weekly_avg_load_volume,
            "ratio": objective_ratio,
            "objective_score": objective_score,
        },
        "combined_score": {
            "subjective_score": subjective_score_effective,
            "objective_score": objective_score,
            "subjective_weight": 0.80,
            "objective_weight": 0.20,
            "combined_score": combined_score,
            "smoothed_score": daily["smoothed_score"],
            "data_sufficient": daily["data_sufficient"],
        },
        "training_load": {
            "atl": round(float(today.get("atl", 0.0) or 0.0), 2),
            "ctl": round(float(today.get("ctl", 0.0) or 0.0), 2),
            "tsb": round(float(today.get("tsb", 0.0) or 0.0), 2),
        },
        "tsb_thresholds": {
            "underloaded": calibration.get("tsb_threshold_underloaded", calibration_defaults["tsb_threshold_underloaded"]),
            "slightly_fresh": calibration.get("tsb_threshold_slightly_fresh", calibration_defaults["tsb_threshold_slightly_fresh"]),
            "balanced": calibration.get("tsb_threshold_balanced", calibration_defaults["tsb_threshold_balanced"]),
            "slightly_fatigued": calibration.get("tsb_threshold_slightly_fatigued", calibration_defaults["tsb_threshold_slightly_fatigued"]),
        },
        "joint_advisory": {
            "raw": {
                "upper": checkin.joint_upper if checkin else None,
                "lower": checkin.joint_lower if checkin else None,
            },
            "state": recommendation_v2.get("joint_advisory", {"upper": None, "lower": None}),
        },
        "last_10_session_classifications": [
            {
                "workout_date": str(s.workout_date) if s.workout_date else None,
                "workout_title": s.workout_title,
                "modality": s.modality,
                "modality_confidence": s.modality_confidence,
                "modality_note": s.modality_note,
                "srpe": s.srpe,
                "verification_status": s.verification_status,
            }
            for s in recent_sessions
        ],
    }
