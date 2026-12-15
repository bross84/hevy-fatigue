from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session, aliased
from sqlalchemy import func, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from pydantic import BaseModel, Field
from typing import Annotated, Optional
from datetime import date as date_type, timedelta, datetime
from contextlib import asynccontextmanager
from uuid import UUID
import httpx
import logging
import json
import os
import threading

from pattern_recovery import build_pattern_history
import ai_provider
import coaching
import coach_tools
import coaching_agent
import coaching_digest
import coaching_equipment
import coaching_provider
import coaching_stream
import exercise_metrics
import weekly_coaching
import daily_coaching
import database as host_database
import joint_baseline
import srpe_modifier
import training_integration
import workout_corrections
import session_scoring
import joint_coaching
import weekly_review
from rackbook.local_day import local_today
from readiness_context import historical_ranges

from recommendations import build_history as build_recommendation_history, RATING_FIELDS

from database import SessionLocal, DailyReadiness, WorkoutLog, WorkoutSession, ExerciseMapping, ExerciseCanonical, ExerciseConflict, AppSetting, CoachingConversation, CoachingTurn, init_db

from credentials import (
    UNREADABLE_KEY_MESSAGE, StoredKeyUnreadable, _encrypt, _decrypt,
    get_db_api_key as _get_db_api_key,
)
from rpe_table import get_set_central_stress, get_set_peripheral_stress, seed_rpe_table
from importer import import_hevy_data, reclassify_existing_sessions

@asynccontextmanager
async def lifespan(app: FastAPI):
    from rackbook import rest_alerts
    startup()
    rest_alerts.start(app)
    try:
        training_app.state.active_rest_sender = app.state.active_rest_sender
        yield
    finally:
        await rest_alerts.stop(app)


app = FastAPI(title="Hevy Fatigue Monitor", lifespan=lifespan)

# CORS — restrict to your Cloudflare tunnel domain in production.
# Set ALLOWED_ORIGIN in your .env file, e.g.:
#   ALLOWED_ORIGIN=https://your-tunnel-domain.com
# Falls back to localhost only if not set.
_allowed_origin = os.environ.get("ALLOWED_ORIGIN", "http://localhost:8000")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[_allowed_origin],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
RESOURCES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")

# --- Database Dependency ---
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# --- Pydantic Models ---


class ReadinessInput(BaseModel):
    date: date_type = Field(default_factory=date_type.today)
    sore_quad_dom: Optional[int] = Field(None, ge=0, le=4)
    sore_posterior: Optional[int] = Field(None, ge=0, le=4)
    sore_upper_push: Optional[int] = Field(None, ge=0, le=4)
    sore_upper_pull: Optional[int] = Field(None, ge=0, le=4)
    sore_arms: Optional[int] = Field(None, ge=0, le=4)
    joint_upper: Optional[int] = Field(None, ge=0, le=4)
    joint_lower: Optional[int] = Field(None, ge=0, le=4)
    tiredness: Optional[int] = Field(None, ge=0, le=4)
    perceived_recovery: Optional[int] = Field(None, ge=0, le=4)

class ReadinessUpdate(BaseModel):
    sore_quad_dom: Optional[int] = Field(None, ge=0, le=4)
    sore_posterior: Optional[int] = Field(None, ge=0, le=4)
    sore_upper_push: Optional[int] = Field(None, ge=0, le=4)
    sore_upper_pull: Optional[int] = Field(None, ge=0, le=4)
    sore_arms: Optional[int] = Field(None, ge=0, le=4)
    joint_upper: Optional[int] = Field(None, ge=0, le=4)
    joint_lower: Optional[int] = Field(None, ge=0, le=4)
    tiredness: Optional[int] = Field(None, ge=0, le=4)
    perceived_recovery: Optional[int] = Field(None, ge=0, le=4)

class SettingsInput(BaseModel):
    hevy_api_key: str


class AISettingsInput(BaseModel):
    # A field left out is kept as saved; a blank api_key keeps the saved key.
    api_key: Optional[str] = None
    provider: Optional[str] = None
    base_url: Optional[str] = Field(None, max_length=500)
    model: Optional[str] = Field(None, max_length=500)


class AIChatMessage(BaseModel):
    role: str
    content: str


class AIChatRequest(BaseModel):
    message: str
    history: list[AIChatMessage] = []
    model: str = ''


class CoachingCreate(BaseModel):
    id: UUID


class CoachingMessage(BaseModel):
    id: UUID
    message: str = Field(min_length=1, max_length=coaching.MAX_MESSAGE_CHARS)
    model: str = Field(min_length=1, max_length=200)
    expected_sequence: int = Field(ge=0, le=coaching.MAX_TURNS)
    retry_pending_turn_id: UUID | None = None

class CoachEquipmentInput(BaseModel):
    items: list[str] = Field(default_factory=list, max_length=len(coaching_equipment.CATALOG))
    notes: str = Field('', max_length=coaching_equipment.MAX_NOTES * 2)


class PatternSensitivityInput(BaseModel):
    v2_threshold_stressed: float = Field(0.75, ge=0.0, le=1.0)
    v2_threshold_neutral: float = Field(0.50, ge=0.0, le=1.0)


class SessionProcessingInput(BaseModel):
    conditioning_stress_scaling_factor: float = Field(29.0, gt=0.0, le=200.0)
    hypertrophy_stress_scaling_factor: float = Field(29.0, gt=0.0, le=200.0)
    auto_verify_confidence_threshold: float = Field(0.87, ge=0.50, le=1.00)


class SessionReclassificationInput(BaseModel):
    force_all: bool = False

class MappingUpdate(BaseModel):
    pct_quad_dom: float = Field(ge=0.0, le=1.0)
    pct_posterior: float = Field(ge=0.0, le=1.0)
    pct_upper_push: float = Field(ge=0.0, le=1.0)
    pct_upper_pull: float = Field(ge=0.0, le=1.0)
    pct_arms: float = Field(0.0, ge=0.0, le=1.0)
    is_conditioning: bool = False
    is_reviewed: bool = True
    exercise_id: Optional[str] = None
    canonical_name: Optional[str] = None


class SessionVerificationUpdate(BaseModel):
    # Optional since labels were retired (#200): omitted keeps the stored value.
    modality: Optional[str] = None
    duration_minutes: Optional[int] = Field(None, ge=1, le=480)
    srpe: Optional[float] = Field(None, ge=0.0, le=10.0)
    verify: bool = True


class SessionStatusUpdate(BaseModel):
    verification_status: str = Field(pattern="^(pending|verified)$")
    modality: Optional[str] = None
    duration_minutes: Optional[int] = Field(None, ge=1, le=480)
    srpe: Optional[float] = Field(None, ge=0.0, le=10.0)


class ExerciseCanonicalInput(BaseModel):
    exercise_id: str
    canonical_title: str


class ExerciseConflictResolveInput(BaseModel):
    canonical_title: str

# --- Stress Calculators ---
def calculate_stress_scores(
    target_date: date_type,
    db: Session,
    *,
    conditioning_scale: float = 29.0,
    hyp_scale: float = 29.0,
) -> dict:
    """
    Calculate central and peripheral stress for a given day across four pathways,
    plus per-pattern (knee/hip/push/pull) stress for Stage 5 EWMA inputs.

    Pathway 1 — Strength / Hypertrophy (per-set RPE math, unchanged):
        central_stress    = sum of (pct² × reps) — intensity-driven, reflects CNS fatigue
        peripheral_stress = sum of (pct  × reps) — volume-driven, reflects muscular fatigue
        pattern_stress[p] = sum of (central_i + peripheral_i) × pct_p  — per set

    Pathway 2 — Conditioning (verified sessions only):
        raw = (srpe × duration_minutes) / scaling_factor
        central   = raw × Σ avg_pct_i²
        peripheral = raw × Σ avg_pct_i
        pattern_stress[p] = raw × avg_pct_p   (per session)

    Pathway 3 — Cardio (verified sessions only):
        raw = (srpe × duration_minutes) / scaling_factor
        central   = raw × 0.30
        peripheral = raw × 0.70
        pattern_stress — zero (cardio has no pattern distribution)

    Pathway 4 — Hypertrophy sRPE fallback (verified sessions only):
        When >=50% of sets lack RPE and sRPE + duration exist, replace Pathway 1
        for the entire session using the conditioning formula and hyp_scale.

    Unverified conditioning/cardio sessions contribute zero stress (silent).
    Multiple sessions on the same date are summed.

    From the labels-retired start (#200, session_scoring.py) a day is scored by content instead:
    only rated lifting sets use Pathway 1 (unrated sets are left out), Pathway 4 is gone, and a
    session with no lifting sets uses Pathway 2 when its exercises have pattern mappings or
    Pathway 3 otherwise, once it has sRPE and duration. Labels and verification are ignored.
    Returns {"central": float, "peripheral": float, "knee": float, "hip": float, "push": float, "pull": float,
    "arms": float}
    """
    HYP_FALLBACK_THRESHOLD = 0.50

    sets = db.query(WorkoutLog).filter(WorkoutLog.date == target_date).all()

    # ── Pathway 1: Strength / Hypertrophy ────────────────────────────────────
    # Backfill-safe conditioning exclusion:
    # prefer per-set snapshot flag, with ExerciseMapping fallback for legacy rows.
    exercise_titles = {s.exercise_title for s in sets if s.exercise_title}
    conditioning_titles = set()
    if exercise_titles:
        mapping_rows = (
            db.query(ExerciseMapping.exercise_title)
            .filter(
                ExerciseMapping.exercise_title.in_(exercise_titles),
                ExerciseMapping.is_conditioning,
            )
            .all()
        )
        conditioning_titles = {row.exercise_title for row in mapping_rows}

    working_sets = [
        s for s in sets
        if not (s.is_conditioning or s.exercise_title in conditioning_titles)
    ]

    by_content = session_scoring.applies(target_date, session_scoring.start_date(db, host_database))

    # Choose the HYP stress source before accumulating any per-set stress.
    # A qualifying fallback replaces the entire session, including sets with RPE.
    # Days scored by content have no Hypertrophy fallback (#200).
    hyp_sessions = [] if by_content else (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date == target_date,
            WorkoutSession.verification_status == "verified",
            WorkoutSession.srpe.isnot(None),
            WorkoutSession.duration_minutes.isnot(None),
            WorkoutSession.modality == "hypertrophy",
        )
        .all()
    )

    hyp_fallback_sessions = []
    for session in hyp_sessions:
        # Check per-set RPE coverage for this session's sets
        session_sets = [
            s for s in working_sets
            if s.workout_id == session.hevy_workout_id
        ]
        if not session_sets:
            # No sets found in working_sets for this session -
            # all sets may have been excluded as conditioning.
            # Still attempt fallback using all sets on the date
            # that match this workout_id.
            session_sets = [
                s for s in sets
                if s.workout_id == session.hevy_workout_id
            ]

        total_sets = len(session_sets)
        if total_sets == 0:
            continue

        missing_rpe = sum(
            1 for s in session_sets
            if s.rpe is None or s.rpe == 0.0
        )
        missing_ratio = missing_rpe / total_sets

        if missing_ratio < HYP_FALLBACK_THRESHOLD:
            # Sufficient RPE coverage: retain the per-set pathway.
            continue

        hyp_fallback_sessions.append((session, session_sets))

    hyp_fallback_ids = {session.hevy_workout_id for session, _ in hyp_fallback_sessions}

    # Fetch pct mappings for all working-set exercises in one query so pattern
    # stress can be accumulated in the same pass as central/peripheral.
    strength_titles = {s.exercise_title for s in working_sets if s.exercise_title}
    pct_map: dict = {}
    if strength_titles:
        pct_rows = (
            db.query(ExerciseMapping)
            .filter(ExerciseMapping.exercise_title.in_(strength_titles))
            .all()
        )
        pct_map = {m.exercise_title: m for m in pct_rows}

    central = peripheral = 0.0
    knee = hip = push = pull = arms = 0.0
    central_by_session: dict = {}

    for s in working_sets:
        if s.workout_id in hyp_fallback_ids:
            continue
        if by_content and not session_scoring.is_rated(s):
            continue  # Unrated lifting sets are left out, never estimated (#201).
        c = get_set_central_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
        p = get_set_peripheral_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
        central    += c
        peripheral += p
        central_by_session[s.workout_id] = central_by_session.get(s.workout_id, 0.0) + c
        m = pct_map.get(s.exercise_title)
        if m:
            ss = c + p
            knee += ss * (m.pct_quad_dom    or 0.0)
            hip  += ss * (m.pct_posterior   or 0.0)
            push += ss * (m.pct_upper_push  or 0.0)
            pull += ss * (m.pct_upper_pull  or 0.0)
            arms += ss * (m.pct_arms        or 0.0)

    # Session RPE feel check (#199): nudge each set-scored session's whole-body stress by at
    # most ±15% when it felt harder or easier than usual. Patterns and peripheral are untouched.
    if central_by_session:
        import database as _models
        rated = (db.query(WorkoutSession)
                 .filter(WorkoutSession.hevy_workout_id.in_(list(central_by_session)),
                         WorkoutSession.srpe.isnot(None))
                 .all())
        for session in rated:
            adjustment = srpe_modifier.session_adjustment(db, _models, session)
            if adjustment:
                central += central_by_session[session.hevy_workout_id] * adjustment['pct']

    # ── Pathways 2 & 3: Conditioning / Cardio ────────────────────────────────
    scaling_factor = conditioning_scale if conditioning_scale > 0.0 else 29.0

    if by_content:
        # Sessions with no lifting sets count once they have sRPE and minutes (#200). Lifting
        # sessions are never scored by minutes, even when every set was unrated.
        lifting_ids = {s.workout_id for s in working_sets}
        for session in (db.query(WorkoutSession)
                        .filter(WorkoutSession.workout_date == target_date,
                                WorkoutSession.srpe.isnot(None),
                                WorkoutSession.duration_minutes.isnot(None))
                        .all()):
            if session.hevy_workout_id in lifting_ids or not session.duration_minutes:
                continue
            raw = (session.srpe * session.duration_minutes) / scaling_factor
            titles = {s.exercise_title for s in sets if s.workout_id == session.hevy_workout_id and s.exercise_title}
            maps = (db.query(ExerciseMapping).filter(ExerciseMapping.exercise_title.in_(titles)).all()
                    if titles else [])
            split = session_scoring.pattern_split(maps)
            if split is None:
                # Plain cardio: whole-body only, as Pathway 3.
                central += raw * 0.30
                peripheral += raw * 0.70
                continue
            # A circuit: spread over its movements, as Pathway 2.
            central += raw * sum(v ** 2 for v in split.values())
            peripheral += raw * sum(split.values())
            knee += raw * split['knee']
            hip += raw * split['hip']
            push += raw * split['push']
            pull += raw * split['pull']
            arms += raw * split['arms']
        return {
            "central":    round(central,    3),
            "peripheral": round(peripheral, 3),
            "knee":       round(knee,       3),
            "hip":        round(hip,        3),
            "push":       round(push,       3),
            "pull":       round(pull,       3),
            "arms":       round(arms,       3),
        }

    cond_sessions = (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date == target_date,
            WorkoutSession.verification_status == "verified",
            WorkoutSession.srpe.isnot(None),
            WorkoutSession.duration_minutes.isnot(None),
            WorkoutSession.modality.in_(["conditioning", "cardio"]),
        )
        .all()
    )

    for session in cond_sessions:
        if session.srpe is None or session.duration_minutes is None:
            continue
        raw = (session.srpe * session.duration_minutes) / scaling_factor

        if session.modality == "conditioning":
            # Pathway 2: use average ExerciseMapping pcts from this session's sets.
            # central weight = Σ avg_pct_i²  (mirrors strength central formula)
            # peripheral weight = Σ avg_pct_i (mirrors strength peripheral formula)
            session_titles = {
                s.exercise_title
                for s in sets
                if s.workout_id == session.hevy_workout_id and s.exercise_title
            }
            pct_c_weight = 0.0
            pct_p_weight = 0.0
            avg_quad = avg_post = avg_push = avg_pull = avg_arms = 0.0
            if session_titles:
                maps = (
                    db.query(ExerciseMapping)
                    .filter(ExerciseMapping.exercise_title.in_(session_titles))
                    .all()
                )
                if maps:
                    n = len(maps)
                    avg_quad = sum(m.pct_quad_dom    for m in maps) / n
                    avg_post = sum(m.pct_posterior   for m in maps) / n
                    avg_push = sum(m.pct_upper_push  for m in maps) / n
                    avg_pull = sum(m.pct_upper_pull  for m in maps) / n
                    avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
                    pct_c_weight = avg_quad**2 + avg_post**2 + avg_push**2 + avg_pull**2 + avg_arms**2
                    pct_p_weight = avg_quad    + avg_post    + avg_push    + avg_pull    + avg_arms
            if pct_c_weight == 0.0 and pct_p_weight == 0.0:
                # Fallback: equal distribution across four patterns
                avg_quad = avg_post = avg_push = avg_pull = 0.25
                pct_c_weight = 4 * (0.25 ** 2)  # 0.25
                pct_p_weight = 4 *  0.25         # 1.0
            central    += raw * pct_c_weight
            peripheral += raw * pct_p_weight
            # Distribute conditioning stress to pattern buckets
            knee += raw * avg_quad
            hip  += raw * avg_post
            push += raw * avg_push
            pull += raw * avg_pull
            arms += raw * avg_arms

        else:
            # Pathway 3: Cardio — flat 30/70 split, no pattern distribution
            central    += raw * 0.30
            peripheral += raw * 0.70
            # Cardio contributes zero to pattern buckets

    # ── Pathway 4: Hypertrophy sRPE Fallback ─────────────────────────
    # Applies when a verified HYP session has sRPE + duration logged
    # but >=50% of its sets are missing RPE values.
    # Uses same formula as conditioning but with a separate scale factor.
    hyp_scaling_factor = hyp_scale if hyp_scale > 0.0 else 29.0

    for session, session_sets in hyp_fallback_sessions:
        # Fallback: sRPE x duration x (1 / hyp_scaling_factor)
        if session.srpe is None or session.duration_minutes is None:
            continue
        raw = (session.srpe * session.duration_minutes) / hyp_scaling_factor

        # Pattern distribution - same approach as conditioning Pathway 2.
        # Use average ExerciseMapping pcts from this session's sets.
        session_titles = {
            s.exercise_title for s in session_sets if s.exercise_title
        }
        avg_quad = avg_post = avg_push = avg_pull = avg_arms = 0.0
        pct_c_weight = pct_p_weight = 0.0

        if session_titles:
            maps = (
                db.query(ExerciseMapping)
                .filter(ExerciseMapping.exercise_title.in_(session_titles))
                .all()
            )
            if maps:
                n = len(maps)
                avg_quad = sum(m.pct_quad_dom   or 0.0 for m in maps) / n
                avg_post = sum(m.pct_posterior  or 0.0 for m in maps) / n
                avg_push = sum(m.pct_upper_push or 0.0 for m in maps) / n
                avg_pull = sum(m.pct_upper_pull or 0.0 for m in maps) / n
                avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
                pct_c_weight = (
                    avg_quad**2 + avg_post**2 +
                    avg_push**2 + avg_pull**2 + avg_arms**2
                )
                pct_p_weight = avg_quad + avg_post + avg_push + avg_pull + avg_arms

        if pct_c_weight == 0.0 and pct_p_weight == 0.0:
            # Fallback: equal distribution across four patterns
            avg_quad = avg_post = avg_push = avg_pull = 0.25
            pct_c_weight = 4 * (0.25 ** 2)
            pct_p_weight = 4 * 0.25

        central    += raw * pct_c_weight
        peripheral += raw * pct_p_weight
        knee += raw * avg_quad
        hip  += raw * avg_post
        push += raw * avg_push
        pull += raw * avg_pull
        arms += raw * avg_arms

    return {
        "central":    round(central,    3),
        "peripheral": round(peripheral, 3),
        "knee":       round(knee,       3),
        "hip":        round(hip,        3),
        "push":       round(push,       3),
        "pull":       round(pull,       3),
        "arms":       round(arms,       3),
    }

# --- Startup ---
ARMS_MIGRATION_SETTING = "migration_arms_group_v1"


def startup():
    from rackbook.config import monitoring_read_path_problem, validate_database_paths
    from database import _db_path
    validate_database_paths(_db_path)
    problem = monitoring_read_path_problem(_db_path)
    if problem:
        logging.getLogger(__name__).warning(problem)
    init_db()
    db = SessionLocal()
    try:
        seed_rpe_table(db)
        _seed_and_migrate_session_processing_settings(db)
        # The session RPE feel check applies from the day this version first starts (#199).
        if _get_setting_value(db, srpe_modifier.START_SETTING) is None:
            _set_setting_value(db, srpe_modifier.START_SETTING, local_today().isoformat())
        # Sessions are scored by content, without labels or verification, from the day this
        # version first starts (#200); earlier days keep their label-based numbers.
        if _get_setting_value(db, session_scoring.START_SETTING) is None:
            _set_setting_value(db, session_scoring.START_SETTING, local_today().isoformat())
        session_scoring.verify_retired_days(db, host_database)
        # Arms stress group (#253): once, move unreviewed auto-classified curls and triceps
        # isolation into Arms. Mappings reviewed by hand are never changed.
        if _get_setting_value(db, ARMS_MIGRATION_SETTING) is None:
            from exercise_classifier import adopt_arms_group
            adopt_arms_group(db)
            _set_setting_value(db, ARMS_MIGRATION_SETTING, "1")
        db.commit()
    finally:
        db.close()

    from rackbook.main import initialize
    initialize()
    training_integration.enable()
    if os.environ.get("HEVY_BACKUP_WORKER", "1") != "0":
        # The Hevy backup runs in the background; saving never waits on it (ADR 0003).
        from rackbook import hevy_backup, hevy_client as training_hevy_client
        hevy_backup.start(training_hevy_client.HevyClient)

