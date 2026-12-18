"""
rpe_observed.py — The RPE table your own logged sets describe, one lift at a time. Nothing here uses the numbers of the
table in use; it only appears beside the result, for comparison.

How a set is read. A set of `reps` at `rpe` is as hard as a set to failure of k = reps + (10 - rpe) reps, so sets at
different RPEs and rep counts that share a k measure the same point of one curve: the share of your max you can lift
for k reps. A true RPE 10 single (k = 1) is 100% by definition.

The scale. Every workout has its own e1RM. A straight line in k (f(k) = 1 - slope * (k - 1)) is fitted to all the sets
to give each workout its e1RM, and then the curve is re-drawn through the sets themselves (their average share at each k,
kept non-increasing) and the e1RMs refitted to it, a few rounds. Every set counts, the TS included: no set is the
reference, so nothing is measured against a number that came from the table.

The bend (#189). Once there are enough sets on both sides of KNOT (4 reps to failure, such as 4 @10, 3 @9 or 2 @8), the
line may bend there: one slope from the RPE 10 single to the knot, another beyond it. The sets decide both slopes;
nothing forces the top to be steeper. Without that data it stays one straight line.

Tested maxes (#189). A dated real 1RM for a movement pins that movement's e1RM for that day's workout only, instead of
working it out from the RPE ratings. It never touches other workouts. A tested max on a day with no logged sets of that
movement changes nothing.

The cells. A cell is the average share of the sets logged at that exact RPE and reps, with the count. Once a lift has
enough data (the gate: sets, workouts and spread of effort) the cells you haven't hit are estimated by interpolating
that curve between the points your sets measured, and marked as estimates; beyond the hardest or easiest effort your sets
reach they stay empty. Pure: no DB access.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Callable

from .exercise_state import LB_PER_KG
from .local_day import local_day_text

PctLookup = Callable[[float, int], "float | None"]
SKIPPED_TYPES = ("warmup", "dropset")

# Enough data to estimate the cells you haven't hit: all three must hold, per lift.
MIN_SETS = 15
MIN_WORKOUTS = 3
MIN_K_SPAN = 4.0   # the hardest and easiest efforts logged are at least this many reps apart

MIN_SLOPE, MAX_SLOPE, SLOPE_STEP = 0.005, 0.08, 0.0001

# The bend: where it sits (reps to failure) and the sets it needs on each side, at or below the knot and above it.
KNOT = 4.0
BEND_MIN_SETS = 5
BEND_MIN_WORKOUTS = 2
COARSE_STEP = 0.002
EST_RPES = [10 - 0.5 * i for i in range(11)]   # 10 down to 5
EST_REPS = list(range(1, 13))


def _k(reps: int, rpe: float) -> float:
    return reps + 10 - rpe


def _usable(sets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The sets that can say anything: not warm-ups or drop sets, with a weight, reps and an RPE."""
    out = []
    for s in sets:
        if s["set_type"] in SKIPPED_TYPES or not s["weight_kg"] or not s["reps"] or s["rpe"] is None:
            continue
        out.append({
            "start": s["workout_start"], "weight": float(s["weight_kg"]), "reps": int(s["reps"]),
            "rpe": float(s["rpe"]), "k": _k(int(s["reps"]), float(s["rpe"])), "ts": bool(s["is_ts"]),
            "workout": s.get("hevy_workout_id") or s["workout_start"],
            "session": (s.get("hevy_workout_id") or s["workout_start"], s.get("exercise_template_id", "")),
            "exercise_title": s.get("exercise_title"),
        })
    return out


def _by_workout(use: list[dict[str, Any]]) -> dict[tuple[str, str], list[tuple[float, float]]]:
    out: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for u in use:
        out[u["session"]].append((u["weight"], u["k"]))
    return out


def _share(k: float, slope: float, high: float | None = None) -> float:
    """The share of the max you can lift for k reps to failure: one straight line, or bent at KNOT when high is given."""
    if high is None or k <= KNOT:
        return 1 - slope * (k - 1)
    return 1 - slope * (KNOT - 1) - high * (k - KNOT)


