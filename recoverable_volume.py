"""Recoverable volume: hard sets, status and the MRV range, per muscle group (#191/#336/#337/#338).

Counts, for each of the 10 muscle groups, the hard sets (working sets at RPE 7 or higher) done
in the last N training sessions, where N is the current microcycle's day count, and (#337) derives
a provisional recoverable-volume status (Recovering fine / Near your limit / Past your limit / Not
enough data yet) from fatigue signs in the last two of those sessions: an e1RM drop, tiredness or
poor recovery, a joint above its usual, and soreness. (#338) learns each muscle's MRV range - the
lowest-to-highest hard-set count across its turning points (sessions where its status first became
Past your limit) in the last 12 months - by replaying that status as of just after each qualifying
past session. Results are always derived on demand from history, check-ins, joint baselines and the
current muscle splits; nothing here is stored, so a corrected split or a joint-baseline decision
corrects history immediately. Session advice (#339) and the AI coach (#341) may act on this
provisional status; the athlete's own tap is still required before anything changes.

This is a host module: it reads logging storage read-only through training.config.database_path()
and reuses the logger's pure helpers (training.weekly_call._sessions/_finished_at,
training.stress_index.session_anchor, training.session_advice.BREAK_REST_DAYS) and coaching's
existing session merge (local exact sets preferred over Hevy imports). It reads host exercise
mappings, check-ins and joint-baseline decisions through the host's own SQLAlchemy session, reusing
joint_baseline's replay rather than re-implementing it. Logging code never imports this module.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3
import time

import coaching_stress
import database
import joint_baseline
import muscle_groups
from database import DailyReadiness, ExerciseMapping
from training import local_day, stress_index, weekly_call
from training.config import database_path
from training.session_advice import BREAK_REST_DAYS

HARD_SET_RPE = 7.0
LOOKBACK_DAYS = 60
MODEL_VERSION = 'recoverable-volume-v1'

STATUS_VERSION = 'recoverable-volume-status-v1'
E1RM_DAYS = 84
E1RM_BASELINE = 3
E1RM_MIN = 2
E1RM_DROP_TS = 3.0
E1RM_DROP_OTHER = 5.0
HIGH_RATING = 3

MRV_VERSION = 'recoverable-volume-mrv-v1'
TURNING_POINT_DAYS = 365
MRV_MIN_POINTS = 2

JOINT_MUSCLES = {'upper': ('Chest', 'Lats', 'Back', 'Shoulders', 'Biceps', 'Triceps'),
                 'lower': ('Quads', 'Glutes', 'Hamstrings', 'Calves', 'Back')}
SORENESS_MUSCLES = {'sore_quad_dom': ('Quads',), 'sore_posterior': ('Glutes', 'Hamstrings', 'Back'),
                     'sore_upper_push': ('Chest', 'Shoulders', 'Triceps'), 'sore_upper_pull': ('Lats', 'Back', 'Biceps'),
                     'sore_arms': ('Biceps', 'Triceps')}


def _training_sessions(sessions, credit_for, cutoff):
    """Kept training sessions (oldest first), each dict(id, date, start_time, working=[(set, credit), ...]).

    Pure: no database access. `sessions` is what coaching._merged_sessions returns. `credit_for(title)`
    maps an exercise title to its per-muscle credit: {} for an unmapped exercise, or None for one
    marked conditioning (skipped like a conditioning set)."""
    today = local_day.local_day(cutoff)
    training_sessions = []
    for session in sessions:
        start_time = session.get('start_time')
        if start_time:
            start = coaching_stress.utc_start(start_time)
            kept = start is not None and start < cutoff
        else:
            day = local_day.local_day(session.get('date'))
            kept = day is not None and day < today
        if not kept:
            continue
        working = []
        for s in session.get('sets', []):
            if s['role'] == 'warmup' or s['conditioning']:
                continue
            credit = credit_for(s['title'])
            if credit is None:
                continue
            working.append((s, credit))
        if working:
            training_sessions.append(dict(id=session['id'], date=session['date'], start_time=start_time, working=working))
    return training_sessions


def hard_sets(sessions, credit_for, cutoff, window_size):
    """Hard-set counts per muscle group from merged sessions (oldest first), as of cutoff.

    Pure: no database access. `window_size` is the microcycle's day count; None or 0 means there
    is no microcycle to size the window from."""
    cutoff_iso = cutoff.isoformat()
    if not window_size:
        return dict(model_version=MODEL_VERSION, status='no_microcycle', cutoff=cutoff_iso,
                    window=None, muscles={}, unmapped_titles=[])

    training_sessions = _training_sessions(sessions, credit_for, cutoff)
    window = training_sessions[-window_size:]
    stats = {muscle: dict(credited_sets=0, sets_without_rpe=0, hard_credit=0.0, all_credit=0.0)
             for muscle in muscle_groups.MUSCLE_GROUPS}
    unmapped_titles = set()
    for entry in window:
        for s, credit in entry['working']:
            if not credit:
                unmapped_titles.add(s['title'])
                continue
            has_rpe = s['actual_rpe'] is not None and s.get('rpe_source') != 'copied_target'
            hard = has_rpe and s['actual_rpe'] >= HARD_SET_RPE
            for muscle, value in credit.items():
                row = stats[muscle]
                row['credited_sets'] += 1
                if not has_rpe:
                    row['sets_without_rpe'] += 1
                if hard:
                    row['hard_credit'] += value
                row['all_credit'] += value

    muscles = {}
    for muscle in muscle_groups.MUSCLE_GROUPS:
        row = stats[muscle]
        # Never mix the two counting methods within one muscle.
        if row['sets_without_rpe'] * 2 > row['credited_sets']:
            method, count = 'all_sets_rpe_missing', row['all_credit']
        else:
            method, count = 'rpe_7_plus', row['hard_credit']
        muscles[muscle] = dict(hard_sets=count, method=method,
                                credited_sets=row['credited_sets'], sets_without_rpe=row['sets_without_rpe'])

    return dict(model_version=MODEL_VERSION, status='ok', cutoff=cutoff_iso,
                window=dict(size=window_size, session_count=len(window),
                            sessions=[dict(id=e['id'], date=e['date']) for e in window]),
                muscles=muscles, unmapped_titles=sorted(unmapped_titles))


def window_size():
    """(N, source): the active microcycle's day count ('active'), else the most recently finished
    one's ('latest_finished'), else (None, None). N is the microcycle's day count, not replayed
    historically."""
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            active = conn.execute('SELECT * FROM mesocycles WHERE active = 1 AND archived = 0').fetchone()
            if active is not None:
                sessions = weekly_call._sessions(active)
                if sessions:
                    return len(sessions), 'active'
            best = None
            for row in conn.execute('SELECT * FROM mesocycles WHERE archived = 0').fetchall():
                finished = weekly_call._finished_at(conn, row)
                if finished and (best is None or finished > best[0]):
                    best = (finished, row)
            if best is not None:
                return len(weekly_call._sessions(best[1])), 'latest_finished'
            return None, None
    except (sqlite3.Error, OSError):
        return None, None


def credit_lookup(db, titles):
    """A credit_for(title) function from the host's saved muscle splits, falling back to Hevy's
    own stored muscles when none is saved (#342). Cached per title."""
    mappings = {m.exercise_title.strip().lower(): m for m in db.query(ExerciseMapping).all()}
    hevy = muscle_groups.hevy_muscle_lookup_by_title(titles)
    cache = {}

    def credit_for(title):
        key = (title or '').strip().lower()
        if key in cache:
            return cache[key]
        mapping = mappings.get(key)
        if mapping is not None and mapping.is_conditioning:
            credit = None
        else:
            pcts = muscle_groups.pcts_from_mapping(mapping)
            primary, others = hevy.get(key, (None, []))
            if muscle_groups.classify_split(pcts, primary, others) == 'set':
                credit = muscle_groups.set_credit(pcts)
            else:
                credit = muscle_groups.fallback_credit(primary, others)
        cache[key] = credit
        return credit

    return credit_for


# ── Recoverable-volume status: pure helpers (#337) ─────────────────────────────────────────

def _lift_sets(session):
    """{exercise_id: [sets]} from the session's working sets (a `_training_sessions` entry)."""
    lifts = {}
    for s, _credit in session['working']:
        lifts.setdefault(s['exercise_id'], []).append(s)
    return lifts


def _standard_e1rm(sets):
    """The standard session e1RM: the heaviest set with an entered RPE (#336's has_rpe rule);
    blank or copied-target RPEs never anchor. None when no set has an entered RPE."""
    converted = []
    for s in sets:
        has_rpe = s['actual_rpe'] is not None and s.get('rpe_source') != 'copied_target'
        converted.append(dict(weight_kg=s['weight_kg'], reps=s['reps'], rpe=s['actual_rpe'] if has_rpe else None))
    anchor = stress_index.session_anchor(converted)
    return None if anchor is None else anchor['e1rm']


def e1rm_signs(all_sessions, tm_rows, cutoff):
    """{session_id: [dict(kind='e1rm_drop', exercise_id, title, drop_pct, compared)]} from e1RM drops.

    Pure: no database access. `all_sessions` is the full `_training_sessions` list (the whole
    lookback, not just the window), because baselines need older sessions. `tm_rows` are
    training_max_history rows (dict(exercise_template_id, e1rm_lb, set_at)); a lift with any TS
    row compares TS e1RMs only, matched to a session by start time, and skips sessions without one.
    Every other lift compares the standard session e1RM. The baseline ignores breaks.
    """
    ts_lift_ids = {row['exercise_template_id'] for row in tm_rows}
    ts_by_key = {}
    for row in tm_rows:
        start = coaching_stress.utc_start(row['set_at'])
        if start is not None and start < cutoff:
            ts_by_key[(row['exercise_template_id'], start)] = row['e1rm_lb']

    by_lift = {}
    for session in all_sessions:
        day = local_day.local_day(session['date'])
        for exercise_id, sets in _lift_sets(session).items():
            if exercise_id in ts_lift_ids:
                start = coaching_stress.utc_start(session.get('start_time'))
                value = ts_by_key.get((exercise_id, start)) if start is not None else None
                compared = 'top_set'
            else:
                value = _standard_e1rm(sets)
                compared = 'standard'
            if value is None:
                continue
            by_lift.setdefault(exercise_id, []).append(
                dict(session=session, day=day, value=value, title=sets[0]['title'], compared=compared))

    signs = {}
    for exercise_id, entries in by_lift.items():
        is_ts = exercise_id in ts_lift_ids
        threshold = E1RM_DROP_TS if is_ts else E1RM_DROP_OTHER
        prev_hit = False
        for i, entry in enumerate(entries):
            baseline = [e for e in entries[:i] if (entry['day'] - e['day']).days <= E1RM_DAYS][-E1RM_BASELINE:]
            if len(baseline) < E1RM_MIN:
                prev_hit = False
                continue
            avg = sum(e['value'] for e in baseline) / len(baseline)
            drop_pct = (avg - entry['value']) / avg * 100
            hit = drop_pct >= threshold
            if hit if is_ts else (hit and prev_hit):
                signs.setdefault(entry['session']['id'], []).append(
                    dict(kind='e1rm_drop', exercise_id=exercise_id, title=entry['title'],
                         drop_pct=round(drop_pct, 2), compared=entry['compared']))
            prev_hit = hit
    return signs


def checkin_signs(session_date, checkin, joint_above):
    """Fatigue signs from that day's check-in: tiredness/poor recovery, joint above usual, soreness.

    Pure: no database access. `checkin` is that local date's daily_readiness row as a dict, or
    None (a missing check-in gives no sign, never a zero). `joint_above` is {(region, date): bool}."""
    signs = []
    if checkin is not None:
        tiredness, recovery = checkin.get('tiredness'), checkin.get('perceived_recovery')
        if (tiredness is not None and tiredness >= HIGH_RATING) or (recovery is not None and recovery >= HIGH_RATING):
            signs.append(dict(kind='tired', muscles='all_trained'))
        for field, muscles in SORENESS_MUSCLES.items():
            rating = checkin.get(field)
            if rating is not None and rating >= HIGH_RATING:
                signs.append(dict(kind='soreness', field=field, rating=rating, muscles=muscles))
    for region, muscles in JOINT_MUSCLES.items():
        if joint_above.get((region, session_date)):
            signs.append(dict(kind='joint_above_usual', region=region, muscles=muscles))
    return signs


def _rest_days(a, b):
    """Calendar days of rest strictly between local days a and b (a before b)."""
    return (b - a).days - 1


def _split_by_break(day_list, a_date, b_date):
    """Whether any two neighbouring workout dates in [a_date, b_date] are BREAK_REST_DAYS+ apart."""
    days = sorted({d for d in day_list if a_date <= d <= b_date})
    return any(_rest_days(days[i], days[i + 1]) >= BREAK_REST_DAYS for i in range(len(days) - 1))


def _evidence(session, muscle, signs_by_session):
    return dict(id=session['id'], date=session['date'], signs=signs_by_session[session['id']].get(muscle, []))


def _checkin_dict(row):
    """A DailyReadiness row as the plain dict checkin_signs expects."""
    return dict(tiredness=row.tiredness, perceived_recovery=row.perceived_recovery,
                sore_quad_dom=row.sore_quad_dom, sore_posterior=row.sore_posterior,
                sore_upper_push=row.sore_upper_push, sore_upper_pull=row.sore_upper_pull,
                sore_arms=row.sore_arms)


def volume_status(sessions, credit_for, cutoff, window_size, checkins, joint_above, tm_rows):
    """Recoverable-volume status (#337) per muscle group: Recovering fine / Near your limit /
    Past your limit / Not enough data yet, with the evidence behind it. Pure: no database access."""
    cutoff_iso = cutoff.isoformat()
    volume = hard_sets(sessions, credit_for, cutoff, window_size)
    today = local_day.local_day(cutoff)
    trained = _training_sessions(sessions, credit_for, cutoff)
    rest = _rest_days(local_day.local_day(trained[-1]['date']), today) if trained else None

    if volume['status'] == 'no_microcycle':
        muscles = {muscle: dict(status='not_enough_data', reason='no_microcycle', sessions=[])
                   for muscle in muscle_groups.MUSCLE_GROUPS}
        return dict(model_version=STATUS_VERSION, provisional=True, cutoff=cutoff_iso,
                    rest_days_before_cutoff=rest, volume=volume, muscles=muscles)

    window = trained[-window_size:]
    e1rm = e1rm_signs(trained, tm_rows, cutoff)
    all_days = sorted({local_day.local_day(s['date']) for s in trained})

    signs_by_session = {}
    for session in window:
        day = local_day.local_day(session['date'])
        credited = {m for _s, credit in session['working'] for m, v in credit.items() if v}
        per_muscle = {m: [] for m in credited}
        lift_credit = {}
        for s, credit in session['working']:
            lift_credit.setdefault(s['exercise_id'], credit)
        for sign in e1rm.get(session['id'], []):
            for m, v in lift_credit.get(sign['exercise_id'], {}).items():
                if v and m in per_muscle:
                    per_muscle[m].append(sign)
        for sign in checkin_signs(day, checkins.get(day), joint_above):
            if sign['kind'] == 'tired':
                for m in credited:
                    per_muscle[m].append(sign)
            else:
                for m in sign['muscles']:
                    if m in per_muscle:
                        per_muscle[m].append(sign)
        signs_by_session[session['id']] = per_muscle

    muscles = {}
    for muscle in muscle_groups.MUSCLE_GROUPS:
        m_sessions = [s for s in window if muscle in signs_by_session[s['id']]]
        if len(m_sessions) < 2:
            muscles[muscle] = dict(status='not_enough_data', reason='fewer_than_2_sessions',
                                    sessions=[_evidence(s, muscle, signs_by_session) for s in m_sessions])
            continue
        if rest is not None and rest >= BREAK_REST_DAYS:
            muscles[muscle] = dict(status='recovering_fine', reason='break',
                                    sessions=[_evidence(s, muscle, signs_by_session) for s in m_sessions[-2:]])
            continue
        a_session, b_session = m_sessions[-2], m_sessions[-1]
        a_day, b_day = local_day.local_day(a_session['date']), local_day.local_day(b_session['date'])
        a_kinds = (set() if _split_by_break(all_days, a_day, b_day)
                   else {sign['kind'] for sign in signs_by_session[a_session['id']][muscle]})
        b_kinds = {sign['kind'] for sign in signs_by_session[b_session['id']][muscle]}
        past = len(b_kinds) >= 2 and len(a_kinds) >= 1
        near = (len(a_kinds) >= 1 and len(b_kinds) >= 1) or len(b_kinds) >= 2
        status = 'past_limit' if past else 'near_limit' if near else 'recovering_fine'
        muscles[muscle] = dict(status=status, reason=None,
                                sessions=[_evidence(a_session, muscle, signs_by_session),
                                          _evidence(b_session, muscle, signs_by_session)])

    return dict(model_version=STATUS_VERSION, provisional=True, cutoff=cutoff_iso,
                rest_days_before_cutoff=rest, volume=volume, muscles=muscles)


# ── MRV range: turning points per muscle group (#338) ─────────────────────────────────────

def _mrv_range(points):
    """dict(low, high, points) from MRV_MIN_POINTS+ turning points, counted by one method; else None."""
    if len(points) < MRV_MIN_POINTS:
        return None
    counts = [p['hard_sets'] for p in points]
    return dict(low=min(counts), high=max(counts), points=len(points))


def _status_at(sessions, credit_for, cut, window_size, checkins, joint_above, tm_rows):
    """`volume_status` as of just after `cut`, narrowing `sessions` and `tm_rows` to it first.

    Pure: no database access. Factored out of `mrv_ranges` (#341) so a replay across several
    cutoffs can share it."""
    cut_day = local_day.local_day(cut)
    sessions_at = [x for x in sessions
                   if local_day.local_day(x['date']) >= cut_day - timedelta(days=LOOKBACK_DAYS + E1RM_DAYS)]
    tm_at = [row for row in tm_rows if coaching_stress.utc_start(row['set_at']) < cut]
    return volume_status(sessions_at, credit_for, cut, window_size, checkins, joint_above, tm_at)


def _point_lifts(window, muscle, method):
    """The lifts in `window` (`_training_sessions` entries) with full credit for `muscle`, most sets
    first, counted the same way as a turning point's `method`: dict(exercise_id, title, hard_sets)."""
    lifts = {}
    for session in window:
        for s, credit in session['working']:
            if credit.get(muscle, 0) < muscle_groups.LARGEST_SHARE_CREDIT:
                continue
            if method == 'rpe_7_plus':
                has_rpe = s['actual_rpe'] is not None and s.get('rpe_source') != 'copied_target'
                if not has_rpe or s['actual_rpe'] < HARD_SET_RPE:
                    continue
            lift = lifts.setdefault(s['exercise_id'].casefold(),
                                    dict(exercise_id=s['exercise_id'], title=s['title'], hard_sets=0.0))
            lift['hard_sets'] += credit[muscle]
    return sorted(lifts.values(), key=lambda x: (-x['hard_sets'], x['title']))


def _range_lifts(points):
    """The lifts across the turning points behind a range, no repeats."""
    lifts = {}
    for point in points:
        for lift in point['lifts']:
            lifts.setdefault(lift['exercise_id'].casefold(), dict(exercise_id=lift['exercise_id'], title=lift['title']))
    return list(lifts.values())


def mrv_ranges(sessions, credit_for, cutoff, window_size, checkins, joint_above, tm_rows):
    """Per-muscle MRV range (#338): the lowest-to-highest hard-set count across the muscle's
    turning points - sessions where its status first becomes Past your limit, after being
    anything else - in the last TURNING_POINT_DAYS. Turning points counted under the
    all_sets_rpe_missing fallback are kept in `fallback_range` and never mixed into `range`.

    Pure: no database access. Re-replays volume_status as of just after each qualifying
    session's start, so a later session's signs can never change an earlier turning point.
    `window_size` is the active microcycle's current day count (#336); it is not replayed
    historically, so every replay uses today's window size, not the one at that past moment."""
    cutoff_iso = cutoff.isoformat()
    if not window_size:
        muscles = {muscle: dict(status='not_enough_data', reason='no_microcycle', turning_points=[],
                                 range=None, fallback_range=None, range_lifts=[], fallback_range_lifts=[])
                   for muscle in muscle_groups.MUSCLE_GROUPS}
        return dict(model_version=MRV_VERSION, provisional=True, cutoff=cutoff_iso,
                    look_back_days=TURNING_POINT_DAYS, muscles=muscles)

    today = local_day.local_day(cutoff)
    earliest = today - timedelta(days=TURNING_POINT_DAYS)
    trained = _training_sessions(sessions, credit_for, cutoff)
    replay_sessions = [s for s in trained if s.get('start_time') and local_day.local_day(s['date']) >= earliest]

    by_id = {s['id']: s for s in trained}
    turning_points = {muscle: [] for muscle in muscle_groups.MUSCLE_GROUPS}
    previous_status = {}
    for s in replay_sessions:
        cut = coaching_stress.utc_start(s['start_time']) + timedelta(seconds=1)
        r = _status_at(sessions, credit_for, cut, window_size, checkins, joint_above, tm_rows)
        credited = {m for _set, credit in s['working'] for m, v in credit.items() if v}
        for muscle in credited:
            status = r['muscles'][muscle]['status']
            if status == 'past_limit' and previous_status.get(muscle) != 'past_limit':
                method = r['volume']['muscles'][muscle]['method']
                window = [by_id[x['id']] for x in r['volume']['window']['sessions']]
                turning_points[muscle].append(dict(
                    session_id=s['id'], date=s['date'],
                    hard_sets=r['volume']['muscles'][muscle]['hard_sets'],
                    method=method, lifts=_point_lifts(window, muscle, method)))
            previous_status[muscle] = status

    muscles = {}
    for muscle in muscle_groups.MUSCLE_GROUPS:
        points = turning_points[muscle]
        counted = [p for p in points if p['method'] == 'rpe_7_plus']
        fallback = [p for p in points if p['method'] == 'all_sets_rpe_missing']
        mrv_range, fallback_range = _mrv_range(counted), _mrv_range(fallback)
        status = 'range' if mrv_range is not None else 'not_enough_data'
        muscles[muscle] = dict(status=status, reason=None if mrv_range is not None else 'fewer_than_2_turning_points',
                                turning_points=points, range=mrv_range, fallback_range=fallback_range,
                                range_lifts=_range_lifts(counted) if mrv_range else [],
                                fallback_range_lifts=_range_lifts(fallback) if fallback_range else [])

    return dict(model_version=MRV_VERSION, provisional=True, cutoff=cutoff_iso,
                look_back_days=TURNING_POINT_DAYS, muscles=muscles)


def _tm_rows(cutoff):
    """training_max_history rows with set_at strictly before cutoff, or [] on a read error."""
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute(
                'SELECT exercise_template_id, e1rm_lb, set_at FROM training_max_history').fetchall()]
    except (sqlite3.Error, OSError):
        return []
    return [row for row in rows if (coaching_stress.utc_start(row['set_at']) or cutoff) < cutoff]


