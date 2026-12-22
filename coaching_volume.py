"""Recoverable volume for the AI coach (#341): a per-muscle picture and the rules for acting on it,
including which muscles the weekly call adds a set to so their limits get found (#358).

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

from sqlalchemy.orm import Session

import coaching_stress
import database
import joint_baseline
import muscle_groups
import recoverable_volume
import starting_limits
from database import CoachingConversation, DailyReadiness
from rackbook import local_day, session_advice, weekly_call
from rackbook.config import database_path

VERSION = 'coach-volume-v3'
MAX_SIGNS_PER_DAY = 4
MAX_ADD_MUSCLES = 2
MIN_DONE_SHARE = 0.9
SAME_LIFTS_SHARE = 0.5
SEARCH_LOOK_BACK = 3
# A `not_adding` reason that ends an open limit search. A muscle past its limit or a main lift on
# joint hold ends one too; `lift_climbing` only pauses it, but frees its slot.
ENDING_REASONS = ('at_known_limit', 'at_entered_limit', 'no_suitable_lift', 'joints_up')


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
        compact = dict(muscle=row['muscle'], hard_sets=row['hard_sets'], method=row['method'],
                       status=row['status'], signs=signs, range=row['range'])
        if 'range_lifts' in row:
            compact['range_lifts'] = row['range_lifts']
        if 'starting_limit' in row:
            compact['starting_limit'] = row['starting_limit']
        out.append(compact)
    return out


def _unavailable(basis):
    return dict(version=VERSION, provisional=True, basis=basis, status='unavailable', muscles=[])


def current(db, *, cutoff=None, basis='now'):
    """The coach's picture of recoverable volume right now (or as of `cutoff`), from the same
    numbers as the dashboard's Recoverable volume card."""
    try:
        card = starting_limits.attach_card(db, recoverable_volume.recoverable_volume_card(db, cutoff=cutoff))
        return dict(version=VERSION, provisional=True, basis=basis, as_of=card['cutoff'], status=card['status'],
                    session_count=card['session_count'], break_days=card['break_days'],
                    muscles=compact_rows(card['rows']))
    except Exception:
        logging.getLogger(__name__).error('Could not read recoverable volume for the coach')
        return _unavailable(basis)


def _working_sets(exercise):
    return [s for s in exercise.get('sets', []) if s.get('type') != 'warmup']


def _planned_hard(planned_set):
    """Whether a planned set is meant to count as a hard set."""
    return (planned_set.get('rpe') or 0) >= recoverable_volume.HARD_SET_RPE


def _planned_lifts(plan, days=None):
    """(day_number, exercise) for every planned lift, only on the day numbers in `days` when given."""
    for day_number, session in enumerate(_plan_days(plan), 1):
        if days is None or day_number in days:
            for exercise in session.get('exercises', []):
                yield day_number, exercise


def _main_lifts(plan, muscle, credit_for, days=None):
    """(day_number, exercise) for the planned lifts whose main muscle (full credit; ties included)
    `muscle` is."""
    return [(day_number, exercise) for day_number, exercise in _planned_lifts(plan, days)
            if (credit_for(exercise.get('title')) or {}).get(muscle, 0) >= muscle_groups.LARGEST_SHARE_CREDIT]


def _lift_refs(plan, muscle, credit_for):
    """The muscle's main lifts in `plan`, no repeats: [dict(exercise_template_id, title)]."""
    lifts = {}
    for _day, exercise in _main_lifts(plan, muscle, credit_for):
        lifts.setdefault(exercise.get('exercise_template_id'),
                         dict(exercise_template_id=exercise.get('exercise_template_id'), title=exercise.get('title')))
    return list(lifts.values())


def _title_keys(titles):
    return {(title or '').strip().lower() for title in titles}


def _on_hold(lifts, held):
    """Whether any of `lifts` (dicts with a title) is on joint hold; `held` is `_title_keys` output."""
    return bool(held & _title_keys(lift.get('title') for lift in lifts))


def _oldest_first(search):
    return search['started_on'], muscle_groups.MUSCLE_GROUPS.index(search['muscle'])


