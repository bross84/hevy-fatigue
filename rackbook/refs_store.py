"""
refs_store.py — Per-movement settings for the log page, kept in SQLite.

Keyed by the Hevy exercise template id so the same choices follow the movement into every workout:
  basis   'e1rm' or 'tm': which number weights are planned from
  auto_weights whether either basis is selected; False leaves both unselected
  ls      whether the last set's e1RM (LSe1RM) feeds the next set's weight
  tm_pct  the TM as a fraction of the e1RM (default 0.95)
  step_kg the plate step planned weights are rounded to (default 2.5 kg; a light lift like a pull-up wants 0.5)
  rest_sec the rest timer for this movement, in seconds (0 = off); None means use the page's default rest
  weight_unit 'kg' or 'lb'; None follows the page's default unit
  plate_loader 'on' or 'off': whether this movement shows the plate loader; None follows the movement's name
The e1RM and TM themselves are not stored: they are worked out from the movement's last session in Hevy.
(The table also holds older e1rm_lb / tm_lb / auto columns from an earlier version; they are unused.)
"""
from __future__ import annotations

from typing import Any

from .database import get_db

DEFAULT_TM_PCT = 0.95
DEFAULT_STEP_KG = 2.5
DEFAULT_STEP_LB = 5.0
DEFAULT_BAR_KG = 20.0
DEFAULT_CHAIN_KG = 0.0

_COLUMNS = "exercise_template_id, basis, auto_weights, ls, tm_pct, step_kg, step_lb, bar_kg, chain_kg, rest_sec, weight_unit, plate_loader"


def _row_to_ref(row) -> dict[str, Any]:
    return {
        "exercise_template_id": row["exercise_template_id"],
        "basis": row["basis"],
        "auto_weights": bool(row["auto_weights"]),
        "ls": bool(row["ls"]),
        "tm_pct": row["tm_pct"],
        "step_kg": row["step_kg"],
        "step_lb": row["step_lb"],
        "bar_kg": row["bar_kg"],
        "chain_kg": row["chain_kg"],
        "rest_sec": row["rest_sec"],
        "weight_unit": row["weight_unit"],
        "plate_loader": row["plate_loader"],
    }


def list_refs() -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM exercise_refs ORDER BY exercise_template_id").fetchall()
    return [_row_to_ref(r) for r in rows]


def save_ref(
    exercise_template_id: str, basis: str, ls: bool, tm_pct: float,
    step_kg: float = DEFAULT_STEP_KG, step_lb: float = DEFAULT_STEP_LB,
    bar_kg: float = DEFAULT_BAR_KG, chain_kg: float = DEFAULT_CHAIN_KG, rest_sec: int | None = None,
    weight_unit: str | None = None,
    auto_weights: bool = True,
    plate_loader: str | None = None,
) -> dict[str, Any]:
    if plate_loader not in (None, "on", "off"):
        raise ValueError("plate_loader must be 'on', 'off' or None")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO exercise_refs (exercise_template_id, basis, ls, tm_pct, step_kg, step_lb, bar_kg, chain_kg, rest_sec, weight_unit, auto_weights, plate_loader)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(exercise_template_id) DO UPDATE SET
                basis = excluded.basis,
                auto_weights = excluded.auto_weights,
                ls = excluded.ls,
                tm_pct = excluded.tm_pct,
                step_kg = excluded.step_kg,
                step_lb = excluded.step_lb,
                bar_kg = excluded.bar_kg,
                chain_kg = excluded.chain_kg,
                rest_sec = excluded.rest_sec,
                weight_unit = excluded.weight_unit,
                plate_loader = excluded.plate_loader,
                updated_at = CURRENT_TIMESTAMP
            """,
            (exercise_template_id, basis, 1 if ls else 0, tm_pct, step_kg, step_lb, bar_kg, chain_kg, rest_sec, weight_unit, int(auto_weights), plate_loader),
        )
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM exercise_refs WHERE exercise_template_id = ?", (exercise_template_id,)
        ).fetchone()
    return _row_to_ref(row)
