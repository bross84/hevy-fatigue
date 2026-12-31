"""A short digest of the training report for conversations whose coach can look things up (coach tools, step 4).

Pure: no database, Hevy or provider access. It takes the full report coaching.build_report has already
computed (every summary is calculated before anything is cut) and keeps what the coach needs up front:
the plans and which days are done, the last few sessions as exact sets, a line per recent movement, the
check-ins and the stress/progress summaries. Everything else is one lookup away (see coach_tools.py).

Sets are written the way the athlete reads them: weight in kg x reps @RPE ("120x3@8"). Warm-ups and
conditioning are left out and counted. Words the athlete wrote (a skipped day's note, a movement's or a
microcycle's note in a plan, a note typed on a movement while logging) keep the field name `athlete_note`, so
the coach can tell them from the app's own data.
"""
MODE = 'digest'
VERSION = 'training-digest-v1'

PLANS = 3                  # plans outlined, active first (the lookups reach the rest)
RECENT_SESSIONS = 6
RECENT_WINDOWS = 4         # rolling 7-day windows kept in the pattern stress and workload sections
RECENT_MICROCYCLES = 8
TREND_DAYS = 28            # a movement trained within this many days gets a line in movement_trends
KNOWN_MOVEMENTS = 40
RECENT_CHECKINS = 14
RECENT_RECORDS = 6
PRIOR_CONVERSATIONS = 2
PRIOR_TURNS = 2
PRIOR_CHARS = 800
OPENING_TURNS = 2
OPENING_CHARS = 1500
NOTE_CHARS = 300
PLAN_NOTE_CHARS = 600       # a microcycle's own note, where the athlete may describe its intent

# Limitations that only describe sections the digest does not carry; the digest adds its own.
_DROPPED_LIMITATIONS = ('Detail caps:', 'Prior review excerpts:', 'known_movements lists up to')

DIGEST_LIMITATION = (
    'This is a digest, not the full six-month report: plans are outlined (use plan_document for the full prescription), '
    f'the last {RECENT_SESSIONS} sessions are exact sets, movement_trends has one line per movement trained in the '
    f'last {TREND_DAYS} days, and older sessions, recommendation feedback and earlier plans are not included. '
    'Look up what is missing instead of guessing.')


def is_digest(evidence):
    return isinstance(evidence, dict) and evidence.get('mode') == MODE


def number(value):
    """52.5 -> '52.5', 120.0 -> '120', None -> '?'."""
    if value is None:
        return '?'
    text = f'{round(float(value), 1):.1f}'
    return text[:-2] if text.endswith('.0') else text


def set_text(weight, reps, rpe, flag=''):
    """One set as '120x3@8'; an unknown weight or reps shows as '?', and an unknown RPE is left off."""
    out = f"{number(weight)}x{'?' if reps is None else reps}"
    if rpe is not None:
        out += '@' + number(rpe)
    return out + flag


def _planned_text(sets):
    """Planned sets grouped the way the app shows them: '5x4 @8', '1x3 @7, 1x3 @8, 1x3 @9 TS'."""
    groups = []
    for s in sets or []:
        if not isinstance(s, dict):
            continue
        key = (s.get('reps'), s.get('reps_max'), s.get('rpe'), bool(s.get('ts')), s.get('type') or 'normal')
        if groups and groups[-1][0] == key:
            groups[-1][1] += 1
        else:
            groups.append([key, 1])
    parts = []
    for (reps, reps_max, rpe, ts, kind), count in groups:
        span = f'{reps}-{reps_max}' if reps_max and reps_max != reps else f'{reps}'
        text = f'{count}x{span}' + (f' @{number(rpe)}' if rpe is not None else '')
        parts.append(text + (' TS' if ts else '') + ('' if kind == 'normal' else f' {kind}'))
    return ', '.join(parts)


def _note(value, limit=NOTE_CHARS):
    text = ' '.join(str(value).split()) if value else ''
    return text[:limit] or None


def _sessions_of(document):
    return [s for week in (document or {}).get('weeks', []) if isinstance(week, dict)
            for s in week.get('sessions', []) if isinstance(s, dict)]


def _state(row):
    if row is None:
        return 'pending'
    if row.get('outcome') == 'skipped':
        return 'skipped'
    return 'trained' if row.get('hevy_workout_id') else 'marked'


def _planned_movement(exercise):
    out = dict(exercise_template_id=exercise.get('exercise_template_id'), title=exercise.get('title'),
               sets=_planned_text(exercise.get('sets')))
    note = _note(exercise.get('notes') or exercise.get('note'))
    if note:
        out['athlete_note'] = note
    return out