def _load(db, cutoff, days):
    """(sessions, credit_for, n, source): the merged sessions and muscle-split lookup for `cutoff`,
    looking back `days`, plus the active microcycle's day count and its source."""
    today = local_day.local_day(cutoff)
    start = today - timedelta(days=days)
    n, source = window_size()

    import coaching  # avoid a top-level cycle: coaching imports this module (#341).

    local = dict(sets=[], reviews=[])
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            local_day.register(conn)
            conn.execute('BEGIN')
            coaching._read_local_sessions(conn, start, today, local)
    except (sqlite3.Error, OSError):
        local = dict(sets=[], reviews=[])

    sessions = coaching._merged_sessions(db, start, today, local)
    titles = sorted({s['title'] for session in sessions for s in session['sets']})
    credit_for = credit_lookup(db, titles)
    return sessions, credit_for, n, source


def recent_training(db, *, cutoff=None, days=28):
    """(trained, credit_for): training sessions in the last `days` local days, and the muscle-split lookup."""
    cutoff = cutoff or datetime.now(timezone.utc)
    first = local_day.local_day(cutoff) - timedelta(days=days)
    sessions, credit_for, _n, _source = _load(db, cutoff, days)
    trained = [s for s in _training_sessions(sessions, credit_for, cutoff) if local_day.local_day(s['date']) > first]
    return trained, credit_for


