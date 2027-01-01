"""Training stress v3: a descriptive training-dose estimate, independent of load planning.

One reference e1RM per movement/session, from the fixed default rep-max curve: the larger
of the session's heaviest usable set and the best recorded-RPE session e1RM in the
preceding 84 days (earlier sessions only, no look-ahead). The history term stops a
session's back-off sets from being re-scored by whichever top set happens to be logged;
a session that beats its history still raises its own reference. Blank RPEs are
estimated at 5 for scoring but never set the history reference; recorded values are
untouched.

Bodyweight sets (`bodyweight` true, prepared by bodyweight_stress) differ: a blank RPE is not
scored (counted in unrated_sets), and a set with no weight is scored from reps and RPE alone and
never sets a reference. The fitted coefficients and 80/120/150% bands are working conventions, not
recovery limits. Pure: no database or network access.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median

from .local_day import local_day, local_today

MODEL_VERSION = "training-stress-v3"
BASELINE_DAYS = 56
REFERENCE_DAYS = 84
ESTIMATED_RPE = 5.0
CENTRAL_BETA = 14.72311
PERIPHERAL_SCALE = 0.5365534125622946
EFFORT_MULTIPLIER = 1.23927
REP_MAX_PERCENT = (
    100, 95.5, 92.2, 89.2, 86.3, 83.7, 81.1, 78.6, 76.2, 73.9,
    72.4, 70.7, 69.1, 67.6, 66.3, 65, 63.8, 62.7, 61.7, 60.8,
    59.9, 59.1, 58.4, 57.7, 57.1, 56.5, 55.9, 55.4, 54.9, 54.5,
    54.1, 53.7, 53.3, 53, 52.7, 52.4, 52.2, 51.9, 51.7, 51.5,
    51.3, 51.1, 50.9, 50.8, 50.6, 50.5, 50.4, 50.3, 50.2, 50.1,
)


def default_fraction(reps: int, rpe: float) -> float | None:
    k = reps + 10 - rpe
    if not math.isfinite(k) or not 1 <= k <= len(REP_MAX_PERCENT):
        return None
    low, high = math.floor(k), math.ceil(k)
    percent = REP_MAX_PERCENT[low - 1]
    if high != low:
        percent += (REP_MAX_PERCENT[high - 1] - percent) * (k - low)
    return math.floor(percent * 10 + 0.50000001) / 1000


def empty_score() -> dict:
    return {"total": 0.0, "peripheral": 0.0, "central": 0.0,
            "sets": 0, "estimated_sets": 0, "skipped_sets": 0, "unrated_sets": 0}


def session_score(sets: list[dict], reference_e1rm: float | None = None) -> dict:
    return score_session_sets(sets, reference_e1rm)[0]


def _usable_sets(sets: list[dict]) -> tuple[list[tuple], int, int]:
    """(weight, reps, rpe, estimated, index) for each scorable working set, plus the skipped and unrated counts.

    weight is None for a bodyweight set scored from reps and RPE alone."""
    usable, skipped, unrated = [], 0, 0
    for index, s in enumerate(sets):
        if s.get("type", s.get("set_type")) == "warmup":
            continue
        weight, reps, rpe = s.get("weight_kg"), s.get("reps"), s.get("rpe")
        bodyweight = bool(s.get("bodyweight"))
        if bodyweight and rpe is None and isinstance(reps, int) and not isinstance(reps, bool) and reps > 0:
            unrated += 1
            continue
        rpe = ESTIMATED_RPE if rpe is None else rpe
        no_load = bodyweight and weight is None
        if ((not no_load and (not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0))
                or not isinstance(reps, int) or isinstance(reps, bool) or reps <= 0
                or not isinstance(rpe, (int, float)) or not math.isfinite(rpe) or not 0 <= rpe <= 10
                or default_fraction(reps, rpe) is None):
            skipped += 1
            continue
        usable.append((weight, reps, rpe, s.get("rpe") is None, index))
    return usable, skipped, unrated


def _anchor(usable: list[tuple]) -> tuple | None:
    usable = [s for s in usable if s[0] is not None]
    # Ties: higher RPE, then fewer reps. Deterministic under set reordering.
    return max(usable, key=lambda s: (s[0], s[2], -s[1])) if usable else None


def _anchor_e1rm(usable: list[tuple]) -> float | None:
    anchor = _anchor(usable)
    return None if anchor is None else anchor[0] / default_fraction(anchor[1], anchor[2])


def session_anchor(sets: list[dict]) -> dict | None:
    """The heaviest recorded-RPE working set and the e1RM it implies; blank-RPE sets never anchor.

    index points back into `sets`, so callers can read any extra fields (such as provenance)."""
    anchor = _anchor([u for u in _usable_sets(sets)[0] if not u[3]])
    if anchor is None:
        return None
    weight, reps, rpe, _, index = anchor
    return dict(index=index, weight_kg=weight, reps=reps, rpe=rpe, e1rm=weight / default_fraction(reps, rpe))


def session_e1rm(sets: list[dict]) -> float | None:
    """A session's e1RM from recorded RPEs only; blank-RPE sets never set a history reference."""
    anchor = session_anchor(sets)
    return None if anchor is None else anchor["e1rm"]


