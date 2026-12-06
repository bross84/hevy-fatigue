"""Tests for GET /hevy/workouts and the /recent page route. The Hevy client is mocked: no network."""
import os
import shutil
import sys
import tempfile
import unittest
import warnings
from unittest import mock

import httpx
from cryptography.fernet import InvalidToken

warnings.filterwarnings("ignore", category=ResourceWarning)

_IMPORT_DIR = tempfile.mkdtemp()
os.environ.setdefault("RACKBOOK_DB_PATH", os.path.join(_IMPORT_DIR, "import.db"))

from fastapi.testclient import TestClient  # noqa: E402

from rackbook import main  # noqa: E402

RAW_PAGE = {
    "page": 1,
    "page_count": 3,
    "workouts": [
        {
            "id": "w1",
            "title": "Day 1",
            "start_time": "2026-09-30T17:00:00+00:00",
            "end_time": "2026-09-30T17:58:00+00:00",
            "exercises": [
                {
                    "index": 0,
                    "title": "Squat (Barbell)",
                    "exercise_template_id": "tpl-squat",
                    "sets": [{"index": 0, "type": "normal", "weight_kg": 120, "reps": 5, "rpe": 6}],
                }
            ],
        }
    ],
}


def _status_error(code):
    request = httpx.Request("GET", "https://api.hevyapp.com/v1/workouts")
    return httpx.HTTPStatusError("boom", request=request, response=httpx.Response(code, request=request))


class WorkoutsRouteCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["RACKBOOK_DB_PATH"] = os.path.join(self.tmp, "test.db")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

        patcher = mock.patch("rackbook.main.hevy_client.HevyClient")
        self.hevy_cls = patcher.start()
        self.addCleanup(patcher.stop)
        self.hevy = self.hevy_cls.return_value
        self.hevy.list_workouts.return_value = RAW_PAGE
        env = mock.patch.dict(os.environ, {"HEVY_WRITES_ENABLED": "1"})  # mocked client only
        env.start()
        self.addCleanup(env.stop)

    def backup(self, minutes=0):
        """One pass of the Hevy backup worker against the mocked client, as if `minutes` had passed."""
        from datetime import datetime, timedelta, timezone
        from rackbook import hevy_backup
        return hevy_backup.run_once(lambda: self.hevy, now=datetime.now(timezone.utc) + timedelta(minutes=minutes))