def recoverable_volume_status(db, *, cutoff=None):
    """Recoverable-volume status (#337) per muscle group, derived fresh from history, check-ins,
    joint baselines and the current muscle splits."""
    cutoff = cutoff or datetime.now(timezone.utc)
    today = local_day.local_day(cutoff)
    sessions, credit_for, n, source = _load(db, cutoff, LOOKBACK_DAYS + E1RM_DAYS)
    trained = _training_sessions(sessions, credit_for, cutoff)
    window = trained[-n:] if n else []

    checkins = {}
    if window:
        start_date = local_day.local_day(window[0]['date'])
        rows = db.query(DailyReadiness).filter(DailyReadiness.date >= start_date, DailyReadiness.date <= today).all()
        checkins = {r.date: _checkin_dict(r) for r in rows}

    joint_above = {}
    if window:
        all_checkins = joint_baseline.load_checkins(db, database)
        decisions = joint_baseline.load_decisions(db, database)
        window_dates = sorted({local_day.local_day(s['date']) for s in window
                                if local_day.local_day(s['date']) in checkins})
        for region, meta in joint_baseline.REGIONS.items():
            region_decisions = [x for x in decisions if x['region'] == region]
            pairs = [(c['date'], c.get(meta['field'])) for c in all_checkins]
            for day in window_dates:
                state = joint_baseline.replay_region(pairs, region_decisions, day)
                joint_above[(region, day)] = bool(state['today'] and state['today']['above'])

    result = volume_status(sessions, credit_for, cutoff, n, checkins, joint_above, _tm_rows(cutoff))
    if result['volume']['window'] is not None:
        result['volume']['window']['source'] = source
    return result


