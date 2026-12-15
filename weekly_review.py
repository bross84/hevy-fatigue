"""Week in review: a computed, no-AI summary of a finished microcycle for the Dashboard card.

Pure glue over coaching.build_report. It never re-derives stress, progress or microcycle rules;
every number comes from the existing report. The stress label/streak rule below is a display-only
heuristic for this card (not the stress model, score, trial or any recommendation) and must not
change any of those.
"""
import coaching
import coaching_stress
import database as host_database
import joint_baseline
from rackbook import local_day

# Display-only heuristics for the card's stress label; they do not change the stress model,
# score, trial or any recommendation.
STRESS_HIGH_RATIO = 1.25   # latest window above this multiple of the usual median reads "High"
STRESS_LOW_RATIO = 0.75    # latest window below this multiple of the usual median reads "Low"
MIN_HIGH_STREAK = 2        # a "High" streak is only called out from this many trained windows

CONTEXT_LIMIT = 10_000_000  # large enough that build_report trims nothing this card reads


def _word(value):
    if value <= 1:
        return 'Low'
    if value == 2:
        return 'Moderate'
    return 'High'


def _checkins_block(daily_checkins, first_date, last_date, no_flags):
    window = [c for c in daily_checkins if first_date <= c['date'] <= last_date]
    tiredness = [c['tiredness'] for c in window if c['tiredness'] is not None]
    joints = [max(c['joint_upper'] or 0, c['joint_lower'] or 0) for c in window
              if c['joint_upper'] is not None or c['joint_lower'] is not None]
    return dict(
        days_with_checkins=len(window),
        tiredness=None if not tiredness else dict(min=min(tiredness), max=max(tiredness), word=_word(max(tiredness))),
        joints=None if not joints else dict(min=min(joints), max=max(joints), word=_word(max(joints)), no_flags=no_flags))


def _stress_block(index):
    if index.get('status') != 'available':
        return {p: dict(latest=None, median=None, label=None, high_streak=0, provisional=True)
                for p in coaching_stress.PATTERNS}
    windows, typical = index['windows'], index['typical_window']
    out = {}
    for p in coaching_stress.PATTERNS:
        median, provisional = typical[p]['median'], typical[p]['provisional']
        latest = windows[-1]['patterns'][p]['total']
        if median is None or provisional:
            out[p] = dict(latest=round(latest, 2), median=median, label=None, high_streak=0, provisional=True)
            continue
        high_cut, low_cut = median * STRESS_HIGH_RATIO, median * STRESS_LOW_RATIO
        label = 'High' if latest > high_cut else 'Low' if latest < low_cut else 'Normal'
        streak = 0
        for window in reversed(windows):
            if not window['trained'] or window['patterns'][p]['total'] <= high_cut:
                break
            streak += 1
        out[p] = dict(latest=round(latest, 2), median=median, label=label,
                       high_streak=streak if streak >= MIN_HIGH_STREAK else 0, provisional=False)
    return out


def _find_microcycle(summary, plan_id):
    return next((entry for entry in summary if entry.get('plan_id') == plan_id), None)


def _sets_delta(summary, target):
    for earlier in reversed(summary[:summary.index(target)]):
        if earlier['source'] == 'plan' and earlier['skipped_sessions'] == 0:
            return target['working_sets'] - earlier['working_sets']
    return None


def _block_of(saved_plans, plan_id):
    """(program name, cycle) a plan belongs to, or None when the plan does not name a program."""
    document = next((p['document'] for p in saved_plans if p['id'] == plan_id), None) or {}
    program = (document.get('program_name') or '').strip()
    return (program, document.get('cycle') or 1) if program else None


def _chart_microcycles(summary, saved_plans, plan_id):
    """The microcycles the chart shows: the target's own programming block (same program and cycle), up to six.

    An earlier program's weeks are a different block and do not belong in this one's comparison. A plan
    that names no program has no block to filter by, so it keeps the plain last-six behavior."""
    entries = [entry for entry in summary if entry['source'] == 'plan']
    block = _block_of(saved_plans, plan_id)
    if block is not None:
        entries = [entry for entry in entries if _block_of(saved_plans, entry.get('plan_id')) == block]
    return [dict(name=entry['microcycle'], working_sets=entry['working_sets'],
                 skipped_sessions=entry['skipped_sessions'], current=entry.get('plan_id') == plan_id,
                 days=entry.get('days', [])) for entry in entries[-6:]]


def _top_progressing(exercises):
    best = None
    for exercise in exercises:
        progress = exercise.get('progress') or {}
        if progress.get('status') != 'progressing':
            continue
        if best is None or progress['change_pct'] > best[1]:
            best = (exercise['title'], progress['change_pct'])
    return best


def _gaps(progress_summary, pattern_stress_index):
    gaps = []
    counts = progress_summary.get('movements', {})
    total, insufficient = sum(counts.values()), counts.get('insufficient_evidence', 0)
    if total and insufficient == total:
        gaps.append(f'All {total} movements too new to judge')
    elif insufficient:
        gaps.append(f'{insufficient} movements too new to judge')
    if pattern_stress_index.get('status') != 'available':
        gaps.append('Usual stress range not set yet')
    elif all(window['provisional'] for window in pattern_stress_index['typical_window'].values()):
        gaps.append('Usual stress range not set yet')
    return gaps


def review(db, plan_id, *, today=None):
    """The computed Week in review for one finished microcycle. Raises ValueError for an unknown plan id."""
    today = today or local_day.local_today()
    report = coaching.build_report(db, today=today, context_limit=CONTEXT_LIMIT, microcycle_days=True)
    summary = report['microcycle_summary']['microcycles']
    target = _find_microcycle(summary, plan_id)
    if target is None:
        raise ValueError(f'No microcycle {plan_id} in the review window.')
    no_flags = joint_baseline.current_status(db, host_database, today).get('call') is None
    microcycles = _chart_microcycles(summary, report['saved_plans'], plan_id)
    progressing = _top_progressing(report['exercises'])
    return dict(
        microcycle=dict(
            plan_id=plan_id, name=target['microcycle'], first_date=target['first_date'], last_date=target['last_date'],
            planned_sessions=target['planned_sessions'], completed_sessions=target['completed_sessions'],
            skipped_sessions=target['skipped_sessions'], pending_sessions=target['pending_sessions'],
            working_sets=target['working_sets'], sets_delta=_sets_delta(summary, target)),
        microcycles=microcycles,
        checkins=_checkins_block(report['daily_checkins'], target['first_date'], target['last_date'], no_flags),
        stress=_stress_block(report['pattern_stress_index']),
        trends=dict(counts=report['progress_summary']['movements'],
                    top_progressing=None if progressing is None else dict(title=progressing[0], change_pct=progressing[1])),
        gaps=_gaps(report['progress_summary'], report['pattern_stress_index']))
