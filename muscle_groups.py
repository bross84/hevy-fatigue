"""Muscle groups and the shared set-credit rule for recoverable volume (#191/#342).

The exercise mapping card's muscle split lives next to its pattern split in
`exercise_mappings.py` (host, SQLAlchemy). This module holds what every #191 sub-feature
needs from it: the 10 muscle groups, the set-credit rule that turns a split (or a
fallback to Hevy's own stored muscles) into credited working sets per muscle, and the
status ('set' / 'fallback' / 'unmapped') the mapping-card UI and the microcycle-setup
note both show.

Reading Hevy's stored primary/other muscles means reading rackbook (logging) storage
read-only, which host modules already do for Hevy-only workouts (see host_history.py)
and joint evidence (joint_baseline.py). Logging never imports this module or any other
host code; it learns the status through the provider host_history registers with
rackbook.host_reader at startup (training_integration.enable).
"""
from __future__ import annotations

from contextlib import closing
import json
import logging
import sqlite3

logger = logging.getLogger(__name__)

MUSCLE_GROUPS = (
    'Quads', 'Glutes', 'Hamstrings', 'Chest', 'Lats', 'Back',
    'Shoulders', 'Biceps', 'Triceps', 'Calves',
)

# Column suffix on exercise_mappings for each muscle group (pct_m_<suffix>).
MUSCLE_COLUMNS = {
    'Quads': 'pct_m_quads',
    'Glutes': 'pct_m_glutes',
    'Hamstrings': 'pct_m_hamstrings',
    'Chest': 'pct_m_chest',
    'Lats': 'pct_m_lats',
    'Back': 'pct_m_back',
    'Shoulders': 'pct_m_shoulders',
    'Biceps': 'pct_m_biceps',
    'Triceps': 'pct_m_triceps',
    'Calves': 'pct_m_calves',
}

# Hevy's own muscle vocabulary, mapped to the 10 groups (#342 Rules). Anything absent
# here (abdominals, forearms, adductors, abductors, neck, cardio, full_body, other) is
# ignored for recoverable volume.
HEVY_MUSCLE_MAP = {
    'quadriceps': 'Quads',
    'glutes': 'Glutes',
    'hamstrings': 'Hamstrings',
    'chest': 'Chest',
    'lats': 'Lats',
    'upper_back': 'Back',
    'lower_back': 'Back',
    'traps': 'Back',
    'shoulders': 'Shoulders',
    'biceps': 'Biceps',
    'triceps': 'Triceps',
    'calves': 'Calves',
}

LARGEST_SHARE_CREDIT = 1.0
MINOR_SHARE_CREDIT = 0.5
MINOR_SHARE_THRESHOLD = 0.10  # at or above this share: 1/2 set. Below it: nothing.
_EPS = 1e-9


def set_credit(split: dict) -> dict:
    """The set-credit rule (#342): the largest share (ties share it) gets 1 set; every
    other muscle at 10% or more gets 1/2; under 10% gets nothing. `split` maps muscle
    group name to its share (0..1). An empty or all-zero split credits nothing."""
    nonzero = {muscle: value for muscle, value in split.items() if value and value > 0}
    if not nonzero:
        return {}
    top = max(nonzero.values())
    credit = {}
    for muscle, value in nonzero.items():
        if value >= top - _EPS:
            credit[muscle] = LARGEST_SHARE_CREDIT
        elif value >= MINOR_SHARE_THRESHOLD - _EPS:
            credit[muscle] = MINOR_SHARE_CREDIT
    return credit


def fallback_credit(primary_muscle, other_muscles) -> dict:
    """Hevy's own stored muscles, direct-mapped (#342 fallback): primary -> 1, each other
    -> 1/2. Muscles outside the 10 groups are ignored. Credits nothing when neither the
    primary nor any other muscle maps to one of the 10 groups (an unmapped exercise)."""
    credit: dict = {}
    primary_group = HEVY_MUSCLE_MAP.get((primary_muscle or '').strip().lower())
    if primary_group:
        credit[primary_group] = LARGEST_SHARE_CREDIT
    for raw in other_muscles or []:
        group = HEVY_MUSCLE_MAP.get((raw or '').strip().lower())
        if group:
            credit[group] = max(credit.get(group, 0.0), MINOR_SHARE_CREDIT)
    return credit


def pcts_from_mapping(mapping) -> dict:
    """{'Quads': 0.8, ...} from an ExerciseMapping row's pct_m_* columns, zeros left out."""
    if mapping is None:
        return {}
    out = {}
    for muscle, column in MUSCLE_COLUMNS.items():
        value = getattr(mapping, column, None) or 0.0
        if value > 0:
            out[muscle] = value
    return out


def classify_split(pcts: dict, primary_muscle, other_muscles) -> str:
    """'set' when the mapping card has an explicit muscle split saved, 'fallback' when
    none is saved but Hevy's stored muscles cover it, else 'unmapped' (#342)."""
    if pcts and sum(pcts.values()) > 0.5:
        return 'set'
    if fallback_credit(primary_muscle, other_muscles):
        return 'fallback'
    return 'unmapped'


def hevy_muscle_lookup_by_title(titles) -> dict:
    """{'title lowercased': (primary_muscle, [other_muscles])} for these exercise titles,
    read from the logging app's exercise catalog (local_exercises, then the older
    hevy_exercise_cache for anything only cached there). Read-only; empty on any error
    or when logging storage is unavailable."""
    wanted = {(t or '').strip().lower() for t in titles if t and t.strip()}
    if not wanted:
        return {}
    out: dict = {}
    try:
        from rackbook.config import database_path
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            for title, primary, other_json in conn.execute(
                "SELECT title, primary_muscle, other_muscles FROM local_exercises WHERE primary_muscle IS NOT NULL"
            ):
                key = (title or '').strip().lower()
                if key in wanted and key not in out:
                    try:
                        others = json.loads(other_json) if other_json else []
                    except (TypeError, ValueError):
                        others = []
                    out[key] = (primary, others)
            missing = wanted - out.keys()
            if missing:
                for title, primary in conn.execute(
                    "SELECT title, primary_muscle FROM hevy_exercise_cache WHERE primary_muscle IS NOT NULL"
                ):
                    key = (title or '').strip().lower()
                    if key in missing and key not in out:
                        out[key] = (primary, [])
    except Exception:
        logger.error('Could not read Hevy muscle data from logging storage')
        return {}
    return out