def recoverable_volume(db, *, cutoff=None):
    """Hard-set counts per muscle group, derived fresh from history and the current splits."""
    cutoff = cutoff or datetime.now(timezone.utc)
    sessions, credit_for, n, source = _load(db, cutoff, LOOKBACK_DAYS)

    result = hard_sets(sessions, credit_for, cutoff, n)
    if result['window'] is not None:
        result['window']['source'] = source
    return result


def _fatigue_inputs(db, start_date, today):
    """(checkins, joint_above) for `start_date`..`today`: the check-in and `above_by_date`
    loading reused by `recoverable_volume_mrv` and `recoverable_volume_replay` (#341)."""
    rows = db.query(DailyReadiness).filter(DailyReadiness.date >= start_date, DailyReadiness.date <= today).all()
    checkins = {r.date: _checkin_dict(r) for r in rows}

    joint_above = {}
    all_checkins = joint_baseline.load_checkins(db, database)
    decisions = joint_baseline.load_decisions(db, database)
    for region, meta in joint_baseline.REGIONS.items():
        region_decisions = [x for x in decisions if x['region'] == region]
        pairs = [(c['date'], c.get(meta['field'])) for c in all_checkins]
        above = joint_baseline.above_by_date(pairs, region_decisions, today)
        for d, v in above.items():
            joint_above[(region, d)] = v
    return checkins, joint_above


