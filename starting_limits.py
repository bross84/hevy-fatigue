"""Starting limits (#361): a weekly hard-set limit per muscle that the athlete gives before training shows one.

Either typed in ("entered") or suggested by a few questions and accepted ("answers"). A starting limit
never changes a muscle's status, live session advice or the learned MRV range, and a learned range
replaces it. The suggestion rules live in static/starting-limits.js; this module validates and stores.

Host-only: one JSON value in app_settings. It never writes logging storage, and logging never imports it.
Limits are stored per week, as given, and converted to the microcycle when read.
"""
from datetime import datetime, timedelta, timezone
import json
import logging
import math

import muscle_groups
import recoverable_volume
from database import AppSetting
from rackbook import local_day

SETTING_KEY = 'starting_limits_v1'
MAX_SETS = 60
MIN_SPAN_DAYS = 14
AREAS = {'lower': ('Quads', 'Glutes', 'Hamstrings', 'Calves'),
         'upper': ('Chest', 'Lats', 'Back', 'Shoulders', 'Biceps', 'Triceps')}


class StartingLimitError(ValueError):
    """A save the athlete can correct; the message is safe to show."""


def _row(db):
    return db.query(AppSetting).filter(AppSetting.key == SETTING_KEY).first()


def load(db):
    """The stored value, or None when there is none or it can't be read."""
    row = _row(db)
    try:
        data = json.loads(row.value) if row and row.value else None
        if data is None or data['source'] not in ('entered', 'answers', 'dismissed'):
            return None
        limits = {m: dict(low=float(data['limits'][m]['low']), high=float(data['limits'][m]['high']))
                  for m in muscle_groups.MUSCLE_GROUPS if m in data['limits']}
        return dict(source=data['source'], days_per_week=data['days_per_week'], limits=limits,
                    answers=data['answers'], saved_at=data['saved_at'])
    except (ValueError, TypeError, KeyError):
        return None


def _checked_limits(limits):
    unknown = sorted(str(m) for m in limits if m not in muscle_groups.MUSCLE_GROUPS)
    if unknown:
        raise StartingLimitError('Unknown muscle: ' + ', '.join(unknown))
    if not limits:
        raise StartingLimitError('Fill in at least one muscle first.')
    out = {}
    for muscle in muscle_groups.MUSCLE_GROUPS:
        if muscle not in limits:
            continue
        low, high = limits[muscle]['low'], limits[muscle]['high']
        if not (0 < low <= MAX_SETS and 0 < high <= MAX_SETS):
            raise StartingLimitError(f'{muscle}: use a number above 0 and up to {MAX_SETS}.')
        if low > high:
            raise StartingLimitError(f'{muscle}: the lowest number is above the highest.')
        if low * 2 % 1 or high * 2 % 1:
            raise StartingLimitError(f'{muscle}: use whole or half sets.')
        out[muscle] = dict(low=low, high=high)
    return out


def save(db, data):
    """Validate and store `data` (source, days_per_week, limits, answers); returns what is stored."""
    source = data.get('source')
    limits, days, answers = {}, None, None
    if source in ('entered', 'answers'):
        limits = _checked_limits(data.get('limits') or {})
    elif source != 'dismissed':
        raise StartingLimitError('Unknown kind of starting limit.')
    if source == 'entered':
        days = data.get('days_per_week')
        if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 7:
            raise StartingLimitError('Choose how many days a week you train, from 1 to 7.')
    elif source == 'answers':
        answers = data.get('answers')
        if any(m not in muscle_groups.MUSCLE_GROUPS for m in (answers or {}).get('slow') or []):
            raise StartingLimitError('Unknown muscle in your answers.')
        days = recent_summary(db)['days_per_week']
    value = json.dumps(dict(source=source, days_per_week=days, limits=limits, answers=answers,
                            saved_at=datetime.now(timezone.utc).isoformat()), separators=(',', ':'))
    row = _row(db)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=SETTING_KEY, value=value))
    db.commit()
    return load(db)


def clear(db):
    """Back to never having answered."""
    row = _row(db)
    if row:
        db.delete(row)
        db.commit()


def recent_summary(db, *, cutoff=None):
    """dict(days_per_week, sets={'lower', 'upper'}) from recent training; None where the log can't say.

    `sets` counts the last 7 local days' sets at RPE 7 or higher, once per area when a main muscle is in it."""
    cutoff = cutoff or datetime.now(timezone.utc)
    today = local_day.local_day(cutoff)
    trained, _credit_for = recoverable_volume.recent_training(db, cutoff=cutoff)
    dates = sorted({local_day.local_day(s['date']) for s in trained})
    days_per_week = None
    if len(dates) >= 2:
        span = (today - dates[0]).days + 1
        if span >= MIN_SPAN_DAYS:
            days_per_week = min(7, max(1, math.floor(len(dates) / span * 7 + 0.5)))

    hard, working, blank = (dict.fromkeys(AREAS, 0) for _ in range(3))
    for session in trained:
        if local_day.local_day(session['date']) <= today - timedelta(days=7):
            continue
        for s, credit in session['working']:
            has_rpe = s['actual_rpe'] is not None and s.get('rpe_source') != 'copied_target'
            for area, muscles in AREAS.items():
                if not any(credit.get(m, 0) >= muscle_groups.LARGEST_SHARE_CREDIT for m in muscles):
                    continue
                working[area] += 1
                blank[area] += not has_rpe
                hard[area] += has_rpe and s['actual_rpe'] >= recoverable_volume.HARD_SET_RPE
    return dict(days_per_week=days_per_week,
                sets={a: hard[a] if hard[a] and blank[a] * 2 <= working[a] else None for a in AREAS})


def per_microcycle(saved, muscle, size):
    """The muscle's saved weekly limit in hard sets for a microcycle of `size` days, to the nearest
    half set: dict(low, high, source), or None. With no training days a week the number is kept. Pure."""
    if not size or not saved or saved['source'] == 'dismissed' or muscle not in saved['limits']:
        return None
    factor = size / saved['days_per_week'] if saved['days_per_week'] else 1
    limit = saved['limits'][muscle]
    return dict(low=math.floor(limit['low'] * factor * 2 + 0.5) / 2,
                high=math.floor(limit['high'] * factor * 2 + 0.5) / 2, source=saved['source'])


def attach_rows(rows, saved, size):
    """`recoverable_volume.card_rows` output with `starting_limit` on each row that has no learned
    range and was counted from RPEs, the only count a starting limit compares with. Pure."""
    out = []
    for row in rows:
        limit = (per_microcycle(saved, row['muscle'], size)
                 if not row['range'] and row['method'] == 'rpe_7_plus' else None)
        out.append(dict(row, starting_limit=limit) if limit else row)
    return out


def attach_card(db, card):
    """The dashboard card with the saved value as `starting` and each row's starting limit; the card
    as it was when anything fails."""
    try:
        saved = load(db)
        return dict(card, starting=saved,
                    rows=attach_rows(card['rows'], saved, recoverable_volume.window_size()[0]))
    except Exception:
        logging.getLogger(__name__).error('Could not add starting limits to recoverable volume')
        return card