def score_session_sets(sets: list[dict], reference_e1rm: float | None = None) -> tuple[dict, list[dict | None]]:
    """Aligned set contributions, all using the same movement/session reference.

    reference_e1rm is the best earlier recorded-RPE e1RM for this movement; the
    session's own heaviest-set e1RM is used when it is larger or no history exists.
    """
    out = empty_score()
    contributions = [None] * len(sets)
    usable, out["skipped_sets"], out["unrated_sets"] = _usable_sets(sets)
    if not usable:
        return out, contributions
    e1rm = _anchor_e1rm(usable)
    if (e1rm is not None and isinstance(reference_e1rm, (int, float)) and not isinstance(reference_e1rm, bool)
            and math.isfinite(reference_e1rm) and reference_e1rm > e1rm):
        e1rm = reference_e1rm
    for weight, reps, rpe, estimated, index in usable:
        intensity = default_fraction(reps, rpe) if weight is None else weight / e1rm
        central = reps * 1e-6 * math.exp(CENTRAL_BETA * intensity)
        peripheral = PERIPHERAL_SCALE * intensity * sum(
            EFFORT_MULTIPLIER ** (rpe - 10 - j) for j in range(reps))
        contributions[index] = dict(total=(central + peripheral) / 2, central=central,
                                   peripheral=peripheral, sets=1, estimated_sets=int(estimated), skipped_sets=0,
                                   unrated_sets=0)
        out["central"] += central
        out["peripheral"] += peripheral
        out["sets"] += 1
        out["estimated_sets"] += int(estimated)
    out["total"] = (out["central"] + out["peripheral"]) / 2
    return out, contributions


def parse_time(value) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None


def merge_history(entries: list[dict], local_rows: list[dict]) -> list[dict]:
    """Local workouts are complete snapshots: replace their Hevy sets, never add twice.

    This also preserves low RPEs, exact weights, and local-only saves whose Hevy
    history hasn't propagated yet. This overlay is only used for stress.
    """
    # A backed-up app save replaces its Hevy copy by the Hevy link; one not backed up yet stays under its record key.
    local = [dict(s, workout_id=s.get("hevy_link") or s.get("hevy_workout_id"),
                  workout_start_time=s.get("workout_start")) for s in local_rows]
    ids = {s["workout_id"] for s in local if s.get("workout_id")}
    times = {parse_time(s.get("workout_start_time")) for s in local if not s.get("workout_id")}
    times.discard(None)
    return [dict(s) for s in entries if s.get("workout_id") not in ids
            and parse_time(s.get("workout_start_time")) not in times] + local


def _prior_best(best: list[tuple], start: datetime | None) -> float | None:
    """Best e1RM from earlier sessions in the 84 days before start. best is sorted by time.

    Sessions at an identical timestamp do not establish precedence for each other.
    """
    if start is None:
        return None
    floor = start - timedelta(days=REFERENCE_DAYS)
    found = None
    for time, e1rm in reversed(best):
        if time <= floor:
            break
        if time < start and e1rm is not None and (found is None or e1rm > found):
            found = e1rm
    return found


def _score_chronologically(groups: dict) -> tuple[list[tuple], list[tuple]]:
    """Score each session against only its own earlier history.

    Returns ([(key, sets, score)], [(start, recorded e1RM or None)]), both oldest first.
    """
    ordered = sorted(groups.items(), key=lambda item: (item[0][1], item[0][0]))
    best = [(key[1], session_e1rm(sets)) for key, sets in ordered]
    scored = [(key, sets, session_score(sets, _prior_best(best, key[1]))) for key, sets in ordered]
    return scored, best


def add_scores(scores) -> dict:
    out = empty_score()
    for score in scores:
        for key in out:
            out[key] += score[key]
    return out


def build_summary(entries: list[dict], current_sets: list[dict], *, now: datetime,
                  session_start: datetime | None = None, preview_sets: list[dict] | None = None) -> dict:
    """Rolling trailing durations include completed draft sets once, at their session start.

    Baseline = median session in the preceding 56 days, excluding this draft.
    Empty calendar weeks affect rolling totals, never become zero-dose sessions.
    """
    now = parse_time(now)
    if now is None:
        raise ValueError("now must include a timezone")
    current_at = parse_time(session_start) if session_start is not None else now
    groups = defaultdict(list)
    for entry in entries:
        timestamp = parse_time(entry.get("workout_start_time"))
        if timestamp is None or timestamp > now:
            continue
        groups[(entry.get("workout_id") or "", timestamp)].append(entry)
    scored, best = _score_chronologically(groups)
    sessions = [(key[1], score) for key, _, score in scored]
    reference = _prior_best(best, current_at)
    current, set_scores = score_session_sets(current_sets, reference)
    result = _summary_from_sessions(sessions, current, now, current_at)
    result["set_scores"] = set_scores
    preview, preview_scores = score_session_sets(
        preview_sets if preview_sets is not None else current_sets, reference)
    result.update(preview=preview, preview_set_scores=preview_scores,
                  preview_status=stress_status(preview, result["window"]["median"]),
                  next_day_load=_next_day_load(sessions, current, now, current_at))
    return result


