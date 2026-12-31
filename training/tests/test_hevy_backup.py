"""Hevy backup worker (ADR 0003): every outcome of a backup pass. Temporary SQLite and a mocked Hevy client only."""
import json
import os
import shutil
import tempfile
import unittest
import uuid
import warnings
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest import mock

import httpx

warnings.filterwarnings("ignore", category=ResourceWarning)

from fastapi.testclient import TestClient  # noqa: E402

from training import hevy_backup, app, workout_saves  # noqa: E402
from training.storage import get_db  # noqa: E402
from training.hevy_api import WorkoutNotSent  # noqa: E402

START = "2026-10-09T15:00:00Z"


def entry(**changes):
    body = {"title": "Squat day", "start_time": START, "end_time": "2026-10-09T16:00:00Z",
            "client_workout_id": str(uuid.uuid4()),
            "exercises": [{"exercise_template_id": "tpl-squat", "title": "Squat",
                           "sets": [{"type": "normal", "weight_kg": 100, "reps": 5, "rpe": 8}]}]}
    body.update(changes)
    return body


def status_error(code, message="nope"):
    request = httpx.Request("POST", "https://api.hevyapp.com/v1/workouts")
    return httpx.HTTPStatusError("boom", request=request, response=httpx.Response(code, request=request, json={"error": message}))


class BackupCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.tmp, "t.db"), "HEVY_WRITES_ENABLED": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.hevy = mock.Mock()
        self.hevy.create_workout.return_value = {"id": "hevy-1"}
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": []}

    def save(self, **changes):
        data = entry(**changes)
        r = self.client.post("/hevy/workouts", json=data)
        self.assertEqual(200, r.status_code, r.text)
        return data["client_workout_id"]

    def run_worker(self, minutes=0, factory=None):
        return hevy_backup.run_once(factory or (lambda: self.hevy), now=datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=1))

    def row(self, cid):
        return workout_saves.read(cid)

    def hevy_copy(self, cid, hevy_id="remote-9", **changes):
        """The workout as Hevy would list it: the frozen body this app would send, plus an id."""
        body = json.loads(self.row(cid)["hevy_payload"])["workout"]
        return {**body, "id": hevy_id, **changes}


class TestCreate(BackupCase):

    def test_a_queued_save_is_sent_once_and_linked(self):
        cid = self.save()
        self.assertEqual([(cid, "linked")], self.run_worker())
        row = self.row(cid)
        self.assertEqual(("backed_up", "hevy-1"), (row["backup_state"], row["hevy_workout_id"]))
        self.assertEqual([], self.run_worker(minutes=5))
        self.hevy.create_workout.assert_called_once()

    def test_sending_is_committed_before_hevy_is_called(self):
        cid = self.save()
        seen = []
        self.hevy.create_workout.side_effect = lambda body: seen.append(self.row(cid)["backup_state"]) or {"id": "hevy-1"}
        self.run_worker()
        self.assertEqual(["sending"], seen)

    def test_unreachable_hevy_requeues_with_a_backoff(self):
        cid = self.save()
        self.hevy.create_workout.side_effect = httpx.ConnectError("down")
        self.assertEqual("requeued", self.run_worker()[0][1])
        self.assertEqual("queued", self.row(cid)["backup_state"])
        self.assertEqual([], self.run_worker(minutes=0))                       # not due yet
        self.assertEqual("requeued", self.run_worker(minutes=2)[0][1])         # 1 minute later
        self.assertEqual(2, self.row(cid)["backup_attempts"])
        self.hevy.create_workout.side_effect = None
        self.assertEqual("linked", self.run_worker(minutes=30)[0][1])

    def test_a_write_that_was_never_sent_requeues(self):
        cid = self.save()
        self.hevy.create_workout.side_effect = WorkoutNotSent("Hevy writes are disabled")
        self.assertEqual("requeued", self.run_worker()[0][1])
        self.assertEqual("queued", self.row(cid)["backup_state"])

    def test_hevy_refusing_the_workout_is_rejected_with_its_reason_and_not_retried(self):
        cid = self.save()
        self.hevy.create_workout.side_effect = status_error(422, "Invalid exercise_template_id")
        self.assertEqual("rejected", self.run_worker()[0][1])
        row = self.row(cid)
        self.assertEqual("rejected", row["backup_state"])
        self.assertIn("Invalid exercise_template_id", row["backup_error"])
        self.assertEqual([], self.run_worker(minutes=500))
        self.assertEqual(1, self.hevy.create_workout.call_count)

    def test_a_timeout_or_server_error_needs_a_check_and_is_never_reposted(self):
        for failure in (httpx.ReadTimeout("slow"), status_error(500), RuntimeError("???")):
            with self.subTest(failure=repr(failure)):
                self.hevy.create_workout.reset_mock()
                self.hevy.create_workout.side_effect = failure
                cid = self.save()
                self.assertEqual("needs_check", self.run_worker()[0][1])
                self.assertEqual("needs_check", self.row(cid)["backup_state"])
                self.assertEqual(1, self.hevy.create_workout.call_count)
                self.hevy.create_workout.side_effect = None
                self.run_worker(minutes=500)
                self.assertEqual(1, self.hevy.create_workout.call_count, "needs_check must never create")

    def test_no_credentials_waits_for_the_key(self):
        cid = self.save()

        def no_key():
            raise ValueError("No Hevy API key configured.")
        self.assertEqual("no_credentials", self.run_worker(factory=no_key)[0][1])
        row = self.row(cid)
        self.assertEqual("queued", row["backup_state"])
        self.assertIn("key", row["backup_error"].lower())
        self.assertEqual("linked", self.run_worker(minutes=5)[0][1])

    def test_writes_off_marks_the_save_off_and_turning_them_on_queues_it(self):
        cid = self.save()
        with mock.patch.dict(os.environ, {"HEVY_WRITES_ENABLED": "0"}):
            self.assertEqual("off", self.run_worker()[0][1])
            self.assertEqual("off", self.row(cid)["backup_state"])
            self.hevy.create_workout.assert_not_called()
        self.assertEqual("linked", self.run_worker(minutes=1)[0][1])

    def test_a_crash_while_sending_becomes_needs_check_at_startup(self):
        cid = self.save()
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE workout_saves SET backup_state='sending' WHERE client_workout_id=?", (cid,))
        workout_saves.initialize()
        self.assertEqual("needs_check", self.row(cid)["backup_state"])
        self.run_worker(minutes=500)
        self.hevy.create_workout.assert_not_called()


