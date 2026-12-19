"""Describe your program in words, and the AI fills in the program setup (#323).

The athlete types an overview of their plan; the AI provider saved in Settings answers with a program setup
as JSON, which this module reads into the same shape the program setup editor uses (rackbook/program_setup.py),
with movements as names. The page matches each name to the athlete's exercise library and leaves any it
cannot match as a "Choose" movement. Nothing here saves anything: the result lands in the editor unsaved.
"""
import json
import re

from rackbook import program_setup

MAX_TEXT_CHARS = 4000
MAX_TITLES = 3000
TITLE_CHARS = 200
# The rows each style uses; Custom names its own.
STYLE_ROWS = dict(linear=['Lifts'], dup=['Heavy', 'Medium', 'Light'], block=['Volume', 'Strength', 'Peak'],
                  conjugate=['ME', 'DE', 'RE'])

INSTRUCTIONS = f"""You turn an athlete's description of their strength program into a program setup for a training app.
Reply with one JSON object and nothing else.

Shape:
{{"style": "conjugate", "day_count": 4, "rows": ["ME", "DE", "RE"],
  "microcycles": [{{"days": {{"1": {{"ME": ["Movement"]}}, "2": {{"ME": ["Movement"], "RE": ["Movement"]}}}}}}]}}

Rules:
- style is one of: linear (rows ["Lifts"]), dup (rows ["Heavy", "Medium", "Light"]), block (rows ["Volume", "Strength", "Peak"]), conjugate (rows ["ME", "DE", "RE"]), or custom, with 1 to {program_setup.MAX_ROWS} short row names of your own (up to {program_setup.ROW_CHARS} characters) when none of the others fit. Use exactly the rows of the style you pick.
- day_count is the number of training days in one microcycle, 2 to 7. Days are numbered 1 to day_count in training order. A microcycle is the athlete's repeating run of training days; it can take any number of calendar days, so never assume weeks.
- microcycles is the loop in order, 1 to {program_setup.MAX_LOOP}. If every microcycle is the same, give one. If movements rotate from one microcycle to the next, give one microcycle for each step of the rotation, until the pattern starts again.
- Each day lists, under its rows, the movements done that day for that kind of work. Leave out days and rows with nothing in them.
- Up to {program_setup.MAX_MICRO_LIFTS} different movements in one microcycle and {program_setup.MAX_LIFTS} in total. Keep to the main lifts and the movements the athlete names.
- When a title in the athlete's exercise library matches a movement, write that title exactly as it appears. Otherwise use the athlete's own name for it.
- Do not add movements, days or microcycles the description does not give."""


class DraftError(Exception):
    """The AI's answer could not be read as a program setup; the message is safe to show."""


def messages(text, titles):
    """The request: the rules and the athlete's exercise library, then their description."""
    library = '\n'.join(dict.fromkeys(' '.join(str(t).split())[:TITLE_CHARS] for t in titles if str(t).strip()))
    system = INSTRUCTIONS + '\n\nThe athlete\'s exercise library, one title per line:\n' + (library or '(empty)')
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': text.strip()}]


def _answer(reply):
    """The JSON object in the reply, allowing for a code fence or a sentence around it."""
    text = re.sub(r'^```(?:json)?|```$', '', (reply or '').strip(), flags=re.MULTILINE).strip()
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise DraftError('The AI didn’t answer with a program setup. Try again, or add more detail.')
    try:
        value = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise DraftError('The AI’s answer couldn’t be read. Try again.') from exc
    if not isinstance(value, dict):
        raise DraftError('The AI’s answer couldn’t be read. Try again.')
    return value


def _rows(style, rows):
    """The style's own rows; rows of the AI's own make it Custom. Returns (style, rows, trimmed)."""
    names = [' '.join(str(r).split()) for r in rows] if isinstance(rows, list) else []
    names = [n for n in names if n]
    if style in STYLE_ROWS:
        if not names or [n.casefold() for n in names] == [r.casefold() for r in STYLE_ROWS[style]]:
            return style, list(STYLE_ROWS[style]), False
        style = 'custom'
    kept = []
    for name in names:
        if len(name) <= program_setup.ROW_CHARS and name.casefold() not in {k.casefold() for k in kept}:
            kept.append(name)
    trimmed = len(kept) != len(names) or len(kept) > program_setup.MAX_ROWS
    return style, kept[:program_setup.MAX_ROWS] or ['Main work'], trimmed


def parse(reply):
    """The AI's answer as {style, day_count, rows, loop, trimmed}; loop maps row -> movement name -> days.

    Anything that does not fit (an unknown day or row, a movement past the limits) is left out and `trimmed`
    says so. Raises DraftError when no movement can be read at all."""
    value = _answer(reply)
    style = str(value.get('style') or '').strip().lower()
    if style not in program_setup.STYLES:
        style = 'custom'
    try:
        day_count = int(value.get('day_count'))
    except (TypeError, ValueError):
        day_count = 0
    if not 2 <= day_count <= 7:
        raise DraftError('The AI couldn’t tell how many training days are in a microcycle. Say how many, then try again.')
    style, rows, trimmed = _rows(style, value.get('rows'))
    by_name = {row.casefold(): row for row in rows}
    micros = value.get('microcycles')
    if not isinstance(micros, list):
        micros = []
    if len(micros) > program_setup.MAX_LOOP:
        micros, trimmed = micros[:program_setup.MAX_LOOP], True
    spelling, loop = {}, []
    for micro in micros:
        days = micro.get('days') if isinstance(micro, dict) else None
        cells = {row: {} for row in rows}
        in_micro = set()
        for day_key, day in (days.items() if isinstance(days, dict) else []):
            try:
                number = int(day_key)
            except (TypeError, ValueError):
                number = 0
            if not 1 <= number <= day_count or not isinstance(day, dict):
                trimmed = True
                continue
            for row_name, names in day.items():
                row = by_name.get(' '.join(str(row_name).split()).casefold())
                if row is None or not isinstance(names, list):
                    trimmed = True
                    continue
                for name in names:
                    name = ' '.join(str(name).split())[:TITLE_CHARS]
                    if not name:
                        continue
                    key = name.casefold()
                    if key not in in_micro and len(in_micro) >= program_setup.MAX_MICRO_LIFTS:
                        trimmed = True
                        continue
                    if key not in spelling:
                        if len(spelling) >= program_setup.MAX_LIFTS:
                            trimmed = True
                            continue
                        spelling[key] = name
                    in_micro.add(key)
                    held = cells[row].setdefault(spelling[key], [])
                    if number not in held:
                        held.append(number)
        for row in cells.values():
            for held in row.values():
                held.sort()
        loop.append(cells)
    if not spelling:
        raise DraftError('No movements could be read from your description. Name the lifts and the days they’re on.')
    return dict(style=style, day_count=day_count, rows=rows, loop=loop, trimmed=trimmed)