def _next_day_load(sessions, current, now, current_at):
    # Tomorrow starts after today's local date closes. The seven completed days
    # in that window include today and the six preceding local dates.
    today = local_today(now)
    first_day = today - timedelta(days=6)
    draft_start = current_at if current["sets"] else None
    prior = sum(score["total"] for at, score in sessions
                if at != draft_start and first_day <= local_day(at) <= today)
    checked = current["total"] if current_at <= now and first_day <= local_day(current_at) <= today else 0.0
    return {"prior_stress": prior, "workout_stress": checked}


def stress_status(score: dict, typical: float | None) -> str:
    if not score["sets"]:
        return "no_sets"
    if typical is None:
        return "no_baseline"
    ratio = score["total"] / typical
    return "below_usual" if ratio < .8 else "usual" if ratio <= 1.2 else "elevated" if ratio <= 1.5 else "much_higher"


def _summary_from_sessions(sessions, current, now, current_at):
    baseline = [s for t, s in sessions if now - timedelta(days=BASELINE_DAYS) < t <= now and s["sets"]]
    values = [s["total"] for s in baseline]
    typical = median(values) if values else None
    window = {"median": typical, "lower": typical * .8 if typical is not None else None,
              "upper": typical * 1.2 if typical is not None else None,
              "elevated_upper": typical * 1.5 if typical is not None else None,
              "sessions": len(values), "estimated_sessions": sum(s["estimated_sets"] > 0 for s in baseline),
              "provisional": len(values) < 6, "days": BASELINE_DAYS}
    status = stress_status(current, typical)
    rolling = {}
    for days in (7, 28):
        scores = [s for t, s in sessions if now - timedelta(days=days) < t <= now]
        if current_at is not None and now - timedelta(days=days) < current_at <= now:
            scores.append(current)
        rolling[str(days)] = add_scores(scores)
    last = max((t for t, s in sessions if s["sets"]), default=None)
    return {"model_version": MODEL_VERSION, "session": current, "window": window,
            "set_scores": [], "preview": current, "preview_set_scores": [], "preview_status": status,
            "status": status, "rolling_7": rolling["7"], "rolling_28": rolling["28"],
            "days_since_last": (now - last).days if last else None,
            "as_of": now.isoformat()}


def build_dashboard(entries: list[dict], *, now: datetime, days: int = 56) -> dict:
    """Recalculate saved history without writes; historical windows have no look-ahead.

    The display range never truncates the history used for rolling totals or a
    session's preceding baseline. days=0 includes all available saved history.
    Scores are computed once, shared by current totals and retrospective windows.
    """
    now = parse_time(now)
    if now is None:
        raise ValueError("now must include a timezone")
    groups = defaultdict(list)
    for entry in entries:
        start = parse_time(entry.get("workout_start_time"))
        if start is not None and start <= now:
            groups[(entry.get("workout_id") or "", start)].append(entry)
    scored = _score_chronologically(groups)[0]
    # Warm-up-only workouts are not movement exposures; invalid working sets remain visible.
    scored = [(key, sets, score) for key, sets, score in scored
              if score["sets"] or score["skipped_sets"] or score["unrated_sets"]]
    sessions = [(key[1], score) for key, _, score in scored]
    current = _summary_from_sessions(sessions, empty_score(), now, now)
    current["next_day_load"] = _next_day_load(sessions, current["session"], now, now)
    cutoff = now - timedelta(days=days) if days else None
    rows = []
    prior = []
    for key, sets, score in scored:
        start = key[1]
        if cutoff is None or start > cutoff:
            # Workouts with an identical timestamp do not establish precedence.
            earlier = [(t, s) for t, s in prior if t < start]
            summary = _summary_from_sessions(earlier, score, start, start)
            rows.append({"workout_id": key[0] or None, "title": sets[0].get("workout_title") or "Workout",
                         "start_time": start.isoformat(), "score": score,
                         "window": summary["window"], "status": summary["status"],
                         "rolling_7": summary["rolling_7"], "rolling_28": summary["rolling_28"]})
        prior.append((start, score))
    return {"model_version": MODEL_VERSION, "as_of": now.isoformat(), "days": days,
            "current": current, "sessions": rows, "available_sessions": len(scored),
            "first_recorded_at": scored[0][0][1].isoformat() if scored else None}
