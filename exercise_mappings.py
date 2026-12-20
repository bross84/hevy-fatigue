"""Saving a movement-pattern mapping and its canonical exercise name (#146).

Moved unchanged out of main.py. The PUT /api/exercises/mappings/{key} route turns a ServiceError
into the same HTTP error it raised before; nothing is committed when one is raised before the commit.
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from database import ExerciseCanonical, ExerciseMapping, WorkoutLog
import muscle_groups


class ServiceError(Exception):
    """A request the service refuses, with the HTTP status and detail the route returns."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def update(db: Session, mapping_key: str, data) -> dict:
    """Apply a MappingUpdate to the mapping found by mapping ID or exercise ID, then commit."""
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
            raise ServiceError(status_code=404, detail=f"Exercise mapping #{key} not found.")
    else:
        resolved_exercise_id = key
        mapping = _resolve_mapping_from_exercise_id(resolved_exercise_id)

    if resolved_exercise_id and mapping is None:
        mapping = _resolve_mapping_from_exercise_id(resolved_exercise_id)

    if mapping is None:
        raise ServiceError(status_code=404, detail="Exercise mapping not found for that identifier.")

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
            raise ServiceError(
                status_code=422,
                detail="Pattern percentages must sum to 1.0 (±0.005) unless stress exclusion is enabled.",
            )
        pct_quad_dom = data.pct_quad_dom
        pct_posterior = data.pct_posterior
        pct_upper_push = data.pct_upper_push
        pct_upper_pull = data.pct_upper_pull
        pct_arms = data.pct_arms

    muscle_pcts = {g: getattr(data, muscle_groups.MUSCLE_COLUMNS[g]) for g in muscle_groups.MUSCLE_GROUPS}
    total_muscle_pct = sum(muscle_pcts.values())
    if data.is_conditioning:
        # Conditioning entries are excluded from both the pattern and the muscle split.
        muscle_pcts = {g: 0.0 for g in muscle_groups.MUSCLE_GROUPS}
    elif total_muscle_pct > 0.005:
        if abs(total_muscle_pct - 1.0) > 0.005:
            raise ServiceError(
                status_code=422,
                detail="Muscle percentages must sum to 1.0 (±0.005), or be left blank to use Hevy's stored muscles.",
            )
    else:
        muscle_pcts = {g: 0.0 for g in muscle_groups.MUSCLE_GROUPS}

    mapping.pct_quad_dom    = pct_quad_dom
    mapping.pct_posterior   = pct_posterior
    mapping.pct_upper_push  = pct_upper_push
    mapping.pct_upper_pull  = pct_upper_pull
    mapping.pct_arms        = pct_arms
    for g in muscle_groups.MUSCLE_GROUPS:
        setattr(mapping, muscle_groups.MUSCLE_COLUMNS[g], muscle_pcts[g])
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
            raise ServiceError(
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
            sync_to_canonical_title(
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
        raise ServiceError(status_code=500, detail="Mapping row not found after save.")

    response_pcts = muscle_groups.pcts_from_mapping(response_mapping)
    hevy_primary, hevy_others = muscle_groups.hevy_muscle_lookup_by_title(
        [response_mapping.exercise_title]
    ).get((response_mapping.exercise_title or "").lower(), (None, []))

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
        **{muscle_groups.MUSCLE_COLUMNS[g]: getattr(response_mapping, muscle_groups.MUSCLE_COLUMNS[g]) or 0.0
           for g in muscle_groups.MUSCLE_GROUPS},
        "muscle_split_status": muscle_groups.classify_split(response_pcts, hevy_primary, hevy_others),
        "is_conditioning": response_mapping.is_conditioning,
        "source": response_mapping.source,
        "is_reviewed": response_mapping.is_reviewed,
    }


def sync_to_canonical_title(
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
                **{muscle_groups.MUSCLE_COLUMNS[g]: getattr(source_mapping, muscle_groups.MUSCLE_COLUMNS[g]) or 0.0
                   for g in muscle_groups.MUSCLE_GROUPS},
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
            for g in muscle_groups.MUSCLE_GROUPS:
                column = muscle_groups.MUSCLE_COLUMNS[g]
                setattr(canonical_mapping, column, getattr(source_mapping, column) or 0.0)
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
