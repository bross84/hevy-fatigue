import logging
import os
import re

import httpx
from .database import get_db
from .local_exercises import mirror_hevy

_BASE_URL = "https://api.hevyapp.com/v1"
from credentials import get_api_key, save_api_key


class WorkoutNotSent(ValueError):
    """A local preflight check prevented any remote workout request."""


class CreatedWithoutId(ValueError):
    """Hevy accepted an exercise creation (2xx) but its reply held no readable ID."""


logger = logging.getLogger(__name__)
# A bare reply is trusted only when it looks like a Hevy ID, never a word such as "Created".
_BARE_ID = re.compile(r'^(?:\d{1,20}|[0-9A-Fa-f]{8}|[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})$')


def _usable_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).strip()
    return text or None


def _created_exercise_id(response) -> str:
    """Read the new template ID. The public schema documents {"id": 123}, but the live
    reply has differed, so the nested and bare forms Hevy uses elsewhere are accepted."""
    try:
        data = response.json()
    except ValueError:
        data = (response.text or '').strip().strip('"')
    if isinstance(data, dict):
        found = _usable_id(data.get('id'))
        for key in ('exercise_template', 'exercise_templates', 'exercise'):
            nested = data.get(key)
            if found is None and isinstance(nested, list) and len(nested) == 1:
                nested = nested[0]
            if found is None and isinstance(nested, dict):
                found = _usable_id(nested.get('id'))
        if found is not None:
            return found
        shape = 'object with keys ' + ','.join(sorted(map(str, data)))
    else:
        found = _usable_id(data)
        if found is not None and _BARE_ID.match(found):
            return found
        shape = type(data).__name__
    # Shape only: never the reply's values or any credential.
    logger.warning('Hevy accepted an exercise creation but the reply had no readable ID (%s).', shape)
    raise CreatedWithoutId('Hevy did not return an exercise ID; check the catalog before retrying.')


