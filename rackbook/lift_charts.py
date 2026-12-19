"""
lift_charts.py — A chart of its own for squat, bench and deadlift (#188), and which chart each lift plans with.

The shared chart (`rpe_chart`, loaded from the CSV) stays the default for every movement. A main lift's own chart is the
straight line its rated sets from the last WINDOW_DAYS fit (the slope shown on the RPE Charts page, worked out by
rpe_observed): share of the max = 1 - slope x (reps to failure - 1), with reps to failure = reps + 10 - RPE. It covers
efforts from a true RPE 10 single up to the easiest effort those sets reached; beyond that the shared chart fills in.
It is ready once those sets pass the same data gate as the page's estimated cells, and it keeps updating as sets come in.
Once those sets also cover both sides of the knot (rpe_observed.KNOT, 4 reps to failure), the line bends there with a
slope of its own on each side (#189), and a tested max pins its own day's workout (tested_maxes).

A lift uses its own chart only after the user switches it once (a row in rpe_chart_choices); switching back removes
the row. Which movements belong to a lift comes from the Microcycles page assignments (rpe_assignments).

History: once switched, a lift's sets from WINDOW_DAYS before the switch onwards use its chart; older sets keep the
shared chart, and saved TMs are never rewritten.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

from .database import get_db
from . import rpe_assignments, rpe_observed, tested_maxes

Lift = Literal["squat", "bench", "deadlift"]
LIFTS: tuple[str, ...] = ("squat", "bench", "deadlift")
WINDOW_DAYS = 182
PctLookup = Callable[[float, int], "float | None"]

# The cells the page and the log page receive: RPE 4 to 10 in half steps, 1 to 30 reps (the shared CSV's range).
CELL_RPES = [10 - 0.5 * i for i in range(13)]
CELL_REPS = range(1, 31)


def ensure_schema(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS rpe_chart_choices (
        lift TEXT PRIMARY KEY CHECK(lift IN ('squat', 'bench', 'deadlift')),
        switched_at TEXT NOT NULL)""")


def _when(text: str | None) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


_FITS: dict[tuple, dict[str, Any]] = {}   # the same sets and tested maxes give the same chart: skip refitting them


def fit_lift(rows: list[dict[str, Any]], now: datetime, tested: list[dict[str, Any]] | tuple = ()) -> dict[str, Any]:
    """The lift's own chart from its rated sets in the last WINDOW_DAYS. Pure apart from a small cache."""
    cutoff = now - timedelta(days=WINDOW_DAYS)
    recent = [r for r in rows if (stamp := _when(r.get("workout_start"))) is not None and stamp >= cutoff]
    use = rpe_observed._usable(recent)
    anchors = rpe_observed.anchors_for(use, tested)
    key = (tuple((u["session"], u["weight"], u["k"], u["workout"]) for u in use), tuple(sorted(anchors.items())))
    if key in _FITS:
        return _FITS[key]
    ks = [u["k"] for u in use]
    gate = {"sets": len(use), "min_sets": rpe_observed.MIN_SETS,
            "workouts": len({u["workout"] for u in use}), "min_workouts": rpe_observed.MIN_WORKOUTS,
            "k_span": (max(ks) - min(ks)) if ks else 0.0, "min_k_span": rpe_observed.MIN_K_SPAN}
    workouts = rpe_observed._by_workout(use)
    fitted = rpe_observed._fit_slope(workouts, anchors)
    passed = (gate["sets"] >= gate["min_sets"] and gate["workouts"] >= gate["min_workouts"]
              and gate["k_span"] >= gate["min_k_span"])
    bend_gate = rpe_observed.bend_gate(use)
    bent = rpe_observed._fit_bend(workouts, anchors) if passed and fitted and bend_gate["passed"] else None
    result = {"ready": bool(passed and fitted), "slope": fitted[1] if fitted else None,
              "bend": {"knot": rpe_observed.KNOT, "low": bent[1], "high": bent[2]} if bent else None,
              "bend_gate": bend_gate, "tested_sessions": len(anchors),
              "max_k": max(ks) if ks else None, "gate": gate, "window_days": WINDOW_DAYS}
    if len(_FITS) > 32:
        _FITS.clear()
    _FITS[key] = result
    return result


def line_pct(fit: dict[str, Any], rpe: float, reps: int) -> float | None:
    """The lift chart's share of the max for reps at RPE, or None outside the efforts its sets cover."""
    if not fit.get("ready") or reps < 1:
        return None
    k = reps + 10 - float(rpe)
    if k < 1 or k > fit["max_k"]:
        return None
    bend = fit.get("bend")
    value = rpe_observed._share(k, bend["low"], bend["high"]) if bend else rpe_observed._share(k, fit["slope"])
    return round(value, 4) if value > 0 else None


