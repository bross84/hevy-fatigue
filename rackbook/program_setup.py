"""The athlete's program setup (#316): how their main lifts rotate from one microcycle to the next.

One saved setup per athlete, in the logging database beside the microcycles it describes. It is a grid:
for each microcycle of a repeating loop, which kind of work (a row, named in the athlete's own words) each
chosen lift gets, and on which days (numbered from 1). Nothing here reads notes or guesses from labels; the coach is
told the grid as facts and judges effort from reps, RPE and check-ins (see coaching.program_block).

Where the athlete is in the loop follows the microcycle number within the cycle. An anchor ("Where are you
now?") ties one microcycle of a cycle to one loop microcycle; later microcycles of that cycle count forward
from it, and a cycle without an anchor starts the loop at its first microcycle.
"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .config import database_path
from .database import get_db

STYLES = ('linear', 'dup', 'block', 'conjugate', 'custom')
STYLE_NAMES = dict(linear='Linear', dup='DUP', block='Block', conjugate='Conjugate', custom='Custom')
# A conjugate setup rotates many variations through the loop, but any one microcycle names only a few; the
# coach is told the latest and next microcycles, so its size follows the per-microcycle limit.
MAX_LIFTS = 40
MAX_MICRO_LIFTS = 10
MAX_ROWS = 5
MAX_LOOP = 24
ROW_CHARS = 24
COACH_TITLE_CHARS = 60


class SetupError(Exception):
    """A request the athlete can correct; the message is safe to show."""
    def __init__(self, message, status=409):
        self.status = status
        super().__init__(message)


class Lift(BaseModel):
    exercise_template_id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)


class Anchor(BaseModel):
    """Microcycle `micro` of cycle `cycle` is loop microcycle `grid`; the athlete is on day `day` of it."""
    cycle: int = Field(ge=1, le=9999)
    micro: int = Field(ge=1, le=9999)
    grid: int = Field(ge=1, le=MAX_LOOP)
    day: int | None = Field(default=None, ge=1, le=7)


class SetupInput(BaseModel):
    style: Literal['linear', 'dup', 'block', 'conjugate', 'custom']
    day_count: int = Field(ge=2, le=7)
    lifts: list[Lift] = Field(min_length=1, max_length=MAX_LIFTS)
    rows: list[str] = Field(min_length=1, max_length=MAX_ROWS)
    # One entry per loop microcycle: row name -> exercise_template_id -> day numbers (1 = the first day).
    loop: list[dict[str, dict[str, list[int]]]] = Field(min_length=1, max_length=MAX_LOOP)
    anchor: Anchor | None = None

    @model_validator(mode='after')
    def consistent(self):
        self.rows = [' '.join(str(r).split()) for r in self.rows]
        if any(not r for r in self.rows):
            raise ValueError('Every row needs a name')
        if any(len(r) > ROW_CHARS for r in self.rows):
            raise ValueError(f'Row names are limited to {ROW_CHARS} characters')
        if len({r.casefold() for r in self.rows}) != len(self.rows):
            raise ValueError('Row names must be different')
        ids = [lift.exercise_template_id for lift in self.lifts]
        if len(set(ids)) != len(ids):
            raise ValueError('Each movement can be chosen once')
        loop = []
        for micro in self.loop:
            if not set(micro).issubset(self.rows):
                raise ValueError('The grid names a row that is not in the setup')
            cleaned = {}
            for row in self.rows:
                cells = micro.get(row) or {}
                if not set(cells).issubset(ids):
                    raise ValueError('The grid names a movement that is not in the setup')
                kept = {}
                for lift_id in ids:
                    days = cells.get(lift_id) or []
                    if any(not 1 <= d <= self.day_count for d in days):
                        raise ValueError(f'Days must be between 1 and {self.day_count}')
                    if days:
                        kept[lift_id] = sorted(set(days))
                cleaned[row] = kept
            if len({lift_id for kept in cleaned.values() for lift_id in kept}) > MAX_MICRO_LIFTS:
                raise ValueError(f'Up to {MAX_MICRO_LIFTS} movements in one microcycle')
            loop.append(cleaned)
        if not any(cells for micro in loop for cells in micro.values()):
            raise ValueError('Pick a day for at least one movement')
        self.loop = loop
        if self.anchor and self.anchor.grid > len(self.loop):
            raise ValueError('Where you are now must be one of the loop microcycles')
        if self.anchor and self.anchor.day and self.anchor.day > self.day_count:
            raise ValueError('The day you are on must be one of the days in a microcycle')
        return self


class SetupView(BaseModel):
    setup: SetupInput | None
    saved_at: str | None
    position: dict


def ensure_schema(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS program_setup ('
                 'id INTEGER PRIMARY KEY CHECK (id = 1), document TEXT NOT NULL, saved_at TEXT NOT NULL)')


def grid_for(setup, cycle, micro):
    """The loop microcycle (1-based) that microcycle `micro` of cycle `cycle` follows."""
    length = len(setup['loop'])
    anchor = setup.get('anchor')
    if anchor and anchor['cycle'] == cycle:
        return (anchor['grid'] - 1 + micro - anchor['micro']) % length + 1
    return (micro - 1) % length + 1


def _stored(conn):
    row = conn.execute('SELECT document, saved_at FROM program_setup WHERE id = 1').fetchone()
    if row is None:
        return None, None
    return SetupInput.model_validate(json.loads(row['document'])).model_dump(), row['saved_at']


def _next_day(conn, plan_id, document):
    """The first day not yet trained or skipped, or None when every day is done."""
    sessions = [s for week in document.get('weeks', []) for s in week.get('sessions', [])]
    done = {r['session_id'] for r in conn.execute(
        'SELECT session_id FROM mesocycle_completions WHERE mesocycle_id = ?', (plan_id,))}
    pending = [i for i, s in enumerate(sessions, 1) if s.get('id') not in done]
    return pending[0] if pending else (None if sessions else 1)


def latest_microcycle(conn):
    """The saved microcycle furthest along (highest cycle, then microcycle number), or None."""
    best = None
    for row in conn.execute('SELECT id, document FROM mesocycles WHERE archived = 0'):
        try:
            document = json.loads(row['document'])
        except (TypeError, ValueError):
            continue
        key = (int(document.get('cycle') or 1), int(document.get('week') or 1))
        if best is None or key > best[0]:
            best = (key, row['id'], document)
    if best is None:
        return None
    (cycle, micro), plan_id, document = best
    next_day = _next_day(conn, plan_id, document)
    return dict(cycle=cycle, micro=micro, name=document.get('name') or '', finished=next_day is None, next_day=next_day)


def current_day(setup, latest):
    """The day the athlete is on in their latest microcycle: what they said, moved on by what they have logged."""
    if latest is None or latest['finished']:
        return None
    anchor = (setup or {}).get('anchor') or {}
    said = anchor.get('day') if (anchor.get('cycle'), anchor.get('micro')) == (latest['cycle'], latest['micro']) else None
    return max(said or 0, latest['next_day'] or 0) or None


def position(conn, setup):
    """Where the athlete is: the latest saved microcycle, the one after it, and whether to ask about the loop."""
    latest = latest_microcycle(conn)
    if latest is None:
        nxt = dict(cycle=1, micro=1)
    else:
        nxt = dict(cycle=latest['cycle'], micro=latest['micro'] + 1)
    if setup:
        if latest:
            latest = dict(latest, grid=grid_for(setup, latest['cycle'], latest['micro']), day=current_day(setup, latest))
        nxt['grid'] = grid_for(setup, nxt['cycle'], nxt['micro'])
    anchor = (setup or {}).get('anchor')
    # Ask "Where are you now?" when saved microcycles exist in a cycle the setup has not been told about.
    ask = bool(setup and latest and (not anchor or anchor['cycle'] < latest['cycle']))
    return dict(latest=latest, next=nxt, ask=ask)


def _view(conn):
    setup, saved_at = _stored(conn)
    return dict(setup=setup, saved_at=saved_at, position=position(conn, setup))


def read():
    with get_db() as conn:
        ensure_schema(conn)
        return _view(conn)


def save(data: SetupInput):
    """Replace the setup. The first save with microcycles already saved must say where the athlete is now."""
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        ensure_schema(conn)
        latest = latest_microcycle(conn)
        document = data.model_dump()
        if document['anchor'] is None:
            if latest:
                raise SetupError('Choose which loop microcycle matches your latest microcycle.', 422)
            document['anchor'] = dict(cycle=1, micro=1, grid=1)
        conn.execute('INSERT INTO program_setup (id, document, saved_at) VALUES (1, ?, ?) '
                     'ON CONFLICT(id) DO UPDATE SET document = excluded.document, saved_at = excluded.saved_at',
                     (json.dumps(document, separators=(',', ':')), datetime.now(timezone.utc).isoformat()))
        return _view(conn)


def set_anchor(anchor: Anchor):
    """Answer "Where are you now?" for a new cycle without editing the rest of the setup."""
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        ensure_schema(conn)
        setup, _ = _stored(conn)
        if setup is None:
            raise SetupError('Set up your program first.', 404)
        if anchor.grid > len(setup['loop']):
            raise SetupError('Where you are now must be one of the loop microcycles.', 422)
        setup['anchor'] = anchor.model_dump()
        conn.execute('UPDATE program_setup SET document = ?, saved_at = ? WHERE id = 1',
                     (json.dumps(setup, separators=(',', ':')), datetime.now(timezone.utc).isoformat()))
        return _view(conn)


def _lineup(setup, grid):
    """By lift, in the setup's order: which rows it is in for this loop microcycle, and on which days."""
    micro = setup['loop'][grid - 1]
    lineup = []
    for lift in setup['lifts']:
        work = [dict(row=row, days=micro[row][lift['exercise_template_id']])
                for row in setup['rows'] if lift['exercise_template_id'] in micro.get(row, {})]
        if work:
            lineup.append(dict(lift=lift['title'][:COACH_TITLE_CHARS], work=work))
    return lineup


