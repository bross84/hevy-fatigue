"""Custom exercises: saved here first, usable at once; a background worker (exercise_backup)
adds the Hevy copy later. Frozen intent, no automatic repost, independent movement history."""
import json
import os
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import local_exercises
from .database import get_db

ExerciseType = Literal['weight_reps', 'reps_only', 'bodyweight_reps', 'bodyweight_assisted_reps', 'duration', 'weight_duration', 'distance_duration', 'short_distance_weight']
Equipment = Literal['none', 'barbell', 'dumbbell', 'kettlebell', 'machine', 'plate', 'resistance_band', 'suspension', 'other']
Muscle = Literal['abdominals', 'shoulders', 'biceps', 'triceps', 'forearms', 'quadriceps', 'hamstrings', 'calves', 'glutes', 'abductors', 'adductors', 'lats', 'upper_back', 'traps', 'lower_back', 'chest', 'cardio', 'neck', 'full_body', 'other']


class CreationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    title: str = Field(min_length=1, max_length=150)
    exercise_type: ExerciseType
    equipment_category: Equipment
    muscle_group: Muscle
    other_muscles: list[Muscle] = Field(default_factory=list, max_length=19)
    source_id: str | None = Field(default=None, max_length=200)

    @field_validator('title')
    @classmethod
    def clean_title(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Enter an exercise name.')
        return value

    @model_validator(mode='after')
    def muscles(self):
        if len(set(self.other_muscles)) != len(self.other_muscles) or self.muscle_group in self.other_muscles:
            raise ValueError('Secondary muscles must be distinct and exclude the primary muscle.')
        return self


def writes_enabled():
    """Whether the Hevy copy can be sent. Saving an exercise here never needs it."""
    return os.environ.get('HEVY_WRITES_ENABLED', '0') == '1' and os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') != '1'


MESSAGES = {
    'queued': 'Saved here. The Hevy copy will be added in the background.',
    'sending': 'Saved here. Adding the Hevy copy now.',
    'backed_up': 'Saved here and in Hevy.',
    'needs_check': 'Saved here. Hevy did not confirm the copy; check Hevy before sending again.',
    'rejected': 'Saved here. Hevy did not accept the copy.',
    'off': 'Saved here. The Hevy copy is off for now.',
}


def status(identity):
    with closing(get_db()) as conn:
        row = conn.execute('SELECT * FROM exercise_creations WHERE id=?', (str(identity),)).fetchone()
    if not row:
        raise LookupError('Creation attempt not found.')
    keyed = bool(row['local_keyed'])
    return {'request_id': row['id'], 'local_id': row['id'],
            # The ID every record uses: the local ID for an exercise made here, else the Hevy ID.
            'exercise_id': row['id'] if keyed else row['remote_id'],
            'hevy_id': row['remote_id'], 'state': row['backup_state'], 'backup_state': row['backup_state'],
            'backup_error': row['backup_error'], 'message': MESSAGES.get(row['backup_state'], 'Saved here.'),
            'title': json.loads(row['payload'])['title']}


def _source(conn, source_id):
    """The local record of the exercise being duplicated (by record key or Hevy ID), or None."""
    return conn.execute('SELECT * FROM local_exercises WHERE id=? OR hevy_id=?', (source_id, source_id)).fetchone()


def create(data, client=None):
    """Save the exercise here and queue its Hevy copy. Hevy is never called and writes need not be enabled.
    `client` is accepted for older callers."""
    identity = str(data.request_id)
    body = data.model_dump(mode='json', exclude={'request_id'})
    payload = json.dumps(body, sort_keys=True)
    with closing(get_db()) as conn:
        old = conn.execute('SELECT * FROM exercise_creations WHERE id=?', (identity,)).fetchone()
    if old:
        if old['payload'] != payload:
            raise ValueError('This creation ID already belongs to different exercise details.')
        return status(identity)
    prefs = {}
    with closing(get_db()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        if local_exercises.title_taken(conn, data.title, identity):
            raise ValueError('That exercise name already exists. Choose a distinct name or select the existing exercise.')
        if data.source_id:
            source = _source(conn, data.source_id)
            if source is None:
                raise ValueError('The exercise to copy was not found.')
            if source['title'].strip().casefold() == data.title.casefold():
                raise ValueError('Give the duplicate a distinct name.')
            if source['exercise_type'] == data.exercise_type and source['equipment'] == data.equipment_category:
                # Only equipment/rest/display increments; strength records and sources are never inherited.
                ref = conn.execute('SELECT step_kg,step_lb,bar_kg,chain_kg,rest_sec,weight_unit FROM exercise_refs WHERE exercise_template_id=?',
                                   (data.source_id,)).fetchone()
                prefs = dict(ref) if ref else {}
        now, stamp = time.time(), datetime.now(timezone.utc).isoformat()
        # One transaction: the creation record, the local exercise, its picker entry and its preferences,
        # all under the local ID. Nothing here waits for Hevy.
        conn.execute("INSERT INTO exercise_creations(id,payload,title_key,state,remote_id,before_ids,preferences,created_at,local_keyed,"
                     "backup_state,backup_attempts,lookup_attempts,next_backup_at) VALUES(?,?,?,'complete',NULL,'[]',?,?,1,'queued',0,0,?)",
                     (identity, payload, data.title.casefold(), json.dumps(prefs), now, stamp))
        local_exercises.save_created(conn, identity, body)
        conn.execute('INSERT INTO hevy_exercise_cache(id,title,primary_muscle) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET '
                     'title=excluded.title, primary_muscle=excluded.primary_muscle', (identity, body['title'], body['muscle_group']))
        if prefs:
            conn.execute('INSERT OR IGNORE INTO exercise_refs(exercise_template_id,step_kg,step_lb,bar_kg,chain_kg,rest_sec,weight_unit) VALUES(?,?,?,?,?,?,?)',
                         (identity, *[prefs[k] for k in ('step_kg', 'step_lb', 'bar_kg', 'chain_kg', 'rest_sec', 'weight_unit')]))
    try:
        from . import exercise_backup
        exercise_backup.wake()
    except Exception:
        pass
    return status(identity)


def reconcile(identity, client_factory):
    """The athlete's 'Check Hevy' tap: a read-only look, linking only on exactly one full match."""
    from . import exercise_backup
    return exercise_backup.check_now(str(identity), client_factory)


def send_again(identity, client_factory):
    from . import exercise_backup
    return exercise_backup.send_again(str(identity), client_factory)