def recoverable_volume_mrv(db, *, cutoff=None, size=None):
    """MRV range (#338) per muscle group, derived fresh from history, check-ins and joint
    baselines; nothing is stored, so turning points are re-derived on every call. Replays use
    the current microcycle's day count (#336), not the one active at each past turning point.
    `size`, when given, replaces that day count (#341) - the AI coach replays a finished
    microcycle's own day count rather than whatever microcycle is active now."""
    cutoff = cutoff or datetime.now(timezone.utc)
    today = local_day.local_day(cutoff)
    look_back = TURNING_POINT_DAYS + LOOKBACK_DAYS + E1RM_DAYS
    sessions, credit_for, n, source = _load(db, cutoff, look_back)
    if size is not None:
        n = size

    start_date = today - timedelta(days=look_back)
    checkins, joint_above = _fatigue_inputs(db, start_date, today)

    result = mrv_ranges(sessions, credit_for, cutoff, n, checkins, joint_above, _tm_rows(cutoff))
    result['window_source'] = source
    return result


def recoverable_volume_replay(db, cutoffs, *, size):
    """[volume_status result] as of each cutoff (aware datetimes, oldest first), loaded once (#341).

    History is loaded once for the whole span rather than once per cutoff, since the AI coach
    replays several cutoffs within one finished microcycle. `size` is that microcycle's own day
    count, used at every cutoff (#336's active-microcycle size is not what a past cutoff saw)."""
    today = local_day.local_day(cutoffs[-1])
    days = (today - local_day.local_day(cutoffs[0])).days + LOOKBACK_DAYS + E1RM_DAYS
    sessions, credit_for, _n, _source = _load(db, cutoffs[-1], days)
    checkins, joint_above = _fatigue_inputs(db, today - timedelta(days=days), today)
    tm_rows = _tm_rows(cutoffs[-1])
    return [_status_at(sessions, credit_for, cut, size, checkins, joint_above, tm_rows) for cut in cutoffs]