class TestListHevyWorkouts(WorkoutsRouteCase):

    def test_returns_summarised_page(self):
        r = self.client.get("/hevy/workouts")
        self.assertEqual(200, r.status_code, r.text)
        body = r.json()
        self.assertEqual((1, 3), (body["page"], body["page_count"]))
        w = body["workouts"][0]
        self.assertEqual(("w1", "Day 1", 58, 1), (w["id"], w["title"], w["duration_minutes"], w["working_sets"]))
        s = w["exercises"][0]["sets"][0]
        self.assertEqual((120.0, 264.6, 5, 6.0), (s["weight_kg"], s["weight_lb"], s["reps"], s["rpe"]))

    def _record(self, reps, rpe, workout_id="w1", set_type="normal", target_rpe=None):
        from rackbook import set_log
        set_log.record([{
            "hevy_workout_id": workout_id, "workout_title": "Day 1", "workout_start": "2026-09-30T17:00:00+00:00",
            "workout_end": None, "exercise_template_id": "tpl-squat", "exercise_title": "Squat (Barbell)",
            "set_number": 1, "set_type": set_type, "weight_kg": 120, "reps": reps, "rpe": rpe, "is_ts": 0,
            "target_rpe": target_rpe}])

    def test_recent_returns_prescription_alongside_actual_without_changing_hevy_rpe(self):
        self._record(5, 6, target_rpe=7)
        s = self.client.get('/hevy/workouts').json()['workouts'][0]['exercises'][0]['sets'][0]
        self.assertEqual((s['target_rpe'], s['rpe']), (7, 6))

    def test_rpe_hevy_dropped_comes_back_from_the_local_record(self):
        page = {**RAW_PAGE, "workouts": [{**RAW_PAGE["workouts"][0], "exercises": [
            {**RAW_PAGE["workouts"][0]["exercises"][0], "sets": [{"index": 0, "type": "normal", "weight_kg": 120, "reps": 5}]}]}]}
        self.hevy.list_workouts.return_value = page
        self._record(5, 5.5)
        s = self.client.get("/hevy/workouts").json()["workouts"][0]["exercises"][0]["sets"][0]
        self.assertEqual(5.5, s["rpe"])

    def test_local_rpe_is_not_used_when_the_sets_do_not_line_up(self):
        page = {**RAW_PAGE, "workouts": [{**RAW_PAGE["workouts"][0], "exercises": [
            {**RAW_PAGE["workouts"][0]["exercises"][0], "sets": [{"index": 0, "type": "normal", "weight_kg": 120, "reps": 5}]}]}]}
        self.hevy.list_workouts.return_value = page
        self._record(3, 5.5, target_rpe=7)
        s = self.client.get("/hevy/workouts").json()["workouts"][0]["exercises"][0]["sets"][0]
        self.assertIsNone(s["rpe"])
        self.assertIsNone(s['target_rpe'])

    def test_one_movement_that_does_not_line_up_does_not_hide_the_others(self):
        squat = RAW_PAGE["workouts"][0]["exercises"][0]
        bench = {**squat, "title": "Bench", "exercise_template_id": "tpl-bench",
                 "sets": [{"index": 0, "type": "normal", "weight_kg": 90, "reps": 5}]}
        squat = {**squat, "sets": [{"index": 0, "type": "normal", "weight_kg": 120, "reps": 5}]}
        self.hevy.list_workouts.return_value = {**RAW_PAGE, "workouts": [{**RAW_PAGE["workouts"][0], "exercises": [squat, bench]}]}
        self._record(3, 7)  # squat: reps differ from Hevy, so it must stay as Hevy has it
        from rackbook import set_log
        set_log.record([{
            "hevy_workout_id": "w1", "workout_title": "Day 1", "workout_start": "2026-09-30T17:00:00+00:00",
            "workout_end": None, "exercise_template_id": "tpl-bench", "exercise_title": "Bench",
            "set_number": 1, "set_type": "normal", "weight_kg": 90, "reps": 5, "rpe": 5, "is_ts": 0}])
        ex = self.client.get("/hevy/workouts").json()["workouts"][0]["exercises"]
        self.assertIsNone(ex[0]["sets"][0]["rpe"])
        self.assertEqual(5.0, ex[1]["sets"][0]["rpe"])

    def test_passes_paging_through_to_hevy(self):
        self.client.get("/hevy/workouts?page=2&page_size=5")
        self.hevy.list_workouts.assert_called_once_with(page=2, page_size=5)

    def test_page_size_over_hevy_maximum_is_rejected(self):
        self.assertEqual(422, self.client.get("/hevy/workouts?page_size=11").status_code)

    def test_page_zero_is_rejected(self):
        self.assertEqual(422, self.client.get("/hevy/workouts?page=0").status_code)

    def test_empty_account(self):
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": []}
        body = self.client.get("/hevy/workouts").json()
        self.assertEqual([], body["workouts"])

    def test_no_api_key_is_a_400_with_the_reason(self):
        self.hevy_cls.side_effect = ValueError("No Hevy API key configured.")
        r = self.client.get("/hevy/workouts")
        self.assertEqual(400, r.status_code)
        self.assertIn("No Hevy API key", r.json()["detail"])

    def test_undecryptable_stored_key_is_a_400(self):
        self.hevy_cls.side_effect = InvalidToken()
        r = self.client.get("/hevy/workouts")
        self.assertEqual(400, r.status_code)
        self.assertEqual(main.UNREADABLE_KEY_MESSAGE, r.json()["detail"])

    def test_hevy_rejecting_the_key_is_a_502_that_mentions_the_key(self):
        self.hevy.list_workouts.side_effect = _status_error(401)
        r = self.client.get("/hevy/workouts")
        self.assertEqual(502, r.status_code)
        self.assertIn("rejected the API key", r.json()["detail"])

    def test_other_hevy_errors_are_a_502_with_the_status(self):
        self.hevy.list_workouts.side_effect = _status_error(500)
        r = self.client.get("/hevy/workouts")
        self.assertEqual(502, r.status_code)
        self.assertIn("500", r.json()["detail"])

    def test_network_failure_is_a_502(self):
        self.hevy.list_workouts.side_effect = httpx.ConnectError("down")
        r = self.client.get("/hevy/workouts")
        self.assertEqual(502, r.status_code)
        self.assertIn("reach Hevy", r.json()["detail"])