class TestBodyWeightRefresh(BackupCase):
    """Weigh-ins are refreshed in the background so today's is usually there before a workout is read (#392)."""

    def setUp(self):
        super().setUp()
        hevy_backup._body_weight_retry_at = None
        self.addCleanup(setattr, hevy_backup, "_body_weight_retry_at", None)
        self.pages = [[{"date": "2026-10-11", "weight_kg": 76.9}], [{"date": "2026-10-10", "weight_kg": 77.5}]]
        self.hevy.list_body_measurements.side_effect = lambda page=1, page_size=10: {
            "page": page, "page_count": len(self.pages), "body_measurements": self.pages[page - 1]}
        self.now = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)

    def refresh(self, hours=0):
        hevy_backup._sync_body_weight(lambda: self.hevy, self.now + timedelta(hours=hours))

    def asked(self):
        pages = [c.kwargs.get("page", c.args[0] if c.args else 1) for c in self.hevy.list_body_measurements.call_args_list]
        self.hevy.list_body_measurements.reset_mock()
        return pages

    def test_everything_when_empty_then_page_one_at_most_every_six_hours(self):
        self.refresh()
        self.assertEqual(self.asked(), [1, 2])
        self.refresh(hours=5)
        self.assertEqual(self.asked(), [])
        self.refresh(hours=7)
        self.assertEqual(self.asked(), [1])

    def test_the_read_only_preview_does_nothing(self):
        with mock.patch.dict(os.environ, {"RACKBOOK_READ_ONLY_PREVIEW": "1"}):
            self.refresh()
        self.assertEqual(self.asked(), [])

    def test_a_failure_waits_an_hour_without_raising(self):
        working = self.hevy.list_body_measurements.side_effect
        self.hevy.list_body_measurements.side_effect = RuntimeError("secret detail")
        with self.assertLogs(hevy_backup.logger, "ERROR") as logs:
            self.refresh()
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("secret detail", logs.output[0])
        self.hevy.list_body_measurements.side_effect = working
        self.hevy.list_body_measurements.reset_mock()
        self.refresh(hours=0.5)
        self.assertEqual(self.asked(), [])
        self.refresh(hours=1.1)
        self.assertEqual(self.asked(), [1, 2])