def _solve(slope: float, pts: list[tuple[float, float]], anchor: float | None = None, high: float | None = None):
    """(log of the workout's e1RM, squared misses) along the line at this slope, or None if it goes non-positive.
    anchor: a tested max (kg) for this workout, which fixes its e1RM instead of fitting it."""
    logs = []
    for weight, k in pts:
        f = _share(k, slope, high)
        if f <= 0.05:
            return None
        logs.append(math.log(weight / f))
    mean = math.log(anchor) if anchor else sum(logs) / len(logs)
    return mean, sum((x - mean) ** 2 for x in logs)


def _informative(workouts, anchors):
    """Workouts that say anything about the shape: sets at two or more different k, or a tested max that day."""
    return {key: pts for key, pts in workouts.items() if len({k for _, k in pts}) > 1 or key in anchors}


def _total(informative, anchors, slope: float, high: float | None = None) -> float:
    total = 0.0
    for key, pts in informative.items():
        solved = _solve(slope, pts, anchors.get(key), high)
        if solved is None:
            return math.inf
        total += solved[1]
    return total


def _fit_slope(workouts: dict[tuple[str, str], list[tuple[float, float]]], anchors: dict | None = None):
    """(sum of squared misses, slope, number of sets fitted, number of workouts that pin it), or None.
    Only workouts with sets at two or more different k (or a tested max) say anything about the slope."""
    anchors = anchors or {}
    informative = _informative(workouts, anchors)
    if not informative:
        return None
    best = None
    for i in range(int(round((MAX_SLOPE - MIN_SLOPE) / SLOPE_STEP)) + 1):
        slope = MIN_SLOPE + i * SLOPE_STEP
        total = _total(informative, anchors, slope)
        if best is None or total < best[0]:
            best = (total, slope)
    if best is None or math.isinf(best[0]):
        return None
    return best[0], best[1], sum(len(p) for p in informative.values()), len(informative)


def bend_gate(use: list[dict[str, Any]]) -> dict[str, Any]:
    """Enough sets on both sides of the knot to fit two slopes: at or below it, and beyond it."""
    low = [u for u in use if u["k"] <= KNOT]
    high = [u for u in use if u["k"] > KNOT]
    gate = {"knot": KNOT, "min_sets": BEND_MIN_SETS, "min_workouts": BEND_MIN_WORKOUTS,
            "low_sets": len(low), "low_workouts": len({u["workout"] for u in low}),
            "high_sets": len(high), "high_workouts": len({u["workout"] for u in high})}
    gate["passed"] = (gate["low_sets"] >= BEND_MIN_SETS and gate["high_sets"] >= BEND_MIN_SETS
                      and gate["low_workouts"] >= BEND_MIN_WORKOUTS and gate["high_workouts"] >= BEND_MIN_WORKOUTS)
    return gate


def _fit_bend(workouts: dict[tuple[str, str], list[tuple[float, float]]], anchors: dict | None = None):
    """(sum of squared misses, slope up to the knot, slope beyond it), or None. A coarse grid, then a fine one around
    its best point. Both slopes are free, so a flatter top fits as readily as a steeper one."""
    anchors = anchors or {}
    informative = _informative(workouts, anchors)
    if not informative:
        return None

    def grid(lo_a, hi_a, lo_b, hi_b, step):
        best = None
        na, nb = int(round((hi_a - lo_a) / step)), int(round((hi_b - lo_b) / step))
        for i in range(na + 1):
            a = lo_a + i * step
            for j in range(nb + 1):
                b = lo_b + j * step
                total = _total(informative, anchors, a, b)
                if best is None or total < best[0]:
                    best = (total, a, b)
        return best

    coarse = grid(MIN_SLOPE, MAX_SLOPE, MIN_SLOPE, MAX_SLOPE, COARSE_STEP)
    if coarse is None or math.isinf(coarse[0]):
        return None
    _, a0, b0 = coarse
    fine = grid(max(MIN_SLOPE, a0 - COARSE_STEP), min(MAX_SLOPE, a0 + COARSE_STEP),
                max(MIN_SLOPE, b0 - COARSE_STEP), min(MAX_SLOPE, b0 + COARSE_STEP), SLOPE_STEP)
    best = fine if fine and fine[0] <= coarse[0] else coarse
    return best[0], round(best[1], 4), round(best[2], 4)


