"""Read-only per-movement, per-microcycle volume and top-set history for AI coaching reports.

Pure: no database, Hevy or provider access. From the sessions coaching.build_report has already merged,
it groups work by the planned microcycle each session was completed under (mesocycle_completions) and, for
sessions logged outside a plan, by calendar week, labelled as such. For each movement it states the sets
done against the sets planned and the heaviest set of each microcycle, so a lift trained once a week still
shows a trend after three or four weeks. The trend verdict is exercise_metrics.load_trend, the rule behind
the Exercises tab, so the coach and the athlete read the same label. It never recommends a change.
"""
from collections import defaultdict
from datetime import date, timedelta
import json
from math import isfinite

from exercise_metrics import load_trend

VERSION = 'rackbook-microcycles-v1'
MAX_MICROCYCLES = 6        # one six-week block
MAX_SUMMARY = 8
NAME_CHARS = 40
COLUMNS = ('microcycle', 'first_date', 'sessions', 'sets', 'planned_sets', 'reps', 'top_kg', 'top_reps',
           'top_rpe', 'rpe_entered')
DESCRIPTION = (
    'microcycle_summary lists the latest microcycles, oldest first: planned sessions (planned_sessions, '
    'completed_sessions, skipped_sessions, pending_sessions) and the working sets logged across all movements. '
    'Each exercise\'s microcycles block holds its own history, oldest first, as rows with columns '
    f'{list(COLUMNS)}: sets are non-warmup, non-conditioning sets logged (unknown-role imports included); '
    'planned_sets are the working sets the plan prescribed for sessions not skipped (null when the plan is '
    'unavailable or the movement was not in it); reps is the total of known reps; top_* is the heaviest set '
    '(ties go to more reps; top_kg is null for unloaded sets, which compare by reps); rpe_entered says whether the '
    'top set\'s RPE was typed in the logger (true), imported (false) or blank (null). load_trend is the Exercises-tab rule: heaviest '
    'working load of the latest four sessions in 90 days, newest two against the two before. same_load_streak is '
    'how many latest rows share the newest top_kg. These are descriptive; a microcycle is the planned week the '
    'session was completed under, and source calendar_week marks sessions logged outside any plan.')
LIMITATIONS = (
    'Per-movement microcycle history groups sessions by the plan they were completed under; sessions logged '
    'outside a plan are grouped by calendar week (source calendar_week), which is not a planned microcycle. '
    'Sets are counted, not weighted: they are not hard-set, effort-adjusted or per-muscle volume, and '
    'imported sets of unknown role are included. planned_sets need the saved plan, which can be missing for older '
    'microcycles. The top set is the heaviest load, not an e1RM, so a changed rep range or RPE can move it; '
    'read top_reps and top_rpe beside top_kg. An insufficient_evidence load_trend means the trend is unknown, '
    'not that the movement is fine.',
)


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _week_start(day):
    return day - timedelta(days=day.weekday())


def _loaded(s):
    return s['weight_kg'] is not None and isfinite(s['weight_kg']) and s['weight_kg'] > 0


def _top(sets):
    """The heaviest recorded set (ties: more reps); unloaded sets compare by reps. None if nothing usable."""
    usable = [s for s in sets if s['reps'] is not None and s['reps'] > 0]
    loaded = [s for s in usable if _loaded(s)]
    pool = loaded or usable
    if not pool:
        return None
    return max(pool, key=lambda s: ((s['weight_kg'] if _loaded(s) else 0), s['reps']))


def _document(value):
    try:
        document = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _plans(plans, skipped_by_plan):
    """{plan_id: dict(name, sessions, planned={exercise_id: sets})} from saved plan documents; skipped days excluded."""
    found = {}
    for plan in plans:
        document = _document(plan.get('document'))
        if not isinstance(document.get('weeks'), list):
            continue  # an unreadable plan is unknown, not an empty one
        skipped = skipped_by_plan.get(plan['id'], set())
        planned, sessions, names = defaultdict(int), [], {}
        for week in document.get('weeks', []):
            for session in week.get('sessions', []):
                sessions.append(session.get('id'))
                names[session.get('id')] = str(session.get('name') or '')[:NAME_CHARS]
                if session.get('id') in skipped:
                    continue
                for movement in session.get('exercises', []):
                    key = str(movement.get('exercise_template_id', '')).casefold()
                    planned[key] += sum(1 for x in movement.get('sets', []) if x.get('type') != 'warmup')
        name = document.get('name')
        found[plan['id']] = dict(name=str(name)[:NAME_CHARS] if name else None, sessions=sessions, planned=dict(planned),
                                 session_names=names)
    return found