class TestLookup(BackupCase):

    def needs_check(self):
        cid = self.save()
        self.hevy.create_workout.side_effect = httpx.ReadTimeout("slow")
        self.run_worker()
        self.hevy.create_workout.side_effect = None
        self.hevy.create_workout.reset_mock()
        return cid

    def test_exactly_one_full_match_links(self):
        cid = self.needs_check()
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [self.hevy_copy(cid)]}
        self.assertEqual("linked", self.run_worker(minutes=2)[0][1])
        row = self.row(cid)
        self.assertEqual(("backed_up", "remote-9"), (row["backup_state"], row["hevy_workout_id"]))
        self.hevy.create_workout.assert_not_called()

    def test_no_match_does_not_link_and_does_not_create(self):
        cid = self.needs_check()
        self.assertEqual("not_found", self.run_worker(minutes=2)[0][1])
        self.assertEqual("needs_check", self.row(cid)["backup_state"])
        self.hevy.create_workout.assert_not_called()

    def test_a_different_workout_is_not_a_match(self):
        cid = self.needs_check()
        other = self.hevy_copy(cid)
        other["exercises"][0]["sets"][0]["reps"] = 6
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [other]}
        self.assertEqual("not_found", self.run_worker(minutes=2)[0][1])

    def test_two_matches_are_ambiguous_and_nothing_is_linked(self):
        cid = self.needs_check()
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [
            self.hevy_copy(cid, "a"), self.hevy_copy(cid, "b")]}
        self.assertEqual("ambiguous", self.run_worker(minutes=2)[0][1])
        row = self.row(cid)
        self.assertEqual(("needs_check", None), (row["backup_state"], row["hevy_workout_id"]))
        self.assertIn("More than one", row["backup_error"])

    def test_a_workout_already_linked_to_another_save_is_not_matched(self):
        first = self.save()
        self.run_worker()  # links "hevy-1" to the first save
        cid = self.needs_check()
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [self.hevy_copy(cid, "hevy-1")]}
        self.assertEqual("not_found", self.run_worker(minutes=5)[0][1])
        self.assertEqual("hevy-1", self.row(first)["hevy_workout_id"])

    def test_automatic_lookups_stop_after_five(self):
        cid = self.needs_check()
        minutes = 0
        for _ in range(8):
            minutes += 90
            self.run_worker(minutes=minutes)
        self.assertEqual(5, self.row(cid)["lookup_attempts"])
        self.assertIsNone(self.row(cid)["next_backup_at"])
        self.assertEqual("needs_check", self.row(cid)["backup_state"])

    def test_check_now_is_read_only_and_links_on_one_match(self):
        cid = self.needs_check()
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [self.hevy_copy(cid)]}
        result = hevy_backup.check_now(cid, lambda: self.hevy)
        self.assertEqual("backed_up", result["backup_state"])
        self.hevy.create_workout.assert_not_called()

    def test_send_again_is_an_explicit_tap_that_creates_once(self):
        cid = self.needs_check()
        result = hevy_backup.send_again(cid, lambda: self.hevy)
        self.assertEqual("linked", result["send_outcome"])
        self.hevy.create_workout.assert_called_once()
        with self.assertRaises(Exception):
            hevy_backup.send_again(cid, lambda: self.hevy)  # already backed up: refused


class TestUpdate(BackupCase):

    def edited(self):
        cid = self.save()
        self.run_worker()
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE workout_saves SET local_revision=2,backup_state='queued',next_backup_at=? WHERE client_workout_id=?",
                         (workout_saves.now(), cid))
        return cid

    def test_a_changed_copy_is_put_in_full_and_marked_backed_up(self):
        cid = self.edited()
        self.hevy.update_workout.return_value = {}
        self.assertEqual("updated", self.run_worker(minutes=1)[0][1])
        self.hevy.update_workout.assert_called_once()
        self.assertEqual("hevy-1", self.hevy.update_workout.call_args.args[0])
        self.assertEqual(("backed_up", 2), (self.row(cid)["backup_state"], self.row(cid)["backed_up_revision"]))
        self.assertEqual(1, self.hevy.create_workout.call_count)

    def test_a_failed_put_is_retried_safely(self):
        cid = self.edited()
        self.hevy.update_workout.side_effect = [httpx.ReadTimeout("slow"), {}]
        self.assertEqual("requeued", self.run_worker(minutes=1)[0][1])
        self.assertEqual("updated", self.run_worker(minutes=30)[0][1])
        self.assertEqual(2, self.hevy.update_workout.call_count)
        self.assertEqual("backed_up", self.row(cid)["backup_state"])

    def test_a_missing_hevy_copy_needs_a_check(self):
        cid = self.edited()
        self.hevy.update_workout.side_effect = status_error(404)
        self.assertEqual("needs_check", self.run_worker(minutes=1)[0][1])
        row = self.row(cid)
        self.assertEqual("needs_check", row["backup_state"])
        self.assertIn("not found", row["backup_error"])
        self.hevy.create_workout.assert_called_once()  # only the original create, never a second one


if __name__ == "__main__":
    unittest.main()