def anchors_for(use: list[dict[str, Any]], tested: list[dict[str, Any]] | tuple = ()) -> dict[tuple[str, str], float]:
    """Each workout's tested max (kg), matched by movement and local training day. Only workouts with logged sets."""
    by_day = {(t["exercise_template_id"], str(t["tested_on"])): float(t["weight_kg"]) for t in tested}
    out = {}
    for u in use:
        weight = by_day.get((u["session"][1], local_day_text(u["start"])))
        if weight:
            out[u["session"]] = weight
    return out


def _non_increasing(points: list[tuple[float, float, int]]) -> list[tuple[float, float]]:
    """Pool adjacent points that go the wrong way (a higher k with a higher share) so the curve never rises."""
    blocks: list[list[float]] = []   # [mean, weight, first index, count]
    for i, (_, share, n) in enumerate(points):
        blocks.append([share, float(n), i, 1])
        while len(blocks) > 1 and blocks[-2][0] < blocks[-1][0]:
            b = blocks.pop()
            a = blocks[-1]
            total = a[1] + b[1]
            a[0] = (a[0] * a[1] + b[0] * b[1]) / total
            a[1] = total
            a[3] += b[3]
    out = []
    for mean, _, first, count in blocks:
        for j in range(int(first), int(first) + int(count)):
            out.append((points[j][0], mean))
    return out


def _interp(curve: list[tuple[float, float]], k: float) -> float | None:
    if k < curve[0][0] or k > curve[-1][0]:
        return None
    for (k0, v0), (k1, v1) in zip(curve, curve[1:]):
        if k0 <= k <= k1:
            return v0 if k1 == k0 else v0 + (v1 - v0) * (k - k0) / (k1 - k0)
    return curve[-1][1]


def _refine(workouts: dict[tuple[str, str], list[tuple[float, float]]], slope: float, rounds: int = 60,
            anchors: dict | None = None):
    """Each workout's e1RM (kg) and the curve [(k, share)] drawn through the sets, pinned at (1, 100%).
    A workout with a tested max keeps it as its e1RM; with any tested max the overall scale is theirs."""
    anchors = anchors or {}
    e1rm = {}
    for start, pts in workouts.items():
        solved = _solve(slope, pts, anchors.get(start))
        e1rm[start] = math.exp(solved[0]) if solved else max(w for w, _ in pts)
    anchor_logs = sum(math.log(v) for v in e1rm.values())
    curve: list[tuple[float, float]] = []
    for _ in range(rounds):
        pooled: dict[float, list[float]] = defaultdict(list)
        for start, pts in workouts.items():
            for weight, k in pts:
                pooled[k].append(weight / e1rm[start])
        points = [(k, sum(v) / len(v), len(v)) for k, v in sorted(pooled.items())]
        smooth = _non_increasing(points)
        curve = smooth if smooth and smooth[0][0] == 1.0 else [(1.0, 1.0)] + smooth
        updated = {}
        for start, pts in workouts.items():
            updated[start] = anchors.get(start) or math.exp(sum(math.log(w / _interp(curve, k)) for w, k in pts) / len(pts))
        if not anchors:
            # the overall scale is not something the sets can pin; keep it where the straight-line fit put it
            shift = math.exp((anchor_logs - sum(math.log(v) for v in updated.values())) / len(updated))
            updated = {s: v * shift for s, v in updated.items()}
        change = max(abs(updated[s] - e1rm[s]) / e1rm[s] for s in e1rm)
        e1rm = updated
        if change < 1e-9:
            break
    return e1rm, curve