class TestRecentPage(WorkoutsRouteCase):

    def test_recent_now_opens_the_dashboards_workouts_tab(self):
        # #198: Recent merged into the dashboard's Session Log; old links and shortcuts land there.
        r = self.client.get("/recent", follow_redirects=False)
        self.assertIn(r.status_code, (302, 307))
        self.assertEqual("/#workouts", r.headers["location"])
        self.assertEqual("no-cache", r.headers["cache-control"])


ENTRY = {
    "title": "BS-Bridge 1.3.3",
    "start_time": "2026-10-09T17:00:00Z",
    "end_time": "2026-10-09T18:00:00Z",
    "exercises": [
        {
            "exercise_template_id": "tpl-squat",
            "title": "Squat, Low Bar w/ Belt",
            "sets": [
                {"type": "warmup", "weight_kg": 50, "reps": 5},
                {"type": "normal", "weight_kg": 120, "reps": 5, "rpe": 6},
                {"type": "normal", "weight_kg": 127.5, "reps": 8, "rpe": 5},
            ],
        }
    ],
}


class TestCreateHevyWorkout(WorkoutsRouteCase):
    """Saving is local first (ADR 0003): the save never calls Hevy; the backup worker sends the copy afterwards."""

    def setUp(self):
        super().setUp()
        self.hevy.create_workout.return_value = {"id": "new-1"}

    def _post(self, **overrides):
        return self.client.post("/hevy/workouts", json={**ENTRY, **overrides})

    def _save_and_back_up(self, **overrides):
        r = self._post(**overrides)
        self.assertEqual(200, r.status_code, r.text)
        self.backup()
        return r

    def test_saves_without_calling_hevy_and_returns_the_record_key(self):
        r = self._post()
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual("complete", r.json()["state"])
        self.assertEqual("queued", r.json()["backup_state"])
        self.assertEqual(r.json()["record_key"], r.json()["client_workout_id"])
        self.hevy.create_workout.assert_not_called()

    def test_the_worker_links_the_hevy_copy_afterwards(self):
        r = self._post()
        self.backup()
        status = self.client.get(f"/workout-saves/{r.json()['client_workout_id']}").json()
        self.assertEqual("backed_up", status["backup_state"])
        self.assertEqual("new-1", status["hevy_workout_id"])

    def test_sends_hevys_body_with_kg_and_wrapped_in_workout(self):
        self._save_and_back_up()
        (body,), _ = self.hevy.create_workout.call_args
        w = body["workout"]
        self.assertEqual("BS-Bridge 1.3.3", w["title"])
        sets = w["exercises"][0]["sets"]
        self.assertEqual([50.0, 120.0, 127.5], [s["weight_kg"] for s in sets])
        self.assertEqual("tpl-squat", w["exercises"][0]["exercise_template_id"])

    def test_unstorable_rpe_is_left_blank(self):
        r = self._save_and_back_up()
        self.assertEqual("complete", r.json()["state"])
        (body,), _ = self.hevy.create_workout.call_args
        self.assertIsNone(body["workout"]["exercises"][0]["sets"][2]["rpe"])

    def test_rounds_upload_in_pounds_and_preserves_exact_local_weights(self):
        factor=2.20462262185
        weights=[132.34/factor,132.51/factor]
        self._save_and_back_up(weight_unit='lb',exercises=[{'exercise_template_id':'t','sets':[{'weight_kg':kg,'reps':5} for kg in weights]}])
        body=self.hevy.create_workout.call_args.args[0]
        sent=body['workout']['exercises'][0]['sets']
        self.assertAlmostEqual(132,sent[0]['weight_kg']*factor)
        self.assertAlmostEqual(133,sent[1]['weight_kg']*factor)
        with main.get_db() as conn:
            stored=conn.execute('SELECT weight_kg FROM logged_sets ORDER BY set_number').fetchall()
        self.assertEqual(weights,[row['weight_kg'] for row in stored])

    def test_unstorable_rpe_adds_no_note(self):
        self._save_and_back_up()
        (body,), _ = self.hevy.create_workout.call_args
        self.assertNotIn("notes", body["workout"]["exercises"][0])

    def test_mixed_unit_exercises_preserve_exact_local_weights(self):
        factor = 2.20462262185
        self._save_and_back_up(weight_unit='lb', exercises=[
            {'exercise_template_id': 'curl', 'weight_unit': 'lb', 'sets': [{'weight_kg': 22.5/factor, 'reps': 10}]},
            {'exercise_template_id': 'squat', 'weight_unit': 'kg', 'sets': [{'weight_kg': 62.5, 'reps': 5}]}])
        sent = self.hevy.create_workout.call_args.args[0]['workout']['exercises']
        self.assertAlmostEqual(sent[0]['sets'][0]['weight_kg']*factor, 23)
        self.assertEqual(sent[1]['sets'][0]['weight_kg'], 62.5)
        with main.get_db() as conn:
            stored = {r['exercise_template_id']: r['weight_kg'] for r in conn.execute('SELECT exercise_template_id,weight_kg FROM logged_sets')}
        self.assertEqual(stored, dict(curl=22.5/factor, squat=62.5))

    def test_rpe_outside_0_to_10_is_422(self):
        entry = {**ENTRY, "exercises": [{"exercise_template_id": "t", "sets": [{"reps": 5, "rpe": 11}]}]}
        self.assertEqual(422, self.client.post("/hevy/workouts", json=entry).status_code)

    def test_invalid_workout_is_422_and_nothing_is_sent(self):
        for bad in ({"exercises": []}, {"title": " "}, {"end_time": "2026-10-09T16:00:00Z"}):
            r = self._post(**bad)
            self.assertEqual(422, r.status_code, bad)
        self.backup()
        self.hevy.create_workout.assert_not_called()

    def test_unknown_set_type_is_rejected(self):
        entry = {**ENTRY, "exercises": [{"exercise_template_id": "t", "sets": [{"type": "amrap", "reps": 5}]}]}
        self.assertEqual(422, self.client.post("/hevy/workouts", json=entry).status_code)

    def test_no_api_key_still_saves_and_waits_for_a_key(self):
        self.hevy_cls.side_effect = ValueError("No Hevy API key configured.")
        r = self._post()
        self.assertEqual(200, r.status_code, r.text)
        from datetime import datetime, timezone
        from rackbook import hevy_backup
        def no_key():
            raise ValueError("No Hevy API key configured.")
        hevy_backup.run_once(no_key, now=datetime.now(timezone.utc))
        status = self.client.get(f"/workout-saves/{r.json()['client_workout_id']}").json()
        self.assertEqual("queued", status["backup_state"])
        self.assertIn("key", status["backup_error"].lower())

    def test_hevy_validation_error_marks_the_backup_rejected_with_hevys_reason(self):
        request = httpx.Request("POST", "https://api.hevyapp.com/v1/workouts")
        response = httpx.Response(400, request=request, json={"error": "Invalid exercise_template_id"})
        self.hevy.create_workout.side_effect = httpx.HTTPStatusError("bad", request=request, response=response)
        r = self._post()
        self.assertEqual(200, r.status_code)
        self.backup()
        status = self.client.get(f"/workout-saves/{r.json()['client_workout_id']}").json()
        self.assertEqual("rejected", status["backup_state"])
        self.assertIn("Invalid exercise_template_id", status["backup_error"])
        self.assertEqual(1, self.hevy.create_workout.call_count)

    def test_hevy_unreachable_keeps_the_save_and_tries_again_later(self):
        self.hevy.create_workout.side_effect = httpx.ConnectError("down")
        r = self._post()
        self.assertEqual(200, r.status_code)
        self.backup()
        status = self.client.get(f"/workout-saves/{r.json()['client_workout_id']}").json()
        self.assertEqual("complete", status["state"])
        self.assertEqual("queued", status["backup_state"])
        self.hevy.create_workout.side_effect = None
        self.backup(minutes=2)
        status = self.client.get(f"/workout-saves/{r.json()['client_workout_id']}").json()
        self.assertEqual("backed_up", status["backup_state"])


class TestLogPage(WorkoutsRouteCase):

    def test_log_page_is_served(self):
        r = self.client.get("/log")
        self.assertEqual(200, r.status_code)
        self.assertIn("Log Workout", r.text)


if __name__ == "__main__":
    unittest.main()