def cut_candidates(muscles, plan, credit_for, days=None):
    """Lifts the coach may propose fewer sets for (#341): for each muscle past its limit,
    the planned lifts whose main muscle (full credit; ties included) it is and that plan more
    than one working set, only on the day numbers in `days` when given. Pure. A muscle with no
    such lift is left out."""
    out = []
    for row in muscles:
        if row['status'] != 'past_limit':
            continue
        lifts = []
        for day_number, exercise in _main_lifts(plan, row['muscle'], credit_for, days):
            sets = _working_sets(exercise)
            if len(sets) <= 1:
                continue
            lifts.append(dict(day=day_number, exercise_template_id=exercise.get('exercise_template_id'),
                               title=exercise.get('title'), planned_sets=len(sets),
                               has_top_set=any(s.get('ts') for s in sets)))
        if lifts:
            out.append(dict(muscle=row['muscle'], lifts=lifts))
    return out


def next_plan(plan_id):
    """The active microcycle after `plan_id` that still has a day to do, or None: dict(plan_id,
    name, plan, days), `days` being the 1-based numbers of its pending days. Read-only; a read
    error is raised."""
    with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
        row = conn.execute('SELECT id, document FROM mesocycles WHERE active = 1 AND archived = 0 AND id != ?',
                           (plan_id or '',)).fetchone()
        if row is None:
            return None
        resolved = {r[0] for r in conn.execute(
            'SELECT session_id FROM mesocycle_completions WHERE mesocycle_id = ?', (row[0],))}
    plan = json.loads(row[1])
    days = {number for number, session in enumerate(_plan_days(plan), 1) if session.get('id') not in resolved}
    return dict(plan_id=row[0], name=plan.get('name'), plan=plan, days=days) if days else None


def planned_volume(plan, credit_for):
    """{muscle: dict(hard, sets)} a plan asks for. `sets` counts the working sets that credit the
    muscle at all; `hard` adds the credit of those planned at HARD_SET_RPE or higher. Pure."""
    out = {}
    for _day, exercise in _planned_lifts(plan):
        credit = credit_for(exercise.get('title'))
        if not credit:
            continue
        for planned_set in _working_sets(exercise):
            for muscle, value in credit.items():
                if not value:
                    continue
                row = out.setdefault(muscle, dict(hard=0.0, sets=0))
                row['sets'] += 1
                if _planned_hard(planned_set):
                    row['hard'] += value
    return out


