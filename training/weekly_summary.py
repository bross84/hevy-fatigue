"""The weekly-summary-v1 block a weekly coaching call reply ends with: a verdict, a short plain-language
take and watch line, and the reasons behind movements that changed. Display text only: it is never stored
in a plan, never shown on the Log page, and never used to accept, undo or apply anything. Parsing is pure
and writes nothing; unknown exercise_template_ids are dropped rather than rejecting the whole block.
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import plan_proposals

FENCE = 'weekly-summary-v1'
MAX_REPLY_CHARS = 80_000
MAX_BLOCK_CHARS = 10_000
MAX_REASONS = 30
BLOCK = re.compile(r'```' + re.escape(FENCE) + r'[ \t]*\r?\n(.*?)```', re.DOTALL)


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    day: int = Field(ge=1)
    exercise_template_id: str = Field(min_length=1, max_length=200)
    tag: Literal['stress', 'trend', 'checkin', 'joints', 'volume']
    why: str = Field(min_length=1, max_length=120)


class WeeklySummary(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal['weekly-summary-v1']
    verdict: Literal['keep', 'adjust', 'new']
    take: str = Field(min_length=1, max_length=240)
    watch: str = Field(default='', max_length=160)
    reasons: list[Reason] = Field(default_factory=list, max_length=MAX_REASONS)


def parse(conn, text):
    """The validated weekly-summary-v1 block in a reply, or None. Pure reads; writes nothing.

    At most one block per reply; anything invalid (missing, duplicated, oversized, malformed or
    carrying an unexpected field) returns None rather than a partial result. A reason naming a
    movement this install does not know is dropped; the rest of the block still returns."""
    if not isinstance(text, str) or len(text) > MAX_REPLY_CHARS:
        return None
    blocks = BLOCK.findall(text)
    if len(blocks) != 1 or len(blocks[0]) > MAX_BLOCK_CHARS:
        return None
    try:
        summary = WeeklySummary.model_validate(json.loads(blocks[0]))
    except (json.JSONDecodeError, ValidationError):
        return None
    known = plan_proposals.movement_titles(conn)
    reasons = [r.model_dump() for r in summary.reasons if r.exercise_template_id in known]
    return dict(version=summary.version, verdict=summary.verdict, take=summary.take, watch=summary.watch,
                reasons=reasons)