# --- Sync state (prevents concurrent imports and rate-limits manual triggers) ---
_sync_lock = threading.Lock()
_sync_status = {"running": False, "last_result": None, "last_run": None}

# --- Settings helper ---
_CONDITIONING_SCALING_DEFAULT = 29.0
_HYP_SCALING_DEFAULT = 29.0
_AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT = 0.87

_V2_SETTINGS_DEFAULTS = {
    "v2_threshold_stressed": 0.75,
    "v2_threshold_neutral": 0.50,
    "tsb_threshold_underloaded": 8.0,
    "tsb_threshold_slightly_fresh": 3.0,
    "tsb_threshold_balanced": -5.0,
    "tsb_threshold_slightly_fatigued": -10.0,
    "conditioning_stress_scaling_factor": _CONDITIONING_SCALING_DEFAULT,
    "hypertrophy_stress_scaling_factor": _HYP_SCALING_DEFAULT,
    "auto_verify_confidence_threshold": _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT,
}

_CALIBRATION_DEFAULTS = {
    "enabled": False,
    "threshold_large_decrease": 15.0,
    "threshold_decrease": 13.0,
    "threshold_continue": 8.0,
    "threshold_increase": 6.0,
    "v2_threshold_stressed": 0.75,
    "v2_threshold_neutral": 0.50,
    "tsb_threshold_underloaded": 8.0,
    "tsb_threshold_slightly_fresh": 3.0,
    "tsb_threshold_balanced": -5.0,
    "tsb_threshold_slightly_fatigued": -10.0,
    "adaptive_enabled": False,
    "adaptive_lookback_days": 90,
    "adaptive_min_entries": 21,
}

_VALID_MODALITIES = {"strength", "hypertrophy", "conditioning", "cardio"}


def _normalize_modality(value: str | None) -> str:
    normalized = (value or "").strip().lower()
    if normalized not in _VALID_MODALITIES:
        raise HTTPException(
            status_code=422,
            detail="modality must be one of: strength, hypertrophy, conditioning, cardio",
        )
    return normalized


def _assert_session_can_be_verified(modality: str, duration_minutes: int | None, srpe: float | None) -> None:
    if duration_minutes is None or duration_minutes <= 0 or duration_minutes > 480:
        raise HTTPException(
            status_code=422,
            detail="Valid duration_minutes (1..480) is required before verification.",
        )

    if modality in {"conditioning", "cardio"} and srpe is None:
        raise HTTPException(
            status_code=422,
            detail="sRPE is required to verify conditioning/cardio sessions.",
        )

def _get_setting_value(db: Session, key: str) -> str | None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row else None

def _set_setting_value(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def _get_ai_api_key(db: Session) -> str | None:
    encrypted_api_key = _get_setting_value(db, "ai_api_key")
    if not encrypted_api_key:
        return None
    try:
        api_key = _decrypt(encrypted_api_key)
    except Exception:
        return None
    if not api_key:
        return None
    return api_key


def _extract_provider_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None

    if isinstance(payload, dict):
        if isinstance(payload.get("error"), dict):
            msg = payload["error"].get("message") or payload["error"].get("type")
            if msg:
                return str(msg)
        if isinstance(payload.get("error"), str):
            return payload["error"]
        if isinstance(payload.get("message"), str):
            return payload["message"]

    text = (response.text or "").strip()
    return text if text else f"HTTP {response.status_code}"


def _openai_compatible_messages(system_prompt: str, history: list[AIChatMessage], message: str) -> list[dict]:
    out = [{"role": "system", "content": system_prompt}]
    for item in history:
        role = (item.role or "").strip().lower()
        content = (item.content or "").strip()
        if role not in {"system", "user", "assistant"} or not content:
            continue
        out.append({"role": role, "content": content})
    out.append({"role": "user", "content": message})
    return out


def _ai_endpoint(db: Session) -> dict:
    """The saved provider, address and model for AI requests (never the key)."""
    endpoint = ai_provider.load(lambda key: _get_setting_value(db, key))
    if not endpoint["url"]:
        raise HTTPException(status_code=422, detail="Enter the address for your AI provider in Settings.")
    return endpoint


def _coach_tools_enabled() -> bool:
    """The coach's lookups are off unless COACH_TOOLS_ENABLED=1 (docs/plans/coach-tools.md)."""
    return os.environ.get("COACH_TOOLS_ENABLED", "0") == "1"


def _stream_openrouter(model: str, api_key: str, messages: list[dict], on_finish=None, endpoint: dict | None = None, tools=None,
                       answer_only: bool = False) -> StreamingResponse:
    # The name is historical: any provider in ai_provider.PROVIDERS is reached the same way.
    # With `tools` (coaching_agent.Tool list) the reply may look things up first; a provider that refuses
    # tools gets the same request once more without them, so the reply still arrives.
    endpoint = endpoint or dict(label="OpenRouter", url=ai_provider.PROVIDERS["openrouter"][1])
    client = httpx.Client(timeout=httpx.Timeout(90.0, connect=20.0))
    responses = []

    def open_round(round_messages, tool_schemas):
        response = coaching_provider.open_round(client, endpoint, api_key, model, round_messages, tool_schemas,
                                                _extract_provider_error_message)
        responses.append(response)
        return response

    def _close():
        for response in responses:
            response.close()
        client.close()

    schemas = coaching_agent.schemas(tools) if tools else None
    try:
        try:
            first = open_round(messages, schemas)
        except coaching_provider.ProviderRequestError as exc:
            if not (schemas and exc.status in coaching_provider.TOOLS_REFUSED_STATUSES):
                raise
            schemas = None
            first = open_round(messages, None)
    except coaching_provider.ProviderRequestError as exc:
        client.close()
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if schemas:
        def later_round(round_messages, tool_schemas):
            try:
                return open_round(round_messages, tool_schemas).iter_text()
            except coaching_provider.ProviderRequestError as exc:
                raise coaching_agent.ProviderError(str(exc)) from exc
        chunks = coaching_agent.run(later_round, messages, tools, first=first.iter_text(), answer_only=answer_only)
    else:
        chunks = first.iter_text()
    return StreamingResponse(
        coaching_stream.relay(chunks, on_finish, close=_close),
        media_type="text/event-stream",
    )


def _seed_and_migrate_session_processing_settings(db: Session) -> None:
    """
    Seed Session Processing defaults for new installs.
    """
    key = "auto_verify_confidence_threshold"
    raw = _get_setting_value(db, key)
    if raw is None:
        _set_setting_value(db, key, str(_AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT))
    else:
        try:
            stored = float(raw)
        except (TypeError, ValueError):
            stored = None
        if stored in {0.90, 0.95}:
            _set_setting_value(db, key, str(_AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT))

def _get_conditioning_scaling_factor(db: Session) -> float:
    """
    Read conditioning_stress_scaling_factor from app_settings.
    Normalises (sRPE × duration_minutes) onto the same scale as strength stress.
    Default 29 — chosen so a moderate conditioning session (sRPE 7, 45 min) produces
    a combined stress comparable to a moderate strength day.
    """
    raw = _get_setting_value(db, "conditioning_stress_scaling_factor")
    if raw is None:
        return _CONDITIONING_SCALING_DEFAULT
    try:
        v = float(raw)
        return v if v > 0 else _CONDITIONING_SCALING_DEFAULT
    except (TypeError, ValueError):
        return _CONDITIONING_SCALING_DEFAULT


def _get_auto_verify_confidence_threshold(db: Session) -> float:
    raw = _get_setting_value(db, "auto_verify_confidence_threshold")
    if raw is None:
        return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT
    if 0.50 <= value <= 1.00:
        return value
    return _AUTO_VERIFY_CONFIDENCE_THRESHOLD_DEFAULT


def _validate_tsb_thresholds(cfg: dict) -> None:
    if not (
        cfg["tsb_threshold_underloaded"] >= cfg["tsb_threshold_slightly_fresh"] >=
        cfg["tsb_threshold_balanced"] >= cfg["tsb_threshold_slightly_fatigued"]
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                "TSB thresholds must be in descending order: "
                "underloaded >= slightly_fresh >= balanced >= slightly_fatigued"
            ),
        )


def _validate_pattern_thresholds(cfg: dict) -> None:
    stressed = float(cfg["v2_threshold_stressed"])
    neutral = float(cfg["v2_threshold_neutral"])
    if not (stressed > neutral > 0.0):
        raise HTTPException(
            status_code=422,
            detail="Pattern thresholds must satisfy stressed > neutral > 0",
        )


def _validate_conditioning_scale(cfg: dict) -> None:
    scale = float(cfg["conditioning_stress_scaling_factor"])
    if scale <= 0.0:
        raise HTTPException(
            status_code=422,
            detail="Conditioning load scale must be greater than 0",
        )


def _validate_hypertrophy_scale(cfg: dict) -> None:
    scale = float(cfg["hypertrophy_stress_scaling_factor"])
    if scale <= 0.0:
        raise HTTPException(
            status_code=422,
            detail="Hypertrophy load scale must be greater than 0",
        )


def _validate_auto_verify_threshold(cfg: dict) -> None:
    threshold = float(cfg["auto_verify_confidence_threshold"])
    if not (0.50 <= threshold <= 1.00):
        raise HTTPException(
            status_code=422,
            detail="Auto-verify confidence threshold must be between 0.50 and 1.00",
        )


def _get_v2_settings(db: Session) -> dict:
    def _safe_float(raw: str | None, default: float) -> float:
        if raw is None:
            return default
        try:
            return float(raw)
        except (TypeError, ValueError):
            return default

    cfg = {
        "tsb_threshold_underloaded": _safe_float(
            _get_setting_value(db, "tsb_threshold_underloaded"),
            _V2_SETTINGS_DEFAULTS["tsb_threshold_underloaded"],
        ),
        "tsb_threshold_slightly_fresh": _safe_float(
            _get_setting_value(db, "tsb_threshold_slightly_fresh"),
            _V2_SETTINGS_DEFAULTS["tsb_threshold_slightly_fresh"],
        ),
        "tsb_threshold_balanced": _safe_float(
            _get_setting_value(db, "tsb_threshold_balanced"),
            _V2_SETTINGS_DEFAULTS["tsb_threshold_balanced"],
        ),
        "tsb_threshold_slightly_fatigued": _safe_float(
            _get_setting_value(db, "tsb_threshold_slightly_fatigued"),
            _V2_SETTINGS_DEFAULTS["tsb_threshold_slightly_fatigued"],
        ),
        "v2_threshold_stressed": _safe_float(
            _get_setting_value(db, "fatigue_v2_threshold_stressed"),
            _V2_SETTINGS_DEFAULTS["v2_threshold_stressed"],
        ),
        "v2_threshold_neutral": _safe_float(
            _get_setting_value(db, "fatigue_v2_threshold_neutral"),
            _V2_SETTINGS_DEFAULTS["v2_threshold_neutral"],
        ),
        "conditioning_stress_scaling_factor": _safe_float(
            _get_setting_value(db, "conditioning_stress_scaling_factor"),
            _V2_SETTINGS_DEFAULTS["conditioning_stress_scaling_factor"],
        ),
        "hypertrophy_stress_scaling_factor": _safe_float(
            _get_setting_value(db, "hypertrophy_stress_scaling_factor"),
            _V2_SETTINGS_DEFAULTS["hypertrophy_stress_scaling_factor"],
        ),
        "auto_verify_confidence_threshold": _safe_float(
            _get_setting_value(db, "auto_verify_confidence_threshold"),
            _V2_SETTINGS_DEFAULTS["auto_verify_confidence_threshold"],
        ),
    }
    _validate_tsb_thresholds(cfg)
    _validate_pattern_thresholds(cfg)
    _validate_conditioning_scale(cfg)
    _validate_hypertrophy_scale(cfg)
    _validate_auto_verify_threshold(cfg)
    return cfg