def _planned_day(number_, session, row):
    day = dict(day=number_, name=session.get('name') or f'Day {number_}', state=_state(row), planned=[
        _planned_movement(e) for e in session.get('exercises', []) if isinstance(e, dict)])
    if day['state'] == 'skipped' and row.get('note'):
        day['athlete_note'] = _note(row['note'])
    return day


def plan_outline(plans, completions, *, limit=PLANS):
    """The plans that are not archived, each day with its state and the planned sets, in the order given."""
    done = {}
    for row in completions or []:
        done[(row.get('mesocycle_id'), row.get('session_id'))] = row
    outline = []
    for plan in plans or []:
        if plan.get('archived'):
            continue
        document = plan.get('document') or {}
        item = dict(plan_id=plan.get('id'), name=document.get('name'), cycle=document.get('cycle'),
                    week=document.get('week'), active=bool(plan.get('active')), revision=plan.get('revision'))
        note = _note(document.get('notes'), PLAN_NOTE_CHARS)
        if note:
            item['athlete_note'] = note
        item['days'] = [_planned_day(i, s, done.get((plan.get('id'), s.get('id'))))
                        for i, s in enumerate(_sessions_of(document), 1)]
        outline.append(item)
        if len(outline) >= limit:
            break
    return outline


def session_lines(session):
    """One session as its movements with their working sets written out."""
    groups, skipped = {}, 0
    for s in session.get('sets', []):
        if s.get('role') == 'warmup' or s.get('conditioning'):
            skipped += 1
            continue
        group = groups.setdefault(s.get('exercise_id'), dict(exercise_id=s.get('exercise_id'), title=s.get('title'), sets=[]))
        group['sets'].append(set_text(s.get('weight_kg'), s.get('reps'), s.get('actual_rpe'),
                                      ' TS' if s.get('role') == 'top_set' else ''))
    notes = session.get('athlete_notes') or {}
    for group in groups.values():
        note = _note(notes.get(group['exercise_id']))
        if note:
            group['athlete_note'] = note
    out = dict(id=session.get('id'), date=session.get('date'), title=session.get('title'), source=session.get('source'),
               movements=list(groups.values()))
    if skipped:
        out['warmup_or_conditioning_sets_not_listed'] = skipped
    return out


def _round(value, places=1):
    return round(value, places) if isinstance(value, float) else value


def _trend(exercise):
    stress = exercise.get('stress') or {}
    progress = exercise.get('progress') or {}
    micro = exercise.get('microcycles') or {}
    load = micro.get('load_trend') or {}
    typical = stress.get('typical_session') or {}
    week = stress.get('rolling_7_day') or {}
    latest = stress.get('latest_session') or {}
    return dict(
        exercise_id=exercise.get('exercise_id'), title=exercise.get('title'), exposures=exercise.get('exposure_count'),
        last_date=exercise.get('last_date'), days_since_last=exercise.get('days_since_last'),
        progress=progress.get('status'), load_trend=load.get('status'), load_change_pct=_round(load.get('change_pct')),
        same_load_streak=micro.get('same_load_streak'),
        mean_rpe_error=_round((exercise.get('entered_target_comparisons') or {}).get('mean_rpe_error'), 2),
        stress=dict(status=stress.get('status'), latest_session=latest.get('status'), latest_total=_round(latest.get('total')),
                    usual_low=_round(typical.get('usual_low')), usual_high=_round(typical.get('usual_high')),
                    rolling_7_day_total=_round(week.get('total'))))


def _without_none(value):
    if isinstance(value, dict):
        return {k: _without_none(v) for k, v in value.items() if v is not None}
    return value


def movement_trends(exercises):
    recent = [e for e in exercises or [] if (e.get('days_since_last') if e.get('days_since_last') is not None else 10**6) <= TREND_DAYS]
    recent.sort(key=lambda e: (e.get('days_since_last') or 0, str(e.get('exercise_id'))))
    return [_without_none(_trend(e)) for e in recent]


def _pattern_stress(index):
    if not isinstance(index, dict):
        return index
    return dict(index, windows=(index.get('windows') or [])[-RECENT_WINDOWS:])


def _microcycle_summary(summary):
    if not isinstance(summary, dict):
        return summary
    return dict(summary, microcycles=(summary.get('microcycles') or [])[-RECENT_MICROCYCLES:])


def prior_excerpts(excerpts):
    """Prior review excerpts cut to the digest's size; newest first, the input is not changed."""
    return [dict(id=r.get('id'), evidence_date=r.get('evidence_date'), turns=[
        dict(message=(t.get('message') or '')[:PRIOR_CHARS], response=(t.get('response') or '')[:PRIOR_CHARS])
        for t in (r.get('turns') or [])[-PRIOR_TURNS:]]) for r in (excerpts or [])[:PRIOR_CONVERSATIONS]]