class HevyClient:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or get_api_key()

    def _headers(self) -> dict:
        if not self.api_key:
            raise ValueError("No Hevy API key configured.")
        return {"api-key": self.api_key}

    def get_exercise_template(self, template_id: str) -> dict:
        from urllib.parse import quote
        with httpx.Client(timeout=30) as client:
            response = client.get(f"{_BASE_URL}/exercise_templates/{quote(template_id, safe='')}", headers=self._headers())
            response.raise_for_status()
            return response.json()

    def list_exercise_templates(self) -> list[dict]:
        entries, page = [], 1
        with httpx.Client(timeout=30) as client:
            while True:
                response = client.get(f"{_BASE_URL}/exercise_templates", headers=self._headers(), params={"page": page, "pageSize": 100})
                response.raise_for_status()
                data = response.json()
                entries.extend(data.get("exercise_templates", []))
                if page >= data.get("page_count", 1):
                    return entries
                page += 1

    def create_exercise_template(self, exercise: dict) -> str:
        if os.environ.get('HEVY_WRITES_ENABLED', '0') != '1' or os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') == '1':
            raise WorkoutNotSent('Hevy writes are disabled.')
        if not self.api_key:
            raise WorkoutNotSent('Configure the Hevy credential in Settings before creating an exercise.')
        with httpx.Client(timeout=30) as client:
            response = client.post(f"{_BASE_URL}/exercise_templates", headers=self._headers(), json={"exercise": exercise})
            response.raise_for_status()
            return _created_exercise_id(response)

    def sync_exercise_cache(self) -> int:
        """Fetch all exercise templates from Hevy into hevy_exercise_cache and the local catalog."""
        exercises: list[dict] = []
        page = 1
        with httpx.Client(timeout=30) as client:
            while True:
                resp = client.get(
                    f"{_BASE_URL}/exercise_templates",
                    headers=self._headers(),
                    params={"page": page, "pageSize": 100},
                )
                resp.raise_for_status()
                data = resp.json()
                exercises.extend(data.get("exercise_templates", []))
                if page >= data.get("page_count", 1):
                    break
                page += 1

        with get_db() as conn:
            # An exercise made here is filed under its local ID, so its Hevy copy must not show up a second
            # time in the picker. It stays linked in the local catalog (mirror_hevy never renames it).
            made_here = {r[0] for r in conn.execute(
                "SELECT l.hevy_id FROM exercise_creations c JOIN local_exercises l ON l.id = c.id "
                "WHERE c.local_keyed=1 AND l.hevy_id IS NOT NULL")}
            conn.executemany(
                """
                INSERT INTO hevy_exercise_cache (id, title, primary_muscle)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    primary_muscle = excluded.primary_muscle,
                    cached_at = CURRENT_TIMESTAMP
                """,
                [
                    (e["id"], e["title"], e.get("primary_muscle_group"))
                    for e in exercises if str(e["id"]) not in made_here
                ],
            )
            # Keep the app's own full copy of the catalog (local IDs, Hevy ID as a link).
            mirror_hevy(conn, exercises)

        return len(exercises)

    def list_workouts(self, page: int = 1, page_size: int = 10) -> dict:
        """Fetch one page of the account's workouts. Raises on HTTP or network errors."""
        with httpx.Client(timeout=30) as client:
            resp = client.get(
                f"{_BASE_URL}/workouts",
                headers=self._headers(),
                params={"page": page, "pageSize": page_size},
            )
            resp.raise_for_status()
            return resp.json()

    def list_body_measurements(self, page: int = 1, page_size: int = 10) -> dict:
        """Fetch one page of daily body measurements, newest first. Raises on HTTP or network errors."""
        with httpx.Client(timeout=30) as client:
            resp = client.get(
                f"{_BASE_URL}/body_measurements",
                headers=self._headers(),
                params={"page": page, "pageSize": page_size},
            )
            resp.raise_for_status()
            return resp.json()

    def exercise_history(self,exercise_template_id: str) -> list[dict]:
        """Every logged set for one exercise across all sessions, newest first. Raises on HTTP or network errors."""
        with httpx.Client(timeout=30) as client:
            resp = client.get(
                f"{_BASE_URL}/exercise_history/{exercise_template_id}",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("exercise_history") or []

    def get_workout(self, workout_id: str) -> dict:
        """Read one saved workout by ID. Never modifies Hevy."""
        from urllib.parse import quote
        with httpx.Client(timeout=30) as client:
            resp = client.get(f"{_BASE_URL}/workouts/{quote(workout_id, safe='')}", headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            return data.get("workout", data)

    def create_workout(self, body: dict) -> dict:
        """Create a workout in Hevy and return it. Raises on HTTP or network errors.
        Hevy answers 201 with {"workout": [<workout>]} (a single-element list)."""
        if os.environ.get('HEVY_WRITES_ENABLED', '0') != '1' or os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') == '1':
            raise WorkoutNotSent('Hevy writes are disabled. Enable HEVY_WRITES_ENABLED only at controlled cutover.')
        if not self.api_key:
            raise WorkoutNotSent('Configure the Hevy credential in Settings before saving.')
        with httpx.Client(timeout=30) as client:
            resp = client.post(f"{_BASE_URL}/workouts", headers=self._headers(), json=body)
            resp.raise_for_status()
            created = resp.json().get("workout")
        if isinstance(created, list):
            created = created[0] if created else {}
        return created or {}

    def update_workout(self, workout_id: str, body: dict) -> dict:
        """Replace one workout in Hevy (PUT replaces the whole workout, so a retry is safe).
        Same write gate as create_workout."""
        from urllib.parse import quote
        if os.environ.get('HEVY_WRITES_ENABLED', '0') != '1' or os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') == '1':
            raise WorkoutNotSent('Hevy writes are disabled. Enable HEVY_WRITES_ENABLED only at controlled cutover.')
        if not self.api_key:
            raise WorkoutNotSent('Configure the Hevy credential in Settings before saving.')
        with httpx.Client(timeout=30) as client:
            resp = client.put(f"{_BASE_URL}/workouts/{quote(workout_id, safe='')}", headers=self._headers(), json=body)
            resp.raise_for_status()
            updated = resp.json().get("workout")
        if isinstance(updated, list):
            updated = updated[0] if updated else {}
        return updated or {}
