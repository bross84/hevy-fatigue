"""Soreness stays local; all Hevy calls are mocked."""
import gc
import os
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from rackbook import main
from rackbook.database import get_db


class SorenessCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.tmp.name, "test.db")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(gc.collect)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.entry = dict(title="Test", start_time="2026-10-18T10:00:00Z",
                          end_time="2026-10-18T11:00:00Z", exercises=[dict(exercise_template_id="mock-squat", sets=[dict(type="normal", weight_kg=100, reps=5, rpe=7)])],
                          soreness=dict(squat=dict(level=0), bench_press=dict(level=2), deadlift=dict(pain=True)))

    def test_saved_locally_not_sent_to_hevy(self):
        with patch("rackbook.hevy_client.HevyClient") as remote:
            remote.return_value.create_workout.return_value={"id":"mock-workout"}
            response = self.client.post("/hevy/workouts", json=self.entry)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("soreness", main.build_hevy_workout(self.entry)["workout"])
        with closing(get_db()) as conn:
            row = conn.execute("SELECT * FROM session_soreness").fetchone()
        self.assertEqual((row["squat"], row["bench_press"], row["deadlift"]), (0, 2, None))
        self.assertEqual((row["squat_pain"], row["bench_press_pain"], row["deadlift_pain"]), (0, 0, 1))

    def test_invalid_rating_rejected_before_hevy(self):
        self.entry["soreness"]["squat"] = dict(level=4)
        with patch("rackbook.main._call_hevy") as hevy:
            self.assertEqual(self.client.post("/hevy/workouts", json=self.entry).status_code, 422)
        hevy.assert_not_called()

    def test_missing_ratings_are_not_no_soreness(self):
        self.entry["soreness"] = {}
        with patch("rackbook.hevy_client.HevyClient") as remote:
            remote.return_value.create_workout.return_value={"id":"mock-workout"}
            self.assertEqual(self.client.post("/hevy/workouts", json=self.entry).status_code, 200)
        with closing(get_db()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM session_soreness").fetchone()[0], 0)

    def test_local_failure_saves_nothing_and_the_same_save_is_safe_to_retry(self):
        # Soreness is one of the required local records (ADR 0003): if it cannot be written, nothing is saved.
        self.entry["client_workout_id"] = "33333333-3333-4333-8333-333333333333"
        with patch("rackbook.hevy_client.HevyClient") as remote, patch("rackbook.main.soreness.record", side_effect=RuntimeError("disk")), self.assertLogs("rackbook.workout_saves", level="ERROR"):
            response = self.client.post("/hevy/workouts", json=self.entry)
            remote.return_value.create_workout.assert_not_called()
        self.assertEqual(response.status_code, 500)
        with closing(get_db()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM logged_sets").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM session_soreness").fetchone()[0], 0)
        self.assertEqual(self.client.post("/hevy/workouts", json=self.entry).status_code, 200)
        with closing(get_db()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM session_soreness").fetchone()[0], 1)

    def test_soreness_is_kept_even_when_hevy_fails(self):
        # Local first: Hevy is only the backup, so a Hevy failure no longer stops the ratings being recorded.
        with patch.dict(os.environ, {"HEVY_WRITES_ENABLED": "1"}), patch("rackbook.hevy_client.HevyClient") as remote:  # mocked client only
            remote.return_value.create_workout.side_effect=RuntimeError("mock failure")
            self.assertEqual(self.client.post("/hevy/workouts", json=self.entry).status_code, 200)
            from datetime import datetime, timezone
            from rackbook import hevy_backup
            hevy_backup.run_once(lambda: remote.return_value, now=datetime.now(timezone.utc))
        with closing(get_db()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM session_soreness").fetchone()[0], 1)

    def test_all_levels_and_strict_validation(self):
        for value in (0, 1, 2, 3):
            self.assertEqual(main.PatternSoreness(level=value).level, value)
        from pydantic import ValidationError
        for value in (-1, 4, 1.5, True, "1"):
            with self.assertRaises(ValidationError):
                main.PatternSoreness(level=value)

    def test_repeated_local_record_preserves_observation(self):
        main.soreness.record("mock-workout", self.entry["start_time"], self.entry["soreness"])
        main.soreness.record("mock-workout", self.entry["start_time"], dict(squat=dict(level=3)))
        with closing(get_db()) as conn:
            rows = conn.execute("SELECT * FROM session_soreness").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["squat"], 0)

    def test_edit_preserves_other_patterns_and_never_calls_hevy(self):
        main.soreness.record("mock-workout", self.entry["start_time"], self.entry["soreness"])
        with patch("rackbook.main._call_hevy") as hevy:
            response = self.client.patch("/workout-soreness/mock-workout", json={"deadlift": {"level": 1, "pain": False}})
            self.assertEqual(response.status_code, 200)
            ratings = self.client.get("/workout-soreness/mock-workout").json()
        hevy.assert_not_called()
        self.assertEqual(ratings["squat"]["level"], 0)
        self.assertEqual(ratings["bench_press"], {"level": 2, "pain": False})
        self.assertEqual(ratings["deadlift"], {"level": 1, "pain": False})
        self.client.patch("/workout-soreness/mock-workout", json={"deadlift": None})
        self.assertEqual(self.client.get("/workout-soreness/mock-workout").json()["deadlift"], {"level": None, "pain": False})

    def test_add_forgotten_rating_to_unrated_saved_workout(self):
        self.entry["soreness"] = None
        key = self.client.post("/hevy/workouts", json=self.entry).json()["record_key"]
        with closing(get_db()) as conn:
            before = [dict(row) for row in conn.execute("SELECT * FROM logged_sets")]
        with patch("rackbook.main._call_hevy") as hevy:
            response = self.client.patch(f"/workout-soreness/{key}", json={"deadlift": {"level": 0}})
        hevy.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deadlift"]["level"], 0)
        self.assertIsNone(response.json()["squat"]["level"])
        with closing(get_db()) as conn:
            self.assertEqual([dict(row) for row in conn.execute("SELECT * FROM logged_sets")], before)
            self.assertEqual(conn.execute("SELECT workout_start FROM session_soreness").fetchone()[0], self.entry["start_time"])

    def test_edit_rejects_unknown_workout_and_invalid_rating(self):
        with patch("rackbook.main._call_hevy") as hevy:
            self.assertEqual(self.client.get("/workout-soreness/missing").status_code, 404)
            self.assertEqual(self.client.patch("/workout-soreness/missing", json={"squat": {"level": 1}}).status_code, 404)
            self.assertEqual(self.client.patch("/workout-soreness/missing", json={"squat": {"level": 4}}).status_code, 422)
        hevy.assert_not_called()

    def test_pattern_titles_match_fatigue_mapping(self):
        patterns = self.client.get("/soreness/patterns").json()
        self.assertEqual(patterns[main.progress.LIFT_TITLES["deadlift"]], "deadlift")
        self.assertEqual(patterns[main.progress.LIFT_TITLES["press"]], "bench_press")

    def test_recent_exposes_editor_only_for_locally_recorded_workouts(self):
        main.soreness.record("mock-workout", self.entry["start_time"], self.entry["soreness"])
        from rackbook.tests import local_history
        host = local_history.register(self)
        host.items = [{"id": "mock-workout", "title": "Local", "start_time": "2026-10-02T10:00:00Z", "exercises": []},
                      {"id": "older-hevy-only", "title": "Older", "start_time": "2026-09-01T10:00:00Z", "exercises": []}]
        response = self.client.get("/hevy/workouts")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([w["soreness_editable"] for w in response.json()["workouts"]], [True, False])


class PatchKeepsUnsentFields(unittest.TestCase):
    def test_level_only_patch_keeps_pain_and_pain_only_patch_keeps_level(self):
        from rackbook import soreness
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(tmp, "t.db")}):
            from rackbook.database import init_db
            init_db()
            soreness.record("w1", "2026-10-18T10:00:00Z", {"squat": {"level": 2, "pain": True}})
            self.assertEqual({"level": 3, "pain": True}, soreness.update("w1", {"squat": {"level": 3}})["squat"])
            self.assertEqual({"level": 3, "pain": False}, soreness.update("w1", {"squat": {"pain": False}})["squat"])
            self.assertEqual({"level": None, "pain": False}, soreness.update("w1", {"squat": None})["squat"])
            gc.collect()