class Charts:
    """Everything needed to pick the chart for a movement, read once per request."""

    def __init__(self, shared: dict[tuple[float, int], float], groups: dict[str, str | None],
                 choices: dict[str, str], lift_rows: Callable[[str], list[dict[str, Any]]], now: datetime,
                 tested: list[dict[str, Any]] | tuple = ()):
        self.shared, self.groups, self.choices, self.now, self.tested = shared, groups, choices, now, tested
        self._lift_rows, self._fits = lift_rows, {}

    def shared_pct(self, rpe: float, reps: int) -> float | None:
        return self.shared.get((float(rpe), int(reps)))

    def fit(self, lift: str) -> dict[str, Any]:
        if lift not in self._fits:
            self._fits[lift] = fit_lift(self._lift_rows(lift), self.now, self.tested)
        return self._fits[lift]

    def lift_of(self, template_id: str | None) -> str | None:
        group = self.groups.get(template_id or "")
        return group if group in LIFTS else None

    def uses_own(self, lift: str | None) -> bool:
        """A lift plans with its own chart once switched, as long as its last WINDOW_DAYS still pass the gate."""
        return bool(lift and lift in self.choices and self.fit(lift)["ready"])

    def chart_name(self, template_id: str | None) -> str:
        lift = self.lift_of(template_id)
        return lift if self.uses_own(lift) else "shared"

    def lift_pct(self, lift: str) -> PctLookup:
        fit = self.fit(lift)
        return lambda rpe, reps: line_pct(fit, rpe, reps) or self.shared_pct(rpe, reps)

    def named(self, name: str | None) -> PctLookup:
        """The lookup for a chart a saved workout names; falls back to the shared chart if that chart isn't ready."""
        if name in LIFTS and self.fit(name)["ready"]:
            return self.lift_pct(name)
        return self.shared_pct

    def lookup(self, template_id: str | None) -> PctLookup:
        """The chart a movement plans with today."""
        lift = self.lift_of(template_id)
        return self.lift_pct(lift) if self.uses_own(lift) else self.shared_pct

    def history_cutoff(self, template_id: str | None) -> datetime | None:
        """Sets from this moment on use the lift's chart; None when the movement uses the shared chart."""
        lift = self.lift_of(template_id)
        if not self.uses_own(lift):
            return None
        switched = _when(self.choices[lift]) or self.now
        return switched - timedelta(days=WINDOW_DAYS)

    def lift_view(self, lift: str) -> dict[str, Any]:
        fit = self.fit(lift)
        cells = [[rpe, reps, value] for rpe in CELL_RPES for reps in CELL_REPS
                 if (value := line_pct(fit, rpe, reps)) is not None]
        return {"lift": lift, "chosen": lift in self.choices, "ready": fit["ready"],
                "in_use": "lift" if self.uses_own(lift) else "shared",
                "switched_at": self.choices.get(lift), "slope": fit["slope"], "bend": fit["bend"],
                "bend_gate": fit["bend_gate"], "tested_sessions": fit["tested_sessions"], "max_k": fit["max_k"],
                "gate": fit["gate"], "window_days": WINDOW_DAYS, "rows": cells}


def load(now: datetime | None = None) -> Charts:
    now = now or datetime.now(timezone.utc)
    with closing(get_db()) as conn:
        shared = {(float(r["rpe"]), int(r["reps"])): float(r["percentage"])
                  for r in conn.execute("SELECT rpe, reps, percentage FROM rpe_chart")}
        choices = {r["lift"]: r["switched_at"] for r in conn.execute("SELECT lift, switched_at FROM rpe_chart_choices")}
        groups = {template: value["group"] for template, value in rpe_assignments.read(conn).items()}
        tested = tested_maxes.read(conn)
    cache: dict[str, list[dict[str, Any]]] = {}

    def lift_rows(lift: str) -> list[dict[str, Any]]:
        if not cache:
            from . import rpe_history  # imported here: rpe_history -> hevy_links -> workout_saves imports this module
            cache.update(rpe_history.chart_sets())
        return cache.get(lift, [])

    return Charts(shared, groups, choices, lift_rows, now, tested)


def choose(lift: str, use: Literal["lift", "shared"], now: datetime | None = None) -> dict[str, Any]:
    """Switch a lift to its own chart (only once it is ready) or back to the shared chart. Repeating a choice is a no-op."""
    if lift not in LIFTS:
        raise ValueError("Only squat, bench and deadlift have charts of their own.")
    now = now or datetime.now(timezone.utc)
    if use == "lift":
        charts = load(now)
        if not charts.fit(lift)["ready"]:
            raise ValueError(rpe_assignments.LABELS[lift] + " doesn't have enough rated sets in the last 6 months for a chart of its own yet.")
        with closing(get_db()) as conn, conn:
            conn.execute("INSERT INTO rpe_chart_choices (lift, switched_at) VALUES (?, ?) ON CONFLICT(lift) DO NOTHING",
                         (lift, now.isoformat()))
    else:
        with closing(get_db()) as conn, conn:
            conn.execute("DELETE FROM rpe_chart_choices WHERE lift = ?", (lift,))
    return load(now).lift_view(lift)