def collect(ordered, completions, plans, today):
    """Chronological microcycle groups up to `today`: key, label, source, dates, sessions and their sets. Pure."""
    link, skipped_by_plan, done_by_plan = {}, defaultdict(set), defaultdict(set)
    day_of_workout, day_notes = {}, {}
    for row in completions:
        done_by_plan[row['mesocycle_id']].add(row['session_id'])
        if row['outcome'] == 'skipped':
            skipped_by_plan[row['mesocycle_id']].add(row['session_id'])
            day_notes[(row['mesocycle_id'], row['session_id'])] = row.get('note')
        if row.get('hevy_workout_id'):
            link[row['hevy_workout_id']] = row['mesocycle_id']
            day_of_workout[row['hevy_workout_id']] = row['session_id']
    saved = _plans(plans, skipped_by_plan)
    groups = {}
    for session in ordered:
        day = _day(session['date'])
        if day is None or day > today:
            continue
        plan_id = link.get(session['id'])
        key = ('plan', plan_id) if plan_id else ('week', str(_week_start(day)))
        group = groups.setdefault(key, dict(key=key, source='plan' if plan_id else 'calendar_week', plan_id=plan_id,
                                            first=day, last=day, sessions=[]))
        group['first'], group['last'] = min(group['first'], day), max(group['last'], day)
        group['sessions'].append(session)
    ordered_groups = sorted(groups.values(), key=lambda g: (g['first'], str(g['key'])))
    for group in ordered_groups:
        plan = saved.get(group['plan_id'])
        group['plan'] = plan
        group['label'] = (plan or {}).get('name') or (
            f"microcycle from {group['first']}" if group['source'] == 'plan' else f"week of {_week_start(group['first'])}")
        group['skipped'] = skipped_by_plan.get(group['plan_id'], set())
        group['done'] = done_by_plan.get(group['plan_id'], set())
        group['day_of_workout'] = day_of_workout
        group['skip_notes'] = {sid: note for (pid, sid), note in day_notes.items() if pid == group['plan_id']}
    return ordered_groups


def _working(session):
    return [s for s in session['sets'] if s['role'] != 'warmup' and not s.get('conditioning')]


def _row(group, exercise_id):
    sets = [s for session in group['sessions'] for s in _working(session) if s['exercise_id'] == exercise_id]
    if not sets:
        return None
    top = _top(sets)
    planned = ((group['plan'] or {}).get('planned') or {}).get(str(exercise_id).casefold())
    return [group['label'], str(group['first']),
            len({session['id'] for session in group['sessions'] if any(s['exercise_id'] == exercise_id for s in _working(session))}),
            len(sets), planned, sum(s['reps'] for s in sets if s['reps'] is not None),
            top['weight_kg'] if top and _loaded(top) else None, top['reps'] if top else None,
            top['actual_rpe'] if top else None,
            None if not top or top['actual_rpe'] is None else top.get('rpe_source') == 'entered']


def _streak(rows):
    kg = [row[COLUMNS.index('top_kg')] for row in rows]
    if not kg or kg[-1] is None:
        return 0
    count = 0
    for value in reversed(kg):
        if value != kg[-1]:
            break
        count += 1
    return count


def _days(group):
    """One entry per planned day, in plan order: trained (with its working sets), skipped (with the
    athlete's note), marked done elsewhere (no sets) or still pending. Empty without a readable plan."""
    plan = group['plan']
    if not plan:
        return []
    sets_by_day = defaultdict(int)
    trained = set()
    for session in group['sessions']:
        day_id = group['day_of_workout'].get(session['id'])
        if day_id is not None:
            trained.add(day_id)
            sets_by_day[day_id] += len(_working(session))
    days = []
    for index, session_id in enumerate(plan['sessions'], 1):
        if session_id in group['skipped']:
            state = 'skipped'
        elif session_id in trained:
            state = 'trained'
        elif session_id in group['done']:
            state = 'marked'
        else:
            state = 'pending'
        days.append(dict(day=index, name=plan['session_names'].get(session_id) or f'Day {index}', state=state,
                         sets=sets_by_day[session_id] if state == 'trained' else None,
                         note=(group['skip_notes'].get(session_id) or None) if state == 'skipped' else None))
    return days


def _microcycle_summary(groups, with_days=False):
    out = []
    for group in groups[-MAX_SUMMARY:]:
        plan, sets = group['plan'], [s for session in group['sessions'] for s in _working(session)]
        planned_sessions = len(plan['sessions']) if plan else None
        skipped = len(group['skipped'])
        completed = len(group['done']) - skipped if group['source'] == 'plan' else len(group['sessions'])
        out.append(dict(
            microcycle=group['label'], source=group['source'], plan_id=group['plan_id'],
            first_date=str(group['first']), last_date=str(group['last']),
            planned_sessions=planned_sessions, completed_sessions=completed, skipped_sessions=skipped,
            pending_sessions=None if planned_sessions is None else max(0, planned_sessions - len(group['done'])),
            sessions_logged=len(group['sessions']), working_sets=len(sets),
            unknown_role_sets=sum(s['role'] == 'unknown' for s in sets)))
        if with_days:
            out[-1]['days'] = _days(group)
    return out


def attach(exercises, ordered, completions, plans, today, with_days=False):
    """Add exercise['microcycles'] to each report exercise and return the report-level summary.

    with_days adds a per-day breakdown to each summary entry for the Week in review card only; the AI
    report never asks for it, so what the coach reads is unchanged."""
    groups = collect(ordered, completions, plans, today)
    for exercise in exercises.values():
        exercise_id = exercise['exercise_id']
        rows = [row for row in (_row(group, exercise_id) for group in groups) if row is not None][-MAX_MICROCYCLES:]
        exercise['microcycles'] = dict(rows=rows, same_load_streak=_streak(rows),
                                       load_trend=load_trend(ordered, str(exercise_id), today))
    return dict(model_version=VERSION, description=DESCRIPTION, microcycles=_microcycle_summary(groups, with_days))