# ── Provider for training.session_advice (#339) ───────────────────────────────────────────

_MUSCLE_STATUS_RANK = {'past_limit': 0, 'near_limit': 1, 'recovering_fine': 2, 'not_enough_data': 3}
_STATUS_CACHE = {}
_STATUS_CACHE_SECONDS = 600


def pick_main_muscle(credit, status_result):
    """Pure: the lift's main muscle(s) (#339) - those credited a full working set by `credit`
    (`recoverable_volume.credit_lookup`'s per-title result) - and the worse of their #337
    statuses. No main muscle (`no_main_muscle`) when `credit` is None/{} or no muscle reaches
    `muscle_groups.LARGEST_SHARE_CREDIT` (unmapped or conditioning); `status_result` is never
    read in that case. On a tie, the worse status wins; an equal status keeps the first muscle
    in `muscle_groups.MUSCLE_GROUPS` order."""
    main = [m for m in muscle_groups.MUSCLE_GROUPS if credit and credit.get(m, 0) >= muscle_groups.LARGEST_SHARE_CREDIT]
    if not main:
        return dict(status='no_main_muscle', model_version=STATUS_VERSION, main_muscles=[])
    statuses = {m: status_result['muscles'][m]['status'] for m in main}
    muscle = min(main, key=lambda m: _MUSCLE_STATUS_RANK[statuses[m]])
    return dict(status='available', model_version=STATUS_VERSION, cutoff=status_result['cutoff'],
                main_muscles=main, muscle=muscle, muscle_status=statuses[muscle], statuses=statuses,
                reasons={m: status_result['muscles'][m]['reason'] for m in main},
                evidence={m: status_result['muscles'][m]['sessions'] for m in main})