def facts(conn):
    """What the coach is told about the program, or None when no setup is saved. Read only."""
    try:
        setup, _ = _stored(conn)
    except sqlite3.OperationalError:
        return None  # the table is created on first use; until then there is no setup
    if setup is None:
        return None
    where = position(conn, setup)
    microcycles = []
    latest = where['latest']
    if latest:
        state = ('finished' if latest['finished'] else
                 f"in progress, on day {latest['day']}" if latest.get('day') else 'in progress')
        microcycles.append(dict(role='latest', cycle=latest['cycle'], micro=latest['micro'], plan_name=latest['name'],
                                state=state, grid=latest['grid'],
                                lineup=_lineup(setup, latest['grid'])))
    nxt = where['next']
    microcycles.append(dict(role='next', cycle=nxt['cycle'], micro=nxt['micro'], plan_name=None, state='not saved yet',
                            grid=nxt['grid'], lineup=_lineup(setup, nxt['grid'])))
    length = len(setup['loop'])
    return dict(style=setup['style'], style_name=STYLE_NAMES[setup['style']], day_count=setup['day_count'],
                rows=setup['rows'], loop_length=length, microcycles=microcycles,
                loop_finished=bool(length > 1 and latest and latest['finished'] and latest['grid'] == length),
                anchor_pending=where['ask'])


def coach_facts():
    """facts() from a read-only connection, for the coach on the host. None when unreadable or not set up."""
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            return facts(conn)
    except sqlite3.Error:
        return None


def reserve_facts():
    """Facts of the largest size the limits allow, for budget checks that must leave room for a later edit."""
    rows = ['x' * ROW_CHARS for _ in range(MAX_ROWS)]
    lineup = [dict(lift='x' * COACH_TITLE_CHARS, work=[dict(row=row, days=list(range(1, 8))) for row in rows])
              for _ in range(MAX_MICRO_LIFTS)]
    microcycles = [dict(role=role, cycle=9999, micro=9999, plan_name='x' * 120, state='not saved yet',
                        grid=MAX_LOOP, lineup=lineup) for role in ('latest', 'next')]
    return dict(style='conjugate', style_name='Conjugate', day_count=7, rows=rows, loop_length=MAX_LOOP,
                microcycles=microcycles, loop_finished=True, anchor_pending=True)
