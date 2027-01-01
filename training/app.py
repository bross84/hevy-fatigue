import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Literal

import httpx
from cryptography.fernet import InvalidToken
from credentials import UNREADABLE_KEY_MESSAGE, StoredKeyUnreadable
from fastapi import FastAPI, HTTPException, Query, Response, Request
from fastapi.responses import FileResponse, RedirectResponse
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
from fastapi.staticfiles import StaticFiles
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

from .storage import get_db, get_rpe_percentage, init_db
from . import rest_alerts
from . import soreness
from . import exercise_creation
from . import local_exercises, host_reader, hevy_mode
from . import motivation
from . import session_rpe
from .motivation import MotivationInput
from . import session_checkins
from . import fatigue
from . import fatigue_trial
from . import trial_dashboard
from . import fatigue_relationships
from . import body_weight
from . import hevy_api
from . import exercise_state
from . import exercise_pictures
from . import progress
from . import refs_store
from . import rpe_observed
from . import rpe_history
from . import rpe_assignments
from . import lift_charts
from . import tested_maxes
from . import set_log
from . import hevy_links
from . import session_review
from . import session_advice
from . import stress_index
from .bodyweight_stress import prepare as prepare_bodyweight
from .strength_score import smooth_body_weight
from . import stress_service
from . import mesocycles
from . import program_setup
from . import plan_proposals
from . import plan_changes
from . import weekly_call
from . import training_max
from .workout_payload import build_hevy_workout
from .workout_view import summarize_workout


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize()
    rest_alerts.start(app)
    try:
        yield
    finally:
        await rest_alerts.stop(app)


def initialize():
    init_db()
    rest_alerts.initialize()
    mesocycles.migrate_single_week_plans()
    mesocycles.clear_initial_day_placeholders()
    mesocycles.deactivate_completed_plans()
    from . import workout_saves, exercise_backup
    workout_saves.initialize()
    exercise_backup.recover()


app = FastAPI(title="Hevy-Fatigue Training", lifespan=lifespan)


class PushEndpoint(BaseModel):
    endpoint: str = Field(max_length=4096)

    @field_validator("endpoint")
    @classmethod
    def supported_endpoint(cls, value):
        if not rest_alerts.valid_endpoint(value):
            raise ValueError("Unsupported push endpoint")
        return value


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=256)
    auth: str = Field(min_length=1, max_length=128)


class PushSubscription(PushEndpoint):
    keys: PushKeys


class RestAlert(PushEndpoint):
    automatic: bool = False
    remaining_seconds: int = Field(gt=0, le=2147483647, strict=True)
    exercise_title: str = Field(max_length=512)
    next_set_label: str = Field(max_length=128)


class ForegroundClaim(PushEndpoint):
    alert_id: int = Field(gt=0, le=9223372036854775807, strict=True)


@app.get("/api/push/vapid-public-key")
def push_public_key():
    return {"public_key": rest_alerts.public_key()}


@app.post("/api/push/subscription", status_code=204)
def subscribe_push(body: PushSubscription):
    rest_alerts.subscribe(body.endpoint, body.keys.p256dh, body.keys.auth)


@app.delete("/api/push/subscription", status_code=204)
def unsubscribe_push(body: PushEndpoint):
    rest_alerts.unsubscribe(body.endpoint)


@app.post("/api/push/test")
def test_push(body: PushEndpoint):
    return rest_alerts.send_test(body.endpoint, app.state.active_rest_sender)


@app.put("/api/push/rest-alert", status_code=204)
def schedule_rest_alert(body: RestAlert, response: Response):
    alert_id = rest_alerts.schedule(body.endpoint, body.remaining_seconds, body.exercise_title,
                                    body.next_set_label, body.automatic)
    if not alert_id:
        raise HTTPException(404, "Rest alert subscription missing")
    if body.automatic:
        response.headers["X-Rest-Alert-Id"] = str(alert_id)


@app.post("/api/push/claim")
def claim_rest_alert(body: ForegroundClaim):
    return {"claimed": rest_alerts.claim_foreground(body.endpoint, body.alert_id)}


@app.delete("/api/push/rest-alert", status_code=204)
def cancel_rest_alert(body: PushEndpoint):
    rest_alerts.cancel(body.endpoint)


@app.middleware("http")
async def isolated_preview(request: Request, call_next):
    # Preview DBs may contain an encrypted production key; never permit remote writes.
    # Mounted requests retain the host prefix in scope['path']; match this app's
    # route after removing its root path, just as for a standalone deployment.
    path = request.scope["path"]
    root = request.scope.get("root_path", "").rstrip("/")
    if root and path.startswith(root + "/"):
        path = path[len(root):]
    if os.environ.get("RACKBOOK_READ_ONLY_PREVIEW") == "1" and request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/hevy/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Hevy writes are disabled in this isolated local preview."}, status_code=403)
    response = await call_next(request)
    if path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-cache'
    return response


@app.get("/fatigue-trial/settings", response_model=fatigue_trial.TrialStatus)
def trial_settings():
    return {"enabled": fatigue_trial.enabled(), "preview": os.environ.get("RACKBOOK_READ_ONLY_PREVIEW") == "1"}


@app.post("/fatigue-trial/started", response_model=dict[str, bool])
def trial_started(data: fatigue_trial.MovementStart):
    return fatigue_trial.mark_started(data)


@app.get("/fatigue-trial/comparisons", response_model=list[fatigue_trial.TrialResult], response_model_exclude_none=True)
def trial_comparisons():
    return fatigue_trial.history()


@app.get("/fatigue-trial/evaluation", response_model=list[fatigue_trial.TrialEvaluation])
def trial_evaluation():
    return fatigue_trial.evaluation()


@app.get('/trial', include_in_schema=False)
def trial_page():
    return FileResponse(PACKAGE_DIR / "trial.html", headers=NO_CACHE)


@app.get('/fatigue-trial/dashboard', response_model=trial_dashboard.Dashboard, response_model_exclude_none=True)
def trial_dashboard_data():
    return trial_dashboard.dashboard()


@app.put("/fatigue-trial/settings", response_model=fatigue_trial.TrialStatus)
def trial_configure(data: fatigue_trial.TrialSettings):
    return fatigue_trial.configure(data.enabled)