def _get_calibration_settings(db: Session) -> dict:
    def _safe_float(raw: str | None, default: float) -> float:
        if raw is None:
            return default
        try:
            return float(raw)
        except (TypeError, ValueError):
            return default

    def _safe_int(raw: str | None, default: int) -> int:
        if raw is None:
            return default
        try:
            return int(raw)
        except (TypeError, ValueError):
            return default

    enabled_raw = _get_setting_value(db, "fatigue_calibration_enabled")
    ld_raw = _get_setting_value(db, "fatigue_threshold_large_decrease")
    d_raw = _get_setting_value(db, "fatigue_threshold_decrease")
    c_raw = _get_setting_value(db, "fatigue_threshold_continue")
    i_raw = _get_setting_value(db, "fatigue_threshold_increase")
    v2_stressed_raw = _get_setting_value(db, "fatigue_v2_threshold_stressed")
    v2_neutral_raw = _get_setting_value(db, "fatigue_v2_threshold_neutral")
    tsb_underloaded_raw = _get_setting_value(db, "tsb_threshold_underloaded")
    tsb_fresh_raw = _get_setting_value(db, "tsb_threshold_slightly_fresh")
    tsb_balanced_raw = _get_setting_value(db, "tsb_threshold_balanced")
    tsb_slightly_fatigued_raw = _get_setting_value(db, "tsb_threshold_slightly_fatigued")
    adaptive_enabled_raw = _get_setting_value(db, "fatigue_calibration_adaptive_enabled")
    adaptive_lookback_raw = _get_setting_value(db, "fatigue_calibration_adaptive_lookback_days")
    adaptive_min_raw = _get_setting_value(db, "fatigue_calibration_adaptive_min_entries")

    cfg = {
        "enabled": enabled_raw == "1" if enabled_raw is not None else _CALIBRATION_DEFAULTS["enabled"],
        "threshold_large_decrease": _safe_float(ld_raw, _CALIBRATION_DEFAULTS["threshold_large_decrease"]),
        "threshold_decrease": _safe_float(d_raw, _CALIBRATION_DEFAULTS["threshold_decrease"]),
        "threshold_continue": _safe_float(c_raw, _CALIBRATION_DEFAULTS["threshold_continue"]),
        "threshold_increase": _safe_float(i_raw, _CALIBRATION_DEFAULTS["threshold_increase"]),
        "v2_threshold_stressed": _safe_float(v2_stressed_raw, _CALIBRATION_DEFAULTS["v2_threshold_stressed"]),
        "v2_threshold_neutral": _safe_float(v2_neutral_raw, _CALIBRATION_DEFAULTS["v2_threshold_neutral"]),
        "tsb_threshold_underloaded": _safe_float(tsb_underloaded_raw, _CALIBRATION_DEFAULTS["tsb_threshold_underloaded"]),
        "tsb_threshold_slightly_fresh": _safe_float(tsb_fresh_raw, _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fresh"]),
        "tsb_threshold_balanced": _safe_float(tsb_balanced_raw, _CALIBRATION_DEFAULTS["tsb_threshold_balanced"]),
        "tsb_threshold_slightly_fatigued": _safe_float(tsb_slightly_fatigued_raw, _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fatigued"]),
        "adaptive_enabled": adaptive_enabled_raw == "1" if adaptive_enabled_raw is not None else _CALIBRATION_DEFAULTS["adaptive_enabled"],
        "adaptive_lookback_days": _safe_int(adaptive_lookback_raw, _CALIBRATION_DEFAULTS["adaptive_lookback_days"]),
        "adaptive_min_entries": _safe_int(adaptive_min_raw, _CALIBRATION_DEFAULTS["adaptive_min_entries"]),
    }
    return cfg

# --- Sync Executor (shared by incremental and full sync) ---

def _hevy_import_blocked():
    """'paused' or 'off' when the Hevy backup switch stops imports (Settings, ADR 0003), else None."""
    mode = training_integration.hevy_mode()
    return mode if mode in ("paused", "off") else None


def _execute_sync_pipeline(db: Session) -> dict:
    """
    Core sync pipeline: resolve API key, call importer, update status, return response payload.
    Called by both trigger_sync (incremental) and trigger_sync_full (full reimport).
    Assumes lock is already acquired by the caller.
    """
    api_key = _get_db_api_key(db)
    db.info["hevy_api_key"] = api_key
    result = import_hevy_data(db)
    _sync_status["last_result"] = result
    _sync_status["last_run"] = datetime.utcnow()
    return {
        "status": "complete",
        "synced_at": _sync_status["last_run"].isoformat() + "Z",
    }

# --- Routes ---

@app.get("/", include_in_schema=False)
def serve_frontend():
    index = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index):
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return {"message": "Hevy Fatigue API — place index.html in the static/ folder"}

SYNC_FAILED_MESSAGE = "Check the server log for details."
HEVY_UNREACHABLE_MESSAGE = "Could not reach Hevy. Check the API key in Settings."


def run_incremental_sync(db: Session) -> dict:
    """
    Incremental sync as a service that reports its own outcome (#148), so callers
    never read another run's result from `_sync_status`:
      {"status": "already_running"}                      another sync holds the lock
      {"status": "complete", "synced_at": ..., "result": <importer result>}
      {"status": "failed", "error": <message>}
      {"status": "paused" | "off", "result": {}}         the Hevy backup switch is not On: nothing is imported
    A sync failure is returned, not raised.
    """
    blocked = _hevy_import_blocked()
    if blocked:
        return {"status": blocked, "synced_at": None, "result": {}}
    if not _sync_lock.acquire(blocking=False):
        return {"status": "already_running"}

    try:
        _sync_status["running"] = True
        payload = _execute_sync_pipeline(db)
        # Still holding the lock, so this is this run's own result.
        return {**payload, "result": _sync_status["last_result"]}
    except Exception:
        # Details stay in the server log; callers only learn that this sync failed.
        logging.getLogger(__name__).exception("Incremental sync failed")
        _sync_status["last_result"] = {"error": SYNC_FAILED_MESSAGE}
        return {"status": "failed", "error": SYNC_FAILED_MESSAGE}
    finally:
        _sync_status["running"] = False
        _sync_lock.release()


@app.post("/api/sync")
def trigger_sync(force: bool = False, db: Session = Depends(get_db)):
    """
    Incremental sync: pull latest workouts from Hevy API since last sync.
    Rejects if a sync is already running.
    """
    outcome = run_incremental_sync(db)
    if outcome["status"] == "failed":
        raise HTTPException(status_code=500, detail=SYNC_FAILED_MESSAGE)
    result = outcome.pop("result", None) or {}
    if isinstance(result.get("new_sets"), int):
        outcome["new_sets"] = result["new_sets"]
    if result.get("error"):
        # The importer reports an unreachable Hevy as an error result, not an exception.
        outcome["error"] = HEVY_UNREACHABLE_MESSAGE
    return outcome

@app.post("/api/sync/full")
def trigger_sync_full(db: Session = Depends(get_db)):
    """
    Full sync: wipe imported workout data and reimport entire history from Hevy.
    Intended for recovery after canonical renames or data integrity issues.
    Preserves daily check-ins, exercise mappings, canonical names, and the
    sRPE/modality/duration/verified details typed in for each session.
    Rejects if a sync is already running.
    """
    blocked = _hevy_import_blocked()
    if blocked:
        return {"status": blocked, "synced_at": None}  # checked before the wipe: nothing is touched
    if not _sync_lock.acquire(blocking=False):
        return {"status": "already_running"}

    try:
        # Step 1: Log current app_settings sync keys for auditing
        all_keys = db.query(AppSetting.key).order_by(AppSetting.key).all()
        logged_keys = [row[0] for row in all_keys]
        print(f"[Full Sync] Current app_settings keys before reset: {logged_keys}")

        # Step 2-4: Begin transaction for atomic key-clear + data-wipe
        try:
            # Clear sync-state keys from app_settings
            db.query(AppSetting).filter(AppSetting.key == "last_sync").delete(synchronize_session=False)
            db.query(AppSetting).filter(AppSetting.key == "migration_incremental_sync_v1").delete(synchronize_session=False)
            
            # Keep typed-in session details (sRPE, confirmed modality/duration, verified
            # status) in app_settings, committed with the wipe; the reimport restores them.
            # Imported here, not at module top: the offline trial replay stubs `importer`
            # with only the two names above.
            from importer import store_preserved_session_fields
            store_preserved_session_fields(db)

            # Wipe imported workout data (FK-safe order: workout_logs first, then sessions)
            db.query(WorkoutLog).delete(synchronize_session=False)
            db.query(WorkoutSession).delete(synchronize_session=False)
            
            db.commit()
            print("[Full Sync] Successfully cleared sync state and wiped workout data")
        except Exception as reset_err:
            db.rollback()
            print(f"[Full Sync] Reset transaction failed, no changes applied: {reset_err}")
            raise HTTPException(
                status_code=500,
                detail=f"Full sync reset failed: {reset_err}. No data was changed. Please try again."
            )

        # Step 5: Call shared sync executor to reimport data
        _sync_status["running"] = True
        try:
            return _execute_sync_pipeline(db)
        except Exception as import_err:
            # Step 6: If import fails after wipe, set error state and return explicit message
            print(f"[Full Sync] Import failed after data wipe: {import_err}")
            _set_setting_value(db, "sync_full_error_state", str(import_err))
            db.commit()
            _sync_status["last_result"] = {"error": str(import_err)}
            raise HTTPException(
                status_code=500,
                detail="Full sync failed after data wipe — use Sync Now to retry or restore from backup"
            )
    finally:
        # Step 7: Release lock
        _sync_status["running"] = False
        _sync_lock.release()

@app.get("/api/sync/status")
def sync_status():
    """Check whether a sync is currently running and what the last run returned."""
    return {"running": _sync_status["running"], "last_result": _sync_status["last_result"]}


# ── Settings ──────────────────────────────────────────────────────────────────

@app.get("/api/settings")
def get_settings(db: Session = Depends(get_db)):
    """Return whether the Hevy API key is configured, and a masked preview."""
    try:
        key = _get_db_api_key(db)
    except StoredKeyUnreadable:
        return {"api_key_set": False, "api_key_preview": None, "api_key_error": UNREADABLE_KEY_MESSAGE}
    if key and len(key) >= 4:
        preview = "···" + key[-4:]
    elif key:
        preview = "···"
    else:
        preview = None
    return {"api_key_set": bool(key), "api_key_preview": preview}

@app.put("/api/settings")
def save_settings(data: SettingsInput, db: Session = Depends(get_db)):
    """Encrypt and save the Hevy API key in the database."""
    key = data.hevy_api_key.strip()
    if not key:
        raise HTTPException(status_code=422, detail="API key cannot be empty.")
    encrypted = _encrypt(key)
    row = db.query(AppSetting).filter(AppSetting.key == "hevy_api_key").first()
    if row:
        row.value = encrypted
    else:
        db.add(AppSetting(key="hevy_api_key", value=encrypted))
    db.commit()
    preview = "···" + key[-4:] if len(key) >= 4 else "···"
    return {"message": "API key saved.", "api_key_preview": preview}


def _ai_settings_view(db: Session) -> dict:
    api_key = _get_ai_api_key(db)
    saved = ai_provider.load(lambda key: _get_setting_value(db, key))
    return {
        "configured": bool(api_key),
        "api_key_preview": "···" + api_key[-4:] if api_key else None,
        "provider": saved["provider"],
        "base_url": saved["base_url"],
        "model": saved["model"],
        # The logger and older pages read default_model as the model to send.
        "default_model": saved["model"],
        "providers": ai_provider.providers(),
    }


@app.get("/api/settings/ai")
def get_ai_settings(db: Session = Depends(get_db)):
    return _ai_settings_view(db)


@app.put("/api/settings/ai")
def save_ai_settings(data: AISettingsInput, db: Session = Depends(get_db)):
    api_key = (data.api_key or "").strip()
    try:
        ai_provider.save(
            lambda key: _get_setting_value(db, key), lambda key, value: _set_setting_value(db, key, value),
            provider=data.provider, base_url=data.base_url, model=data.model)
    except ai_provider.SettingError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if api_key:
        _set_setting_value(db, "ai_api_key", _encrypt(api_key))
    db.commit()
    return _ai_settings_view(db)


@app.delete("/api/settings/ai/key")
def remove_ai_key(db: Session = Depends(get_db)):
    db.query(AppSetting).filter(AppSetting.key == "ai_api_key").delete()
    db.commit()
    return _ai_settings_view(db)


@app.post("/api/settings/ai/test")
def test_ai_settings(db: Session = Depends(get_db)):
    """Send one tiny request with the saved provider, model and key."""
    api_key = _get_ai_api_key(db)
    if not api_key:
        return {"ok": False, "detail": "Save an API key first."}
    ok, detail = ai_provider.check(ai_provider.load(lambda key: _get_setting_value(db, key)), api_key)
    return {"ok": ok, "detail": detail}

@app.get("/api/settings/test")
def test_api_key(db: Session = Depends(get_db)):
    """Test whether the stored API key can reach the Hevy API."""
    from hevy_client import HevyClient
    try:
        key = _get_db_api_key(db)
    except StoredKeyUnreadable:
        return {"ok": False, "detail": UNREADABLE_KEY_MESSAGE}
    client = HevyClient(api_key=key)
    ok = client.test_connection()
    return {"ok": ok}

@app.get("/api/settings/v2")
def get_v2_settings(db: Session = Depends(get_db)):
    """Return v2-facing settings used by training state, pattern status, and conditioning scale."""
    return _get_v2_settings(db)


@app.put("/api/settings/v2/pattern-sensitivity")
def save_pattern_sensitivity(data: PatternSensitivityInput, db: Session = Depends(get_db)):
    cfg = {
        "v2_threshold_stressed": round(float(data.v2_threshold_stressed), 3),
        "v2_threshold_neutral": round(float(data.v2_threshold_neutral), 3),
    }
    _validate_pattern_thresholds(cfg)
    _set_setting_value(db, "fatigue_v2_threshold_stressed", str(cfg["v2_threshold_stressed"]))
    _set_setting_value(db, "fatigue_v2_threshold_neutral", str(cfg["v2_threshold_neutral"]))
    db.commit()
    return {"message": "Pattern sensitivity saved.", **cfg}


@app.put("/api/settings/v2/session-processing")
def save_session_processing(data: SessionProcessingInput, db: Session = Depends(get_db)):
    cfg = {
        "conditioning_stress_scaling_factor": round(float(data.conditioning_stress_scaling_factor), 3),
        "hypertrophy_stress_scaling_factor": round(float(data.hypertrophy_stress_scaling_factor), 3),
        "auto_verify_confidence_threshold": round(float(data.auto_verify_confidence_threshold), 2),
    }
    _validate_conditioning_scale(cfg)
    _validate_hypertrophy_scale(cfg)
    _validate_auto_verify_threshold(cfg)
    _set_setting_value(db, "conditioning_stress_scaling_factor", str(cfg["conditioning_stress_scaling_factor"]))
    _set_setting_value(db, "hypertrophy_stress_scaling_factor", str(cfg["hypertrophy_stress_scaling_factor"]))
    _set_setting_value(db, "auto_verify_confidence_threshold", str(cfg["auto_verify_confidence_threshold"]))
    db.commit()
    return {"message": "Session processing settings saved.", **cfg}


@app.post("/api/settings/v2/reclassify-sessions")
def reclassify_sessions(data: SessionReclassificationInput, db: Session = Depends(get_db)):
    result = reclassify_existing_sessions(db=db, force_all=bool(data.force_all))
    return {
        "message": (
            f"{result['reclassified_sessions']} sessions reclassified, "
            f"{result['skipped_verified_sessions']} verified sessions skipped"
        ),
        **result,
    }


# ── Training Load (ATL / CTL / TSB) ──────────────────────────────────────────

def _training_stress_included_through(db: Session) -> date_type:
    """Imported training through yesterday remains active even without check-ins."""
    return date_type.today() - timedelta(days=1)


def _compute_training_load(days: int, db: Session) -> tuple[list[dict], float, float, dict, dict]:
    """
    Calculate ATL, CTL, and TSB for each day using exponentially weighted
    moving averages of the combined daily stress score (central + peripheral).

    ATL (Acute Training Load)   — 7-day EWMA  — short-term fatigue
    CTL (Chronic Training Load) — 42-day EWMA — long-term fitness baseline (Allen 2019 / TrainingPeaks standard)
    TSB (Training Stress Balance) = CTL - ATL  — positive = fresh, negative = fatigued

    Also computes four parallel pattern EWMAs (knee/hip/push/pull) using the
    same k values, sourced from calculate_stress_scores pattern breakdown.
    Pattern loads are included in each history item as "pattern_loads".
    """
    k_atl = 2 / (7  + 1)   # ≈ 0.250
    k_ctl = 2 / (42 + 1)   # ≈ 0.046

    # Pull enough history for CTL to converge (at least 90 days behind)
    lookback = max(days + 150, 180)
    from_date = date_type.today() - timedelta(days=lookback)

    settings = _get_v2_settings(db)
    conditioning_scale = float(settings.get("conditioning_stress_scaling_factor", 29.0) or 29.0)
    hyp_scale = float(settings.get("hypertrophy_stress_scaling_factor", 29.0) or 29.0)

    # Get every distinct workout date in the lookback window
    workout_dates = (
        db.query(WorkoutLog.date)
        .filter(WorkoutLog.date >= from_date)
        .distinct()
        .order_by(WorkoutLog.date)
        .all()
    )

    # Build dicts of date → combined stress and date → pattern stress
    stress_by_date: dict = {}
    pattern_stress_by_date: dict = {}
    pattern_tonnage_by_date: dict = {}
    for row in workout_dates:
        scores = calculate_stress_scores(
            row.date,
            db,
            conditioning_scale=conditioning_scale,
            hyp_scale=hyp_scale,
        )
        stress_by_date[row.date] = scores["central"] + scores["peripheral"]
        pattern_stress_by_date[row.date] = {
            "knee": scores["knee"],
            "hip":  scores["hip"],
            "push": scores["push"],
            "pull": scores["pull"],
            "arms": scores["arms"],
        }

    # Build per-pattern tonnage per day
    tonnage_rows = (
        db.query(
            WorkoutLog.weight_lbs,
            WorkoutLog.reps,
            WorkoutLog.exercise_title,
            WorkoutSession.workout_date,
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .filter(
            WorkoutSession.workout_date >= from_date,
            WorkoutSession.workout_date <= date_type.today(),
        )
        .all()
    )

    exercise_titles = list({r.exercise_title for r in tonnage_rows if r.exercise_title})
    mapping_rows = (
        db.query(ExerciseMapping)
        .filter(ExerciseMapping.exercise_title.in_(exercise_titles))
        .all()
    ) if exercise_titles else []
    mapping_dict = {m.exercise_title: m for m in mapping_rows}

    for weight_lbs, reps, exercise_title, workout_date in tonnage_rows:
        raw_tonnage = float(weight_lbs or 0.0) * int(reps or 0)
        if raw_tonnage <= 0:
            continue
        m = mapping_dict.get(exercise_title)
        arms = 0.0
        if m is None:
            quad = post = push = pull = 0.25
        else:
            total = ((m.pct_quad_dom or 0.0) + (m.pct_posterior or 0.0) + (m.pct_upper_push or 0.0)
                     + (m.pct_upper_pull or 0.0) + (m.pct_arms or 0.0))
            if total <= 0:
                quad = post = push = pull = 0.25
            else:
                quad = (m.pct_quad_dom    or 0.0) / total
                post = (m.pct_posterior   or 0.0) / total
                push = (m.pct_upper_push  or 0.0) / total
                pull = (m.pct_upper_pull  or 0.0) / total
                arms = (m.pct_arms        or 0.0) / total

        if workout_date not in pattern_tonnage_by_date:
            pattern_tonnage_by_date[workout_date] = {"knee": 0.0, "hip": 0.0, "push": 0.0, "pull": 0.0, "arms": 0.0}

        pattern_tonnage_by_date[workout_date]["knee"] += raw_tonnage * quad
        pattern_tonnage_by_date[workout_date]["hip"]  += raw_tonnage * post
        pattern_tonnage_by_date[workout_date]["push"] += raw_tonnage * push
        pattern_tonnage_by_date[workout_date]["pull"] += raw_tonnage * pull
        pattern_tonnage_by_date[workout_date]["arms"] += raw_tonnage * arms

    _PATTERNS = ("knee", "hip", "push", "pull", "arms")

    # Walk day-by-day applying EWMA
    atl, ctl = 0.0, 0.0
    atl_max, ctl_max = 0.0, 0.0
    p_atl = {p: 0.0 for p in _PATTERNS}
    p_ton_atl = {p: 0.0 for p in _PATTERNS}
    p_ctl = {p: 0.0 for p in _PATTERNS}
    results = []
    start = from_date
    end   = date_type.today()
    current = start
    cutoff  = date_type.today() - timedelta(days=days - 1)

    included_through = _training_stress_included_through(db)

    while current <= end:
        # Morning monitoring uses completed days; missing check-ins never erase training.
        locked_in = current <= included_through
        stress = stress_by_date.get(current, 0.0) if locked_in else 0.0
        p_stress = pattern_stress_by_date.get(current, {p: 0.0 for p in _PATTERNS}) if locked_in else {p: 0.0 for p in _PATTERNS}

        atl = stress * k_atl + atl * (1 - k_atl)
        ctl = stress * k_ctl + ctl * (1 - k_ctl)
        tsb = ctl - atl

        for p in _PATTERNS:
            ps = p_stress.get(p, 0.0)
            p_atl[p] = ps * k_atl + p_atl[p] * (1 - k_atl)
            p_ctl[p] = ps * k_ctl + p_ctl[p] * (1 - k_ctl)

        p_ton = pattern_tonnage_by_date.get(current, {p: 0.0 for p in _PATTERNS})
        for p in _PATTERNS:
            pt = p_ton.get(p, 0.0)
            p_ton_atl[p] = pt * k_atl + p_ton_atl[p] * (1 - k_atl)

        # Track full-lookback maxima for normalization (not just the display window)
        if atl > atl_max:
            atl_max = atl
        if ctl > ctl_max:
            ctl_max = ctl

        if current >= cutoff:
            results.append({
                "date":       str(current),
                "atl":        round(atl, 2),
                "ctl":        round(ctl, 2),
                "tsb":        round(tsb, 2),
                "stress":     round(stress, 2),
                "pattern_loads": {
                    p: {
                        "stress":  p_stress.get(p, 0.0),
                        "atl":     round(p_atl[p], 6),
                        "ctl":     round(p_ctl[p], 6),
                        "tsb":     round(p_ctl[p] - p_atl[p], 3),
                        "ton_atl": round(p_ton_atl[p], 1),
                    }
                    for p in _PATTERNS
                },
            })
        current += timedelta(days=1)

    return results, max(atl_max, 1.0), max(ctl_max, 1.0), stress_by_date, pattern_stress_by_date


_REC_LEVELS = ["large_decrease", "decrease", "continue", "increase", "large_increase"]

def _tsb_recommendation(tsb: float) -> str:
    if   tsb >  15: return "large_increase"
    elif tsb >  10: return "increase"
    elif tsb > -10: return "continue"
    elif tsb > -15: return "decrease"
    else:           return "large_decrease"

def _subjective_fatigue(entry) -> float:
    """0.0 (fully fresh) → 1.0 (maximally fatigued) from a DailyReadiness entry."""
    t = (entry.tiredness          or 0) / 4
    r = (entry.perceived_recovery or 0) / 4
    s = ((entry.sore_quad_dom  or 0) + (entry.sore_posterior  or 0) +
         (entry.sore_upper_push or 0) + (entry.sore_upper_pull or 0)) / 16
    # Subjective base weighting (global score):
    # joints are collected but not included in fatigue score weighting.
    return round(0.45 * t + 0.30 * r + 0.25 * s, 3)

def _clamp(value: float, min_value: float, max_value: float) -> float:
    return max(min_value, min(max_value, value))

def _training_modifier(history: list[dict]) -> float:
    """
    Convert recent training stress into a bounded fatigue modifier.

    Positive modifier increases fatigue score (worse); negative reduces it.
    Uses a weighted 3-day recent load vs personal baseline for adaptability.
    """
    if not history:
        return 0.0

    stresses = [max(0.0, float(day.get("stress", 0.0))) for day in history]
    if not any(stresses):
        return 0.0

    return _training_modifier_for_index(stresses, len(stresses) - 1)

def _training_modifier_for_index(stresses: list[float], idx: int) -> float:
    """Compute bounded training modifier using a given day index in a stress series."""
    if not stresses or idx < 0 or idx >= len(stresses):
        return 0.0

    s1 = stresses[idx]
    s2 = stresses[idx - 1] if idx - 1 >= 0 else 0.0
    s3 = stresses[idx - 2] if idx - 2 >= 0 else 0.0
    recent_load = (1.0 * s1 + 0.6 * s2 + 0.3 * s3) / 1.9

    baseline_pool = stresses[:max(0, idx - 2)]
    baseline_slice = baseline_pool[-28:] if baseline_pool else stresses[:idx + 1]
    baseline_load = (sum(baseline_slice) / len(baseline_slice)) if baseline_slice else recent_load

    if baseline_load <= 0:
        return 0.0

    relative_delta = (recent_load - baseline_load) / baseline_load
    return round(_clamp(relative_delta * 1.2, -1.5, 1.5), 2)


def _percentile(values: list[float], p: float) -> float:
    """Linear-interpolated percentile for an unsorted list."""
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])

    ordered = sorted(values)
    idx = (p / 100.0) * (len(ordered) - 1)
    lower = int(idx)
    upper = min(lower + 1, len(ordered) - 1)
    frac = idx - lower
    return (ordered[lower] * (1 - frac)) + (ordered[upper] * frac)

def _recent_fatigue_scores_for_adaptive(db: Session, lookback_days: int) -> list[float]:
    """Compute recent fatigue scores (0..20) from readiness entries for adaptive thresholds."""
    from_date = date_type.today() - timedelta(days=max(1, lookback_days) - 1)
    readiness_rows = (
        db.query(DailyReadiness)
        .filter(DailyReadiness.date >= from_date)
        .order_by(DailyReadiness.date)
        .all()
    )
    if not readiness_rows:
        return []

    history, _, _, _, _ = _compute_training_load(max(lookback_days, 30), db)
    history_index = {h["date"]: idx for idx, h in enumerate(history)}
    stress_series = [max(0.0, float(h.get("stress", 0.0))) for h in history]

    scores: list[float] = []
    for entry in readiness_rows:
        date_key = str(entry.date)
        subj = _subjective_fatigue(entry)
        idx = history_index.get(date_key)
        training_mod = _training_modifier_for_index(stress_series, idx) if idx is not None else 0.0
        score = _clamp((subj * 20) + training_mod, 0.0, 20.0)
        scores.append(round(score, 2))
    return scores

def _resolve_recommendation_thresholds(db: Session, calibration: dict | None = None) -> dict:
    """Resolve active thresholds and mode (default/custom/adaptive/adaptive_fallback)."""
    cfg = calibration or _get_calibration_settings(db)

    if bool(cfg.get("enabled", False)):
        base = {
            "threshold_large_decrease": float(cfg.get("threshold_large_decrease", _CALIBRATION_DEFAULTS["threshold_large_decrease"])),
            "threshold_decrease": float(cfg.get("threshold_decrease", _CALIBRATION_DEFAULTS["threshold_decrease"])),
            "threshold_continue": float(cfg.get("threshold_continue", _CALIBRATION_DEFAULTS["threshold_continue"])),
            "threshold_increase": float(cfg.get("threshold_increase", _CALIBRATION_DEFAULTS["threshold_increase"])),
        }
        mode = "custom"
    else:
        base = {
            "threshold_large_decrease": _CALIBRATION_DEFAULTS["threshold_large_decrease"],
            "threshold_decrease": _CALIBRATION_DEFAULTS["threshold_decrease"],
            "threshold_continue": _CALIBRATION_DEFAULTS["threshold_continue"],
            "threshold_increase": _CALIBRATION_DEFAULTS["threshold_increase"],
        }
        mode = "default"

    if not bool(cfg.get("adaptive_enabled", False)):
        return {"mode": mode, "sample_size": 0, **base}

    lookback_days = int(cfg.get("adaptive_lookback_days", _CALIBRATION_DEFAULTS["adaptive_lookback_days"]))
    min_entries = int(cfg.get("adaptive_min_entries", _CALIBRATION_DEFAULTS["adaptive_min_entries"]))
    scores = _recent_fatigue_scores_for_adaptive(db, lookback_days)
    sample_size = len(scores)

    if sample_size < min_entries:
        return {"mode": "adaptive_fallback", "sample_size": sample_size, **base}

    adaptive = {
        "threshold_large_decrease": round(_percentile(scores, 80), 2),
        "threshold_decrease": round(_percentile(scores, 60), 2),
        "threshold_continue": round(_percentile(scores, 40), 2),
        "threshold_increase": round(_percentile(scores, 20), 2),
    }
    return {"mode": "adaptive", "sample_size": sample_size, **adaptive}


_PATTERN_KEYS = ("knee", "hip", "push", "pull", "arms")
_PATTERN_LABELS = {
    "knee": "Knee",
    "hip": "Hip",
    "push": "Push",
    "pull": "Pull",
    "arms": "Arms",
}


def _resolve_v2_thresholds(calibration: dict | None = None) -> dict:
    cfg = calibration or {}
    stressed = float(cfg.get("v2_threshold_stressed", _CALIBRATION_DEFAULTS["v2_threshold_stressed"]))
    neutral = float(cfg.get("v2_threshold_neutral", _CALIBRATION_DEFAULTS["v2_threshold_neutral"]))

    stressed = _clamp(stressed, 0.0, 1.0)
    neutral = _clamp(neutral, 0.0, 1.0)
    if stressed < neutral:
        stressed, neutral = neutral, stressed

    return {
        "stressed": round(stressed, 3),
        "neutral": round(neutral, 3),
    }


TSB_STATES = [
    ("underloaded", 8.0, "Underloaded", "Fitness is significantly outpacing recent training stress"),
    ("slightly_fresh", 3.0, "Slightly Fresh", "Fitness outpacing fatigue - recovery is ahead of training"),
    ("balanced", -5.0, "Balanced", "Fitness and fatigue well matched - normal training state"),
    ("slightly_fatigued", -10.0, "Slightly Fatigued", "Fatigue outpacing fitness - accumulated stress present"),
    ("fatigued", None, "Fatigued", "Fatigue significantly elevated - recovery is the priority"),
]


FATIGUE_TIERS = [
    (8.0, "High", "Fatigue score elevated"),
    (6.5, "Moderate-High", "Meaningful fatigue present"),
    (4.5, "Moderate", "Some fatigue present"),
    (3.0, "Low-Moderate", "Fatigue manageable"),
    (0.0, "Low", "Feeling recovered"),
]