def add_candidates(*, results, mrv, plan, completions, checked_in, target, target_days, next_exists, credit_for,
                   directions, held_titles, break_days, open_searches, entered_limits=None):
    """The muscles the weekly call adds one hard set to, to find their limits (#358). Pure.

    `results` is one replay result per trained session of the finished microcycle `plan`, oldest
    first. `target` is the plan that gets the set and `target_days` its day numbers that may still
    change (None for all). `entered_limits` is {muscle: limit in this microcycle's hard sets} for the
    limits the athlete typed in (#361); it only counts for a muscle with no learned range. Returns
    (adds, not_adding): at most MAX_ADD_MUSCLES adds whose lifts share no credited muscle, and why
    every other muscle trained or being searched gets none."""
    end = results[-1]
    status = {m: end['muscles'][m]['status'] for m in muscle_groups.MUSCLE_GROUPS}
    counted = end['volume']['muscles']
    past = {m for m, value in status.items() if value == 'past_limit'}
    held = _title_keys(held_titles)
    by_session = {c['session_id']: c for c in completions}
    planned = planned_volume(plan, credit_for)
    upcoming = planned_volume(target, credit_for) if next_exists else {}
    sessions = _plan_days(target)

    def same_lifts(muscle):
        """Whether the target plan trains `muscle` mostly with the lifts its range was found with."""
        known = {str(x['exercise_id']).casefold() for x in mrv['muscles'][muscle].get('range_lifts') or []}
        total = same = 0.0
        for _day, exercise in _planned_lifts(target, target_days):
            credit = (credit_for(exercise.get('title')) or {}).get(muscle, 0)
            hard = credit * sum(_planned_hard(s) for s in _working_sets(exercise))
            total += hard
            if str(exercise.get('exercise_template_id')).casefold() in known:
                same += hard
        return total > 0 and same >= total * SAME_LIFTS_SHARE

    def refusal(muscle):
        """Why `muscle` may not get a set, whichever lift it is; None when it may."""
        if break_days is not None:
            return 'after_break'
        if past - {muscle}:
            return 'another_muscle_past_limit'
        if any(r['muscles'][muscle]['status'] in ('near_limit', 'past_limit') for r in results):
            return 'not_recovering_fine'
        if status[muscle] != 'recovering_fine':
            return 'not_enough_data'
        if counted[muscle]['method'] != 'rpe_7_plus':
            return 'rpes_missing'
        worked = [by_session.get(session.get('id')) for session in _plan_days(plan)
                  if any(_working_sets(e) and (credit_for(e.get('title')) or {}).get(muscle)
                         for e in session.get('exercises', []))]
        if any(c is None or not c.get('hevy_workout_id') or c.get('outcome') == 'skipped' for c in worked):
            return 'day_not_trained'
        if any(local_day.local_day(c['workout_start']) not in checked_in for c in worked):
            return 'checkin_missing'
        if counted[muscle]['credited_sets'] < planned.get(muscle, {}).get('sets', 0) * MIN_DONE_SHARE - 1e-9:
            return 'sets_not_done'
        found = mrv['muscles'][muscle]['range']
        if found and counted[muscle]['hard_sets'] + 1 >= found['low'] and same_lifts(muscle):
            return 'at_known_limit'
        entered = (entered_limits or {}).get(muscle)
        if not found and entered and counted[muscle]['hard_sets'] + 1 >= entered['low']:
            return 'at_entered_limit'
        if next_exists and upcoming.get(muscle, {}).get('hard', 0) > planned.get(muscle, {}).get('hard', 0):
            return 'next_plan_already_higher'
        if any(directions.get(e.get('exercise_template_id')) == 'climbing'
               for _day, e in _main_lifts(target, muscle, credit_for, target_days)):
            return 'lift_climbing'
        return None

    def options(muscle):
        """The lifts that could take the set, best first: [(lift, credited muscles)]."""
        found = []
        for position, (day_number, exercise) in enumerate(_main_lifts(target, muscle, credit_for, target_days)):
            template = exercise.get('exercise_template_id')
            credit = credit_for(exercise.get('title'))
            muscles = [m for m in muscle_groups.MUSCLE_GROUPS if credit.get(m)]
            sets = _working_sets(exercise)
            direction = directions.get(template, 'unknown')
            planned_in_day = sessions[day_number - 1].get('exercises', [])
            if (sum(e.get('exercise_template_id') == template for e in planned_in_day) != 1
                    or len(sets) >= session_advice.MAX_INCREASE_SETS or direction == 'falling'
                    or _on_hold([exercise], held) or any(status[m] in ('near_limit', 'past_limit') for m in muscles)):
                continue
            copy = next((s for s in reversed(sets) if not s.get('ts') and s.get('type', 'normal') == 'normal'), None)
            if copy is None or not _planned_hard(copy):
                continue
            lift = dict(day=day_number, exercise_template_id=template, title=exercise.get('title'), direction=direction,
                        planned_sets=len(sets), proposed_sets=len(sets) + 1,
                        copy_set=dict(reps=copy.get('reps'), reps_max=copy.get('reps_max'), rpe=copy.get('rpe')))
            found.append(((direction != 'flat', len(muscles), len(sets), position), lift, muscles))
        return [(lift, muscles) for _rank, lift, muscles in sorted(found, key=lambda x: x[0])]

    def assess(muscle):
        """(reason, lifts): why the muscle gets nothing, or (None, the lifts that could take the set)."""
        reason = refusal(muscle)
        if reason:
            return reason, []
        found = options(muscle)
        if found:
            return None, found
        main = [e for _day, e in _main_lifts(target, muscle, credit_for, target_days)]
        return ('joints_up' if _on_hold(main, held) else 'no_suitable_lift'), []

    adds, not_adding, used = [], {}, set()

    def take(muscle, found):
        """Add to `muscle` with its best lift that shares no muscle with one already picked."""
        choice = next(((lift, muscles) for lift, muscles in found if not used & set(muscles)), None)
        if choice is None or len(adds) >= MAX_ADD_MUSCLES:
            not_adding[muscle] = 'waiting_turn'
            return False
        lift, muscles = choice
        used.update(muscles)
        adds.append(dict(muscle=muscle, hard_sets=counted[muscle]['hard_sets'], lift=lift,
                         also_works=[m for m in muscles if m != muscle]))
        return True

    # A search with a main lift on joint hold is over, so it gets no priority and holds no slot.
    searching = [x['muscle'] for x in sorted(open_searches, key=_oldest_first)
                 if not _on_hold(_lift_refs(plan, x['muscle'], credit_for), held)]
    slots = 0
    for muscle in searching:
        reason, found = assess(muscle)
        if reason is None:
            take(muscle, found)
            slots += 1  # one waiting its turn keeps its slot
        else:
            not_adding[muscle] = reason
            if reason != 'lift_climbing' and reason not in ENDING_REASONS and muscle not in past:
                slots += 1

    top_set_muscles = {m for _day, e in _planned_lifts(target, target_days)
                       if any(s.get('ts') for s in _working_sets(e))
                       for m, value in (credit_for(e.get('title')) or {}).items() if value}
    ranked = sorted((m for m in muscle_groups.MUSCLE_GROUPS if m not in searching and counted[m]['credited_sets']),
                    key=lambda m: (m not in top_set_muscles, counted[m]['hard_sets']))
    for muscle in ranked:
        reason, found = assess(muscle)
        if reason:
            not_adding[muscle] = reason
        elif slots >= MAX_ADD_MUSCLES:
            not_adding[muscle] = 'waiting_turn'
        elif take(muscle, found):
            slots += 1
    return adds, not_adding