@app.get("/fatigue-trial/daily", response_model=fatigue_trial.DailyCheckin)
def trial_daily(day: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$")):
    return fatigue_trial.daily(day)


@app.post("/fatigue-trial/snapshots", response_model=fatigue_trial.TrialResult, response_model_exclude_none=True)
def trial_snapshot(data: fatigue_trial.SnapshotInput):
    try:
        return fatigue_trial.record(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.get("/fatigue-trial/snapshots/{trial_id}", response_model=fatigue_trial.TrialResult, response_model_exclude_none=True)
def trial_read(trial_id: str):
    try:
        return fatigue_trial.read(trial_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post("/fatigue-trial/snapshots/{trial_id}/complete", response_model=fatigue_trial.TrialResult, response_model_exclude_none=True)
def trial_complete(trial_id: str, data: fatigue_trial.CompletionInput):
    try:
        return fatigue_trial.complete(trial_id, data.hevy_workout_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/fatigue-trial/snapshots/{trial_id}/notes", response_model=dict[str, bool])
def trial_note(trial_id: str, data: fatigue_trial.TrialNote):
    try:
        return fatigue_trial.note(trial_id, data)
    except ValueError as exc:
        raise HTTPException(404, str(exc))

# Pages change whenever the app is rebuilt, so browsers must re-check them instead of reusing a stored copy.
NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    # The front door is the workout log.
    return RedirectResponse("/training/log", headers=NO_CACHE)


# The old multi-tab settings page is retired; its trial switch lives on the host Settings tab. Old bookmarks land there.
@app.get("/legacy")
def legacy_index():
    return RedirectResponse("/#settings", headers=NO_CACHE)


@app.get("/favicon.ico")
def favicon():
    return FileResponse(PACKAGE_DIR.parent / "resources/favicon.png", media_type="image/png", headers=NO_CACHE)


# Lets a phone or tablet add the pages to its home screen and open them like an app.
@app.get("/manifest.webmanifest")
def web_app_manifest():
    return FileResponse(PACKAGE_DIR / "static/manifest.webmanifest", media_type="application/manifest+json", headers=NO_CACHE)


@app.get("/sw.js")
def service_worker():
    # Served from the root so it covers every page. It caches nothing; some browsers want one before offering "Install app".
    return FileResponse(PACKAGE_DIR / "static/sw.js", media_type="text/javascript", headers=NO_CACHE)


app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")


# ── Recent workouts (read from Hevy) ───────────────────────────────────────────

class SetView(BaseModel):
    index: int | None = None
    type: str
    weight_kg: float | None = None
    weight_lb: float | None = None
    reps: int | None = None
    rpe: float | None = None
    target_rpe: float | None = None
    distance_meters: float | None = None
    duration_seconds: float | None = None


class ExerciseView(BaseModel):
    title: str
    notes: str | None = None
    exercise_template_id: str | None = None
    sets: list[SetView]


class WorkoutView(BaseModel):
    id: str
    title: str
    description: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = None
    working_sets: int
    volume_kg: float
    exercises: list[ExerciseView]
    soreness_editable: bool = False


class WorkoutsPage(BaseModel):
    page: int
    page_count: int
    workouts: list[WorkoutView]


@app.get("/recent")
def recent_page():
    # Recent merged into the dashboard's Workouts tab (#198); old links and home-screen shortcuts land there.
    return RedirectResponse("/#workouts", headers=NO_CACHE)


class RecordedSet(BaseModel):
    set_type: str
    weight_kg: float | None = None
    reps: int | None = None
    rpe: float | None = None
    target_rpe: float | None = None


class RecordedExercise(BaseModel):
    exercise_template_id: str
    title: str | None = None
    sets: list[RecordedSet]


class WorkoutRecord(BaseModel):
    recorded: bool
    soreness_editable: bool
    exercises: list[RecordedExercise]


@app.get("/workout-record/{workout_id}", response_model=WorkoutRecord)
def workout_record(workout_id: str):
    """Read-only: a saved workout as this app recorded it, for the dashboard's Session Log (#198)."""
    return {**set_log.workout_record(workout_id), "soreness_editable": soreness.editable(workout_id)}


def _call_hevy(call):
    """Run call(HevyClient) and translate Hevy and key failures into HTTP errors."""
    try:
        return call(hevy_api.HevyClient())
    except InvalidToken:
        raise HTTPException(
            status_code=400,
            detail=UNREADABLE_KEY_MESSAGE,
        )
    except ValueError as exc:  # no key stored, or a corrupt Fernet key file
        raise HTTPException(status_code=400, detail=str(exc))
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (401, 403):
            detail = "Hevy rejected the API key. Check that it's current and that your account is Hevy Pro."
        else:
            detail = f"Hevy returned an error ({status})."
            try:
                message = exc.response.json().get("error")
            except ValueError:
                message = None
            if message:
                detail += f" {message}"
        raise HTTPException(status_code=502, detail=detail)
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Couldn't reach Hevy.")


@app.get("/hevy/workouts", response_model=WorkoutsPage)
def list_hevy_workouts(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=10),
):
    """Recent workouts from this server's own data (ADR 0003, Phase 3): workouts recorded here plus Hevy-only history
    the dashboard imported. Never calls Hevy, so the page works with Hevy down, paused or off."""
    data = host_reader.recent_workouts(page, page_size)
    raw = data["workouts"]
    recorded = set_log.for_workouts([str(w.get("id") or "") for w in raw])
    return {
        "page": data["page"],
        "page_count": data["page_count"],
        # RPEs Hevy dropped (below 6, or 6.5) come back from our own set record
        "workouts": [{**set_log.overlay_summary_rpe(summarize_workout(w), recorded.get(str(w.get("id") or ""), [])),
                      "soreness_editable": soreness.editable(str(w.get("id") or ""))} for w in raw],
    }


# ── Log a workout (write to Hevy) ──────────────────────────────────────────────

class EntrySet(BaseModel):
    type: Literal["warmup", "normal", "failure", "dropset"] = "normal"
    weight_kg: float | None = Field(default=None, ge=0)
    reps: int | None = Field(default=None, ge=0)
    rpe: float | None = Field(default=None, ge=0, le=10)
    target_rpe: float | None = Field(default=None, ge=0, le=10)
    review: session_review.SetEvidence | None = None
    ts: bool = False  # the set that sets this movement's TM; only takes effect once the workout is saved


class EntryExercise(BaseModel):
    exercise_template_id: str
    title: str | None = None
    notes: str | None = None
    weight_unit: Literal['kg', 'lb'] | None = None
    # The lift chart that planned this movement's weights; absent means the shared chart (#188).
    rpe_chart: Literal['squat', 'bench', 'deadlift'] | None = None
    sets: list[EntrySet]


class PatternSoreness(BaseModel):
    level: int | None = Field(default=None, ge=0, le=3, strict=True)
    pain: bool = Field(default=False, strict=True)


class SessionSoreness(BaseModel):
    squat: PatternSoreness | None = None
    bench_press: PatternSoreness | None = None
    deadlift: PatternSoreness | None = None


@app.get("/soreness/patterns", response_model=dict[str, str])
def soreness_patterns():
    return soreness.patterns()


@app.get("/workout-soreness/{workout_id}", response_model=SessionSoreness)
def get_workout_soreness(workout_id: str):
    try:
        return soreness.read(workout_id)
    except ValueError as exc:
        raise HTTPException(404, detail=str(exc))


@app.patch("/workout-soreness/{workout_id}", response_model=SessionSoreness)
def edit_workout_soreness(workout_id: str, ratings: SessionSoreness):
    try:
        return soreness.update(workout_id, ratings.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(404, detail=str(exc))


@app.post('/session-checkins')
def confirm_session_checkin(data: session_checkins.CheckinInput):
    try:
        return session_checkins.record(data)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc


class WorkoutEntry(BaseModel):
    client_workout_id: UUID | None = None
    title: str
    weight_unit: Literal['kg', 'lb'] | None = None
    description: str | None = None
    start_time: str
    end_time: str
    exercises: list[EntryExercise]
    soreness: SessionSoreness | None = None
    motivation: MotivationInput | None = None
    checkin_required: Literal[True] | None = None
    planned_session: mesocycles.PlanLink | None = None
    prescription: session_review.Prescription | None = None
    advisory_links: list[session_advice.AdviceLink] | None = Field(default=None, max_length=100)
    # Whole-session RPE from the Finish box (#199): optional, same values as a set RPE.
    session_rpe: float | None = None

    @model_validator(mode='after')
    def session_rpe_values(self):
        if self.session_rpe is not None and not session_rpe.valid(self.session_rpe):
            raise ValueError('Session RPE must be 4 to 10 in steps of 0.5.')
        return self

    @model_validator(mode='after')
    def review_identities(self):
        if self.prescription is None:
            return self
        seen = set()
        originals = {ex.id: ex for ex in self.prescription.exercises}
        owners = {s.id: ex.id for ex in self.prescription.exercises for s in ex.sets}
        movements = set()
        for ex in self.exercises:
            ids = {s.review.exercise_id for s in ex.sets if s.review}
            if len(ids) != 1 or ids & movements:
                raise ValueError('Each completed movement needs a distinct review identity')
            movements.update(ids)
            for s in ex.sets:
                if s.review is None or s.review.set_id in seen:
                    raise ValueError('Completed sets need unique review identities')
                meta = s.review
                seen.add(meta.set_id)
                if meta.exercise_id in originals and originals[meta.exercise_id].exercise_template_id != ex.exercise_template_id:
                    raise ValueError('Review movement does not match the prescription')
                if meta.set_id in owners and owners[meta.set_id] != meta.exercise_id:
                    raise ValueError('Review set belongs to another prescribed movement')
        return self


@app.get('/session-reviews/{workout_id}', response_model=session_review.ReviewResponse)
def get_session_review(workout_id: str):
    return {**session_review.read(workout_id), 'advisory_outcomes':session_advice.outcomes(workout_id), 'motivation':motivation.read(workout_id)}


@app.post('/session-advice', response_model=session_advice.AdviceView)
def create_session_advice(data: session_advice.AdviceRequest):
    try:
        return session_advice.create(data)
    except session_advice.AdviceError as exc:
        raise HTTPException(exc.status,exc.message) from exc


@app.post('/session-advice/{recommendation_id}/decisions', response_model=session_advice.AdviceView)
def decide_session_advice(recommendation_id: UUID, data: session_advice.DecisionRequest):
    try:
        return session_advice.decide(recommendation_id,data)
    except session_advice.AdviceError as exc:
        raise HTTPException(exc.status,exc.message) from exc


class SavedWorkout(BaseModel):
    state: str | None = None
    client_workout_id: str | None = None
    hevy_workout_id: str | None = None
    status: str | None = None
    failure_reason: str | None = None
    monitoring_refresh: str | None = None
    monitoring_sync_url: str | None = None
    trial_results: list = []
    id: str | None = None
    plan_warning: str | None = None
    record_key: str | None = None
    backup_state: str | None = None
    backup_error: str | None = None
    sync_note: str | None = None
    archived: bool | None = None
    send_outcome: str | None = None


class TrainingMax(BaseModel):
    found: bool
    e1rm_lb: float | None = None
    weight_lb: float | None = None
    reps: int | None = None
    rpe: float | None = None
    set_at: str | None = None


class LiftDataGate(BaseModel):
    sets: int
    min_sets: int
    workouts: int
    min_workouts: int
    k_span: float
    min_k_span: float


class LiftBend(BaseModel):
    knot: float  # reps to failure where the line bends (4: 4 @10, 3 @9, 2 @8)
    low: float  # share of the max lost per extra rep to failure up to the knot
    high: float  # the same beyond it


class BendGate(BaseModel):
    knot: float
    min_sets: int
    min_workouts: int
    low_sets: int  # sets at or below the knot
    low_workouts: int
    high_sets: int  # sets beyond it
    high_workouts: int
    passed: bool


class LiftChart(BaseModel):
    lift: lift_charts.Lift
    chosen: bool  # the user switched this lift to its own chart
    ready: bool  # its last 6 months pass the data gate
    in_use: Literal["lift", "shared"]  # the chart its movements plan with today
    switched_at: str | None = None
    slope: float | None = None  # share of the max lost per extra rep to failure
    bend: LiftBend | None = None  # set once both sides of the knot have enough sets (#189); else one straight line
    bend_gate: BendGate | None = None
    tested_sessions: int = 0  # workouts in the window pinned by a tested max
    max_k: float | None = None  # the easiest effort (reps to failure) its sets reach; beyond it the shared chart fills in
    gate: LiftDataGate
    window_days: int
    rows: list[list[float]]  # [rpe, reps, fraction of e1RM] the lift's own line covers


class RpeTable(BaseModel):
    rows: list[list[float]]  # the shared chart: [rpe, reps, fraction of e1RM], e.g. [8.0, 5, 0.826]
    lifts: dict[str, LiftChart] = {}  # squat, bench, deadlift
    groups: dict[str, str] = {}  # exercise template id -> the lift it belongs to (main lifts only)


class LiftChartChoice(BaseModel):
    use: Literal["lift", "shared"]


class ExerciseRefInput(BaseModel):
    weight_unit: Literal['kg', 'lb'] | None = None  # None follows the page's unit preference.
    basis: Literal["e1rm", "tm"] = "e1rm"
    auto_weights: bool = True
    ls: bool = True  # plan the next set from the last set's e1RM (LSe1RM)
    tm_pct: float = Field(default=refs_store.DEFAULT_TM_PCT, ge=0.5, le=1.0)
    step_kg: float = Field(default=refs_store.DEFAULT_STEP_KG, ge=0.25, le=10.0)  # plate step planned weights round to, in kg
    step_lb: float = Field(default=refs_store.DEFAULT_STEP_LB, ge=0.5, le=25.0)  # the same, when you lift in lb
    bar_kg: float = Field(default=refs_store.DEFAULT_BAR_KG, ge=0, le=100)  # the bar this movement is lifted with (for the plate loader)
    chain_kg: float = Field(default=refs_store.DEFAULT_CHAIN_KG, ge=0, le=200)  # chains hung on the bar: part of the load, not plates
    rest_sec: int | None = Field(default=None, ge=0, le=3600)  # this movement's rest timer in seconds (0 = off); None = the page's default
    plate_loader: Literal['on', 'off'] | None = None  # show the plate loader for this movement; None follows its name


class ExerciseRef(ExerciseRefInput):
    exercise_template_id: str


class PreviousSet(BaseModel):
    type: str
    weight_kg: float | None = None
    weight_lb: float | None = None
    reps: int | None = None
    rpe: float | None = None


class ExerciseState(BaseModel):
    history_note: str | None = None
    previous: list[PreviousSet] = []
    previous_workout_start_time: str | None = None
    found: bool
    workout_title: str | None = None
    workout_start_time: str | None = None
    set_weight_lb: float | None = None
    set_reps: int | None = None
    set_rpe: float | None = None
    e1rm_lb: float | None = None


class StressInput(BaseModel):
    sets: list[EntrySet] = Field(default_factory=list, max_length=500)
    preview_sets: list[EntrySet] | None = Field(default=None, max_length=500)
    session_start: datetime | None = None


class StressScore(BaseModel):
    total: float
    peripheral: float
    central: float
    sets: int
    estimated_sets: int
    skipped_sets: int
    unrated_sets: int = 0


class StressWindow(BaseModel):
    median: float | None
    lower: float | None
    upper: float | None
    elevated_upper: float | None
    sessions: int
    estimated_sessions: int
    provisional: bool
    days: int


class NextDayLoad(BaseModel):
    prior_stress: float
    workout_stress: float


class MovementStress(BaseModel):
    model_version: str
    session: StressScore
    set_scores: list[StressScore | None] = Field(default_factory=list)
    preview: StressScore | None = None
    preview_set_scores: list[StressScore | None] = Field(default_factory=list)
    preview_status: str | None = None
    window: StressWindow
    status: Literal["no_sets", "no_baseline", "below_usual", "usual", "elevated", "much_higher"]
    rolling_7: StressScore
    rolling_28: StressScore
    next_day_load: NextDayLoad | None = None
    days_since_last: int | None
    as_of: str


class StressMovement(BaseModel):
    id: str
    title: str
    primary_key: Literal["squat", "bench", "deadlift"] | None = None


class HistoricalStress(BaseModel):
    workout_id: str | None
    title: str
    start_time: str
    score: StressScore
    window: StressWindow
    status: str
    rolling_7: StressScore
    rolling_28: StressScore


class StressDashboard(BaseModel):
    history_note: str | None = None
    exercise_template_id: str
    model_version: str
    as_of: str
    days: int
    current: MovementStress
    sessions: list[HistoricalStress]
    available_sessions: int
    first_recorded_at: str | None


@app.get("/stress")
@app.get("/stress/details")
def stress_dashboard_page():
    return FileResponse(PACKAGE_DIR / "stress.html", headers=NO_CACHE)


@app.get("/stress/movements", response_model=list[StressMovement])
def stress_movements():
    with get_db() as conn:
        rows = conn.execute("SELECT id, title FROM hevy_exercise_cache ORDER BY title COLLATE NOCASE").fetchall()
    primary = {progress.LIFT_TITLES[key]: key for key in ("squat", "bench", "deadlift")}
    return [{"id": r["id"], "title": r["title"], "primary_key": primary.get(r["title"])} for r in rows]


FatiguePattern = Literal["squat", "bench_press", "deadlift"]


class FatigueRelationshipInput(BaseModel):
    patterns: list[FatiguePattern] = Field(max_length=3)

    @field_validator("patterns")
    @classmethod
    def unique_patterns(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Choose each pattern at most once.")
        return value


class FatigueRelationship(FatigueRelationshipInput):
    exercise_template_id: str
    title: str
    suggested_patterns: list[FatiguePattern]
    reviewed: bool
    reviewed_at: str | None


@app.get("/fatigue/relationships", response_model=list[FatigueRelationship])
def list_fatigue_relationships():
    return fatigue_relationships.list_relationships()


@app.put("/fatigue/relationships/{exercise_id}", response_model=FatigueRelationship)
def save_fatigue_relationship(exercise_id: str, data: FatigueRelationshipInput):
    try:
        return fatigue_relationships.save(exercise_id, data.patterns)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class PendingFatigueMapping(BaseModel):
    exercise_template_id: str
    title: str


class FatigueContext(BaseModel):
    reference_exercise_days: float | None
    reference_pattern_days: float | None
    reference_related_sets_7: float | None
    recent_exercise_days: float | None
    recent_pattern_days: float | None
    recent_related_sets_7: float | None
    latest_exercise_days: float | None
    latest_pattern_days: float | None
    latest_related_sets_7: int | None
    current_exercise_days: float | None
    pending_mappings: list[PendingFatigueMapping]
    additional_work_since_ts: bool
    extra_sets_eligible: bool
    block_reasons: list[str]


class FatiguePoint(BaseModel):
    days_since_exercise: float | None
    days_since_pattern: float | None
    related_sets_7_before: int | None
    related_workouts_7_before: int | None
    dose_complete: bool
    rolling_sets_7: int
    start_time: str
    e1rm_lb: float | None
    ts_reps: int | None
    ts_rpe: float | None
    bodyweight_kg: float | None
    bw_readings: int
    relative_e1rm: float | None
    working_sets: int | None
    total_reps: int | None
    median_reps: float | None
    median_rpe: float | None
    soreness: int | None
    pain: bool


class FatigueCollection(BaseModel):
    ready: bool
    sessions: int
    required_sessions: int
    previous_paired: int
    recent_paired: int
    required_paired_per_window: int
    window_sessions: int
    recent_ratings: int
    required_recent_ratings: int


class FatigueTrend(BaseModel):
    model_version: str
    pattern: str | None
    as_of: str
    baseline_start: str | None
    gap_reset: bool
    comparable_sessions: int
    needed_sessions: int
    collection: FatigueCollection
    context: FatigueContext
    status: str
    action: str
    message: str
    reasons: list[str]
    e1rm_change_pct: float | None
    bw_change_pct: float | None
    relative_change_pct: float | None
    sets_change: float | None
    recent_sets: float | None
    recent_soreness: float | None
    points: list[FatiguePoint]


@app.get("/movement-fatigue/{exercise_template_id}", response_model=FatigueTrend)
def movement_fatigue(exercise_template_id: str):
    return fatigue.load(exercise_template_id, now=datetime.now(timezone.utc))


class MuscleSplitStatusRequest(BaseModel):
    titles: list[str]


@app.post("/api/muscle-split-status", response_model=dict[str, str])
def muscle_split_status(payload: MuscleSplitStatusRequest):
    """Muscle-split status ('set'/'fallback'/'unmapped') for the given exercise titles, keyed by
    title lowercased (#342). Powers the microcycle-setup missing-split note; empty with no host
    registered (standalone logging), so the builder shows no note at all."""
    return host_reader.muscle_split_status(payload.titles)


def _local_exercise_history(template_id):
    """Hevy-only history for an exercise record key, from the dashboard's imported data. No Hevy call (ADR 0003,
    Phase 3); this app's own saved sets are merged in by the callers."""
    return host_reader.hevy_only_history(template_id)


def _stress_history(template_id):
    """Past sets for stress, from local data. merge_history adds every locally saved set once (ADR 0003)."""
    return stress_service.history(template_id, lambda: _local_exercise_history(template_id)), None


def _stress_bodyweight(template_id, merged):
    """The exercise's bodyweight rule for stress and the weigh-ins it needs (#394). Read on every request, after
    the history cache, so a Settings change shows at once."""
    title = next((s["exercise_title"] for s in reversed(merged) if s.get("exercise_title")), None)
    kind = host_reader.bodyweight_kind(template_id, title)
    weigh_ins = body_weight.list_body_measurements() if kind in ("added", "assisted") else []
    return kind, smooth_body_weight(weigh_ins)


def _hevy_history_with_local(template_id):
    """Local history: Hevy-only workouts from the dashboard plus this app's own saved sets, with exact RPEs restored."""
    entries = set_log.with_local_saves(_local_exercise_history(template_id), template_id)
    return set_log.overlay_exact_rpe(entries, set_log.for_exercise(template_id)), None


def _e1rm_by_session(template_id, entries):
    """Progress e1RMs. A lift switched to its own chart uses it from 6 months before the switch on; older sessions
    keep the shared chart, so earlier history doesn't move."""
    charts = lift_charts.load()
    cutoff = charts.history_cutoff(template_id)
    if cutoff is None:
        return progress.e1rm_by_session(entries, charts.shared_pct)
    def recent(entry):
        stamp = lift_charts._when(entry.get("workout_start_time"))
        return stamp is not None and stamp >= cutoff
    newer = [e for e in entries if recent(e)]
    older = [e for e in entries if not recent(e)]
    return (progress.e1rm_by_session(older, charts.shared_pct)
            + progress.e1rm_by_session(newer, charts.lookup(template_id)))


@app.get("/movement-stress/{exercise_template_id}/history", response_model=StressDashboard)
def movement_stress_history(exercise_template_id: str, days: int = Query(56, ge=0, le=3650)):
    entries, note = _stress_history(exercise_template_id)
    merged = stress_index.merge_history(entries, set_log.for_exercise(exercise_template_id))
    kind, smoothed = _stress_bodyweight(exercise_template_id, merged)
    merged = prepare_bodyweight(merged, kind, smoothed)
    return {"exercise_template_id": exercise_template_id, "history_note": note,
            **stress_index.build_dashboard(merged, now=datetime.now(timezone.utc), days=days)}


@app.post("/movement-stress/{exercise_template_id}", response_model=MovementStress)
def preview_movement_stress(exercise_template_id: str, data: StressInput):
    """Read-only preview: completed draft sets plus history, never a Hevy write."""
    if data.session_start is not None and data.session_start.tzinfo is None:
        raise HTTPException(status_code=422, detail="Session start must include a timezone.")
    entries, _note = _stress_history(exercise_template_id)
    merged = stress_index.merge_history(entries, set_log.for_exercise(exercise_template_id))
    kind, smoothed = _stress_bodyweight(exercise_template_id, merged)
    now = datetime.now(timezone.utc)
    def draft(sets):
        return prepare_bodyweight([s.model_dump() for s in sets], kind, smoothed, start=data.session_start or now)
    return stress_index.build_summary(prepare_bodyweight(merged, kind, smoothed), draft(data.sets),
        now=now, session_start=data.session_start,
        preview_sets=draft(data.preview_sets) if data.preview_sets is not None else None)


@app.get("/log")
def log_page():
    return FileResponse(PACKAGE_DIR / "log.html", headers=NO_CACHE)


@app.get('/microcycles')
@app.get('/mesocycles')
def mesocycle_page():
    return FileResponse(PACKAGE_DIR / "mesocycles.html", headers=NO_CACHE)


def _plan_call(fn, *args):
    try:
        return fn(*args)
    except mesocycles.PlanError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


def _setup_call(fn, *args):
    try:
        return fn(*args)
    except program_setup.SetupError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@app.get('/api/program-setup', response_model=program_setup.SetupView)
def read_program_setup():
    """The athlete's program setup (null until saved) and where they are in its loop."""
    return program_setup.read()


@app.put('/api/program-setup', response_model=program_setup.SetupView)
def save_program_setup(data: program_setup.SetupInput):
    return _setup_call(program_setup.save, data)


@app.put('/api/program-setup/anchor', response_model=program_setup.SetupView)
def answer_program_position(data: program_setup.Anchor):
    """Where are you now? for a new cycle, without changing the rest of the setup."""
    return _setup_call(program_setup.set_anchor, data)


@app.get('/api/mesocycles', response_model=list[mesocycles.PlanView])
def list_mesocycles():
    return mesocycles.list_plans()


@app.post('/api/mesocycles', response_model=mesocycles.PlanView)
def create_mesocycle(data: mesocycles.PlanInput):
    return _plan_call(mesocycles.save_plan, data)


@app.get('/api/mesocycles/{plan_id}', response_model=mesocycles.PlanView)
def get_mesocycle(plan_id: str):
    return _plan_call(mesocycles.get_plan, plan_id)


@app.get('/api/mesocycles/{plan_id}/sessions/{session_id}', response_model=mesocycles.PlanView)
def resolve_microcycle_session(plan_id: str, session_id: str):
    return _plan_call(mesocycles.resolve_plan, plan_id, session_id)


@app.put('/api/mesocycles/{plan_id}', response_model=mesocycles.PlanView)
def update_mesocycle(plan_id: str, data: mesocycles.PlanInput):
    return _plan_call(mesocycles.save_plan, data, plan_id)


class PlanProposalRequest(BaseModel):
    text: str = Field(min_length=1, max_length=plan_proposals.MAX_REPLY_CHARS)
    conversation_id: UUID
    turn_id: UUID


@app.post('/api/plan-proposals/preview')
def preview_plan_proposal(data: PlanProposalRequest):
    """Read-only: validate the reply's proposal and describe it. Writes nothing."""
    return plan_proposals.preview(data.text)


@app.post('/api/plan-proposals/save')
def save_plan_proposal(data: PlanProposalRequest):
    """Explicit user action: save the proposal as one new inactive draft microcycle."""
    try:
        return plan_proposals.save_draft(data.text, data.conversation_id, data.turn_id)
    except plan_proposals.ProposalError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


class PlanChangeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=plan_changes.MAX_REPLY_CHARS)
    conversation_id: UUID
    turn_id: UUID


def _change_call(function, *args):
    try:
        return function(*args)
    except plan_changes.ChangeError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@app.post('/api/plan-changes/preview')
def preview_plan_change(data: PlanChangeRequest):
    """Read-only: validate the reply's plan change against the current plan and describe it day by day."""
    return plan_changes.preview(data.text, data.conversation_id, data.turn_id)


@app.post('/api/plan-changes/accept')
def accept_plan_change(data: PlanChangeRequest):
    """The athlete's Accept tap: apply the coach's change to that plan, keeping the previous version for undo (ADR 0002)."""
    return _change_call(plan_changes.accept, data.text, data.conversation_id, data.turn_id)


@app.post('/api/plan-changes/{change_id}/undo')
def undo_plan_change(change_id: UUID):
    """The athlete's Undo tap: restore the plan as it was before that accepted change."""
    return _change_call(plan_changes.undo, str(change_id))


def _call(function, *args):
    try:
        return function(*args)
    except weekly_call.CallError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@app.get('/api/weekly-call')
def weekly_call_due(latest: bool = False):
    """Read-only: the finished microcycle whose weekly coaching call is due on the Log page, or null.

    latest=1 ignores the 14-day call window and any existing next week, for the Dashboard's
    Week in review card, which looks back at a finished microcycle even once its call has passed."""
    return weekly_call.latest_finished() if latest else weekly_call.rollover()


@app.get('/api/weekly-call/{plan_id}')
def weekly_call_status(plan_id: str):
    return _call(weekly_call.status, plan_id)


@app.post('/api/weekly-call/{plan_id}/preview')
def weekly_call_preview(plan_id: str, data: PlanProposalRequest):
    """Read-only: a proposal in this microcycle's call, described as a candidate next week."""
    return _call(weekly_call.preview, data.text, data.conversation_id, data.turn_id, plan_id)


@app.post('/api/weekly-call/{plan_id}/next-week')
def weekly_call_accept(plan_id: str, data: PlanProposalRequest):
    """The athlete's Accept tap in the weekly coaching call: create the next week and make it active (ADR 0002)."""
    return _call(weekly_call.accept_next_week, data.text, data.conversation_id, data.turn_id, plan_id)


@app.post('/api/weekly-call/{plan_id}/run-it-back')
def weekly_call_run_it_back(plan_id: str):
    """The athlete's Run it back tap: repeat the finished microcycle unchanged as the active next week. No AI."""
    return _call(weekly_call.run_it_back, plan_id)


@app.post('/api/weekly-call/{plan_id}/undo')
def weekly_call_undo(plan_id: str):
    """The athlete's Undo tap: remove the untouched next week and restore what was active before."""
    return _call(weekly_call.undo, plan_id)


@app.post('/api/mesocycles/{plan_id}/sessions/{session_id}/complete', response_model=mesocycles.PlanView)
def mark_microcycle_day_completed(plan_id: str, session_id: str):
    return _plan_call(mesocycles.mark_completed, plan_id, session_id)


@app.delete('/api/mesocycles/{plan_id}/sessions/{session_id}/complete', response_model=mesocycles.PlanView)
def undo_microcycle_day_completion(plan_id: str, session_id: str):
    return _plan_call(mesocycles.undo_manual_completion, plan_id, session_id)


class SkipDayRequest(BaseModel):
    note: str | None = Field(default=None, max_length=mesocycles.SKIP_NOTE_CHARS)


@app.post('/api/mesocycles/{plan_id}/sessions/{session_id}/skip', response_model=mesocycles.PlanView)
def skip_microcycle_day(plan_id: str, session_id: str, data: SkipDayRequest | None = None):
    """Resolve a day the athlete will not train: finished for plan progress, recorded as skipped. Local only."""
    return _plan_call(mesocycles.skip_day, plan_id, session_id, data.note if data else None)


@app.delete('/api/mesocycles/{plan_id}/sessions/{session_id}/skip', response_model=mesocycles.PlanView)
def undo_microcycle_day_skip(plan_id: str, session_id: str):
    return _plan_call(mesocycles.undo_skip, plan_id, session_id)


@app.post('/api/mesocycles/{plan_id}/activate', response_model=mesocycles.PlanView)
def activate_mesocycle(plan_id: str):
    return _plan_call(mesocycles.activate, plan_id)


@app.post('/api/mesocycles/{plan_id}/archive', status_code=204)
def archive_mesocycle(plan_id: str):
    _plan_call(mesocycles.archive, plan_id)
    return Response(status_code=204)


@app.post('/api/mesocycles/{plan_id}/deactivate', response_model=mesocycles.PlanView)
def deactivate_mesocycle(plan_id: str):
    return _plan_call(mesocycles.deactivate, plan_id)


@app.get("/rpe-table", response_model=RpeTable)
def get_rpe_table():
    """The shared chart, each main lift's own chart and which one it plans with, so the log page can turn an RPE and
    reps into a percentage of e1RM for each movement."""
    with get_db() as conn:
        rows = conn.execute("SELECT rpe, reps, percentage FROM rpe_chart ORDER BY rpe DESC, reps").fetchall()
    charts = lift_charts.load()
    return {"rows": [[r["rpe"], r["reps"], r["percentage"]] for r in rows],
            "lifts": {lift: charts.lift_view(lift) for lift in lift_charts.LIFTS},
            "groups": {template: group for template, group in charts.groups.items() if group in lift_charts.LIFTS}}


@app.put("/rpe-chart-choices/{lift}", response_model=LiftChart)
def put_lift_chart_choice(lift: lift_charts.Lift, data: LiftChartChoice):
    """Switch a main lift to its own chart, or back to the shared chart. Stays until changed."""
    try:
        return lift_charts.choose(lift, data.use)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc


class TestedMax(BaseModel):
    id: int
    exercise_template_id: str
    exercise_title: str | None = None
    tested_on: str  # YYYY-MM-DD, the local training day
    weight_kg: float
    created_at: str
    used: bool  # logged sets of that movement that day: only then does it pin that workout's e1RM


class TestedMaxInput(BaseModel):
    exercise_template_id: str = Field(min_length=1)
    exercise_title: str | None = Field(default=None, max_length=200)
    tested_on: date
    weight_kg: float = Field(gt=0)


@app.get("/tested-maxes", response_model=list[TestedMax])
def list_tested_maxes():
    """Dated real 1RMs (#189). Each pins its own day's workout of that movement in the RPE fits, nothing else."""
    return tested_maxes.list_all()


@app.post("/tested-maxes", response_model=TestedMax, status_code=201)
def add_tested_max(data: TestedMaxInput):
    try:
        return tested_maxes.add(data.exercise_template_id, data.exercise_title, data.tested_on, data.weight_kg)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.delete("/tested-maxes/{max_id}", status_code=204)
def delete_tested_max(max_id: int):
    if not tested_maxes.remove(max_id):
        raise HTTPException(404, detail="That tested max is already gone.")
    return Response(status_code=204)


class ObservedLift(BaseModel):
    key: rpe_assignments.ChartGroup
    title: str  # chart group label
    exercise_template_id: str | None = None  # None until a set of it has been logged with an RPE
    sets: int  # working sets logged with an RPE
    sessions: int


class ObservedCell(BaseModel):
    rpe: float
    reps: int
    n: int  # sets averaged into this cell (the TS counts like any other set)
    ts: int = 0  # how many of those are the TS
    observed: float  # fraction of each workout's fitted e1RM, averaged over the sets
    chart: float | None = None  # what the RPE table in use says for the same RPE and reps


class EstimatedCell(BaseModel):
    rpe: float
    reps: int
    estimated: float  # interpolated from the sets logged at nearby efforts, never from the table in use
    chart: float | None = None


class DataGate(BaseModel):
    passed: bool  # all three below met: estimated cells are shown
    sets: int
    min_sets: int
    workouts: int
    min_workouts: int
    k_span: float  # reps of effort between the hardest and easiest sets logged
    min_k_span: float


class FitSession(BaseModel):
    workout_start: str
    exercise_title: str | None = None
    e1rm_lb: float  # the e1RM that workout's sets point to along the fitted curve
    table_e1rm_lb: float | None = None  # the e1RM the TS gave from the table in use
    sets: int
    tested: bool = False  # a tested max set this workout's e1RM (#189)


class CurveFit(BaseModel):
    slope: float  # share of the max lost per extra rep to failure, fitted
    table_slope: float | None = None  # the same for the table in use
    rms_error: float  # typical miss of a set against the fit, as a fraction of the max
    informative_sessions: int  # workouts with sets at two or more different k: the ones that pin the slope
    sets_fitted: int
    sessions: list[FitSession]
    bend: LiftBend | None = None  # the two slopes, once both sides of the knot have enough sets (#189)
    bend_gate: BendGate | None = None
    tested_sessions: int = 0


class RpeSource(BaseModel):
    exercise_template_id: str
    title: str
    local_sets: int
    imported_sets: int


class RpeImportResult(BaseModel):
    workouts_scanned: int
    sessions_imported: int
    sets_imported: int
    local_sessions_preserved: int
    sessions_already_imported: int


class ObservedTable(BaseModel):
    exercise_template_id: str
    title: str | None = None
    sets_used: int  # working sets measured, the TS included
    ts_sets: int = 0
    cells: list[ObservedCell]
    estimated: list[EstimatedCell] = []  # only once the gate is passed
    gate: DataGate
    fit: CurveFit | None = None  # a table-free fit to all the sets; None until a workout has sets at two different k
    sources: list[RpeSource] = []


@app.get("/rpe-charts")
def rpe_charts_page():
    return FileResponse(PACKAGE_DIR / "rpe_charts.html", headers=NO_CACHE)


@app.get("/rpe-observed", response_model=list[ObservedLift])
def list_observed_lifts():
    return rpe_history.list_lifts()


@app.get('/rpe-chart-assignments', response_model=dict[str, rpe_assignments.Assignment])
def get_rpe_chart_assignments():
    return rpe_assignments.all_assignments()


@app.post("/rpe-history/import-bs-bridge", response_model=RpeImportResult)
def import_bs_bridge_rpe_history():
    hevy_mode.require_on("import from Hevy")
    prepared = _call_hevy(rpe_history.fetch_bridge)
    return rpe_history.store_import(prepared)


@app.get("/rpe-observed/group/{lift}", response_model=ObservedTable)
def get_observed_group(lift: rpe_assignments.ChartGroup):
    return rpe_history.build_group(lift, get_rpe_percentage)


@app.get("/rpe-observed/{exercise_template_id}", response_model=ObservedTable)
def get_observed_table(exercise_template_id: str):
    """The RPE table your own sets of this movement describe so far, next to the table in use."""
    sets = set_log.for_exercise(exercise_template_id)
    history = training_max.history(exercise_template_id)
    tested = tested_maxes.rows()
    built = rpe_observed.build_observed(sets, history, get_rpe_percentage, tested)
    built["fit"] = rpe_observed.fit_curve(sets, history, get_rpe_percentage, tested)
    title = next((s["exercise_title"] for s in sets if s["exercise_title"]), None)
    return {"exercise_template_id": exercise_template_id, "title": title, **built}


@app.get("/exercise-refs", response_model=list[ExerciseRef])
def list_exercise_refs():
    return refs_store.list_refs()


@app.put("/exercise-refs/{exercise_template_id}", response_model=ExerciseRef)
def put_exercise_ref(exercise_template_id: str, data: ExerciseRefInput):
    return refs_store.save_ref(exercise_template_id, data.basis, data.ls, data.tm_pct, data.step_kg, data.step_lb, data.bar_kg, data.chain_kg, data.rest_sec, data.weight_unit, data.auto_weights, data.plate_loader)


@app.get("/hevy/exercise-state/{exercise_template_id}", response_model=ExerciseState)
def get_exercise_state(exercise_template_id: str):
    """A movement's current e1RM, worked out from its last session in Hevy with the user's RPE table."""
    entries, note = _hevy_history_with_local(exercise_template_id)
    # The reference session is at most 90 days old, so a switched lift's own chart always covers it.
    pct = lift_charts.load().lookup(exercise_template_id)
    state = exercise_state.build_exercise_state(entries, pct, as_of=datetime.now(timezone.utc))
    return {**state, "history_note": note}


@app.get("/training-max/{exercise_template_id}", response_model=TrainingMax)
def get_training_max(exercise_template_id: str):
    """The movement's current TS: the set marked when its newest TS workout was saved. For a lift switched to its own
    chart, a TS from 6 months before the switch on is read through that chart (#188); the saved row is unchanged."""
    ts = training_max.latest(exercise_template_id)
    if not ts["found"]:
        return ts
    charts = lift_charts.load()
    cutoff = charts.history_cutoff(exercise_template_id)
    stamp = lift_charts._when(ts["set_at"])
    if cutoff is None or stamp is None or stamp < cutoff or not ts["weight_lb"] or not ts["reps"] or ts["rpe"] is None:
        return ts
    p = charts.lookup(exercise_template_id)(float(ts["rpe"]), int(ts["reps"]))
    return {**ts, "e1rm_lb": round(ts["weight_lb"] / p, 1)} if p else ts


@app.post("/hevy/workouts", response_model=SavedWorkout, response_model_exclude_unset=True)
def create_hevy_workout(entry: WorkoutEntry):
    from . import workout_saves
    # The server copy comes first; Hevy is not called here (ADR 0003).
    saved = workout_saves.save(entry)
    if entry.client_workout_id is None and saved['state'] != 'complete':
        # The old logger only checks HTTP success before clearing its draft.
        raise HTTPException(400 if saved['state'] == 'prepared' else 502,
                            saved['failure_reason'] or saved['status'])
    return saved


class ReconcileInput(BaseModel):
    hevy_workout_id: str = Field(min_length=1, max_length=200)


@app.get('/workout-saves/{client_workout_id}', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_save_status(client_workout_id: UUID):
    from . import workout_saves
    return workout_saves.status(client_workout_id)


@app.post('/workout-saves/{client_workout_id}/finalize', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_save_finalize(client_workout_id: UUID):
    from . import workout_saves
    return workout_saves.finalize(client_workout_id)


@app.post('/workout-saves/{client_workout_id}/backup/send-again', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_backup_send_again(client_workout_id: UUID):
    """The athlete's explicit tap: send the Hevy copy once more (only when it needs a check or was rejected)."""
    from . import hevy_backup
    return hevy_backup.send_again(str(client_workout_id), hevy_api.HevyClient)


@app.post('/workout-saves/{client_workout_id}/backup/check', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_backup_check(client_workout_id: UUID):
    """Look in Hevy now (read-only) for the copy of a save that needs a check."""
    from . import hevy_backup
    return hevy_backup.check_now(str(client_workout_id), hevy_api.HevyClient)


@app.post('/workout-saves/{client_workout_id}/backup/link', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_backup_link(client_workout_id: UUID, data: ReconcileInput):
    """Link an existing Hevy workout to this save; it must fully match the saved workout."""
    hevy_mode.require_on('link a Hevy workout')
    from . import workout_saves
    return workout_saves.reconcile(client_workout_id, data.hevy_workout_id, hevy_api.HevyClient)


@app.post('/workout-saves/{client_workout_id}/reconcile', response_model=SavedWorkout, response_model_exclude_unset=True)
def workout_save_reconcile(client_workout_id: UUID, data: ReconcileInput):
    hevy_mode.require_on('link a Hevy workout')
    from . import workout_saves
    return workout_saves.reconcile(client_workout_id, data.hevy_workout_id, hevy_api.HevyClient)


# ── Settings ───────────────────────────────────────────────────────────────────

class ApiKeyInput(BaseModel):
    api_key: str


@app.get("/settings")
def get_settings():
    """Return whether the Hevy API key is configured. Never returns the key itself."""
    try:
        key = hevy_api.get_api_key()
    except StoredKeyUnreadable:
        return {"hevy_api_key_set": False, "hevy_api_key_preview": None,
                "hevy_api_key_error": UNREADABLE_KEY_MESSAGE}
    if key and len(key) >= 4:
        preview = "···" + key[-4:]
    elif key:
        preview = "···"
    else:
        preview = None
    return {"hevy_api_key_set": bool(key), "hevy_api_key_preview": preview}


@app.post("/settings/api-key", status_code=204)
def save_api_key(data: ApiKeyInput):
    """Encrypt and store the Hevy API key. Returns 204 on success."""
    key = data.api_key.strip()
    if not key:
        raise HTTPException(status_code=422, detail="API key cannot be empty.")
    hevy_api.save_api_key(key)


# ── Exercise pictures (#192) ─────────────────────────────────────────────────

class ExercisePicturesInput(BaseModel):
    start: str | None = Field(default=None, max_length=1_400_000)   # none for a hold with one picture
    finish: str = Field(max_length=1_400_000)
    card: str = Field(max_length=1_400_000)


@app.get("/pictures")
def pictures_page():
    return FileResponse(PACKAGE_DIR / "pictures.html", headers=NO_CACHE)


@app.get("/exercise-pictures")
def list_exercise_pictures():
    with get_db() as conn:
        return {"pictures": exercise_pictures.index(conn), "usage": exercise_pictures.usage(conn)}


@app.put("/exercise-pictures/{key}")
def save_exercise_pictures(key: str, data: ExercisePicturesInput):
    try:
        start = None if data.start is None else exercise_pictures.decode(data.start)
        finish, card = exercise_pictures.decode(data.finish), exercise_pictures.decode(data.card)
        with get_db() as conn:
            return exercise_pictures.save(conn, key, start, finish, card)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.delete("/exercise-pictures/{key}")
def remove_exercise_pictures(key: str):
    with get_db() as conn:
        exercise_pictures.remove(conn, key)
    return {"removed": True}


@app.get("/exercise-pictures/{key}/{which}")
def exercise_picture(key: str, which: Literal["start", "finish", "card"]):
    with get_db() as conn:
        data = exercise_pictures.image(conn, key, which)
    if data is None:
        raise HTTPException(404, "No picture")
    # Cached for good: every address carries ?v=<version>, and a new save makes a new version.
    return Response(data, media_type="image/jpeg", headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=31536000, immutable"})


# ── Exercises ──────────────────────────────────────────────────────────────────

@app.get('/exercise-creation/options')
def creation_options():
    from typing import get_args
    return {'enabled': exercise_creation.writes_enabled(), 'types': get_args(exercise_creation.ExerciseType),
            'equipment': get_args(exercise_creation.Equipment), 'muscles': get_args(exercise_creation.Muscle)}


def _creation_call(fn, *args):
    try:
        return fn(*args)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except httpx.HTTPError:
        raise HTTPException(502, 'Hevy is unavailable. Your exercise details have been kept; check status before retrying.')


@app.get('/exercise-creation/template/{template_id}')
def creation_template(template_id: str):
    """The details of an exercise to copy, read from this app's own catalog (no Hevy call). An exercise
    that is not in the local catalog yet falls back to Hevy."""
    with get_db() as conn:
        row = conn.execute('SELECT * FROM local_exercises WHERE id=? OR hevy_id=?', (template_id, template_id)).fetchone()
    if row is not None and row['exercise_type'] and row['equipment']:
        return {'id': template_id, 'title': row['title'], 'type': row['exercise_type'], 'equipment': row['equipment'],
                'primary_muscle_group': row['primary_muscle'], 'secondary_muscle_groups': json.loads(row['other_muscles'] or '[]'),
                'is_custom': None if row['is_custom'] is None else bool(row['is_custom'])}
    return _creation_call(lambda: hevy_api.HevyClient().get_exercise_template(template_id))


@app.post('/exercise-creation')
def create_exercise(data: exercise_creation.CreationInput):
    return _creation_call(exercise_creation.create, data)


@app.get('/exercise-creation/{request_id}')
def creation_status(request_id: UUID):
    return _creation_call(exercise_creation.status, request_id)


@app.post('/exercise-creation/{request_id}/reconcile')
def reconcile_exercise_creation(request_id: UUID):
    """Check Hevy (read-only) for the copy of an exercise that needs a check."""
    return _creation_call(exercise_creation.reconcile, request_id, hevy_api.HevyClient)


@app.post('/exercise-creation/{request_id}/send-again')
def send_exercise_again(request_id: UUID):
    """The athlete's explicit tap: send the Hevy copy once more (only when it needs a check or was rejected)."""
    return _creation_call(exercise_creation.send_again, request_id, hevy_api.HevyClient)

@app.get("/exercises")
def get_exercises():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.title, c.primary_muscle, c.cached_at, l.id AS local_id,
                   x.backup_state, x.backup_error, COALESCE(x.local_keyed, 0) AS made_here,
                   CASE WHEN x.local_keyed = 1 AND l.hevy_id IS NULL THEN 0 ELSE 1 END AS in_hevy
            FROM hevy_exercise_cache c
            LEFT JOIN local_exercises l ON l.hevy_id = c.id OR l.id = c.id
            LEFT JOIN exercise_creations x ON x.id = l.id AND x.local_keyed = 1
            ORDER BY c.title COLLATE NOCASE ASC
            """
        ).fetchall()
    return [dict(row) for row in rows]


@app.get("/exercises/local")
def get_local_exercises():
    """The app's own exercise catalog. hevy_id is null while an exercise is not yet in Hevy."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT l.*, c.state AS creation_state, c.backup_state, c.backup_error, COALESCE(c.local_keyed, 0) AS made_here
            FROM local_exercises l LEFT JOIN exercise_creations c ON c.id = l.id
            ORDER BY l.title COLLATE NOCASE ASC
            """
        ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["other_muscles"] = json.loads(item["other_muscles"] or "[]")
        item["is_custom"] = None if item["is_custom"] is None else bool(item["is_custom"])
        item["in_hevy"] = item["hevy_id"] is not None
        out.append(item)
    return out


@app.post("/exercises/sync")
def sync_exercises():
    """Refresh the catalog from Hevy now. The server also does this in the background; no page needs it to load."""
    mode = hevy_mode.get()
    if mode != "on":
        return {"cached": 0, "skipped": mode}
    count = hevy_api.HevyClient().sync_exercise_cache()
    return {"cached": count}


class HevyBackupMode(BaseModel):
    mode: Literal["on", "paused", "off"]


@app.get("/hevy-backup")
def hevy_backup_status():
    """The Hevy backup switch and the backup counts (host Settings, ADR 0003 Phase 3)."""
    return hevy_mode.status()


@app.put("/hevy-backup")
def set_hevy_backup(data: HevyBackupMode):
    return hevy_mode.set_mode(data.mode)


class BodyMeasurementOut(BaseModel):
    date: str
    weight_kg: float
    lean_mass_kg: float | None = None
    fat_percent: float | None = None


@app.post("/body-weight/sync")
def sync_body_weight():
    mode = hevy_mode.get()
    if mode != "on":
        return {"synced": 0, "skipped": mode}
    count = body_weight.sync_body_measurements(hevy_api.HevyClient())
    return {"synced": count}


@app.get("/body-weight", response_model=list[BodyMeasurementOut])
def get_body_weight():
    return body_weight.list_body_measurements()


class ProgressPoint(BaseModel):
    date: str
    e1rm_lb: float
    bodyweight_lb: float | None = None
    bodyweight_source_date: str | None = None
    bodyweight_age_days: int | None = None
    bodyweight_weigh_in_count: int | None = None
    dots: float | None = None


class ProgressData(BaseModel):
    lift: str
    title: str
    series: list[ProgressPoint]
    history_note: str | None = None


@app.get("/progress")
def progress_page():
    return FileResponse(PACKAGE_DIR / "progress.html", headers=NO_CACHE)


@app.get("/progress/data", response_model=ProgressData)
def get_progress_data(lift: Literal["squat", "bench", "deadlift", "press"]):
    """A main lift's e1RM per session (Hevy history + the RPE table) next to smoothed bodyweight and DOTS."""
    title = progress.LIFT_TITLES[lift]
    with get_db() as conn:
        row = conn.execute("SELECT id FROM hevy_exercise_cache WHERE title = ?", (title,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{title}' isn't in the exercise cache. Sync exercises first.")
    entries, note = _hevy_history_with_local(row["id"])
    sessions = _e1rm_by_session(row["id"], entries)
    sex = "female" if os.getenv("DOTS_SEX", "male").lower() == "female" else "male"
    series = progress.build_series(sessions, body_weight.list_body_measurements(), sex)
    return {"lift": lift, "title": title, "series": series, "history_note": note}


