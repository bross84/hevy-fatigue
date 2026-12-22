"""Recoverable volume for the AI coach (#341): a per-muscle picture and the rules for acting on it.

Read-only: it never writes, never contacts Hevy and never raises to its caller. Built on
recoverable_volume.py (#337/#338/#340), it shares that module's statuses and dashboard-card
rows rather than running a second calculation, and reuses rackbook.session_advice's sign
labels and BREAK_REST_DAYS. Logging never imports this module.
"""
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
import json
import logging
import sqlite3

import coaching_stress
import muscle_groups
import recoverable_volume
from rackbook import local_day, session_advice
from rackbook.config import database_path

VERSION = 'coach-volume-v1'
MAX_SIGNS_PER_DAY = 4


def day_start(day):
    """Local midnight for `day`, as an aware UTC datetime."""
    z = local_day.zone()
    start = datetime.combine(day, time(), tzinfo=z) if z else datetime.combine(day, time()).astimezone()
    return start.astimezone(timezone.utc)


def _plan_days(plan):
    """Every planned session in `plan`, flattened across weeks, in order."""
    return [s for week in (plan or {}).get('weeks', []) for s in week.get('sessions', [])]


def compact_rows(rows):
    """`recoverable_volume.card_rows` output with each day's signs turned into short text.

    Pure. Repeats are removed and at most MAX_SIGNS_PER_DAY texts are kept per day."""
    out = []
    for row in rows:
        signs = []
        for entry in row['signs']:
            texts = []
            for sign in entry['signs']:
                label = session_advice._sign_label(sign)
                if label not in texts:
                    texts.append(label)
            signs.append(dict(date=entry['date'], signs=texts[:MAX_SIGNS_PER_DAY]))
        out.append(dict(muscle=row['muscle'], hard_sets=row['hard_sets'], method=row['method'],
                         status=row['status'], signs=signs, range=row['range']))
    return out


def _unavailable(basis):
    return dict(version=VERSION, provisional=True, basis=basis, status='unavailable', muscles=[])


def current(db, *, cutoff=None, basis='now'):
    """The coach's picture of recoverable volume right now (or as of `cutoff`), from the same
    numbers as the dashboard's Recoverable volume card."""
    try:
        card = recoverable_volume.recoverable_volume_card(db, cutoff=cutoff)
        return dict(version=VERSION, provisional=True, basis=basis, as_of=card['cutoff'], status=card['status'],
                    session_count=card['session_count'], break_days=card['break_days'],
                    muscles=compact_rows(card['rows']))
    except Exception:
        logging.getLogger(__name__).error('Could not read recoverable volume for the coach')
        return _unavailable(basis)


def cut_candidates(muscles, plan, credit_for):
    """Lifts the coach may propose fewer sets for (#341): for each muscle past its limit,
    the planned lifts whose main muscle (full credit; ties included) it is and that plan more
    than one working set. Pure. A muscle with no such lift is left out."""
    days = _plan_days(plan)
    out = []
    for row in muscles:
        if row['status'] != 'past_limit':
            continue
        lifts = []
        for day_number, session in enumerate(days, 1):
            for exercise in session.get('exercises', []):
                credit = credit_for(exercise.get('title'))
                if not credit or credit.get(row['muscle'], 0) < muscle_groups.LARGEST_SHARE_CREDIT:
                    continue
                sets = [s for s in exercise.get('sets', []) if s.get('type') != 'warmup']
                if len(sets) <= 1:
                    continue
                lifts.append(dict(day=day_number, exercise_template_id=exercise.get('exercise_template_id'),
                                   title=exercise.get('title'), planned_sets=len(sets),
                                   has_top_set=any(s.get('ts') for s in sets)))
        if lifts:
            out.append(dict(muscle=row['muscle'], lifts=lifts))
    return out


def accepted_extras(workout_ids):
    """Accepted-and-done optional-set advice (#341) for these Hevy workout ids: read-only,
    parameterized. [dict(workout_id, exercise_template_id, done_sets)]."""
    workout_ids = [w for w in workout_ids if w]
    if not workout_ids:
        return []
    placeholders = ','.join('?' for _ in workout_ids)
    query = (f'SELECT o.hevy_workout_id, a.exercise_template_id, a.snapshot, o.outcome '
             f'FROM advisory_outcomes o JOIN session_advisories a ON a.id = o.recommendation_id '
             f'WHERE o.hevy_workout_id IN ({placeholders})')
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, workout_ids).fetchall()
    except (sqlite3.Error, OSError):
        return []
    out = []
    for row in rows:
        snapshot = json.loads(row['snapshot'])
        if snapshot.get('action') != 'optional_set':
            continue
        outcome = json.loads(row['outcome'])
        decision = outcome.get('decision') or {}
        if decision.get('action') != 'accept':
            continue
        actual = outcome.get('actual') or {}
        intended = outcome.get('intended') or {}
        done_sets, intended_sets = actual.get('working_sets'), intended.get('working_sets')
        if done_sets is None or intended_sets is None or done_sets < intended_sets:
            continue
        out.append(dict(workout_id=row['hevy_workout_id'], exercise_template_id=row['exercise_template_id'],
                         done_sets=done_sets))
    return out


