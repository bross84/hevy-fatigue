"""Phase 3 of ADR 0003: the Hevy backup switch (On, Paused, Off) on the logging side. Paused and Off stop every Hevy call
and keep the queue; On resumes it. Temporary SQLite and a mocked Hevy client only."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import httpx

from rackbook import exercise_backup, hevy_backup, hevy_mode
from rackbook.database import get_db
from rackbook.tests.test_exercise_backup import ExerciseCase


class TestSwitch(ExerciseCase):

    def test_it_defaults_to_on_and_the_route_reads_and_changes_it(self):
        self.assertEqual("on", hevy_mode.get())
        body = self.api.get("/hevy-backup").json()
        self.assertEqual(("on", 0, 0, 0, True), (body["mode"], body["queued"], body["needs_check"], body["rejected"], body["writes_enabled"]))
        for mode in ("paused", "off", "on"):
            r = self.api.put("/hevy-backup", json={"mode": mode})
            self.assertEqual((200, mode), (r.status_code, r.json()["mode"]), r.text)
            self.assertEqual(mode, self.api.get("/hevy-backup").json()["mode"])
        self.assertEqual(422, self.api.put("/hevy-backup", json={"mode": "maybe"}).status_code)

    def test_the_counts_cover_workouts_and_new_exercises(self):
        self.make()
        self.save_workout()
        self.assertEqual((2, 0, 0), tuple(hevy_mode.counts()[k] for k in ("queued", "needs_check", "rejected")))
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("slow")
        self.run_exercises()
        counts = hevy_mode.counts()
        self.assertEqual((1, 1, 0), (counts["queued"], counts["needs_check"], counts["rejected"]))
        self.hevy.create_exercise_template.side_effect = None
        with get_db() as conn:
            conn.execute("UPDATE workout_saves SET backup_state='rejected'")
        self.assertEqual(1, hevy_mode.counts()["rejected"])

    def test_paused_and_off_send_and_read_nothing_and_keep_the_queue(self):
        self.make()
        cid = self.save_workout()
        for mode in ("paused", "off"):
            hevy_mode.set_mode(mode)
            self.assertEqual([], self.run_exercises(minutes=2))
            self.assertEqual([], self.run_worker(minutes=2))
        self.assertEqual([], self.hevy.mock_calls)
        self.assertEqual("queued", self.row()["backup_state"])
        hevy_mode.set_mode("on")
        self.run_worker(minutes=3)
        self.assertEqual("backed_up", self.row()["backup_state"])
        self.hevy.create_exercise_template.assert_called_once()
        self.hevy.create_workout.assert_called_once()
        self.assertTrue(cid)

    def test_the_athletes_manual_taps_are_blocked_while_it_is_not_on(self):
        self.make()
        cid = self.save_workout()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("slow")
        self.run_exercises()
        self.hevy.create_exercise_template.side_effect = None
        hevy_mode.set_mode("paused")
        self.hevy.reset_mock()
        with mock.patch.object(__import__("rackbook.main", fromlist=["x"]).hevy_client, "HevyClient", return_value=self.hevy):
            for url in (f"/exercise-creation/{self.key}/reconcile", f"/exercise-creation/{self.key}/send-again",
                        f"/workout-saves/{cid}/backup/check", f"/workout-saves/{cid}/backup/send-again"):
                r = self.api.post(url)
                self.assertEqual(409, r.status_code, (url, r.text))
            for url in (f"/workout-saves/{cid}/backup/link", f"/workout-saves/{cid}/reconcile"):
                r = self.api.post(url, json={"hevy_workout_id": "hw-9"})
                self.assertEqual(409, r.status_code, (url, r.text))
        self.assertEqual([], self.hevy.mock_calls)
        with self.assertRaises(Exception):
            exercise_backup.check_now(self.key, lambda: self.hevy)
        with self.assertRaises(Exception):
            exercise_backup.send_again(self.key, lambda: self.hevy)
        self.assertEqual("needs_check", self.row()["backup_state"])

    def test_a_pause_does_not_lose_a_claimed_create_at_startup(self):
        self.make()
        with get_db() as conn:
            conn.execute("UPDATE exercise_creations SET backup_state='sending'")
        hevy_mode.set_mode("paused")
        exercise_backup.recover()
        self.assertEqual("needs_check", self.row()["backup_state"])  # still never reposted

    def test_the_catalog_refreshes_in_the_background_only_when_on_and_not_too_often(self):
        now = datetime.now(timezone.utc)
        hevy_backup._sync_catalog(lambda: self.hevy, now)
        self.hevy.sync_exercise_cache.assert_called_once()
        hevy_backup._sync_catalog(lambda: self.hevy, now + timedelta(hours=1))
        self.assertEqual(1, self.hevy.sync_exercise_cache.call_count)
        hevy_backup._sync_catalog(lambda: self.hevy, now + timedelta(hours=7))
        self.assertEqual(2, self.hevy.sync_exercise_cache.call_count)

    def test_the_catalog_refresh_failing_never_raises(self):
        self.hevy.sync_exercise_cache.side_effect = httpx.ConnectError("down")
        hevy_backup._sync_catalog(lambda: self.hevy, datetime.now(timezone.utc))

    def test_manual_catalog_and_body_weight_syncs_skip_when_not_on(self):
        hevy_mode.set_mode("paused")
        with mock.patch.object(__import__("rackbook.main", fromlist=["x"]).hevy_client, "HevyClient", return_value=self.hevy):
            self.assertEqual({"cached": 0, "skipped": "paused"}, self.api.post("/exercises/sync").json())
            self.assertEqual({"synced": 0, "skipped": "paused"}, self.api.post("/body-weight/sync").json())
        self.assertEqual([], self.hevy.mock_calls)


if __name__ == "__main__":
    unittest.main()