def previous_searches(db, context, credit_for):
    """The limit searches open going into this microcycle, read back from the evidence saved with an
    earlier weekly call: [dict(muscle, started_on, lifts)]. Read-only."""
    trained = _trained(context['completions'])
    first = coaching_stress.utc_start(trained[0]['workout_start'])
    with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
        rows = conn.execute('SELECT mesocycle_id, workout_start FROM mesocycle_completions '
                            'WHERE hevy_workout_id IS NOT NULL').fetchall()
    last = {}
    for plan_id, started in rows:
        moment = coaching_stress.utc_start(started)
        if moment is not None and plan_id != context.get('plan_id') and (plan_id not in last or moment > last[plan_id]):
            last[plan_id] = moment
    earlier = sorted((p for p in last if last[p] < first), key=lambda p: last[p], reverse=True)

    section = None
    for plan_id in earlier[:SEARCH_LOOK_BACK]:
        conversation = db.get(CoachingConversation, weekly_call.call_identity(plan_id))
        if conversation is None:
            continue
        found = json.loads(conversation.evidence).get('recoverable_volume')
        if found and 'limit_search' in found:
            section = found
            break
    if section is None:
        return []

    searches = {x['muscle']: dict(muscle=x['muscle'], started_on=x['started_on'], lifts=x['lifts'])
                for x in section['limit_search'] if x['state'] == 'open'}
    planned = {}
    for _day, exercise in _planned_lifts(context['plan']):
        template = exercise.get('exercise_template_id')
        planned[template] = max(planned.get(template, 0), len(_working_sets(exercise)))
    started_on = local_day.local_day(trained[0]['workout_start']).isoformat()
    for add in section.get('add_candidates') or []:
        lift = add['lift']
        # A set the athlete never accepted is not in the plan, and opens no search.
        if planned.get(lift['exercise_template_id'], 0) >= lift['proposed_sets']:
            searches.setdefault(add['muscle'], dict(muscle=add['muscle'], started_on=started_on,
                                                    lifts=_lift_refs(context['plan'], add['muscle'], credit_for)))
    return list(searches.values())


def limit_search(*, open_searches, plan, credit_for, end_muscles, adds, not_adding, held_titles):
    """Where each open limit search stands after this microcycle, oldest first. Pure.
    `end_muscles` is the status result's `muscles` after the last trained session."""
    held = _title_keys(held_titles)
    added = {a['muscle'] for a in adds}
    out = []
    for search in sorted(open_searches, key=_oldest_first):
        muscle = search['muscle']
        lifts = _lift_refs(plan, muscle, credit_for)
        kept = {x['exercise_template_id'] for x in lifts}
        if end_muscles[muscle]['status'] == 'past_limit':
            state, reason = 'ended', 'limit_reached'
        elif _on_hold(lifts, held):
            state, reason = 'ended', 'joints_up'
        elif muscle in added:
            state, reason = 'open', 'adding'
        else:
            reason = not_adding[muscle]
            state = 'ended' if reason in ENDING_REASONS else 'open'
        out.append(dict(muscle=muscle, started_on=search['started_on'], state=state, reason=reason, lifts=lifts,
                        changed_lifts=[x['title'] for x in search['lifts'] if x['exercise_template_id'] not in kept]))
    return out


def _trained(completions):
    """The trained completions, oldest first."""
    return sorted((c for c in completions if c.get('hevy_workout_id')),
                  key=lambda c: coaching_stress.utc_start(c['workout_start']))