def _fine_through(muscle, index, results):
    """Whether `muscle` is recovering_fine in every replay result from `index` on."""
    return all(r['muscles'][muscle]['status'] == 'recovering_fine' for r in results[index:])


def proven_extras(accepted, trained, plan, credit_for, results):
    """Extra sets proven worth writing into the plan (#341): accepted, done, and every muscle
    the lift credits stayed Recovering fine through the rest of the microcycle. Pure.
    `trained` is the microcycle's trained completions oldest first, and `results` is the
    `recoverable_volume.recoverable_volume_replay` result for each of them, in the same order."""
    days = _plan_days(plan)
    by_workout = {t['hevy_workout_id']: (i, t) for i, t in enumerate(trained) if t.get('hevy_workout_id')}
    out = []
    for extra in accepted:
        found = by_workout.get(extra['workout_id'])
        if found is None:
            continue
        index, completion = found
        day_number = next((i for i, s in enumerate(days, 1) if s.get('id') == completion.get('session_id')), None)
        if day_number is None:
            continue
        matches = [e for e in days[day_number - 1].get('exercises', [])
                   if e.get('exercise_template_id') == extra['exercise_template_id']]
        if len(matches) != 1:
            continue
        exercise = matches[0]
        credit = credit_for(exercise.get('title'))
        if not credit:
            continue
        sets = [s for s in exercise.get('sets', []) if s.get('type') != 'warmup']
        planned_sets = len(sets)
        if planned_sets >= extra['done_sets']:
            continue
        muscles = sorted(m for m, v in credit.items() if v)
        if not muscles or not all(_fine_through(m, index, results) for m in muscles):
            continue
        out.append(dict(day=day_number, exercise_template_id=exercise.get('exercise_template_id'),
                         title=exercise.get('title'), planned_sets=planned_sets, proposed_sets=planned_sets + 1,
                         done_on=completion.get('workout_start'), muscles=muscles))
    return out


def finished(db, context, *, now=None):
    """The coach's picture of recoverable volume at the end of a finished microcycle (#341).
    `context` is `weekly_coaching.week_context`'s result."""
    now = now or datetime.now(timezone.utc)
    basis = 'finished_microcycle'
    try:
        trained = sorted((c for c in context['completions'] if c.get('hevy_workout_id')),
                          key=lambda c: coaching_stress.utc_start(c['workout_start']))
        if not trained:
            return dict(version=VERSION, provisional=True, basis=basis, status='no_trained_sessions',
                        muscles=[], cut_candidates=[], proven_extra_sets=[])
        plan = context['plan']
        size = len(_plan_days(plan))
        cuts = [coaching_stress.utc_start(c['workout_start']) + timedelta(seconds=1) for c in trained]
        results = recoverable_volume.recoverable_volume_replay(db, [*cuts, now], size=size)
        end = results[-2]
        rest = results[-1]['rest_days_before_cutoff']
        mrv = recoverable_volume.recoverable_volume_mrv(db, cutoff=cuts[-1], size=size)
        muscles = compact_rows(recoverable_volume.card_rows(end, mrv))
        titles = sorted({e.get('title') for s in _plan_days(plan) for e in s.get('exercises', [])})
        credit_for = recoverable_volume.credit_lookup(db, titles)
        break_since_finish_days = rest if rest is not None and rest >= recoverable_volume.BREAK_REST_DAYS else None
        candidates = [] if break_since_finish_days is not None else cut_candidates(muscles, plan, credit_for)
        accepted = accepted_extras([t['hevy_workout_id'] for t in trained])
        extras = proven_extras(accepted, trained, plan, credit_for, results[:-1])
        window = end['volume'].get('window')
        return dict(version=VERSION, provisional=True, basis=basis, as_of=cuts[-1].isoformat(),
                    status=end['volume']['status'], session_count=window['session_count'] if window else None,
                    break_days=None, muscles=muscles, break_since_finish_days=break_since_finish_days,
                    cut_candidates=candidates, proven_extra_sets=extras)
    except Exception:
        logging.getLogger(__name__).error('Could not read recoverable volume for the coach')
        return _unavailable(basis)
