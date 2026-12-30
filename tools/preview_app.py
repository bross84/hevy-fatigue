"""Disposable local preview with Hevy mocked below the routes. No real credentials.

python -X utf8 -m uvicorn tools.preview_app:app --host 127.0.0.1 --port 18127
"""
import os
from pathlib import Path
import tempfile
import atexit
from contextlib import asynccontextmanager
from uuid import uuid4

_data = tempfile.TemporaryDirectory(prefix='hevy-combined-preview-')
os.environ.update(DB_PATH=str(Path(_data.name)/'host.db'),
                  RACKBOOK_DB_PATH=str(Path(_data.name)/'rack.db'),
                  FERNET_KEY_PATH=str(Path(_data.name)/'app.key'),
                  HEVY_WRITES_ENABLED='0', HEVY_FATIGUE_DB_PATH=str(Path(_data.name)/'host.db'))

from datetime import date

import main
from training import app as training, hevy_api, mesocycles
from training.storage import get_db
from training.rest_alerts import RecordingSender


class MockHevy:
    workouts = {}

    def list_workouts(self, page=1, page_size=10):
        return {'page':page,'page_count':1,'workouts':list(self.workouts.values())}

    def exercise_history(self, *args, **kwargs): return []
    def create_workout(self, body):
        workout={**body['workout'],'id':str(uuid4())}
        for exercise in workout['exercises']: exercise.setdefault('title','Squat (Barbell)')
        self.workouts[workout['id']]=workout
        return workout
    def get_workout(self, workout_id): return self.workouts[workout_id]
    def sync_exercise_cache(self): return 1
    def list_body_measurements(self, *args, **kwargs): return {"page":1,"page_count":1,"body_measurements":[]}


hevy_api.HevyClient=MockHevy
main.import_hevy_data=lambda db,full=False:{'status':'mocked preview','imported':0}
app=main.app
app.state.rest_alert_sender = RecordingSender()
atexit.register(lambda: main.SessionLocal.kw['bind'].dispose())

_host_lifespan = app.router.lifespan_context
_preview_seeds = []


def preview_seed(fn):
    _preview_seeds.append(fn)
    return fn


def seed_mapping(db, title, **fields):
    """Get-or-update an ExerciseMapping row by title, so preview layers that each
    want 'their' exercise mapped (#342) don't collide inserting the same title."""
    mapping = db.query(main.ExerciseMapping).filter_by(exercise_title=title).first()
    if mapping is None:
        mapping = main.ExerciseMapping(exercise_title=title)
        db.add(mapping)
    for key, value in fields.items():
        setattr(mapping, key, value)
    return mapping


@asynccontextmanager
async def preview_lifespan(app):
    async with _host_lifespan(app):
        for seed in _preview_seeds:
            seed()
        yield


app.router.lifespan_context = preview_lifespan


@app.get("/_preview/rest-alert-count")
def recorded_rest_alert_count():
    return {"recorded": len(app.state.rest_alert_sender.calls)}


@preview_seed
def seed():
    import training_integration
    with main.SessionLocal() as db:
        main._set_setting_value(db,'ai_chat_model','mock/preview-model'); db.commit()
    training_integration.request_monitoring_refresh=lambda workout_id:'pending'
    with get_db() as db:
        db.execute("INSERT INTO hevy_exercise_cache(id,title,primary_muscle) VALUES ('sq','Squat (Barbell)','quadriceps')")
    with main.SessionLocal() as db:
        seed_mapping(db, 'Squat (Barbell)', pct_quad_dom=1.0, source='auto', is_reviewed=False)
        # A host-side WorkoutLog row too, as if imported from Hevy: the mapping card's exercise_id
        # (needed to save a canonical name) otherwise has nothing to resolve from.
        db.add(main.WorkoutSession(hevy_workout_id='preview-w1', workout_date=date.today(), workout_title='Mock Workout',
                                    modality='strength', verification_status='verified', duration_minutes=40))
        db.add(main.WorkoutLog(date=date.today(), workout_id='preview-w1', exercise_id='sq',
                                exercise_title='Squat (Barbell)', set_number=1, weight_lbs=220.0, reps=5, rpe=8.0))
        db.commit()
    plan=mesocycles.save_plan(mesocycles.PlanInput(name='Mock preview plan',weeks=[dict(name='Week',sessions=[
        dict(id='day-one',name='Mock Workout',exercises=[dict(exercise_template_id='sq',title='Squat (Barbell)',sets=[
            dict(reps=1,rpe=8,weight_kg=100,ts=True),dict(reps=5,rpe=5,weight_kg=80)])]),
        dict(id='day-two',name='Next Workout',exercises=[dict(exercise_template_id='sq',title='Squat (Barbell)',sets=[dict(reps=5,rpe=7)])])])]))
    mesocycles.activate(plan['id'])