def _resolve_tsb_state_thresholds(calibration: dict | None = None) -> dict:
    cfg = calibration or {}
    return {
        "underloaded": float(cfg.get("tsb_threshold_underloaded", _CALIBRATION_DEFAULTS["tsb_threshold_underloaded"])),
        "slightly_fresh": float(cfg.get("tsb_threshold_slightly_fresh", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fresh"])),
        "balanced": float(cfg.get("tsb_threshold_balanced", _CALIBRATION_DEFAULTS["tsb_threshold_balanced"])),
        "slightly_fatigued": float(cfg.get("tsb_threshold_slightly_fatigued", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fatigued"])),
        "fatigued": None,
    }


def _recommendation_history(db: Session, end_date: date_type) -> list[dict]:
    entries = db.query(DailyReadiness).filter(DailyReadiness.date <= end_date).order_by(DailyReadiness.date).all()
    earliest = entries[0].date if entries else end_date
    # Aggregate once, preserving imported training during monitoring gaps.
    volume_rows = (
        db.query(WorkoutSession.workout_date, func.sum(
            func.coalesce(WorkoutLog.weight_lbs, 0.0) * func.coalesce(WorkoutLog.reps, 0)))
        .join(WorkoutLog, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .filter(WorkoutSession.workout_date >= earliest - timedelta(days=180),
                WorkoutSession.workout_date < end_date)
        .group_by(WorkoutSession.workout_date).all()
    )
    checkins = [dict(date=e.date, **{k: getattr(e, k) for k in RATING_FIELDS}) for e in entries]
    volumes = {d: float(volume or 0) for d, volume in volume_rows}
    return build_recommendation_history(checkins, volumes, end_date)


def _combined_recommendation(combined_score: float) -> tuple[str, str, str]:
    # Band boundaries derived from check-in input resolution.
    # Minimum combined score step = ~0.50 pts (single soreness field, 80/20 blend).
    # Maximum single-field step   = ~0.90 pts (tiredness field).
    # All transitional bands are >=1.5 pts so no single field change can skip a tier.
    if combined_score <= 6.0:
        return "large_increase", "Large Increase", "Low fatigue - push hard and increase training load"
    if combined_score <= 8.0:
        return "increase", "Increase", "Below baseline - good time to add volume or intensity"
    if combined_score <= 13.0:
        return "continue", "Continue", "Training load well managed - maintain current approach"
    if combined_score <= 14.0:
        return "decrease", "Decrease", "Fatigue elevated - reduce volume or intensity today"
    return "large_decrease", "Large Decrease", "High fatigue - rest or very light activity only"


def _resolve_fatigue_tier(fatigue_score: float) -> tuple[str, str]:
    for threshold, label, detail in FATIGUE_TIERS:
        if fatigue_score >= threshold:
            return label, detail
    return "Low", "Feeling recovered"


def _state_from_signal(signal: float, thresholds: dict) -> str:
    if signal > thresholds["stressed"]:
        return "stressed"
    if signal >= thresholds["neutral"]:
        return "neutral"
    return "available"


def _resolve_joint_advisory(joint_upper: int, joint_lower: int) -> dict:
    def level(score: int) -> str:
        if score >= 4:
            return "warning"
        if score >= 3:
            return "advisory"
        return "none"

    def label(score: int, region: str) -> str | None:
        if score >= 4:
            return f"{region} joint health poor - consider avoiding loading today"
        if score >= 3:
            return f"{region} joint health suboptimal - be conservative with loading"
        return None

    return {
        "upper": {
            "score": int(joint_upper),
            "level": level(int(joint_upper)),
            "label": label(int(joint_upper), "Upper"),
            "affected_patterns": ["push", "pull", "arms"] if int(joint_upper) >= 3 else [],
        },
        "lower": {
            "score": int(joint_lower),
            "level": level(int(joint_lower)),
            "label": label(int(joint_lower), "Lower"),
            "affected_patterns": ["knee", "hip"] if int(joint_lower) >= 3 else [],
        },
    }


def _pattern_signal_history(db: Session, load_history: list[dict] | None = None) -> list[dict]:
    if load_history is None:
        load_history = _compute_training_load(365, db)[0]
    rows = db.query(DailyReadiness).filter(DailyReadiness.date <= date_type.today()).all()
    checkins = [dict(date=str(r.date), **{field: getattr(r, field) for field in
                ("sore_quad_dom", "sore_posterior", "sore_upper_push", "sore_upper_pull", "sore_arms")}) for r in rows]
    return build_pattern_history(load_history, checkins)


def _build_recommendation_v2(today_pattern_loads: dict, checkin: DailyReadiness | None, calibration: dict | None = None, db: Session | None = None, today_date: date_type | None = None, today_tsb: float = 0.0, fatigue_score: float = 0.0, subjective_score: float | None = None, objective_score: float = 0.0, combined_score: float = 0.0, stress_by_date: dict | None = None, pattern_stress_by_date: dict | None = None, daily_recommendation: dict | None = None, pattern_profiles: dict | None = None) -> dict:
    """
    Stage 6 recommendation engine using pattern ATL/CTL/TSB and same-day soreness.
    Produces a pattern-aware recommendation without implying hidden physiology.
    """
    thresholds = _resolve_v2_thresholds(calibration)
    tsb_thresholds = _resolve_tsb_state_thresholds(calibration)
    joint_upper = int((checkin.joint_upper if checkin else 0) or 0)
    joint_lower = int((checkin.joint_lower if checkin else 0) or 0)
    joint_advisory = _resolve_joint_advisory(joint_upper, joint_lower)
    if pattern_profiles is None:
        pattern_profiles = _pattern_signal_history(db)[-1]["patterns"] if db is not None else {}

    daily = daily_recommendation
    if daily is None:
        daily = (_recommendation_history(db, today_date or date_type.today())[-1]
                 if db is not None else build_recommendation_history([], {}, today_date or date_type.today())[-1])
    training_state = daily["recommendation"]
    training_state_label = daily["recommendation_label"]
    training_state_detail = daily["recommendation_detail"]
    fatigue_score = daily["smoothed_score"]
    fatigue_tier, fatigue_tier_detail = (_resolve_fatigue_tier(fatigue_score)
        if fatigue_score is not None and daily["data_sufficient"]
        else ("Unavailable", "Insufficient monitoring data"))

    pattern_status = {}
    for p in _PATTERN_KEYS:
        profile = dict(pattern_profiles.get(p, {}))
        signal = profile.get("combined_signal")
        profile["status"] = _state_from_signal(signal, thresholds) if signal is not None else "unknown"
        profile["stress_level_label"] = ["Very low", "Low", "Moderate", "Elevated", "High"][profile["dots_filled"]-1] if signal is not None else "Insufficient data"
        pattern_status[p] = profile

    return {
        "training_state": training_state,
        "training_state_label": training_state_label,
        "training_state_detail": training_state_detail,
        "model_version": daily["model_version"],
        "data_sufficient": daily["data_sufficient"],
        "insufficient_data_reasons": daily["insufficient_data_reasons"],
        "consecutive_checkins": daily["consecutive_checkins"],
        "smoothed_score": daily["smoothed_score"],
        "combined_score": daily["combined_score"],
        "objective_score": daily["objective_score"],
        "subjective_score": daily["subjective_score"],
        "tsb": round(float(today_tsb), 3),
        "fatigue_score": fatigue_score,
        "fatigue_tier": fatigue_tier,
        "fatigue_tier_detail": fatigue_tier_detail,
        "pattern_status": pattern_status,
        "joint_advisory": joint_advisory,
        "tsb_thresholds": tsb_thresholds,
        "signal_thresholds": thresholds,
    }


@app.get("/api/training-load")
def get_training_load(days: int = 60, db: Session = Depends(get_db)):
    """
    Return ATL/CTL/TSB history for the chart and today's summary values.
    """
    all_loads, atl_max, ctl_max, stress_by_date, pattern_stress_by_date = _compute_training_load(max(365, days), db)
    pattern_profiles = _pattern_signal_history(db, all_loads[-365:])[-1]["patterns"]
    history = all_loads[-max(1, days):]
    today = history[-1] if history else {"date": str(date_type.today()), "atl": 0, "ctl": 0, "tsb": 0, "stress": 0}
    stress_included_through = _training_stress_included_through(db)
    latest_workout_date = db.query(func.max(WorkoutLog.date)).scalar()
    has_pending_workout_stress = bool(latest_workout_date and latest_workout_date > stress_included_through)

    # Normalize ATL and CTL to a 0–10 scale relative to the user's own peak
    atl_score = round(min(10.0, (today["atl"] / atl_max) * 10), 1)
    ctl_score = round(min(10.0, (today["ctl"] / ctl_max) * 10), 1)

    # CTL trend: compare today vs 7 days ago (rising/flat/declining)
    ctl_7d_ago = history[-8]["ctl"] if len(history) >= 8 else None
    if ctl_7d_ago and ctl_7d_ago > 0:
        ctl_pct_change = (today["ctl"] - ctl_7d_ago) / ctl_7d_ago * 100
        ctl_trend = "building" if ctl_pct_change > 1 else "declining" if ctl_pct_change < -1 else "maintaining"
    else:
        ctl_trend = "maintaining"

    # Keep TSB recommendation available for legacy context displays.
    tsb_rec = _tsb_recommendation(today["tsb"])

    training_mod = _training_modifier(history)  # Legacy diagnostic field only.
    checkin = db.query(DailyReadiness).filter(DailyReadiness.date == date_type.today()).first()

    recommendation_history = _recommendation_history(db, date_type.today())
    daily = recommendation_history[-1]
    fatigue_score = daily["smoothed_score"]
    objective_score = daily["objective_score"]
    subjective_score = daily["subjective_score"]
    combined_score = daily["combined_score"]
    subjective_base_score = subjective_score
    subj = subjective_score / 20 if subjective_score is not None else None
    score_source = "smoothed_checkin" if daily["data_sufficient"] else "insufficient_data"

    calibration = _get_calibration_settings(db)
    thresholds = _resolve_recommendation_thresholds(db, calibration)
    fatigue_rec = daily["recommendation"]
    recommendation_v2 = _build_recommendation_v2(
        today.get("pattern_loads", {}), checkin, calibration, db, date_type.today(),
        today.get("tsb", 0.0), fatigue_score, subjective_score, objective_score,
        combined_score, stress_by_date, pattern_stress_by_date, daily_recommendation=daily,
        pattern_profiles=pattern_profiles,
    )
    daily_by_date = {r["date"]: r for r in recommendation_history}
    for item in history:
        rec = daily_by_date.get(item["date"])
        item["fatigue_score"] = rec["smoothed_score"] if rec else None
        item["recommendation_adjusted"] = rec["recommendation"] if rec else "insufficient_data"
        item["data_sufficient"] = rec["data_sufficient"] if rec else False

    recent_sessions_data = (
        db.query(WorkoutSession)
        .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
        .limit(7)
        .all()
    )

    return {
        "today": {
            "date":                    today["date"],
            "atl":                     today["atl"],
            "ctl":                     today["ctl"],
            "tsb":                     today["tsb"],
            "atl_score":               atl_score,
            "ctl_score":               ctl_score,
            "ctl_trend":               ctl_trend,
            "fatigue_score":           fatigue_score,
            "subjective_base_score":   subjective_base_score,
            "training_modifier":       training_mod,
            "score_source":            score_source,
            "checkin_exists":          bool(checkin),
            "tiredness":               checkin.tiredness           if checkin else None,
            "perceived_recovery":      checkin.perceived_recovery  if checkin else None,
            "recommendation":          fatigue_rec,
            "recommendation_adjusted": fatigue_rec,
            "recommendation_legacy_tsb": tsb_rec,
            "recommendation_v2":       recommendation_v2,
            "subj_fatigue":            subj,
            "calibration_enabled":      calibration.get("enabled", False),
            "recommendation_mode":      thresholds.get("mode", "default"),
            "stress_included_through": str(stress_included_through),
            "has_pending_workout_stress": has_pending_workout_stress,
            "pattern_loads":           today.get("pattern_loads", {}),
        },
        "thresholds": {
            "threshold_large_decrease": thresholds.get("threshold_large_decrease", _CALIBRATION_DEFAULTS["threshold_large_decrease"]),
            "threshold_decrease": thresholds.get("threshold_decrease", _CALIBRATION_DEFAULTS["threshold_decrease"]),
            "threshold_continue": thresholds.get("threshold_continue", _CALIBRATION_DEFAULTS["threshold_continue"]),
            "threshold_increase": thresholds.get("threshold_increase", _CALIBRATION_DEFAULTS["threshold_increase"]),
            "v2_threshold_stressed": calibration.get("v2_threshold_stressed", _CALIBRATION_DEFAULTS["v2_threshold_stressed"]),
            "v2_threshold_neutral": calibration.get("v2_threshold_neutral", _CALIBRATION_DEFAULTS["v2_threshold_neutral"]),
            "tsb_threshold_underloaded": calibration.get("tsb_threshold_underloaded", _CALIBRATION_DEFAULTS["tsb_threshold_underloaded"]),
            "tsb_threshold_slightly_fresh": calibration.get("tsb_threshold_slightly_fresh", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fresh"]),
            "tsb_threshold_balanced": calibration.get("tsb_threshold_balanced", _CALIBRATION_DEFAULTS["tsb_threshold_balanced"]),
            "tsb_threshold_slightly_fatigued": calibration.get("tsb_threshold_slightly_fatigued", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fatigued"]),
            "tsb_threshold_fatigued": None,
            "mode": thresholds.get("mode", "default"),
            "sample_size": thresholds.get("sample_size"),
        },
        "recent_sessions": [
            {
                "hevy_workout_id": s.hevy_workout_id,
                "workout_date": str(s.workout_date),
                "workout_title": s.workout_title,
                "modality": s.modality,
                "duration_minutes": s.duration_minutes,
                "srpe": s.srpe,
                "verification_status": s.verification_status,
            }
            for s in recent_sessions_data
        ],
        "history": history,
    }


def _build_diagnostics_snapshot(db: Session) -> dict:
    today_date = date_type.today()
    all_loads = _compute_training_load(365, db)[0]
    pattern_profiles = _pattern_signal_history(db, all_loads)[-1]["patterns"]
    history = all_loads[-60:]
    today = history[-1] if history else {
        "date": str(today_date),
        "atl": 0.0,
        "ctl": 0.0,
        "tsb": 0.0,
        "stress": 0.0,
        "pattern_loads": {},
    }

    training_mod = _training_modifier(history)
    checkin = db.query(DailyReadiness).filter(DailyReadiness.date == today_date).first()

    tiredness_raw = checkin.tiredness if checkin else None
    recovery_raw = checkin.perceived_recovery if checkin else None
    soreness_components = {
        "sore_quad_dom": checkin.sore_quad_dom if checkin else None,
        "sore_posterior": checkin.sore_posterior if checkin else None,
        "sore_upper_push": checkin.sore_upper_push if checkin else None,
        "sore_upper_pull": checkin.sore_upper_pull if checkin else None,
        "sore_arms": checkin.sore_arms if checkin else None,
    }
    soreness_total_raw = (
        (
            (checkin.sore_quad_dom or 0)
            + (checkin.sore_posterior or 0)
            + (checkin.sore_upper_push or 0)
            + (checkin.sore_upper_pull or 0)
        )
        if checkin
        else None
    )
    soreness_avg_raw = (
        (
            (checkin.sore_quad_dom or 0)
            + (checkin.sore_posterior or 0)
            + (checkin.sore_upper_push or 0)
            + (checkin.sore_upper_pull or 0)
        ) / 4.0
        if checkin
        else None
    )

    if checkin:
        tiredness_contribution = round(0.45 * ((checkin.tiredness or 0) / 4.0) * 20.0, 3)
        recovery_contribution = round(0.30 * ((checkin.perceived_recovery or 0) / 4.0) * 20.0, 3)
        soreness_contribution = round(
            0.25
            * (
                (
                    (checkin.sore_quad_dom or 0)
                    + (checkin.sore_posterior or 0)
                    + (checkin.sore_upper_push or 0)
                    + (checkin.sore_upper_pull or 0)
                ) / 16.0
            )
            * 20.0,
            3,
        )
        subjective_score_from_checkin = round(_subjective_fatigue(checkin) * 20.0, 2)
    else:
        tiredness_contribution = None
        recovery_contribution = None
        soreness_contribution = None
        subjective_score_from_checkin = None

    daily = _recommendation_history(db, today_date)[-1]
    seven_day_load_volume = daily["seven_day_volume"]
    six_month_weekly_avg_load_volume = daily["baseline_weekly_volume"]
    objective_ratio = (seven_day_load_volume / six_month_weekly_avg_load_volume
                       if six_month_weekly_avg_load_volume > 0 else None)
    objective_score = daily["objective_score"]
    subjective_score_effective = daily["subjective_score"]
    combined_score = daily["combined_score"]

    fatigue_score = daily["smoothed_score"]

    calibration = _get_calibration_settings(db)
    thresholds = _resolve_recommendation_thresholds(db, calibration)
    recommendation_v2 = _build_recommendation_v2(
        today.get("pattern_loads", {}),
        checkin,
        calibration,
        db,
        today_date,
        today.get("tsb", 0.0),
        fatigue_score,
        subjective_score_effective,
        objective_score,
        combined_score,
        daily_recommendation=daily,
        pattern_profiles=pattern_profiles,
    )

    recent_sessions = (
        db.query(WorkoutSession)
        .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
        .limit(10)
        .all()
    )

    return {
        "date": str(today_date),
        "checkin_exists": bool(checkin),
        "recommendation_v2": recommendation_v2,
        "score_source": "smoothed_checkin" if daily["data_sufficient"] else "insufficient_data",
        "subjective_breakdown": {
            "formula": "((0.45 × tiredness/4) + (0.30 × perceived_recovery/4) + (0.25 × soreness_total/16)) × 20",
            "raw": {
                "tiredness": tiredness_raw,
                "perceived_recovery": recovery_raw,
                "soreness": soreness_components,
                "soreness_total": soreness_total_raw,
                "soreness_avg": round(soreness_avg_raw, 3) if soreness_avg_raw is not None else None,
                "joint_upper": checkin.joint_upper if checkin else None,
                "joint_lower": checkin.joint_lower if checkin else None,
            },
            "weighted_contributions": {
                "tiredness": tiredness_contribution,
                "perceived_recovery": recovery_contribution,
                "soreness_avg": soreness_contribution,
            },
            "subjective_score_from_checkin": subjective_score_from_checkin,
            "subjective_score_effective": subjective_score_effective,
        },
        "objective_breakdown": {
            "seven_day_load_volume": seven_day_load_volume,
            "six_month_weekly_avg_load_volume": six_month_weekly_avg_load_volume,
            "ratio": objective_ratio,
            "objective_score": objective_score,
        },
        "combined_score": {
            "subjective_score": subjective_score_effective,
            "objective_score": objective_score,
            "subjective_weight": 0.80,
            "objective_weight": 0.20,
            "combined_score": combined_score,
            "smoothed_score": daily["smoothed_score"],
            "data_sufficient": daily["data_sufficient"],
        },
        "training_load": {
            "atl": round(float(today.get("atl", 0.0) or 0.0), 2),
            "ctl": round(float(today.get("ctl", 0.0) or 0.0), 2),
            "tsb": round(float(today.get("tsb", 0.0) or 0.0), 2),
        },
        "tsb_thresholds": {
            "underloaded": calibration.get("tsb_threshold_underloaded", _CALIBRATION_DEFAULTS["tsb_threshold_underloaded"]),
            "slightly_fresh": calibration.get("tsb_threshold_slightly_fresh", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fresh"]),
            "balanced": calibration.get("tsb_threshold_balanced", _CALIBRATION_DEFAULTS["tsb_threshold_balanced"]),
            "slightly_fatigued": calibration.get("tsb_threshold_slightly_fatigued", _CALIBRATION_DEFAULTS["tsb_threshold_slightly_fatigued"]),
        },
        "joint_advisory": {
            "raw": {
                "upper": checkin.joint_upper if checkin else None,
                "lower": checkin.joint_lower if checkin else None,
            },
            "state": recommendation_v2.get("joint_advisory", {"upper": None, "lower": None}),
        },
        "last_10_session_classifications": [
            {
                "workout_date": str(s.workout_date) if s.workout_date else None,
                "workout_title": s.workout_title,
                "modality": s.modality,
                "modality_confidence": s.modality_confidence,
                "modality_note": s.modality_note,
                "srpe": s.srpe,
                "verification_status": s.verification_status,
            }
            for s in recent_sessions
        ],
    }


@app.get("/api/diagnostics/snapshot")
def get_diagnostics_snapshot(db: Session = Depends(get_db)):
    return _build_diagnostics_snapshot(db)


@app.get("/api/volfatigue/summary")
def get_vol_fatigue_summary(
    start_date: str | None = None,
    end_date: str | None = None,
    db: Session = Depends(get_db),
):
    """
    Vol-Fatigue Correlation view: rolling stress load, raw tonnage, set count, and readiness.

    Query parameters:
      start_date: ISO date string (default: 28 days ago)
      end_date: ISO date string (default: today)

    Returns both daily values (daily_tonnage, daily_stress, daily_set_count) and
    rolling 7-day sums/averages (rolling_stress, rolling_tonnage, rolling_set_count, rolling_readiness) per day.
    Daily values are zero on rest days. Rolling readiness is null when fewer than 3 of the trailing 7 days have check-in data.
    """
    # Parse or default dates
    if end_date:
        try:
            end = date_type.fromisoformat(end_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="end_date must be ISO format (YYYY-MM-DD)")
    else:
        end = date_type.today()

    if start_date:
        try:
            start = date_type.fromisoformat(start_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="start_date must be ISO format (YYYY-MM-DD)")
    else:
        start = end - timedelta(days=28)

    # Generate date spine for response
    date_spine = []
    current = start
    while current <= end:
        date_spine.append(current)
        current += timedelta(days=1)

    # Lookback window for rolling computation (need 6 prior days for 7-day window)
    lookback_start = start - timedelta(days=6)

    # Get all sessions in the extended window (lookback + main window)
    sessions = (
        db.query(WorkoutSession)
        .filter(
            WorkoutSession.workout_date >= lookback_start,
            WorkoutSession.workout_date <= end,
            WorkoutSession.modality.in_(_VALID_MODALITIES),
        )
        .all()
    )

    # Get all readiness entries in the extended window
    readiness_entries = (
        db.query(DailyReadiness)
        .filter(
            DailyReadiness.date >= lookback_start,
            DailyReadiness.date <= end,
        )
        .all()
    )

    # Build lookup dicts: per-day stress sums and readiness scores
    stress_by_date: dict[date_type, float] = {}
    session_count_by_date: dict[date_type, int] = {}
    readiness_by_date: dict[date_type, float] = {}
    tonnage_by_date: dict[date_type, float] = {}
    set_count_by_date: dict[date_type, int] = {}

    # Accumulate stress by date
    for session in sessions:
        date = session.workout_date
        if date not in session_count_by_date:
            session_count_by_date[date] = 0
            stress_by_date[date] = 0.0

        session_count_by_date[date] += 1

        # Calculate stress for this session date
        scores = calculate_stress_scores(date, db)
        session_stress = scores["central"] + scores["peripheral"]
        stress_by_date[date] += session_stress

    # Build readiness lookup (subjective_score on 0-20 scale)
    for entry in readiness_entries:
        subj = _subjective_fatigue(entry)
        subjective_score = round(subj * 20.0, 2)
        readiness_by_date[entry.date] = subjective_score

    # Build raw tonnage and set count lookup by date (all modalities)
    tonnage_rows = (
        db.query(
            WorkoutLog.weight_lbs,
            WorkoutLog.reps,
            WorkoutSession.workout_date,
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .filter(
            WorkoutSession.workout_date >= lookback_start,
            WorkoutSession.workout_date <= end,
        )
        .all()
    )

    for weight_lbs, reps, workout_date in tonnage_rows:
        if workout_date not in tonnage_by_date:
            tonnage_by_date[workout_date] = 0.0
            set_count_by_date[workout_date] = 0

        tonnage_by_date[workout_date] += float(weight_lbs or 0.0) * int(reps or 0)
        set_count_by_date[workout_date] += 1

    # Build response data with rolling windows
    data = []
    for date in date_spine:
        # 7-day rolling window: current day + 6 prior days
        rolling_stress = 0.0
        readiness_values = []

        for i in range(7):
            check_date = date - timedelta(days=6 - i)
            rolling_stress += stress_by_date.get(check_date, 0.0)
            if check_date in readiness_by_date:
                readiness_values.append(readiness_by_date[check_date])

        rolling_tonnage = 0.0
        rolling_set_count = 0

        for i in range(7):
            check_date = date - timedelta(days=6 - i)
            rolling_tonnage += tonnage_by_date.get(check_date, 0.0)
            rolling_set_count += set_count_by_date.get(check_date, 0)

        # Compute rolling readiness (null if fewer than 3 days with data)
        if len(readiness_values) >= 3:
            rolling_readiness = round(sum(readiness_values) / len(readiness_values), 2)
        else:
            rolling_readiness = None

        # Session count for this specific date
        session_count = session_count_by_date.get(date, 0)

        data.append(
            {
                "date": str(date),
                "daily_tonnage": round(tonnage_by_date.get(date, 0.0), 1),
                "daily_stress": round(stress_by_date.get(date, 0.0), 1),
                "daily_set_count": set_count_by_date.get(date, 0),
                "rolling_stress": round(rolling_stress, 1),
                "rolling_tonnage": round(rolling_tonnage, 1),
                "rolling_set_count": rolling_set_count,
                "rolling_readiness": rolling_readiness,
                "session_count": session_count,
            }
        )

    return {
        "start_date": str(start),
        "end_date": str(end),
        "data": data,
    }


def _build_ai_system_prompt(db: Session) -> str:
    snapshot = _build_diagnostics_snapshot(db)
    today_date = date_type.today()

    def _fmt_text(value: object) -> str:
        if value is None:
            return "N/A"
        text = str(value).strip()
        return text if text else "N/A"

    def _fmt_num(value: object, decimals: int = 2) -> str:
        if value is None:
            return "N/A"
        if isinstance(value, (int, float)):
            return f"{value:.{decimals}f}"
        return _fmt_text(value)

    def _fmt_metric(value: object, decimals: int = 1) -> str:
        if value is None:
            return "N/A"
        if isinstance(value, (int, float)):
            n = float(value)
            if abs(n - round(n)) < 1e-9:
                return f"{int(round(n)):,}"
            return f"{n:,.{decimals}f}".rstrip("0").rstrip(".")
        return _fmt_text(value)

    combined = snapshot.get("combined_score", {})
    subjective = snapshot.get("subjective_breakdown", {})
    subjective_raw = subjective.get("raw", {})
    soreness = subjective_raw.get("soreness", {})
    objective = snapshot.get("objective_breakdown", {})
    training = snapshot.get("training_load", {})
    joint = snapshot.get("joint_advisory", {})
    joint_raw = joint.get("raw", {})
    joint_state = joint.get("state", {})

    def _joint_state_level(state_value: object) -> str:
        if isinstance(state_value, dict):
            return _fmt_text(state_value.get("level"))
        return _fmt_text(state_value)

    lines = [
        "You are an S&C assistant helping interpret this athlete snapshot.",
        f"Date: {_fmt_text(snapshot.get('date', str(today_date)))}",
        "",
        "SCALE REFERENCE (critical for correct interpretation):",
        "",
        "All subjective inputs use the same scale:",
        "- 0 = none / fully recovered / no issue",
        "- 1 = minimal / slight",
        "- 2 = moderate / normal training fatigue (expected, not concerning)",
        "- 3 = elevated / approaching caution territory",
        "- 4 = severe / injury risk / do not train through this",
        "",
        "This applies to: Tiredness, Perceived Recovery, all Soreness fields, and Joint Health.",
        "A score of 1 means minimal fatigue or soreness - nearly fresh.",
        "A score of 2 is normal post-training state - not a red flag.",
        "Interpret daily ratings with the shared recommendation and monitoring status; a low rating today does not erase earlier fatigue.",
        "",
        "Combined Score and Subjective Score: 0 = fully fresh/recovered, 20 = maximum fatigue.",
        "",
        "Objective Score: 0-20, neutral indicator of recent training volume relative to your 6-month weekly baseline.",
        "- 0 = little to no recent training",
        "- 10 = training at your historical average",
        "- 20 = training at 2x or more your historical average",
        "This is NOT a readiness score. High does not mean recovered, low does not mean fatigued.",
        "It contributes only 20% to the Combined Score - use it as load context, not a recovery signal.",
        "",
        "TSB: positive = more fitness than fatigue (favorable for performance), negative = more fatigue than fitness (caution).",
        "Volume Ratio: 1.0 = at baseline, >1.0 = above normal load, <1.0 = below normal load.",
        "",
        f"Recommendation: {snapshot['recommendation_v2']['training_state_label']}",
        f"Recommendation context: {snapshot['recommendation_v2']['training_state_detail']}",
        "When recommendation data is insufficient, say Continue Training as Normal; do not infer an increase or decrease from missing observations.",
        "Recovery memory allows worsening immediately, but requires confirmation before increasing training.",
        "Scores:",
        f"Combined Score: {_fmt_num(combined.get('combined_score'))}",
        f"Subjective Score: {_fmt_num(combined.get('subjective_score'))}",
        f"Objective Score: {_fmt_num(combined.get('objective_score'))}",
        "",
        "Check-in Details:",
    ]

    if snapshot.get("checkin_exists"):
        lines.extend([
            f"Tiredness: {_fmt_text(subjective_raw.get('tiredness'))}",
            f"Perceived Recovery: {_fmt_text(subjective_raw.get('perceived_recovery'))}",
            f"Sore Quad: {_fmt_text(soreness.get('sore_quad_dom'))}",
            f"Sore Posterior: {_fmt_text(soreness.get('sore_posterior'))}",
            f"Sore Upper Push: {_fmt_text(soreness.get('sore_upper_push'))}",
            f"Sore Upper Pull: {_fmt_text(soreness.get('sore_upper_pull'))}",
            f"Sore Arms: {_fmt_text(soreness.get('sore_arms'))}",
            f"Joint Upper Raw: {_fmt_text(subjective_raw.get('joint_upper'))}",
            f"Joint Lower Raw: {_fmt_text(subjective_raw.get('joint_lower'))}",
        ])
    else:
        lines.append("No check-in recorded for today")

    lines.extend([
        "",
        "Joint Advisory:",
        f"Upper Raw: {_fmt_text(joint_raw.get('upper'))}",
        f"Lower Raw: {_fmt_text(joint_raw.get('lower'))}",
        f"Upper State: {_joint_state_level(joint_state.get('upper'))}",
        f"Lower State: {_joint_state_level(joint_state.get('lower'))}",
        "",
        "Training Load:",
        f"ATL: {_fmt_num(training.get('atl'))}",
        f"CTL: {_fmt_num(training.get('ctl'))}",
        f"TSB: {_fmt_num(training.get('tsb'))}",
        "",
        "Volume Baseline:",
        f"7-day Load Volume: {_fmt_num(objective.get('seven_day_load_volume'))}",
        f"6-month Weekly Avg Load Volume: {_fmt_num(objective.get('six_month_weekly_avg_load_volume'))}",
        f"Volume Ratio: {_fmt_num(objective.get('ratio'), 4)}",
        "",
        "Last 3 Sessions:",
    ])

    recent_sessions = (
        db.query(WorkoutSession)
        .filter(WorkoutSession.workout_date.isnot(None))
        .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
        .limit(3)
        .all()
    )

    if not recent_sessions:
        lines.append("No recent sessions found")
    else:
        for session in recent_sessions:
            # No session-type label (#200): the coach reads the sets, RPEs and check-ins.
            duration_display = (
                f"{int(session.duration_minutes)}min"
                if session.duration_minutes is not None
                else "N/A"
            )

            feel = srpe_modifier.session_adjustment(db, host_database, session)
            lines.append(
                f"- {_fmt_text(session.workout_date)} | "
                f"{_fmt_text(session.workout_title)} | "
                f"{duration_display} | "
                f"sRPE: {_fmt_num(session.srpe, 1)}"
                + (f" | {feel['note']}" if feel and feel.get('note') else "")
            )

            exercise_rows = (
                db.query(
                    WorkoutLog.exercise_title.label("exercise_title"),
                    func.count(WorkoutLog.id).label("set_count"),
                    func.coalesce(func.sum(WorkoutLog.reps), 0).label("total_reps"),
                    func.coalesce(
                        func.sum(
                            func.coalesce(WorkoutLog.weight_lbs, 0.0) *
                            func.coalesce(WorkoutLog.reps, 0)
                        ),
                        0.0,
                    ).label("total_volume"),
                    func.max(WorkoutLog.weight_lbs).label("top_weight"),
                    func.avg(WorkoutLog.rpe).label("avg_rpe"),
                    func.min(WorkoutLog.id).label("first_log_id"),
                )
                .filter(WorkoutLog.workout_id == session.hevy_workout_id)
                .group_by(WorkoutLog.exercise_title)
                .order_by(func.min(WorkoutLog.id))
                .all()
            )

            if not exercise_rows:
                lines.append("  No exercise detail available")
                continue

            for row in exercise_rows:
                detail = (
                    f"  {_fmt_text(row.exercise_title)}: "
                    f"{int(row.set_count or 0)} sets, "
                    f"{int(row.total_reps or 0)} reps, "
                    f"{_fmt_metric(row.total_volume)} lbs volume, "
                    f"top {_fmt_metric(row.top_weight)} lbs"
                )
                if row.avg_rpe is not None:
                    detail += f", avg RPE {_fmt_num(row.avg_rpe, 1)}"
                lines.append(detail)

    return "\n".join(lines)


@app.post("/api/ai/chat")
def ai_chat_proxy(data: AIChatRequest, db: Session = Depends(get_db)):
    api_key = _get_ai_api_key(db)
    if not api_key:
        raise HTTPException(status_code=422, detail="AI settings are not configured.")

    message = (data.message or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="message cannot be empty.")

    endpoint = _ai_endpoint(db)
    model = endpoint["saved_model"] or (data.model or "").strip()
    if not model:
        raise HTTPException(status_code=422, detail="Choose a model in Settings first.")

    system_prompt = _build_ai_system_prompt(db)
    history = data.history or []
    messages = _openai_compatible_messages(system_prompt, history, message)
    return _stream_openrouter(model, api_key, messages, endpoint=endpoint)


@app.get('/api/ai/equipment')
def coach_equipment_get(db: Session = Depends(get_db)):
    return dict(catalog=coaching_equipment.catalog(), max_notes=coaching_equipment.MAX_NOTES,
                **coaching_equipment.load(db))


@app.put('/api/ai/equipment')
def coach_equipment_put(data: CoachEquipmentInput, db: Session = Depends(get_db)):
    try:
        saved = coaching_equipment.save(db, data.items, data.notes)
    except coaching_equipment.EquipmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return dict(catalog=coaching_equipment.catalog(), max_notes=coaching_equipment.MAX_NOTES, **saved)


@app.get('/api/ai/conversations')
def coaching_list(db: Session = Depends(get_db)):
    rows = coaching.visible_conversations(db)
    def label(evidence):
        return (evidence.get('week_context') or evidence.get('daily_context') or evidence.get('joint_context') or {}).get('label')
    return [dict(id=r.id,created_at=r.created_at,label=label(coaching.parsed(r.evidence,{}))) for r in rows]


@app.post('/api/ai/daily-reviews')
def coaching_daily_review(data: daily_coaching.DailyReviewInput, db: Session = Depends(get_db)):
    try:
        existing=daily_coaching.current(db,data.date)
        if existing: return existing
        return daily_coaching.prepare(db,data.date,historical_ranges(_recommendation_history(db,data.date)),digest=_coach_tools_enabled())
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/ai/daily-reviews/{entry_date}')
def coaching_daily_read(entry_date: date_type, db: Session = Depends(get_db)):
    try:
        return daily_coaching.current(db,entry_date)
    except ValueError:
        return None


@app.post('/api/ai/week-reviews')
def coaching_week_review(data: weekly_coaching.WeekReviewInput,db: Session = Depends(get_db)):
    try:
        snapshot=_build_diagnostics_snapshot(db)
        monitoring={k:snapshot[k] for k in ('date','score_source','recommendation_v2','combined_score','training_load','joint_advisory')}
        if data.kind=='call':
            # A joint call due at the same time is folded into the weekly call (#154).
            monitoring['joint_call']=joint_baseline.call_context(db,host_database,local_today())
            # How recent sessions felt against the athlete's usual session RPE (#199).
            monitoring['session_rpe']=srpe_modifier.recent_summary(db,host_database,local_today())
        return weekly_coaching.prepare(db,data,monitoring,digest=_coach_tools_enabled())
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/weekly-review/{plan_id}')
def weekly_review_card(plan_id: str, db: Session = Depends(get_db)):
    """Read-only, computed Week in review for one finished microcycle: no AI, same numbers every time."""
    try:
        return weekly_review.review(db, plan_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ── Joint baseline (#154) ─────────────────────────────────────────────────────

@app.get('/api/joint/status')
def joint_status(db: Session = Depends(get_db)):
    return joint_baseline.current_status(db, host_database, local_today())


@app.get('/api/joint/evidence')
def joint_evidence(db: Session = Depends(get_db)):
    return joint_baseline.current_evidence(db, host_database, local_today())


@app.post('/api/joint/decisions')
def joint_decide(data: joint_baseline.DecisionInput, db: Session = Depends(get_db)):
    try:
        return joint_baseline.record_decision(db, host_database, data, local_today())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post('/api/ai/joint-calls')
def coaching_joint_call(db: Session = Depends(get_db)):
    try:
        snapshot = _build_diagnostics_snapshot(db)
        monitoring = {k:snapshot[k] for k in ('date','score_source','recommendation_v2','combined_score','training_load','joint_advisory')}
        view = joint_coaching.prepare(db, monitoring, local_today(), digest=_coach_tools_enabled())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dict(view, first_message=joint_coaching.first_message(view))


@app.post('/api/ai/conversations')
def coaching_create(data: CoachingCreate, db: Session = Depends(get_db)):
    identity = str(data.id)
    if not db.get(CoachingConversation, identity):
        try:
            snapshot = _build_diagnostics_snapshot(db)
            monitoring = {k:snapshot[k] for k in ('date','score_source','recommendation_v2','combined_score','training_load','joint_advisory')}
            evidence = coaching.build_report(db,monitoring_context=monitoring,digest=_coach_tools_enabled())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _with_context_usage(coaching.save_conversation(db,identity,evidence))
    return _with_context_usage(coaching.conversation(db,identity))


def _with_context_usage(view):
    """The AI Coach meter: how full this conversation is, read with the live planning a send would use."""
    return dict(view, context_usage=coaching.context_usage(view, live=coaching.live_planning(view['id'])))


@app.get('/api/ai/conversations/{conversation_id}')
def coaching_read(conversation_id: UUID, db: Session = Depends(get_db)):
    try:
        return _with_context_usage(coaching.conversation(db,str(conversation_id)))
    except LookupError as exc:
        raise HTTPException(404,str(exc)) from exc


@app.delete('/api/ai/conversations/{conversation_id}')
def coaching_hide(conversation_id: UUID, db: Session = Depends(get_db)):
    try:
        return coaching.hide_conversation(db, str(conversation_id))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def _coach_lookups(view):
    """(tools or None, answer_only) for the next reply in this conversation.

    Lookups are offered when switched on; a digest conversation always gets them, since its digest leaves the
    detail to the lookups. The first daily note gets them only when its evidence is the digest: its lookups end
    the day before the check-in (the same training cutoff as its evidence), and only its final answer is
    recorded, so the note keeps its strict format. An older daily note built from the full report gets none."""
    digest = coaching_digest.is_digest(view['evidence'])
    if coaching.needs_daily_recommendation(view):
        if not digest:
            return None, False
        cutoff = date_type.fromisoformat(view['evidence']['daily_context']['training_cutoff']) - timedelta(days=1)
        return coach_tools.build_tools(SessionLocal, cutoff=cutoff), True
    if _coach_tools_enabled() or digest:
        return coach_tools.build_tools(SessionLocal), False
    return None, False


@app.post('/api/ai/conversations/{conversation_id}/messages')
def coaching_send(conversation_id: UUID, data: CoachingMessage, db: Session = Depends(get_db)):
    api_key = _get_ai_api_key(db)
    if not api_key: raise HTTPException(422,'AI settings are not configured.')
    endpoint = _ai_endpoint(db)
    # The model saved in Settings wins; the request's model is only used before one is saved.
    message, model = data.message.strip(), endpoint['saved_model'] or data.model.strip()
    if not message: raise HTTPException(422,'Message must not be blank.')
    if not model: raise HTTPException(422,'Choose a model in Settings first.')
    try:
        view = coaching.conversation(db,str(conversation_id))
        tools, answer_only = _coach_lookups(view)
        messages = coaching.messages(view,message,live=coaching.live_planning(str(conversation_id)),lookups=bool(tools))
        coaching.begin_turn(
            db, str(conversation_id), str(data.id), message, model, data.expected_sequence,
            retry_pending_turn_id=str(data.retry_pending_turn_id) if data.retry_pending_turn_id else None,
        )
    except LookupError as exc:
        raise HTTPException(404,str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc

    def finish(content, status, reason=None):
        coaching.finish_turn(SessionLocal,str(data.id),view,content,status,reason)
    try:
        return _stream_openrouter(model,api_key,messages,on_finish=finish,endpoint=endpoint,
                                  **(dict(tools=tools,answer_only=answer_only) if tools else {}))
    except Exception as exc:
        # An HTTP error before streaming (bad key, unknown model, no credit) carries the provider's own message.
        finish('', 'failed', coaching_stream.clip(getattr(exc,'detail',None) or 'The request to the AI provider failed.'))
        raise


# ── Readiness history ─────────────────────────────────────────────────────────

@app.get("/api/readiness/combined-history")
def get_readiness_combined_history(days: int = 7, db: Session = Depends(get_db)):
    """Return fixed daily combined-readiness history for the Today trend chart."""
    days = max(1, int(days))
    today = date_type.today()
    from_date = today - timedelta(days=days - 1)

    return [row for row in historical_ranges(_recommendation_history(db, today)) if row["date"] >= str(from_date)]


@app.get("/api/stress/patterns/{target_date}")
def get_pattern_stress(target_date: date_type, db: Session = Depends(get_db)):
    """
    Return central and peripheral stress broken down by movement pattern for a given date.
    Uses ExerciseMapping percentage splits to distribute each set's stress across patterns.
    Conditioning exercises are excluded from pattern totals.
    """
    sets = db.query(WorkoutLog).filter(WorkoutLog.date == target_date).all()

    patterns = {
        "quad_dom":    {"central": 0.0, "peripheral": 0.0},
        "posterior":   {"central": 0.0, "peripheral": 0.0},
        "upper_push":  {"central": 0.0, "peripheral": 0.0},
        "upper_pull":  {"central": 0.0, "peripheral": 0.0},
        "arms":        {"central": 0.0, "peripheral": 0.0},
        "unassigned":  {"central": 0.0, "peripheral": 0.0},
        "conditioning":{"central": 0.0, "peripheral": 0.0},
    }

    for s in sets:
        central = get_set_central_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
        peripheral = get_set_peripheral_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)

        mapping = db.query(ExerciseMapping).filter(
            ExerciseMapping.exercise_title == s.exercise_title
        ).first()

        if mapping and mapping.is_conditioning:
            patterns["conditioning"]["central"]    += central
            patterns["conditioning"]["peripheral"] += peripheral
            continue

        if mapping:
            total_pct = (mapping.pct_quad_dom + mapping.pct_posterior +
                         mapping.pct_upper_push + mapping.pct_upper_pull + (mapping.pct_arms or 0.0))

            if total_pct > 0:
                patterns["quad_dom"]["central"]      += central    * mapping.pct_quad_dom
                patterns["quad_dom"]["peripheral"]   += peripheral * mapping.pct_quad_dom
                patterns["posterior"]["central"]     += central    * mapping.pct_posterior
                patterns["posterior"]["peripheral"]  += peripheral * mapping.pct_posterior
                patterns["upper_push"]["central"]    += central    * mapping.pct_upper_push
                patterns["upper_push"]["peripheral"] += peripheral * mapping.pct_upper_push
                patterns["upper_pull"]["central"]    += central    * mapping.pct_upper_pull
                patterns["upper_pull"]["peripheral"] += peripheral * mapping.pct_upper_pull
                patterns["arms"]["central"]          += central    * (mapping.pct_arms or 0.0)
                patterns["arms"]["peripheral"]       += peripheral * (mapping.pct_arms or 0.0)
            else:
                patterns["unassigned"]["central"]    += central
                patterns["unassigned"]["peripheral"] += peripheral
        else:
            patterns["unassigned"]["central"]    += central
            patterns["unassigned"]["peripheral"] += peripheral

    for p in patterns.values():
        p["central"]    = round(p["central"], 3)
        p["peripheral"] = round(p["peripheral"], 3)

    return {"date": target_date, "patterns": patterns}

@app.post("/api/readiness")
def submit_readiness(data: ReadinessInput, db: Session = Depends(get_db)):
    """Submit the daily readiness check-in."""
    existing = db.query(DailyReadiness).filter(DailyReadiness.date == data.date).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Readiness entry for {data.date} already exists.")

    # Auto-calculate stress scores from yesterday's Hevy data
    yesterday = data.date - timedelta(days=1)
    stress = calculate_stress_scores(yesterday, db)

    entry = DailyReadiness(
        date=data.date,
        sore_quad_dom=data.sore_quad_dom,
        sore_posterior=data.sore_posterior,
        sore_upper_push=data.sore_upper_push,
        sore_upper_pull=data.sore_upper_pull,
        sore_arms=data.sore_arms,
        joint_upper=data.joint_upper,
        joint_lower=data.joint_lower,
        tiredness=data.tiredness,
        perceived_recovery=data.perceived_recovery,
        central_stress=stress["central"],
        peripheral_stress=stress["peripheral"],
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {
        "message": "Readiness logged successfully",
        "date": entry.date,
        "central_stress": stress["central"],
        "peripheral_stress": stress["peripheral"]
    }

@app.get("/api/readiness/today")
def get_today_readiness(db: Session = Depends(get_db)):
    """Check if today's readiness entry already exists."""
    entry = db.query(DailyReadiness).filter(DailyReadiness.date == date_type.today()).first()
    if not entry:
        raise HTTPException(status_code=404, detail="No readiness entry for today yet.")
    return entry

@app.get("/api/readiness")
def get_readiness_entries(days: int = 30, db: Session = Depends(get_db)):
    """Return readiness entries for the past N days."""
    since = date_type.today() - timedelta(days=days)
    entries = db.query(DailyReadiness).filter(
        DailyReadiness.date >= since
    ).order_by(DailyReadiness.date).all()
    return entries

@app.get("/api/readiness/log")
def get_readiness_log(db: Session = Depends(get_db)):
    """Return all readiness entries with full fields, newest first."""
    entries = (
        db.query(DailyReadiness)
        .order_by(DailyReadiness.date.desc())
        .all()
    )
    if not entries:
        return []

    daily_by_date = {r["date"]: r for r in _recommendation_history(db, date_type.today())}

    result = []
    for e in entries:
        date_key = str(e.date)
        daily = daily_by_date.get(date_key)
        # Future entries are not evidence for today's recommendation.
        key = daily["recommendation"] if daily else "insufficient_data"

        result.append({
            "date":                    date_key,
            "sore_quad_dom":           e.sore_quad_dom      or 0,
            "sore_posterior":          e.sore_posterior      or 0,
            "sore_upper_push":         e.sore_upper_push     or 0,
            "sore_upper_pull":         e.sore_upper_pull     or 0,
            "sore_arms":               e.sore_arms,
            "joint_upper":             e.joint_upper         or 0,
            "joint_lower":             e.joint_lower         or 0,
            "tiredness":               e.tiredness           or 0,
            "perceived_recovery":      e.perceived_recovery  or 0,
            "central_stress":          e.central_stress,
            "peripheral_stress":       e.peripheral_stress,
            "fatigue_score":           daily["smoothed_score"] if daily else None,
            "subjective_base_score":   daily["subjective_score"] if daily else None,
            "data_sufficient":         daily["data_sufficient"] if daily else False,
            "recommendation_label":    daily["recommendation_label"] if daily else "Continue Training as Normal",
            "recommendation":          key,
            "recommendation_adjusted": key,
        })
    return result

@app.put("/api/readiness/{entry_date}")
def update_readiness(entry_date: date_type, data: ReadinessUpdate, db: Session = Depends(get_db)):
    """Update the subjective fields of an existing readiness entry."""
    entry = db.query(DailyReadiness).filter(DailyReadiness.date == entry_date).first()
    if not entry:
        raise HTTPException(status_code=404, detail=f"No readiness entry for {entry_date}")
    entry.sore_quad_dom      = data.sore_quad_dom
    entry.sore_posterior     = data.sore_posterior
    entry.sore_upper_push    = data.sore_upper_push
    entry.sore_upper_pull    = data.sore_upper_pull
    entry.sore_arms          = data.sore_arms
    entry.joint_upper        = data.joint_upper
    entry.joint_lower        = data.joint_lower
    entry.tiredness          = data.tiredness
    entry.perceived_recovery = data.perceived_recovery
    db.commit()
    return {"message": "Entry updated", "date": str(entry_date)}

@app.delete("/api/readiness/{entry_date}")
def delete_readiness(entry_date: date_type, db: Session = Depends(get_db)):
    """Delete a readiness entry by date."""
    entry = db.query(DailyReadiness).filter(DailyReadiness.date == entry_date).first()
    if not entry:
        raise HTTPException(status_code=404, detail=f"No readiness entry for {entry_date}")
    db.delete(entry)
    db.commit()
    return {"message": "Entry deleted", "date": str(entry_date)}

class ArchivedRestoreResult(BaseModel):
    restored: bool


@app.get("/api/workouts/archived")
def list_archived_workouts(db: Session = Depends(get_db)):
    """Archived workouts (deleted in Hevy or here), newest first. They are hidden from lists, charts and stress."""
    return training_integration.list_archived(db)


@app.post("/api/workouts/archived/{workout_key}/restore", response_model=ArchivedRestoreResult)
def restore_archived_workout(workout_key: str, db: Session = Depends(get_db)):
    if not training_integration.restore_workout(db, workout_key):
        raise HTTPException(status_code=404, detail="No archived workout with that key.")
    return {"restored": True}


@app.post("/api/workouts/{workout_key}/delete")
def delete_saved_workout(workout_key: str, db: Session = Depends(get_db)):
    """Archive a workout (restorable). Hevy's API cannot delete, so the answer says when to delete the Hevy copy by hand."""
    result = training_integration.delete_workout(db, workout_key)
    if result is None:
        raise HTTPException(status_code=404, detail="Workout not found.")
    return result


@app.get("/api/workouts/recent")
def get_recent_workouts(count: int = 12, db: Session = Depends(get_db)):
    """Return the N most recent workouts with per-workout stress calculations."""
    workout_groups = (
        db.query(
            WorkoutLog.date,
            WorkoutLog.workout_id,
            WorkoutLog.workout_title,
            func.count(WorkoutLog.id).label('set_count'),
            func.sum(WorkoutLog.weight_lbs * WorkoutLog.reps).label('volume'),
            func.avg(WorkoutLog.rpe).label('avg_rpe'),
        )
        .group_by(WorkoutLog.workout_id, WorkoutLog.date, WorkoutLog.workout_title)
        .order_by(WorkoutLog.date.desc(), WorkoutLog.workout_id.desc())
        .limit(count)
        .all()
    )

    result = []
    for row in workout_groups:
        # Stress calculated from this workout's sets only (not the whole day)
        workout_sets = db.query(WorkoutLog).filter(
            WorkoutLog.workout_id == row.workout_id
        ).all()

        central = sum(
            get_set_central_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            for s in workout_sets
        )
        peripheral = sum(
            get_set_peripheral_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            for s in workout_sets
        )

        result.append({
            "date":              str(row.date),
            "workout_title":     row.workout_title,
            "set_count":         row.set_count,
            "volume":            round(float(row.volume or 0), 0),
            "avg_rpe":           round(row.avg_rpe, 1) if row.avg_rpe else None,
            "central_stress":    round(central, 3),
            "peripheral_stress": round(peripheral, 3),
        })

    return result


def _compute_session_pattern_summary(hevy_workout_id: str, db: Session) -> dict:
    """
    Returns pattern distribution for a session as normalized percentages.
    Keys: knee, hip, push, pull. Values: 0.0–100.0, rounded to 0 decimal places.
    Only patterns with >0% are included. Returns empty dict if no mappings found.
    """
    logs = db.query(WorkoutLog).filter(WorkoutLog.workout_id == hevy_workout_id).all()
    titles = {s.exercise_title for s in logs if s.exercise_title}
    if not titles:
        return {}
    maps = db.query(ExerciseMapping).filter(ExerciseMapping.exercise_title.in_(titles)).all()
    if not maps:
        return {}
    map_lookup = {m.exercise_title: m for m in maps}
    knee = hip = push = pull = arms = 0.0
    count = 0
    for log in logs:
        m = map_lookup.get(log.exercise_title)
        if not m:
            continue
        knee += m.pct_quad_dom or 0.0
        hip  += m.pct_posterior or 0.0
        push += m.pct_upper_push or 0.0
        pull += m.pct_upper_pull or 0.0
        arms += m.pct_arms or 0.0
        count += 1
    if count == 0:
        return {}
    total = knee + hip + push + pull + arms
    if total == 0.0:
        return {}
    return {
        k: round(v / total * 100)
        for k, v in [("knee", knee), ("hip", hip), ("push", push), ("pull", pull), ("arms", arms)]
        if v > 0.0
    }


@app.get("/api/workout-sessions")
def get_workout_sessions(
    days: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    start_date: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """List workout sessions for review and verification workflows."""
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))

    # No range asked for means all history (#234); the page pages through it with limit/offset.
    window = date_type.today() - timedelta(days=max(1, days) - 1) if days is not None else None
    since = window
    if start_date:
        try:
            since = date_type.fromisoformat(start_date)
        except ValueError:
            since = window

    q = db.query(WorkoutSession)
    if since is not None:
        q = q.filter(WorkoutSession.workout_date >= since)

    if status:
        status_normalized = status.strip().lower()
        if status_normalized not in {"pending", "verified"}:
            raise HTTPException(status_code=422, detail="status must be 'pending' or 'verified'")
        q = q.filter(WorkoutSession.verification_status == status_normalized)

    rows = (
        q.order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    labels_start = session_scoring.start_date(db, host_database)
    backups = training_integration.backup_info([row.hevy_workout_id for row in rows])

    return [
        {
            # Where the Hevy backup stands, for workouts saved here (ADR 0003).
            **backups.get(row.hevy_workout_id, {}),
            "source": row.source,
            # How the session is counted and its lifting/scored/unscored set counts (#200).
            **session_scoring.session_summary(db, host_database, row, labels_start),
            "hevy_workout_id": row.hevy_workout_id,
            "workout_date": str(row.workout_date),
            "workout_title": row.workout_title,
            "start_time": row.start_time,
            "end_time": row.end_time,
            "duration_minutes": row.duration_minutes,
            "modality": row.modality,
            "modality_confidence": row.modality_confidence,
            "modality_note": row.modality_note,
            "verification_status": row.verification_status,
            "verified_at": row.verified_at,
            "srpe": row.srpe,
            "needs_manual_duration": row.duration_minutes is None,
            "pattern_summary": _compute_session_pattern_summary(row.hevy_workout_id, db),
        }
        for row in rows
    ]


@app.get("/api/workout-sessions/pending")
def get_pending_workout_sessions(days: int = 30, db: Session = Depends(get_db)):
    """Convenience endpoint for pending verification queue."""
    return get_workout_sessions(days=days, status="pending", db=db)


@app.get("/api/workout-sessions/{hevy_workout_id}/exercises")
def get_session_exercise_summary(hevy_workout_id: str, db: Session = Depends(get_db)):
    """Return exercise list with set counts for a single session (used by verification card)."""
    session_row = db.query(WorkoutSession).filter(
        WorkoutSession.hevy_workout_id == hevy_workout_id
    ).first()
    if not session_row:
        raise HTTPException(status_code=404, detail="Session not found.")

    rows = db.execute(
        text(
            """
            SELECT exercise_title, COUNT(*) AS set_count
            FROM workout_logs
            WHERE workout_id = :wid
            GROUP BY exercise_title
            ORDER BY MIN(id)
            """
        ),
        {"wid": hevy_workout_id},
    ).fetchall()

    return [{"title": r[0], "set_count": r[1]} for r in rows]


@app.get("/api/workout-sessions/pending-count")
def get_pending_session_count(days: int = 45, db: Session = Depends(get_db)):
    """Returns count of pending sessions within the same date window as the verification queue."""
    since = date_type.today() - timedelta(days=max(1, days) - 1)
    count = db.query(WorkoutSession).filter(
        WorkoutSession.verification_status == "pending",
        WorkoutSession.workout_date >= since,
    ).count()
    return {"count": count}


@app.get("/api/workout-sessions/{hevy_workout_id}")
def get_workout_session_detail(hevy_workout_id: str, db: Session = Depends(get_db)):
    """Return one session plus on-demand detail for the Workouts session log."""
    session_row = db.query(WorkoutSession).filter(
        WorkoutSession.hevy_workout_id == hevy_workout_id
    ).first()
    if not session_row:
        raise HTTPException(status_code=404, detail=f"Workout session {hevy_workout_id} not found")

    # In the order they were done (#198): each import rewrites a workout's sets in Hevy's order.
    workout_sets = (
        db.query(WorkoutLog)
        .filter(WorkoutLog.workout_id == hevy_workout_id)
        .order_by(WorkoutLog.id.asc())
        .all()
    )

    total_volume = 0.0
    rpe_values = []
    exercise_rollup = {}
    set_rows = []
    for s in workout_sets:
        weight = float(s.weight_lbs or 0)
        reps = int(s.reps or 0)
        set_volume = weight * reps
        total_volume += set_volume
        if s.rpe is not None:
            rpe_values.append(float(s.rpe))

        title = s.exercise_title or "Unknown exercise"
        agg = exercise_rollup.setdefault(title, {
            "exercise_title": title,
            "exercise_id": s.exercise_id,
            "notes": s.notes,
            "set_count": 0,
            "total_reps": 0,
            "total_volume": 0.0,
            "top_weight": 0.0,
            "top_e1rm": None,
            "rpe_values": [],
        })
        agg["set_count"] += 1
        agg["total_reps"] += reps
        agg["total_volume"] += set_volume
        agg["top_weight"] = max(float(agg["top_weight"]), weight)
        if s.estimated_1rm is not None:
            agg["top_e1rm"] = max(float(s.estimated_1rm), agg["top_e1rm"] or 0.0)
        if s.rpe is not None:
            agg["rpe_values"].append(float(s.rpe))

        set_rows.append({
            "id": s.id,
            "exercise_title": title,
            "set_number": s.set_number,
            "weight_lbs": s.weight_lbs,
            "reps": s.reps,
            "rpe": s.rpe,
            "rir": s.rir,
            "notes": s.notes,
        })

    exercises = []
    for title in exercise_rollup:  # first-done order, not alphabetical (#198)
        agg = exercise_rollup[title]
        avg_rpe = None
        if agg["rpe_values"]:
            avg_rpe = round(sum(agg["rpe_values"]) / len(agg["rpe_values"]), 1)
        exercises.append({
            "exercise_title": agg["exercise_title"],
            "exercise_id": agg["exercise_id"],
            "notes": agg["notes"],
            "set_count": agg["set_count"],
            "total_reps": agg["total_reps"],
            "total_volume": round(float(agg["total_volume"]), 0),
            "top_weight": round(float(agg["top_weight"]), 1),
            "top_e1rm": None if agg["top_e1rm"] is None else round(agg["top_e1rm"], 1),
            "avg_rpe": avg_rpe,
        })

    detail_type = "pending" if session_row.verification_status == "pending" else session_row.modality
    stress_sets = workout_sets
    labels_start = session_scoring.start_date(db, host_database)
    by_content = session_scoring.applies(session_row.workout_date, labels_start)
    if by_content:
        # Labels retired (#200): the session's own sets decide how it is shown and scored.
        cond = session_scoring.conditioning_titles(db, host_database, {s.exercise_title for s in workout_sets})
        lifting = [s for s in workout_sets if session_scoring.is_lifting(s, cond)]
        if lifting:
            detail_type = "strength"
            stress_sets = [s for s in lifting if session_scoring.is_rated(s)]
        else:
            titles = {s.exercise_title for s in workout_sets if s.exercise_title}
            maps = db.query(ExerciseMapping).filter(ExerciseMapping.exercise_title.in_(titles)).all() if titles else []
            detail_type = "conditioning" if session_scoring.pattern_split(maps) else "cardio"

    response = {
        "detail_type": detail_type,
        "session": {
            "hevy_workout_id": session_row.hevy_workout_id,
            "workout_date": str(session_row.workout_date),
            "workout_title": session_row.workout_title,
            "start_time": session_row.start_time,
            "end_time": session_row.end_time,
            "duration_minutes": session_row.duration_minutes,
            "modality": session_row.modality,
            "modality_confidence": session_row.modality_confidence,
            "modality_note": session_row.modality_note,
            "verification_status": session_row.verification_status,
            "verified_at": session_row.verified_at,
            "srpe": session_row.srpe,
            "needs_manual_duration": session_row.duration_minutes is None,
            "description": session_row.description,
            "source": session_row.source,
            **training_integration.backup_info([session_row.hevy_workout_id]).get(session_row.hevy_workout_id, {}),
        },
        "summary": {
            "set_count": len(workout_sets),
            "exercise_count": len(exercises),
            "volume": round(float(total_volume), 0),
            "avg_rpe": round(sum(rpe_values) / len(rpe_values), 1) if rpe_values else None,
        },
        "exercises": exercises,
        **({"scoring": session_scoring.session_summary(db, host_database, session_row, labels_start)} if by_content else {}),
    }

    if detail_type in {"strength", "hypertrophy"}:
        central = sum(
            get_set_central_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            for s in stress_sets
        )
        peripheral = sum(
            get_set_peripheral_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            for s in stress_sets
        )
        # Per exercise, from the same per-set scoring as the session totals: rated sets only, no session-RPE feel
        # adjustment, so the exercises' central stress can differ slightly from the session's.
        by_title = {}
        for s in stress_sets:
            c = get_set_central_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            p = get_set_peripheral_stress(s.weight_lbs, s.reps, s.rpe, s.rir, s.exercise_title, db)
            row = by_title.setdefault(s.exercise_title or "Unknown exercise", [0.0, 0.0, 0])
            row[0] += c
            row[1] += p
            row[2] += 1
        for ex in exercises:
            c, p, n = by_title.get(ex["exercise_title"], (0.0, 0.0, 0))
            ex["stress"] = {"rated_sets": n,
                            "central": round(c, 2) if n else None,
                            "peripheral": round(p, 2) if n else None,
                            "total": round(c + p, 2) if n else None}
        feel = srpe_modifier.session_adjustment(db, host_database, session_row)
        response["stress"] = {
            "central": round(central * (1 + (feel['pct'] if feel else 0.0)), 3),
            "peripheral": round(peripheral, 3),
        }
        # Session RPE feel check (#199): what changed whole-body stress, for the session note.
        response["srpe_adjustment"] = feel
        response["sets"] = set_rows

    elif detail_type == "conditioning":
        stress = None
        scaling_factor = _get_conditioning_scaling_factor(db)
        if session_row.srpe is not None and session_row.duration_minutes is not None:
            raw = (session_row.srpe * session_row.duration_minutes) / scaling_factor
            avg_quad = avg_post = avg_push = avg_pull = 0.25
            avg_arms = 0.0
            session_titles = {s.exercise_title for s in workout_sets if s.exercise_title}
            if session_titles:
                maps = (
                    db.query(ExerciseMapping)
                    .filter(ExerciseMapping.exercise_title.in_(session_titles))
                    .all()
                )
                if maps:
                    n = len(maps)
                    avg_quad = sum(m.pct_quad_dom for m in maps) / n
                    avg_post = sum(m.pct_posterior for m in maps) / n
                    avg_push = sum(m.pct_upper_push for m in maps) / n
                    avg_pull = sum(m.pct_upper_pull for m in maps) / n
                    avg_arms = sum(m.pct_arms or 0.0 for m in maps) / n
            pct_c_weight = avg_quad**2 + avg_post**2 + avg_push**2 + avg_pull**2 + avg_arms**2
            pct_p_weight = avg_quad + avg_post + avg_push + avg_pull + avg_arms
            stress = {
                "raw": round(raw, 3),
                "central": round(raw * pct_c_weight, 3),
                "peripheral": round(raw * pct_p_weight, 3),
                "pattern_distribution": {
                    "knee": round(avg_quad, 3),
                    "hip": round(avg_post, 3),
                    "push": round(avg_push, 3),
                    "pull": round(avg_pull, 3),
                    "arms": round(avg_arms, 3),
                },
                "scaling_factor": scaling_factor,
            }
        response["stress"] = stress

    elif detail_type == "cardio":
        stress = None
        scaling_factor = _get_conditioning_scaling_factor(db)
        if session_row.srpe is not None and session_row.duration_minutes is not None:
            raw = (session_row.srpe * session_row.duration_minutes) / scaling_factor
            stress = {
                "raw": round(raw, 3),
                "central": round(raw * 0.30, 3),
                "peripheral": round(raw * 0.70, 3),
                "scaling_factor": scaling_factor,
            }
        response["stress"] = stress

    else:
        response["pending_requirements"] = {
            "needs_manual_duration": session_row.duration_minutes is None,
            "needs_srpe": session_row.modality in {"conditioning", "cardio"},
            "modality": session_row.modality,
        }
        response["sets"] = set_rows

    return response


class SetWeightUpdate(BaseModel):
    weight_lbs: float = Field(gt=0, le=2000)


@app.put("/api/workout-sessions/{hevy_workout_id}/sets/{log_id}/weight")
def correct_set_weight(hevy_workout_id: str, log_id: int, data: SetWeightUpdate, db: Session = Depends(get_db)):
    """Correct one imported set's weight (lbs), e.g. typed as lbs while Hevy held kg."""
    try:
        return workout_corrections.edit_set_weight(db, hevy_workout_id, log_id, data.weight_lbs)
    except workout_corrections.CorrectionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@app.post("/api/workout-sessions/{hevy_workout_id}/refresh-from-hevy")
def refresh_workout_from_hevy(hevy_workout_id: str, db: Session = Depends(get_db)):
    """Pull one workout fresh from Hevy and re-import it."""
    blocked = _hevy_import_blocked()
    if blocked:
        raise HTTPException(status_code=409, detail="Hevy imports are switched off in Settings.")
    if not _sync_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A sync is running. Try again in a moment.")
    try:
        db.info["hevy_api_key"] = _get_db_api_key(db)
        return workout_corrections.refresh_from_hevy(db, hevy_workout_id)
    except workout_corrections.CorrectionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    finally:
        _sync_lock.release()


@app.put("/api/workout-sessions/{hevy_workout_id}/verify")
def verify_workout_session(
    hevy_workout_id: str,
    data: SessionVerificationUpdate,
    db: Session = Depends(get_db),
):
    """Manual verification endpoint with modality pre-selected from importer inference."""
    session_row = db.query(WorkoutSession).filter(
        WorkoutSession.hevy_workout_id == hevy_workout_id
    ).first()
    if not session_row:
        raise HTTPException(status_code=404, detail=f"Workout session {hevy_workout_id} not found")

    modality = _normalize_modality(data.modality) if data.modality else session_row.modality
    duration_minutes = data.duration_minutes if data.duration_minutes is not None else session_row.duration_minutes
    srpe = data.srpe if data.srpe is not None else session_row.srpe

    if session_scoring.applies(session_row.workout_date, session_scoring.start_date(db, host_database)):
        # Labels retired (#200): only minutes and session RPE are edited; field ranges are
        # checked by the request model, and a run without a session RPE is simply not counted.
        if duration_minutes is None or not 1 <= duration_minutes <= 480:
            raise HTTPException(status_code=422, detail="Valid duration_minutes (1..480) is required.")
    else:
        # Editing and verifying share this endpoint and use the same field validation rules.
        _assert_session_can_be_verified(modality=modality, duration_minutes=duration_minutes, srpe=srpe)

    session_row.modality = modality
    session_row.duration_minutes = duration_minutes
    session_row.srpe = srpe

    if data.verify:
        session_row.verification_status = "verified"
        session_row.verified_at = datetime.utcnow()
    elif session_row.verification_status == "pending":
        session_row.verified_at = None
    db.commit()
    db.refresh(session_row)

    return {
        "hevy_workout_id": session_row.hevy_workout_id,
        "verification_status": session_row.verification_status,
        "modality": session_row.modality,
        "modality_confidence": session_row.modality_confidence,
        "modality_note": session_row.modality_note,
        "duration_minutes": session_row.duration_minutes,
        "srpe": session_row.srpe,
        "verified_at": session_row.verified_at,
    }


@app.put("/api/workout-sessions/{hevy_workout_id}/status")
def update_workout_session_status(
    hevy_workout_id: str,
    data: SessionStatusUpdate,
    db: Session = Depends(get_db),
):
    """Set session status to pending/verified while applying Stage 2 verification rules."""
    session_row = db.query(WorkoutSession).filter(
        WorkoutSession.hevy_workout_id == hevy_workout_id
    ).first()
    if not session_row:
        raise HTTPException(status_code=404, detail=f"Workout session {hevy_workout_id} not found")

    modality = _normalize_modality(data.modality) if data.modality else session_row.modality
    duration_minutes = data.duration_minutes if data.duration_minutes is not None else session_row.duration_minutes
    srpe = data.srpe if data.srpe is not None else session_row.srpe

    session_row.modality = modality
    session_row.duration_minutes = duration_minutes
    session_row.srpe = srpe

    if data.verification_status == "verified":
        _assert_session_can_be_verified(modality=modality, duration_minutes=duration_minutes, srpe=srpe)
        session_row.verification_status = "verified"
        session_row.verified_at = datetime.utcnow()
    else:
        session_row.verification_status = "pending"
        session_row.verified_at = None

    db.commit()
    db.refresh(session_row)

    return {
        "hevy_workout_id": session_row.hevy_workout_id,
        "verification_status": session_row.verification_status,
        "modality": session_row.modality,
        "modality_confidence": session_row.modality_confidence,
        "modality_note": session_row.modality_note,
        "duration_minutes": session_row.duration_minutes,
        "srpe": session_row.srpe,
        "verified_at": session_row.verified_at,
    }


def _derive_pattern(pct_quad, pct_post, pct_push, pct_pull, is_cond, pct_arms=0.0):
    """Return a human-readable pattern label from exercise_mappings pct columns."""
    if is_cond:
        return "Conditioning"
    vals = {
        "Knee": pct_quad or 0.0,
        "Hip": pct_post or 0.0,
        "Push": pct_push or 0.0,
        "Pull": pct_pull or 0.0,
        "Arms": pct_arms or 0.0,
    }
    best = max(vals, key=lambda k: vals[k])
    return best if vals[best] > 0 else None


class ExerciseTrendRequest(BaseModel):
    exercise_ids: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(min_length=1, max_length=30)


@app.post("/api/exercises/trends")
def get_exercise_trends(request: ExerciseTrendRequest, db: Session = Depends(get_db)):
    """Read trend summaries for the exercises on one program-builder day."""
    ids = dict.fromkeys(request.exercise_ids)
    today = local_today()
    loads = coaching.exercise_load_trends(db, ids, today=today)
    return {
        exercise_id: {
            "load_trend": loads[exercise_id],
            "e1rm_trend": exercise_metrics.e1rm_trend(db, exercise_id, today),
        }
        for exercise_id in ids
    }


@app.get("/api/exercises/metrics")
def get_exercise_metrics(
    exercise_id: Optional[str] = None,
    filter: str = "all",
    window_days: int = 0,
    db: Session = Depends(get_db),
):
    """Return exercise-level performance metrics. List or detail depending on exercise_id."""
    today = date_type.today()

    if exercise_id:
        # ── Detail mode ────────────────────────────────────────────────────
        eid = exercise_id.strip().upper()
        trend_today = local_today()

        # Basic info row
        base_row = db.execute(text("""
            WITH exercise_base AS (
                SELECT
                    wl.exercise_id,
                    MAX(ws.workout_date) AS last_date,
                    COUNT(DISTINCT wl.workout_id) AS total_sessions
                FROM workout_logs wl
                JOIN workout_sessions ws ON wl.workout_id = ws.hevy_workout_id
                WHERE wl.exercise_id = :eid COLLATE NOCASE
                GROUP BY wl.exercise_id
            ),
            recent_title AS (
                SELECT wl.exercise_title
                FROM workout_logs wl
                WHERE wl.exercise_id = :eid COLLATE NOCASE
                ORDER BY wl.date DESC
                LIMIT 1
            )
            SELECT
                eb.exercise_id,
                eb.last_date,
                eb.total_sessions,
                rt.exercise_title AS recent_title,
                ec.canonical_title,
                em.pct_quad_dom,
                em.pct_posterior,
                em.pct_upper_push,
                em.pct_upper_pull,
                em.pct_arms,
                em.is_conditioning
            FROM exercise_base eb
            LEFT JOIN recent_title rt ON 1=1
            LEFT JOIN exercise_canonical ec ON ec.exercise_id = :eid COLLATE NOCASE
            LEFT JOIN exercise_mappings em
                ON LOWER(rt.exercise_title) = LOWER(em.exercise_title)
        """), {"eid": eid}).fetchone()

        if not base_row:
            raise HTTPException(status_code=404, detail="exercise_id not found")

        last_date = base_row.last_date
        days_ago = (today - date_type.fromisoformat(str(last_date))).days if last_date else None
        title = base_row.canonical_title or base_row.recent_title
        pattern = _derive_pattern(
            base_row.pct_quad_dom, base_row.pct_posterior,
            base_row.pct_upper_push, base_row.pct_upper_pull,
            base_row.is_conditioning, base_row.pct_arms,
        )

        # Personal records (all-time)
        pr_row = db.execute(text("""
            SELECT
                MAX(CASE
                    WHEN reps >= 1 AND reps <= 10 AND weight_lbs > 0
                    THEN weight_lbs / (1.0278 - 0.0278 * reps)
                    ELSE NULL
                END) AS estimated_1rm,
                MAX(weight_lbs * reps) AS best_set_volume,
                MAX(weight_lbs) AS max_weight
            FROM workout_logs
            WHERE exercise_id = :eid COLLATE NOCASE
              AND weight_lbs IS NOT NULL
              AND reps IS NOT NULL
        """), {"eid": eid}).fetchone()

        personal_records = {
            "estimated_1rm": round(pr_row.estimated_1rm, 1) if pr_row.estimated_1rm else None,
            "best_set_volume": round(pr_row.best_set_volume, 1) if pr_row.best_set_volume else None,
            "max_weight": round(pr_row.max_weight, 1) if pr_row.max_weight else None,
        }

        # Top 3 best sets by volume (all-time)
        top_sets_rows = db.execute(text("""
            SELECT
                ws.workout_date AS date,
                wl.weight_lbs,
                wl.reps,
                (wl.weight_lbs * wl.reps) AS set_vol
            FROM workout_logs wl
            JOIN workout_sessions ws ON wl.workout_id = ws.hevy_workout_id
            WHERE wl.exercise_id = :eid COLLATE NOCASE
              AND wl.weight_lbs IS NOT NULL
              AND wl.reps IS NOT NULL
            ORDER BY set_vol DESC
            LIMIT 3
        """), {"eid": eid}).fetchall()

        top_3_best_sets = [
            {
                "date": str(r.date),
                "weight_lbs": round(float(r.weight_lbs), 1),
                "reps": r.reps,
            }
            for r in top_sets_rows
        ]

        # Chart data — optionally windowed
        chart_params: dict = {"eid": eid}
        window_clause = ""
        if window_days and window_days > 0:
            since = today - timedelta(days=window_days)
            window_clause = "AND ws.workout_date >= :since"
            chart_params["since"] = str(since)

        chart_rows = db.execute(text(f"""
            SELECT
                ws.workout_date AS date,
                MAX(wl.weight_lbs) AS max_weight,
                SUM(wl.weight_lbs * wl.reps) AS session_vol,
                CAST(SUM(wl.weight_lbs * wl.reps) AS REAL) / COUNT(*) AS avg_vol_per_set
            FROM workout_logs wl
            JOIN workout_sessions ws ON wl.workout_id = ws.hevy_workout_id
            WHERE wl.exercise_id = :eid COLLATE NOCASE
              AND wl.weight_lbs IS NOT NULL
              AND wl.reps IS NOT NULL
              {window_clause}
            GROUP BY ws.workout_date
            ORDER BY ws.workout_date ASC
        """), chart_params).fetchall()

        charts = {
            "max_weight_over_time": [
                {"date": str(r.date), "value": round(float(r.max_weight), 1)}
                for r in chart_rows
            ],
            "avg_volume_per_set": [
                {"date": str(r.date), "value": round(float(r.avg_vol_per_set), 1)}
                for r in chart_rows
            ],
            "session_volume": [
                {"date": str(r.date), "value": round(float(r.session_vol), 1)}
                for r in chart_rows
            ],
        }

        return {
            "exercise_id": eid,
            "title": title,
            "pattern": pattern,
            "last_trained_days_ago": days_ago,
            "total_sessions": base_row.total_sessions,
            "personal_records": personal_records,
            "top_3_best_sets": top_3_best_sets,
            "charts": charts,
            "load_trend": coaching.exercise_load_trend(db, base_row.exercise_id, today=trend_today),
            "e1rm_trend": exercise_metrics.e1rm_trend(db, base_row.exercise_id, trend_today),
        }

    # ── List mode ──────────────────────────────────────────────────────────
    list_rows = db.execute(text("""
        WITH exercise_base AS (
            SELECT
                wl.exercise_id,
                MAX(ws.workout_date) AS last_date,
                COUNT(DISTINCT wl.workout_id) AS total_sessions
            FROM workout_logs wl
            JOIN workout_sessions ws ON wl.workout_id = ws.hevy_workout_id
            WHERE wl.exercise_id IS NOT NULL
            GROUP BY wl.exercise_id
        ),
        recent_title AS (
            SELECT
                wl.exercise_id,
                wl.exercise_title,
                ROW_NUMBER() OVER (
                    PARTITION BY wl.exercise_id
                    ORDER BY wl.date DESC
                ) AS rn
            FROM workout_logs wl
            WHERE wl.exercise_id IS NOT NULL
        )
        SELECT
            eb.exercise_id,
            eb.last_date,
            eb.total_sessions,
            rt.exercise_title AS recent_title,
            ec.canonical_title,
            em.pct_quad_dom,
            em.pct_posterior,
            em.pct_upper_push,
            em.pct_upper_pull,
            em.pct_arms,
            em.is_conditioning
        FROM exercise_base eb
        LEFT JOIN recent_title rt
            ON eb.exercise_id = rt.exercise_id AND rt.rn = 1
        LEFT JOIN exercise_canonical ec ON ec.exercise_id = eb.exercise_id
        LEFT JOIN exercise_mappings em
            ON LOWER(rt.exercise_title) = LOWER(em.exercise_title)
        ORDER BY eb.last_date DESC
    """)).fetchall()

    result = []
    for r in list_rows:
        last_date = r.last_date
        days_ago = (today - date_type.fromisoformat(str(last_date))).days if last_date else None
        is_active = days_ago is not None and days_ago <= 56
        if filter == "active" and not is_active:
            continue
        pattern = _derive_pattern(
            r.pct_quad_dom, r.pct_posterior,
            r.pct_upper_push, r.pct_upper_pull,
            r.is_conditioning, r.pct_arms,
        )
        result.append({
            "exercise_id": r.exercise_id,
            "title": r.canonical_title or r.recent_title,
            "pattern": pattern,
            "last_trained_days_ago": days_ago,
            "total_sessions": r.total_sessions,
            "is_active": is_active,
        })

    return {"exercises": result}


@app.get("/api/exercises/mappings")
def get_exercise_mappings(unreviewed: bool = False, db: Session = Depends(get_db)):
    """Return all exercise movement pattern mappings with usage stats from WorkoutLog."""
    q = db.query(ExerciseMapping)
    if unreviewed:
        q = q.filter(ExerciseMapping.is_reviewed == False)
    mappings = q.order_by(ExerciseMapping.exercise_title).all()

    # Pull set count and most-recent date for every exercise in one query
    usage_rows = db.query(
        func.lower(WorkoutLog.exercise_title).label("title_lc"),
        func.count(WorkoutLog.id).label("use_count"),
        func.max(WorkoutLog.date).label("last_used"),
    ).filter(WorkoutLog.exercise_title.isnot(None)).group_by(func.lower(WorkoutLog.exercise_title)).all()

    usage = {r.title_lc: {"use_count": r.use_count, "last_used": str(r.last_used)} for r in usage_rows}

    latest_title_subquery = (
        db.query(
            func.lower(WorkoutLog.exercise_title).label("title_lc"),
            WorkoutLog.exercise_id.label("exercise_id"),
            func.row_number().over(
                partition_by=func.lower(WorkoutLog.exercise_title),
                order_by=(WorkoutLog.date.desc(), WorkoutLog.id.desc()),
            ).label("row_num"),
        )
        .filter(WorkoutLog.exercise_title.isnot(None))
        .filter(WorkoutLog.exercise_id.isnot(None))
        .subquery()
    )

    title_identity_rows = (
        db.query(latest_title_subquery.c.title_lc, latest_title_subquery.c.exercise_id)
        .filter(latest_title_subquery.c.row_num == 1)
        .all()
    )
    title_to_exercise_id = {r.title_lc: r.exercise_id for r in title_identity_rows}

    canonical_rows = db.query(ExerciseCanonical.exercise_id, ExerciseCanonical.canonical_title).all()
    canonical_by_exercise_id = {r.exercise_id: r.canonical_title for r in canonical_rows}

    return [
        {
            "id": m.id,
            "exercise_title": m.exercise_title,
            "exercise_id": title_to_exercise_id.get((m.exercise_title or "").lower()),
            "canonical_name": canonical_by_exercise_id.get(title_to_exercise_id.get((m.exercise_title or "").lower())),
            "pct_quad_dom": m.pct_quad_dom,
            "pct_posterior": m.pct_posterior,
            "pct_upper_push": m.pct_upper_push,
            "pct_upper_pull": m.pct_upper_pull,
            "pct_arms": m.pct_arms or 0.0,
            "is_conditioning": m.is_conditioning,
            "source": m.source,
            "is_reviewed": m.is_reviewed,
            "use_count": usage.get((m.exercise_title or "").lower(), {}).get("use_count", 0),
            "last_used": usage.get((m.exercise_title or "").lower(), {}).get("last_used", None),
        }
        for m in mappings
    ]

@app.put("/api/exercises/mappings/{mapping_key}")
def update_exercise_mapping(
    mapping_key: str, data: MappingUpdate, db: Session = Depends(get_db)
):
    """Update a movement pattern mapping and optionally canonical title using mapping ID or exercise ID."""
    key = (mapping_key or "").strip()
    provided_exercise_id = (data.exercise_id or "").strip()
    mapping = None
    resolved_exercise_id = provided_exercise_id or None

    def _looks_like_uuid(value: str) -> bool:
        try:
            UUID(value)
            return True
        except (ValueError, TypeError):
            return False

    def _resolve_mapping_from_exercise_id(exercise_id: str):
        canonical_row = (
            db.query(ExerciseCanonical)
            .filter(ExerciseCanonical.exercise_id == exercise_id)
            .first()
        )
        if canonical_row and canonical_row.canonical_title:
            canonical_mapping = (
                db.query(ExerciseMapping)
                .filter(func.lower(ExerciseMapping.exercise_title) == canonical_row.canonical_title.strip().lower())
                .first()
            )
            if canonical_mapping:
                return canonical_mapping

        latest_title_row = (
            db.query(WorkoutLog.exercise_title)
            .filter(WorkoutLog.exercise_id == exercise_id)
            .filter(WorkoutLog.exercise_title.isnot(None))
            .order_by(WorkoutLog.date.desc(), WorkoutLog.id.desc())
            .first()
        )
        if latest_title_row and latest_title_row[0]:
            return (
                db.query(ExerciseMapping)
                .filter(func.lower(ExerciseMapping.exercise_title) == latest_title_row[0].strip().lower())
                .first()
            )

        return None

    # Frontend now sends UUID exercise_id in the route key. Resolve that path
    # first so we target the right mapping row before issuing ORM updates.
    if _looks_like_uuid(key):
        resolved_exercise_id = key
        mapping = _resolve_mapping_from_exercise_id(resolved_exercise_id)
    elif key.isdigit():
        mapping = db.query(ExerciseMapping).filter(ExerciseMapping.id == int(key)).first()
        if not mapping:
            raise HTTPException(status_code=404, detail=f"Exercise mapping #{key} not found.")
    else:
        resolved_exercise_id = key
        mapping = _resolve_mapping_from_exercise_id(resolved_exercise_id)

    if resolved_exercise_id and mapping is None:
        mapping = _resolve_mapping_from_exercise_id(resolved_exercise_id)

    if mapping is None:
        raise HTTPException(status_code=404, detail="Exercise mapping not found for that identifier.")

    if not resolved_exercise_id:
        latest_id_row = (
            db.query(WorkoutLog.exercise_id)
            .filter(func.lower(WorkoutLog.exercise_title) == (mapping.exercise_title or "").lower())
            .filter(WorkoutLog.exercise_id.isnot(None))
            .order_by(WorkoutLog.date.desc(), WorkoutLog.id.desc())
            .first()
        )
        resolved_exercise_id = latest_id_row[0].strip() if latest_id_row and latest_id_row[0] else None

    total_pct = data.pct_quad_dom + data.pct_posterior + data.pct_upper_push + data.pct_upper_pull + data.pct_arms
    if data.is_conditioning:
        # Conditioning entries are excluded from movement-pattern stress.
        pct_quad_dom = 0.0
        pct_posterior = 0.0
        pct_upper_push = 0.0
        pct_upper_pull = 0.0
        pct_arms = 0.0
    else:
        if abs(total_pct - 1.0) > 0.005:
            raise HTTPException(
                status_code=422,
                detail="Pattern percentages must sum to 1.0 (±0.005) unless stress exclusion is enabled.",
            )
        pct_quad_dom = data.pct_quad_dom
        pct_posterior = data.pct_posterior
        pct_upper_push = data.pct_upper_push
        pct_upper_pull = data.pct_upper_pull
        pct_arms = data.pct_arms

    mapping.pct_quad_dom    = pct_quad_dom
    mapping.pct_posterior   = pct_posterior
    mapping.pct_upper_push  = pct_upper_push
    mapping.pct_upper_pull  = pct_upper_pull
    mapping.pct_arms        = pct_arms
    mapping.is_conditioning = data.is_conditioning
    mapping.is_reviewed     = data.is_reviewed
    mapping.source          = "user"
    original_mapping_id     = mapping.id

    # Flush base mapping changes to DB under the existing row identity before any
    # canonical sync runs. _sync_mapping_to_canonical_title may delete this row
    # (treating it as the "source" mapping) and recreate it under the canonical
    # title, which would make the ORM object stale if we hadn't flushed first.
    db.flush()

    canonical_name = data.canonical_name
    if canonical_name is not None:
        if not resolved_exercise_id:
            raise HTTPException(
                status_code=422,
                detail="exercise_id is required to update canonical_name for this exercise.",
            )

        canonical_name_stripped = canonical_name.strip()
        if canonical_name_stripped:
            previous_row = (
                db.query(ExerciseCanonical)
                .filter(ExerciseCanonical.exercise_id == resolved_exercise_id)
                .first()
            )
            previous_canonical_title = previous_row.canonical_title if previous_row else None

            now = datetime.utcnow()
            stmt = sqlite_insert(ExerciseCanonical).values(
                exercise_id=resolved_exercise_id,
                canonical_title=canonical_name_stripped,
                created_at=now,
                updated_at=now,
            ).on_conflict_do_update(
                index_elements=[ExerciseCanonical.exercise_id],
                set_={
                    "canonical_title": canonical_name_stripped,
                    "updated_at": now,
                },
            )
            db.execute(stmt)

            # This may delete the source mapping row and create/rename to the
            # canonical title. The base flush above ensures pattern changes are
            # persisted under the source row before it is moved.
            _sync_mapping_to_canonical_title(
                db=db,
                exercise_id=resolved_exercise_id,
                canonical_title=canonical_name_stripped,
                old_canonical_title=previous_canonical_title,
            )

            (
                db.query(WorkoutLog)
                .filter(WorkoutLog.exercise_id == resolved_exercise_id)
                .update({WorkoutLog.exercise_title: canonical_name_stripped}, synchronize_session=False)
            )
        else:
            (
                db.query(ExerciseCanonical)
                .filter(ExerciseCanonical.exercise_id == resolved_exercise_id)
                .delete(synchronize_session=False)
            )

    db.commit()

    # Re-query response mapping fresh after commit to avoid using a potentially
    # stale ORM object (the source row may have been deleted by canonical sync).
    current_canonical_name = None
    response_mapping = None
    if resolved_exercise_id:
        canonical_row = (
            db.query(ExerciseCanonical)
            .filter(ExerciseCanonical.exercise_id == resolved_exercise_id)
            .first()
        )
        current_canonical_name = canonical_row.canonical_title if canonical_row else None
        if current_canonical_name:
            response_mapping = (
                db.query(ExerciseMapping)
                .filter(func.lower(ExerciseMapping.exercise_title) == current_canonical_name.strip().lower())
                .first()
            )

    if response_mapping is None:
        # No canonical sync happened (or canonical was cleared): re-query by PK.
        response_mapping = db.query(ExerciseMapping).filter(ExerciseMapping.id == original_mapping_id).first()

    if response_mapping is None:
        raise HTTPException(status_code=500, detail="Mapping row not found after save.")

    return {
        "id": response_mapping.id,
        "exercise_title": response_mapping.exercise_title,
        "exercise_id": resolved_exercise_id,
        "canonical_name": current_canonical_name,
        "pct_quad_dom": response_mapping.pct_quad_dom,
        "pct_posterior": response_mapping.pct_posterior,
        "pct_upper_push": response_mapping.pct_upper_push,
        "pct_upper_pull": response_mapping.pct_upper_pull,
        "pct_arms": response_mapping.pct_arms or 0.0,
        "is_conditioning": response_mapping.is_conditioning,
        "source": response_mapping.source,
        "is_reviewed": response_mapping.is_reviewed,
    }


@app.get("/api/exercises/canonical")
def get_exercise_canonical_rows(db: Session = Depends(get_db)):
    latest_log_subquery = (
        db.query(
            WorkoutLog.exercise_id.label("exercise_id"),
            WorkoutLog.exercise_title.label("latest_hevy_title"),
            func.row_number().over(
                partition_by=WorkoutLog.exercise_id,
                order_by=(WorkoutLog.date.desc(), WorkoutLog.id.desc()),
            ).label("row_num"),
        )
        .filter(WorkoutLog.exercise_id.isnot(None))
        .subquery()
    )

    rows = (
        db.query(
            ExerciseCanonical.exercise_id,
            ExerciseCanonical.canonical_title,
            ExerciseCanonical.created_at,
            ExerciseCanonical.updated_at,
            latest_log_subquery.c.latest_hevy_title,
        )
        .outerjoin(
            latest_log_subquery,
            (latest_log_subquery.c.exercise_id == ExerciseCanonical.exercise_id)
            & (latest_log_subquery.c.row_num == 1),
        )
        .order_by(ExerciseCanonical.canonical_title.asc(), ExerciseCanonical.exercise_id.asc())
        .all()
    )

    return [
        {
            "exercise_id": row.exercise_id,
            "canonical_title": row.canonical_title,
            "latest_hevy_title": row.latest_hevy_title,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]


def _sync_mapping_to_canonical_title(
    db: Session,
    exercise_id: str,
    canonical_title: str,
    old_canonical_title: str | None,
):
    canonical_title_stripped = canonical_title.strip()
    canonical_title_lc = canonical_title_stripped.lower()

    source_titles: list[str] = []
    if old_canonical_title:
        old_title_stripped = old_canonical_title.strip()
        if old_title_stripped and old_title_stripped.lower() != canonical_title_lc:
            source_titles.append(old_title_stripped)

    latest_log_row = (
        db.query(WorkoutLog.exercise_title)
        .filter(WorkoutLog.exercise_id == exercise_id)
        .filter(WorkoutLog.exercise_title.isnot(None))
        .order_by(WorkoutLog.date.desc(), WorkoutLog.id.desc())
        .first()
    )
    if latest_log_row and latest_log_row[0]:
        latest_title = latest_log_row[0].strip()
        if latest_title and latest_title.lower() != canonical_title_lc:
            source_titles.append(latest_title)

    # Keep source_titles order while removing case-insensitive duplicates.
    deduped_source_titles: list[str] = []
    seen = set()
    for title in source_titles:
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped_source_titles.append(title)

    canonical_mapping = (
        db.query(ExerciseMapping)
        .filter(func.lower(ExerciseMapping.exercise_title) == canonical_title_lc)
        .first()
    )

    source_mapping = None
    source_mapping_title_lc = None
    for title in deduped_source_titles:
        title_lc = title.lower()
        mapping_row = (
            db.query(ExerciseMapping)
            .filter(func.lower(ExerciseMapping.exercise_title) == title_lc)
            .first()
        )
        if mapping_row:
            source_mapping = mapping_row
            source_mapping_title_lc = title_lc
            break

    if source_mapping:
        if canonical_mapping is None:
            canonical_mapping = ExerciseMapping(
                exercise_title=canonical_title_stripped,
                pct_quad_dom=source_mapping.pct_quad_dom,
                pct_posterior=source_mapping.pct_posterior,
                pct_upper_push=source_mapping.pct_upper_push,
                pct_upper_pull=source_mapping.pct_upper_pull,
                pct_arms=source_mapping.pct_arms or 0.0,
                source=source_mapping.source,
                is_reviewed=source_mapping.is_reviewed,
                is_conditioning=source_mapping.is_conditioning,
            )
            db.add(canonical_mapping)
        else:
            canonical_mapping.pct_quad_dom = source_mapping.pct_quad_dom
            canonical_mapping.pct_posterior = source_mapping.pct_posterior
            canonical_mapping.pct_upper_push = source_mapping.pct_upper_push
            canonical_mapping.pct_upper_pull = source_mapping.pct_upper_pull
            canonical_mapping.pct_arms = source_mapping.pct_arms or 0.0
            canonical_mapping.source = source_mapping.source
            canonical_mapping.is_reviewed = source_mapping.is_reviewed
            canonical_mapping.is_conditioning = source_mapping.is_conditioning
    elif canonical_mapping is None:
        canonical_mapping = ExerciseMapping(
            exercise_title=canonical_title_stripped,
            pct_quad_dom=0.0,
            pct_posterior=0.0,
            pct_upper_push=0.0,
            pct_upper_pull=0.0,
            pct_arms=0.0,
            source="auto",
            is_reviewed=False,
            is_conditioning=False,
        )
        db.add(canonical_mapping)

    removable_title_lc = source_mapping_title_lc
    if removable_title_lc and removable_title_lc != canonical_title_lc:
        (
            db.query(ExerciseMapping)
            .filter(func.lower(ExerciseMapping.exercise_title) == removable_title_lc)
            .delete(synchronize_session=False)
        )


@app.post("/api/exercises/canonical")
def save_exercise_canonical(data: ExerciseCanonicalInput, db: Session = Depends(get_db)):
    exercise_id = data.exercise_id.strip()
    canonical_title = data.canonical_title.strip()

    if not exercise_id or not canonical_title:
        raise HTTPException(status_code=400, detail="exercise_id and canonical_title are required.")

    previous_row = db.query(ExerciseCanonical).filter(ExerciseCanonical.exercise_id == exercise_id).first()
    previous_canonical_title = previous_row.canonical_title if previous_row else None

    now = datetime.utcnow()
    stmt = sqlite_insert(ExerciseCanonical).values(
        exercise_id=exercise_id,
        canonical_title=canonical_title,
        created_at=now,
        updated_at=now,
    ).on_conflict_do_update(
        index_elements=[ExerciseCanonical.exercise_id],
        set_={
            "canonical_title": canonical_title,
            "updated_at": now,
        },
    )
    db.execute(stmt)

    _sync_mapping_to_canonical_title(
        db=db,
        exercise_id=exercise_id,
        canonical_title=canonical_title,
        old_canonical_title=previous_canonical_title,
    )

    db.commit()

    row = db.query(ExerciseCanonical).filter(ExerciseCanonical.exercise_id == exercise_id).first()
    if row is None:
        raise HTTPException(status_code=500, detail="Failed to retrieve canonical entry after upsert.")
    return {
        "exercise_id": row.exercise_id,
        "canonical_title": row.canonical_title,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@app.delete("/api/exercises/canonical/{exercise_id}")
def delete_exercise_canonical(exercise_id: str, db: Session = Depends(get_db)):
    exercise_id_stripped = exercise_id.strip()
    row = db.query(ExerciseCanonical).filter(ExerciseCanonical.exercise_id == exercise_id_stripped).first()
    if not row:
        raise HTTPException(status_code=404, detail="Exercise canonical entry not found.")

    db.delete(row)
    db.commit()
    return {"deleted": True}


@app.get("/api/exercises/conflicts")
def get_exercise_conflicts(db: Session = Depends(get_db)):
    rows = (
        db.query(ExerciseConflict)
        .filter(ExerciseConflict.resolved == False)
        .order_by(ExerciseConflict.detected_at.desc())
        .all()
    )
    return [
        {
            "exercise_id": r.exercise_id,
            "hevy_title": r.hevy_title,
            "stored_title": r.stored_title,
            "detected_at": r.detected_at,
        }
        for r in rows
    ]


@app.post("/api/exercises/conflicts/{exercise_id}/resolve")
def resolve_exercise_conflict(
    exercise_id: str,
    data: ExerciseConflictResolveInput,
    db: Session = Depends(get_db),
):
    exercise_id = exercise_id.strip()
    conflict = db.query(ExerciseConflict).filter(ExerciseConflict.exercise_id == exercise_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict not found.")

    canonical_title = data.canonical_title.strip()
    if not canonical_title:
        raise HTTPException(status_code=422, detail="canonical_title must not be empty.")

    previous_row = db.query(ExerciseCanonical).filter(ExerciseCanonical.exercise_id == exercise_id).first()
    previous_canonical_title = previous_row.canonical_title if previous_row else None

    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    from datetime import datetime as _dt
    stmt = sqlite_insert(ExerciseCanonical).values(
        exercise_id=exercise_id,
        canonical_title=canonical_title,
        created_at=_dt.utcnow(),
        updated_at=_dt.utcnow(),
    ).on_conflict_do_update(
        index_elements=["exercise_id"],
        set_={"canonical_title": canonical_title, "updated_at": _dt.utcnow()},
    )
    db.execute(stmt)

    _sync_mapping_to_canonical_title(
        db=db,
        exercise_id=exercise_id,
        canonical_title=canonical_title,
        old_canonical_title=previous_canonical_title,
    )

    conflict.resolved = True
    conflict.resolved_at = _dt.utcnow()
    db.commit()
    return {"resolved": True, "canonical_title": canonical_title}


@app.post("/api/exercises/conflicts/{exercise_id}/dismiss")
def dismiss_exercise_conflict(exercise_id: str, db: Session = Depends(get_db)):
    from datetime import datetime as _dt
    exercise_id = exercise_id.strip()
    conflict = db.query(ExerciseConflict).filter(ExerciseConflict.exercise_id == exercise_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict not found.")

    conflict.resolved = True
    conflict.resolved_at = _dt.utcnow()
    db.commit()
    return {"dismissed": True}


# ── Movement analytics ────────────────────────────────────────────────────────

@app.get("/api/movements/search")
def search_movements(q: str = "", db: Session = Depends(get_db)):
    """Return up to 20 exercise-title matches for autocomplete.

    Back-compat: keeps `results` as a title-only string list used by existing UI.
    Also returns `items` with `{exercise_id, title}` for callers that need IDs.
    """
    q_stripped = q.strip()
    if len(q_stripped) < 2:
        return {"results": [], "items": []}

    latest_by_exercise_subquery = (
        db.query(
            WorkoutLog.exercise_id.label("exercise_id"),
            func.max(WorkoutLog.id).label("latest_log_id"),
        )
        .filter(WorkoutLog.exercise_id.isnot(None))
        .group_by(WorkoutLog.exercise_id)
        .subquery()
    )

    latest_log = aliased(WorkoutLog)
    display_title_expr = func.coalesce(
        ExerciseCanonical.canonical_title,
        ExerciseMapping.exercise_title,
        latest_log.exercise_title,
    )

    rows = (
        db.query(
            latest_log.exercise_id.label("exercise_id"),
            display_title_expr.label("title"),
        )
        .join(
            latest_by_exercise_subquery,
            latest_log.id == latest_by_exercise_subquery.c.latest_log_id,
        )
        .outerjoin(
            ExerciseCanonical,
            ExerciseCanonical.exercise_id == latest_log.exercise_id,
        )
        .outerjoin(
            ExerciseMapping,
            ExerciseMapping.exercise_title == func.coalesce(
                ExerciseCanonical.canonical_title,
                latest_log.exercise_title,
            ),
        )
        .filter(display_title_expr.ilike(f"%{q_stripped}%"))
        .order_by(func.lower(display_title_expr).asc())
        .limit(20)
        .all()
    )

    items = [
        {"exercise_id": row.exercise_id, "title": row.title}
        for row in rows
        if row.exercise_id and row.title
    ]
    return {
        "results": [item["title"] for item in items],
        "items": items,
    }


def _movements_window_start(window: str):
    days_by_window = {
        "8w": 56,
        "6m": 180,
        "1y": 365,
    }
    if window == "all":
        return None
    days = days_by_window.get(window)
    if days is None:
        raise HTTPException(status_code=400, detail="window must be one of: 8w, 6m, 1y, all.")
    return date_type.today() - timedelta(days=days)


@app.get("/api/movements/session-trend")
def movements_session_trend(
    exercise_id: str = "",
    exercise: str = "",
    window: str = "6m",
    db: Session = Depends(get_db),
):
    """Return per-session top-set, avg-weight, and best e1RM for a movement (verified sessions only)."""
    exercise_id_stripped = exercise_id.strip()
    exercise_stripped = exercise.strip()
    if not exercise_id_stripped and not exercise_stripped:
        raise HTTPException(status_code=400, detail="exercise_id or exercise parameter is required.")
    window_stripped = window.strip().lower()
    range_start = _movements_window_start(window_stripped)

    display_title_expr = func.coalesce(
        ExerciseCanonical.canonical_title,
        ExerciseMapping.exercise_title,
        WorkoutLog.exercise_title,
    )

    query = (
        db.query(
            WorkoutLog,
            WorkoutSession,
            display_title_expr.label("display_title"),
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .outerjoin(ExerciseCanonical, ExerciseCanonical.exercise_id == WorkoutLog.exercise_id)
        .outerjoin(
            ExerciseMapping,
            ExerciseMapping.exercise_title == func.coalesce(
                ExerciseCanonical.canonical_title,
                WorkoutLog.exercise_title,
            ),
        )
        .filter(
            WorkoutSession.verification_status == "verified",
        )
        .order_by(WorkoutSession.workout_date.asc(), WorkoutSession.hevy_workout_id.asc(), WorkoutLog.set_number.asc())
    )
    if exercise_id_stripped:
        query = query.filter(WorkoutLog.exercise_id.collate("NOCASE") == exercise_id_stripped)
    else:
        query = query.filter(func.lower(display_title_expr) == exercise_stripped.lower())
    if range_start is not None:
        query = query.filter(WorkoutSession.workout_date >= range_start)

    rows = query.all()

    from collections import defaultdict
    session_sets = defaultdict(list)
    session_dates = {}
    movement_title = None
    for log_row, session_row, display_title in rows:
        sid = session_row.hevy_workout_id
        session_sets[sid].append(log_row)
        session_dates[sid] = session_row.workout_date
        if movement_title is None and display_title:
            movement_title = display_title

    result = []
    for sid in sorted(session_sets.keys(), key=lambda s: (session_dates[s], s)):
        set_rows = session_sets[sid]
        weights = [float(r.weight_lbs) for r in set_rows if r.weight_lbs is not None]
        top_set = round(max(weights), 1) if weights else None
        avg_weight = round(sum(weights) / len(weights), 1) if weights else None

        result.append({
            "session_date": str(session_dates[sid]),
            "exercise_id": exercise_id_stripped or set_rows[0].exercise_id,
            "movement_title": movement_title or set_rows[0].exercise_title,
            "top_set": top_set,
            "avg_weight": avg_weight,
            "e1rm": exercise_metrics.best_session_e1rm(set_rows),
        })

    return result


@app.get("/api/movements/volume-trend")
def movements_volume_trend(
    exercise_id: str = "",
    exercise: str = "",
    window: str = "6m",
    db: Session = Depends(get_db),
):
    """Return per-week volume for a movement grouped by Monday-start ISO week (verified sessions only)."""
    exercise_id_stripped = exercise_id.strip()
    exercise_stripped = exercise.strip()
    if not exercise_id_stripped and not exercise_stripped:
        raise HTTPException(status_code=400, detail="exercise_id or exercise parameter is required.")
    window_stripped = window.strip().lower()
    range_start = _movements_window_start(window_stripped)

    display_title_expr = func.coalesce(
        ExerciseCanonical.canonical_title,
        ExerciseMapping.exercise_title,
        WorkoutLog.exercise_title,
    )

    query = (
        db.query(
            WorkoutLog,
            WorkoutSession,
            display_title_expr.label("display_title"),
        )
        .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
        .outerjoin(ExerciseCanonical, ExerciseCanonical.exercise_id == WorkoutLog.exercise_id)
        .outerjoin(
            ExerciseMapping,
            ExerciseMapping.exercise_title == func.coalesce(
                ExerciseCanonical.canonical_title,
                WorkoutLog.exercise_title,
            ),
        )
        .filter(
            WorkoutSession.verification_status == "verified",
        )
        .order_by(WorkoutSession.workout_date.asc(), WorkoutLog.set_number.asc())
    )
    if exercise_id_stripped:
        query = query.filter(WorkoutLog.exercise_id.collate("NOCASE") == exercise_id_stripped)
    else:
        query = query.filter(func.lower(display_title_expr) == exercise_stripped.lower())
    if range_start is not None:
        query = query.filter(WorkoutSession.workout_date >= range_start)

    rows = query.all()

    from collections import defaultdict
    weekly_volume = defaultdict(float)
    movement_title = None
    for log_row, session_row, display_title in rows:
        ws = session_row.workout_date - timedelta(days=session_row.workout_date.weekday())
        weekly_volume[ws] += float(log_row.weight_lbs or 0) * int(log_row.reps or 0)
        if movement_title is None and display_title:
            movement_title = display_title

    result = [
        {
            "week_start": str(ws),
            "exercise_id": exercise_id_stripped,
            "movement_title": movement_title,
            "weekly_volume": round(weekly_volume[ws], 1),
        }
        for ws in sorted(weekly_volume.keys())
    ]

    return result


# --- Static files (mounted AFTER all API routes) ---
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
if os.path.isdir(RESOURCES_DIR):
    app.mount("/resources", StaticFiles(directory=RESOURCES_DIR), name="resources")


# Mounted pages retain their own sqlite3 services and tables.
from rackbook.main import app as training_app
app.mount("/training", training_app)