def build_observed(sets: list[dict[str, Any]], ts_history: list[dict[str, Any]], chart: PctLookup,
                   tested: list[dict[str, Any]] | tuple = ()) -> dict[str, Any]:
    """
    sets: logged_sets rows for one lift (weight_kg, reps, rpe, set_type, is_ts, workout_start).
    ts_history is unused here (kept so callers pass the same arguments as fit_curve).
    chart: the RPE table in use, rpe/reps -> fraction of e1RM or None, only to sit beside each value.
    tested: tested maxes (exercise_template_id, tested_on, weight_kg) that pin their own day's workout.
    Returns the observed cells, the data gate, and (once the gate is passed) the estimated cells.
    """
    use = _usable(sets)
    workouts = _by_workout(use)
    ks = [u["k"] for u in use]
    gate = {
        "passed": False,
        "sets": len(use), "min_sets": MIN_SETS,
        "workouts": len({u["workout"] for u in use}), "min_workouts": MIN_WORKOUTS,
        "k_span": (max(ks) - min(ks)) if ks else 0.0, "min_k_span": MIN_K_SPAN,
    }
    anchors = anchors_for(use, tested)
    fitted = _fit_slope(workouts, anchors)
    result: dict[str, Any] = {"sets_used": 0, "ts_sets": 0, "cells": [], "estimated": [], "gate": gate}
    if fitted is None:
        return result
    e1rm, curve = _refine(workouts, fitted[1], anchors=anchors)

    buckets: dict[tuple[float, int], list[float]] = defaultdict(list)
    ts_count: dict[tuple[float, int], int] = defaultdict(int)
    for u in use:
        key = (u["rpe"], u["reps"])
        buckets[key].append(u["weight"] / e1rm[u["session"]])
        ts_count[key] += 1 if u["ts"] else 0
    result["sets_used"] = len(use)
    result["ts_sets"] = sum(ts_count.values())
    result["cells"] = [
        {"rpe": rpe, "reps": reps, "n": len(v), "ts": ts_count[(rpe, reps)], "observed": sum(v) / len(v), "chart": chart(rpe, reps)}
        for (rpe, reps), v in sorted(buckets.items(), key=lambda kv: (-kv[0][0], kv[0][1]))
    ]

    gate["passed"] = len(use) >= MIN_SETS and gate["workouts"] >= MIN_WORKOUTS and gate["k_span"] >= MIN_K_SPAN
    if gate["passed"]:
        for rpe in EST_RPES:
            for reps in EST_REPS:
                if (rpe, reps) in buckets:
                    continue
                value = _interp(curve, _k(reps, rpe))
                if value is not None:
                    result["estimated"].append({"rpe": rpe, "reps": reps, "estimated": value, "chart": chart(rpe, reps)})
    return result


def fit_curve(sets: list[dict[str, Any]], ts_history: list[dict[str, Any]], chart: PctLookup,
              tested: list[dict[str, Any]] | tuple = ()) -> dict[str, Any] | None:
    """
    The straight-line slope (fraction of the max lost per extra rep to failure) and each workout's e1RM that best fit the
    sets, or None when no workout has sets at two different k (or a tested max). Once both sides of the knot have enough
    sets, the bend's two slopes too, and the e1RMs follow the bent line. Alongside, the table in use's slope and the e1RM
    the TS gave.
    """
    use = _usable(sets)
    workouts = _by_workout(use)
    anchors = anchors_for(use, tested)
    fitted = _fit_slope(workouts, anchors)
    if fitted is None:
        return None
    sse, slope, fitted_sets, informative = fitted
    gate = bend_gate(use)
    bent = _fit_bend(workouts, anchors) if gate["passed"] else None
    low, high = (bent[1], bent[2]) if bent else (slope, None)
    if bent:
        sse = bent[0]
    ts_marks = sorted(ts_history, key=lambda t: t["set_at"])
    sessions = []
    metadata = {u["session"]: u for u in use}
    for session in sorted(workouts, key=lambda key: (metadata[key]["start"], key)):
        start = metadata[session]["start"]
        solved = _solve(low, workouts[session], anchors.get(session), high)
        if solved is None:
            continue
        table = None
        for t in ts_marks:
            if t["set_at"] > start:
                break
            table = t
        sessions.append({
            "workout_start": start,
            "exercise_title": metadata[session]["exercise_title"],
            "e1rm_lb": math.exp(solved[0]) * LB_PER_KG,
            "table_e1rm_lb": table["e1rm_lb"] if table else None,
            "sets": len(workouts[session]),
            "tested": session in anchors,
        })
    two, ten = chart(10.0, 2), chart(10.0, 10)
    return {
        "slope": slope,
        "table_slope": (two - ten) / 8 if two is not None and ten is not None else None,
        "rms_error": math.sqrt(sse / fitted_sets),
        "informative_sessions": informative,
        "sets_fitted": fitted_sets,
        "sessions": sessions,
        "bend": {"knot": KNOT, "low": low, "high": high} if bent else None,
        "bend_gate": gate,
        "tested_sessions": len(anchors),
    }