def _cached_status(db, cutoff):
    """`recoverable_volume_status(db, cutoff=cutoff)`, cached for `_STATUS_CACHE_SECONDS` under
    the newest `cutoff` only: the lifts of one workout share a cutoff, so its history loads
    once per workout, not once per lift. A different cutoff drops the old entry and reloads."""
    key = cutoff.isoformat()
    now = time.monotonic()
    cached = _STATUS_CACHE.get(key)
    if cached is not None and now - cached[0] < _STATUS_CACHE_SECONDS:
        return cached[1]
    result = recoverable_volume_status(db, cutoff=cutoff)
    _STATUS_CACHE.clear()
    _STATUS_CACHE[key] = (now, result)
    return result


def main_muscle_status(title, cutoff):
    """Provider for training.session_advice (#339): the lift's main-muscle status as of cutoff."""
    with database.SessionLocal() as db:
        credit = credit_lookup(db, [title])(title)
        if not credit:
            return pick_main_muscle(credit, None)
        return pick_main_muscle(credit, _cached_status(db, cutoff))


# ── Dashboard card (#340) ─────────────────────────────────────────────────────────────────

def card_rows(status, mrv):
    """Dashboard card rows (#340) from a `volume_status` and an `mrv_ranges` result: one row per
    muscle credited in the window, in MUSCLE_GROUPS order. Signs are only given for a muscle near
    or past its limit, and never from before a break the status itself set aside. Pure."""
    volume = status['volume']
    if volume['status'] == 'no_microcycle':
        return []
    window_days = [local_day.local_day(s['date']) for s in volume['window']['sessions']]
    rows = []
    for muscle in muscle_groups.MUSCLE_GROUPS:
        counted = volume['muscles'][muscle]
        if not counted['credited_sets']:
            continue
        state = status['muscles'][muscle]
        sessions = state['sessions'] if state['status'] in ('near_limit', 'past_limit') else []
        if len(sessions) == 2 and _split_by_break(
                window_days, *(local_day.local_day(s['date']) for s in sessions)):
            sessions = sessions[1:]
        ranges = mrv['muscles'][muscle]
        # A range is only comparable with a count made the same way, so follow the row's method.
        kind = 'range' if counted['method'] == 'rpe_7_plus' else 'fallback_range'
        found = ranges[kind]
        row = dict(muscle=muscle, hard_sets=counted['hard_sets'], method=counted['method'],
                   status=state['status'],
                   signs=[dict(date=s['date'], signs=s['signs']) for s in sessions if s['signs']],
                   range=dict(low=found['low'], high=found['high']) if found else None)
        if found:
            row['range_lifts'] = [lift['title'] for lift in ranges.get(kind + '_lifts', [])]
        rows.append(row)
    return rows


def recoverable_volume_card(db, *, cutoff=None):
    """Everything the dashboard's Recoverable volume card shows (#340), as of one cutoff."""
    cutoff = cutoff or datetime.now(timezone.utc)
    status = recoverable_volume_status(db, cutoff=cutoff)
    mrv = recoverable_volume_mrv(db, cutoff=cutoff)
    window, rest = status['volume']['window'], status['rest_days_before_cutoff']
    return dict(provisional=True, cutoff=status['cutoff'], status=status['volume']['status'],
                session_count=window['session_count'] if window else None,
                break_days=rest if rest is not None and rest >= BREAK_REST_DAYS else None,
                rows=card_rows(status, mrv))