def _limit_finding(db, context, *, trained, results, mrv, target, target_days, next_exists, credit_for,
                   break_days, proven, now, entered_limits):
    """`finished`'s limit-finding keys: the reads that `add_candidates` and `limit_search` need."""
    import coaching  # avoid a top-level cycle: coaching imports weekly and daily modules that import this one.

    plan = context['plan']
    searches = previous_searches(db, context, credit_for)
    ids = sorted({e.get('exercise_template_id') for _day, e in _planned_lifts(target, target_days)
                  if e.get('exercise_template_id')})
    directions = coaching.lift_directions(db, ids, today=local_day.local_day(trained[-1]['workout_start']))
    held = joint_baseline.current_status(db, database, local_day.local_day(now))['held_exercises']
    dates = [local_day.local_day(c['workout_start']) for c in trained]
    checked_in = {row.date for row in db.query(DailyReadiness).filter(
        DailyReadiness.date.in_(dates), DailyReadiness.tiredness.isnot(None),
        DailyReadiness.perceived_recovery.isnot(None))}
    adds, not_adding = add_candidates(
        results=results, mrv=mrv, plan=plan, completions=context['completions'], checked_in=checked_in,
        target=target, target_days=target_days, next_exists=next_exists, credit_for=credit_for,
        directions=directions, held_titles=held, break_days=break_days, open_searches=searches,
        entered_limits=entered_limits)
    states = limit_search(open_searches=searches, plan=plan, credit_for=credit_for,
                          end_muscles=results[-1]['muscles'], adds=adds, not_adding=not_adding, held_titles=held)
    # A proven extra set already proposes this exact change.
    proposed = {(x['day'], x['exercise_template_id']) for x in proven}
    adds = [a for a in adds if (a['lift']['day'], a['lift']['exercise_template_id']) not in proposed]
    keep = dict.fromkeys([x['muscle'] for x in states if x['state'] == 'open'] + [a['muscle'] for a in adds])
    keep_lifts = [dict(muscle=muscle, lifts=[
        dict(day=day, exercise_template_id=e.get('exercise_template_id'), title=e.get('title'))
        for day, e in _main_lifts(target, muscle, credit_for, target_days)]) for muscle in keep]
    return dict(add_candidates=adds, not_adding=not_adding, limit_search=states, keep_lifts=keep_lifts)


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
        trained = _trained(context['completions'])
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
        try:
            saved = starting_limits.load(db)
        except Exception:
            logging.getLogger(__name__).error('Could not read starting limits for the coach')
            saved = None
        muscles = compact_rows(starting_limits.attach_rows(recoverable_volume.card_rows(end, mrv), saved, size))
        entered = ({m: starting_limits.per_microcycle(saved, m, size) for m in saved['limits']}
                   if saved and saved['source'] == 'entered' else {})
        upcoming, adding = None, True
        try:
            upcoming = next_plan(context.get('plan_id'))
        except Exception:
            logging.getLogger(__name__).error('Could not read the next microcycle for the coach')
            adding = False
        target, target_days = (upcoming['plan'], upcoming['days']) if upcoming else (plan, None)
        titles = sorted({e.get('title') or '' for p in (plan, target) for _day, e in _planned_lifts(p)})
        credit_for = recoverable_volume.credit_lookup(db, titles)
        break_since_finish_days = rest if rest is not None and rest >= recoverable_volume.BREAK_REST_DAYS else None
        candidates = ([] if break_since_finish_days is not None
                      else cut_candidates(muscles, target, credit_for, target_days))
        accepted = accepted_extras([t['hevy_workout_id'] for t in trained])
        extras = proven_extras(accepted, trained, plan, credit_for, results[:-1])
        finding = dict(add_candidates=[], not_adding={}, limit_search=[], keep_lifts=[])
        if adding:
            # A failure here must not lose the cuts above.
            try:
                # A short session of its own, so these reads leave no transaction open on the caller's.
                with Session(bind=db.get_bind()) as reader:
                    finding = _limit_finding(reader, context, trained=trained, results=results[:-1], mrv=mrv,
                                             target=target, target_days=target_days, next_exists=upcoming is not None,
                                             credit_for=credit_for, break_days=break_since_finish_days, proven=extras,
                                             now=now, entered_limits=entered)
            except Exception:
                logging.getLogger(__name__).error('Could not work out limit-finding sets for the coach')
        window = end['volume'].get('window')
        return dict(version=VERSION, provisional=True, basis=basis, as_of=cuts[-1].isoformat(),
                    status=end['volume']['status'], session_count=window['session_count'] if window else None,
                    break_days=None, muscles=muscles, break_since_finish_days=break_since_finish_days,
                    cut_candidates=candidates, proven_extra_sets=extras, **finding,
                    target_plan=dict(plan_id=upcoming['plan_id'], name=upcoming['name']) if upcoming else None)
    except Exception:
        logging.getLogger(__name__).error('Could not read recoverable volume for the coach')
        return _unavailable(basis)