def condense(report):
    """The digest of a full report (the report is not changed)."""
    limits = [t for t in report.get('limitations', []) if not t.startswith(_DROPPED_LIMITATIONS)]
    limits.append(f'known_movements lists up to {KNOWN_MOVEMENTS} movements from this window and saved plans (most recent first); '
                  'proposals may use these ids or any id in the live exercise_library.')
    limits.append('Prior conversations: the latest two, last two completed turns each, at most '
                  f'{PRIOR_CHARS} characters per message. They are historical claims, not verified outcomes.')
    limits.append(DIGEST_LIMITATION)
    result = dict(
        version=report.get('version'), mode=MODE, digest_version=VERSION, captured_at=report.get('captured_at'),
        window=report.get('window'), monitoring_context=report.get('monitoring_context'),
        stress_model=report.get('stress_model'), coverage=report.get('coverage'),
        available_equipment=report.get('available_equipment'),
        plans=plan_outline(report.get('saved_plans'), report.get('plan_completions')),
        recent_sessions=[session_lines(s) for s in (report.get('recent_sessions') or [])[-RECENT_SESSIONS:]],
        movement_trends=movement_trends(report.get('exercises')),
        pattern_stress_index=_pattern_stress(report.get('pattern_stress_index')),
        progress_summary=report.get('progress_summary'),
        microcycle_summary=_microcycle_summary(report.get('microcycle_summary')),
        workload_windows=(report.get('workload_windows') or [])[-RECENT_WINDOWS:],
        daily_checkins=(report.get('daily_checkins') or [])[-RECENT_CHECKINS:],
        pretraining_checkins=(report.get('pretraining_checkins') or [])[-RECENT_RECORDS:],
        motivation_checkins=(report.get('motivation_checkins') or [])[-RECENT_RECORDS:],
        confirmed_session_checkins=(report.get('confirmed_session_checkins') or [])[-RECENT_RECORDS:],
        proposal_outcomes=report.get('proposal_outcomes'),
        known_movements=(report.get('known_movements') or [])[:KNOWN_MOVEMENTS],
        prior_review_excerpts=prior_excerpts(report.get('prior_review_excerpts')),
        references=report.get('references'), limitations=limits)
    if 'recoverable_volume' in report:
        result['recoverable_volume'] = report['recoverable_volume']
    return result


def week_digest(context):
    """The weekly-call context in digest form: each planned day beside what was logged, not the full documents.

    `context` is weekly_coaching.week_context's result. The planned microcycle is laid out day by day with its
    state and planned sets; the sets actually logged for a day follow as written-out lists. A movement swapped on
    the day shows up as a logged movement with no planned twin, which is what the coach needs to see."""
    plan = context.get('plan') or {}
    done = {c.get('session_id'): c for c in context.get('completions', [])}
    logged = {w.get('session_id'): w for w in context.get('actual_workouts', [])}
    days = []
    for i, session in enumerate(_sessions_of(plan), 1):
        row = done.get(session.get('id'))
        day = _planned_day(i, session, row)
        if row and row.get('workout_start'):
            day['started_at'] = row['workout_start']
        workout = logged.get(session.get('id'))
        if workout:
            groups = {}
            for s in workout.get('sets', []):
                if s.get('set_type') == 'warmup':
                    continue
                g = groups.setdefault(s.get('exercise_template_id'), dict(
                    exercise_template_id=s.get('exercise_template_id'), title=s.get('exercise_title'), sets=[]))
                flag = ' failure' if s.get('set_type') == 'failure' else ''
                g['sets'].append(set_text(s.get('weight_kg'), s.get('reps'), s.get('rpe'), flag))
            day['logged'] = list(groups.values())
        days.append(day)
    opening = [dict(sequence=t.get('sequence'), message=(t.get('message') or '')[:OPENING_CHARS],
                    response=(t.get('response') or '')[:OPENING_CHARS])
               for t in (context.get('opening_discussion') or [])[-OPENING_TURNS:]]
    keep = ('plan_id', 'kind', 'label', 'plan_revision', 'current_checkin', 'saved_workout_count',
            'manually_marked_count', 'skipped_count', 'skipped_sessions', 'opening_review_id', 'next_week')
    out = {k: context.get(k) for k in keep}
    out.update(version=VERSION, days=days, opening_discussion=opening,
               limitations=list(context.get('limitations') or []) + [
                   'days lays the planned microcycle out beside the sets logged for each day (weight_kg x reps @RPE, warm-ups '
                   'left out). Use the microcycle lookup for the full detail and plan_document for the saved prescription. '
                   f'Opening discussion is the latest {OPENING_TURNS} completed turns, at most {OPENING_CHARS} characters each.'])
    return out
