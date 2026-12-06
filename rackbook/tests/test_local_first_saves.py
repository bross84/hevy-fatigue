"""Local-first saves (ADR 0003): the server saves first, Hevy gets a backup later.
Temporary SQLite and a mocked Hevy client only; the real account and real databases are never touched."""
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

from rackbook import hevy_backup, hevy_links, main, set_log, workout_archive, workout_saves  # noqa: E402
from rackbook.database import get_db  # noqa: E402

START = "2026-10-09T15:00:00Z"


def entry(**changes):
    body = {"title": "Squat day", "start_time": START, "end_time": "2026-10-09T16:00:00Z",
            "client_workout_id": str(uuid.uuid4()),
            "exercises": [{"exercise_template_id": "tpl-squat", "title": "Squat",
                           "sets": [{"type": "normal", "weight_kg": 100, "reps": 5, "rpe": 5.5},
                                    {"type": "normal", "weight_kg": 100, "reps": 5, "rpe": 8}]}]}
    body.update(changes)
    return body


class LocalFirstCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.tmp, "t.db"), "HEVY_WRITES_ENABLED": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        patcher = mock.patch("rackbook.main.hevy_client.HevyClient")
        self.hevy_cls = patcher.start()
        self.addCleanup(patcher.stop)
        self.hevy = self.hevy_cls.return_value
        self.hevy.create_workout.return_value = {"id": "hevy-1"}
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": []}
        self.hevy.exercise_history.return_value = []

    def post(self, data=None):
        data = data or entry()
        r = self.client.post("/hevy/workouts", json=data)
        self.assertEqual(200, r.status_code, r.text)
        return r.json()

    def backup(self, minutes=0):
        return hevy_backup.run_once(lambda: self.hevy, now=datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=1))

    def count(self, table, where="1=1", args=()):
        with closing(get_db()) as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]


class TestSaveFirst(LocalFirstCase):

    def test_a_save_is_complete_before_hevy_is_asked(self):
        saved = self.post()
        self.assertEqual(("complete", "queued"), (saved["state"], saved["backup_state"]))
        self.assertEqual("Saved · backing up to Hevy", saved["status"])
        self.hevy.create_workout.assert_not_called()
        self.assertEqual(2, self.count("logged_sets", "hevy_workout_id=?", (saved["record_key"],)))

    def test_hevy_down_or_no_key_does_not_lose_or_block_the_save(self):
        self.hevy_cls.side_effect = ValueError("No Hevy API key configured.")
        saved = self.post()
        self.assertEqual("complete", saved["state"])
        self.assertEqual(2, self.count("logged_sets"))

    def test_the_same_save_twice_makes_one_set_of_records(self):
        data = entry()
        first, second = self.post(data), self.post(data)
        self.assertEqual(first["record_key"], second["record_key"])
        self.assertEqual(2, self.count("logged_sets"))
        self.assertEqual(1, self.count("workout_saves"))
        self.backup()
        self.backup(minutes=30)
        self.assertEqual(1, self.hevy.create_workout.call_count)

    def test_the_record_key_is_the_save_id_and_the_hevy_id_is_only_a_link(self):
        saved = self.post()
        self.backup()
        row = workout_saves.read(saved["client_workout_id"])
        self.assertEqual(row["client_workout_id"], row["record_key"])
        self.assertEqual("hevy-1", row["hevy_workout_id"])
        self.assertEqual(row["record_key"], hevy_links.record_key_for_hevy("hevy-1"))
        self.assertEqual("hevy-1", hevy_links.hevy_id_for(row["record_key"]))
        self.assertEqual(0, self.count("logged_sets", "hevy_workout_id=?", ("hevy-1",)))

    def test_status_messages_follow_the_backup(self):
        saved = self.post()
        cid = saved["client_workout_id"]
        self.assertEqual("Saved · backing up to Hevy", self.client.get(f"/workout-saves/{cid}").json()["status"])
        self.backup()
        self.assertEqual("Saved · backed up to Hevy", self.client.get(f"/workout-saves/{cid}").json()["status"])
        with mock.patch.dict(os.environ, {"HEVY_WRITES_ENABLED": "0"}):
            other = self.post()
            self.backup()
            self.assertEqual("off", self.client.get(f"/workout-saves/{other['client_workout_id']}").json()["backup_state"])

    def test_the_manual_actions_are_routes_and_only_apply_to_the_right_states(self):
        saved = self.post()
        cid = saved["client_workout_id"]
        self.assertEqual(409, self.client.post(f"/workout-saves/{cid}/backup/check").status_code)
        self.assertEqual(409, self.client.post(f"/workout-saves/{cid}/backup/send-again").status_code)
        self.hevy.create_workout.side_effect = httpx.ReadTimeout("slow")
        self.backup()
        self.hevy.create_workout.side_effect = None
        self.assertEqual("needs_check", self.client.get(f"/workout-saves/{cid}").json()["backup_state"])
        checked = self.client.post(f"/workout-saves/{cid}/backup/check")
        self.assertEqual(200, checked.status_code, checked.text)
        self.assertEqual("needs_check", checked.json()["backup_state"])
        again = self.client.post(f"/workout-saves/{cid}/backup/send-again")
        self.assertEqual(200, again.status_code, again.text)
        self.assertEqual("backed_up", again.json()["backup_state"])


class TestHistory(LocalFirstCase):

    def previous(self):
        return self.client.get("/hevy/exercise-state/tpl-squat").json()["previous"]

    def hevy_rows(self, workout_id):
        return [{"workout_id": workout_id, "workout_title": "Squat day", "workout_start_time": START,
                 "set_type": "normal", "weight_kg": 100, "reps": 5, "rpe": rpe} for rpe in (None, 8)]

    def test_a_not_yet_backed_up_workout_shows_once(self):
        self.post()
        self.assertEqual(2, len(self.previous()))

    def test_it_still_shows_once_after_hevy_has_a_copy(self):
        self.post()
        self.backup()
        self.hevy.exercise_history.return_value = self.hevy_rows("hevy-1")
        previous = self.previous()
        self.assertEqual(2, len(previous))
        self.assertEqual([5.5, 8.0], [p["rpe"] for p in previous])  # exact RPE kept below Hevy's 6 floor

    def test_a_hevy_failure_falls_back_to_this_apps_sets_with_a_note(self):
        self.post()
        self.hevy.exercise_history.side_effect = httpx.ConnectError("down")
        body = self.client.get("/hevy/exercise-state/tpl-squat").json()
        self.assertEqual(2, len(body["previous"]))
        self.assertEqual("Hevy unavailable; showing this app's saved sets", body["history_note"])

    def test_stress_history_counts_a_local_workout_once_before_and_after_backup(self):
        self.post()
        before = self.client.get("/movement-stress/tpl-squat/history?days=3650").json()
        self.backup()
        self.hevy.exercise_history.return_value = self.hevy_rows("hevy-1")
        after = self.client.get("/movement-stress/tpl-squat/history?days=3650").json()
        self.assertEqual(1, before["available_sessions"])
        self.assertEqual(1, after["available_sessions"])


class TestArchive(LocalFirstCase):

    def test_archive_hides_the_sets_and_restore_brings_them_back(self):
        saved = self.post()
        key = saved["record_key"]
        self.backup()
        workout_archive.archive(key, "deleted_here")
        self.assertEqual(0, self.count("logged_sets", "hevy_workout_id=?", (key,)))
        self.assertEqual([key], [a["key"] for a in workout_archive.list_archived()])
        self.assertEqual([], self.client.get("/hevy/exercise-state/tpl-squat").json()["previous"])
        workout_archive.restore(key)
        self.assertEqual(2, self.count("logged_sets", "hevy_workout_id=?", (key,)))
        self.assertEqual([], workout_archive.list_archived())
        self.assertEqual("hevy-1", workout_saves.read(saved["client_workout_id"])["hevy_workout_id"])  # link kept

    def test_an_archived_workout_is_not_sent_to_hevy(self):
        saved = self.post()
        workout_archive.archive(saved["record_key"], "deleted_here")
        self.assertEqual([], self.backup())
        self.hevy.create_workout.assert_not_called()

    def test_restoring_after_a_hevy_delete_queues_a_new_copy_and_remembers_the_old_id(self):
        saved = self.post()
        key, cid = saved["record_key"], saved["client_workout_id"]
        self.backup()
        self.assertEqual(("archived", key), hevy_links.handle_deleted("hevy-1"))
        self.assertEqual(0, self.count("logged_sets", "hevy_workout_id=?", (key,)))
        self.hevy.create_workout.return_value = {"id": "hevy-2"}
        workout_archive.restore(key)
        row = workout_saves.read(cid)
        self.assertEqual(("queued", None), (row["backup_state"], row["hevy_workout_id"]))
        self.assertEqual(["hevy-1"], json.loads(row["previous_hevy_ids"]))
        self.backup(minutes=1)
        self.assertEqual("hevy-2", workout_saves.read(cid)["hevy_workout_id"])
        self.assertEqual(2, self.hevy.create_workout.call_count)

    def test_restore_of_something_not_archived_is_a_404(self):
        saved = self.post()
        with self.assertRaises(Exception):
            workout_archive.restore(saved["record_key"])


class TestHevyDecisions(LocalFirstCase):
    """What the importer does when a workout comes back from Hevy (rackbook side of the rules)."""

    def body(self, saved):
        return json.loads(workout_saves.read(saved["client_workout_id"])["hevy_payload"])["workout"]

    def test_the_echo_of_our_own_backup_is_skipped(self):
        saved = self.post()
        self.backup()
        echo = {**self.body(saved), "id": "hevy-1"}
        self.assertEqual(("echo", saved["record_key"]), hevy_links.handle_hevy_workout(echo))

    def test_a_hevy_edit_is_accepted_and_keeps_low_exact_rpes(self):
        saved = self.post()
        self.backup()
        edited = {**self.body(saved), "id": "hevy-1"}
        edited["exercises"][0]["sets"][1]["weight_kg"] = 105
        edited["exercises"][0]["sets"][0]["rpe"] = None
        edited["exercises"][0]["sets"][1]["rpe"] = 8
        action, key = hevy_links.handle_hevy_workout(edited)
        self.assertEqual(("accepted", saved["record_key"]), (action, key))
        with closing(get_db()) as conn:
            rows = conn.execute("SELECT weight_kg,rpe FROM logged_sets WHERE hevy_workout_id=? ORDER BY set_number", (key,)).fetchall()
        self.assertEqual([(100, 5.5), (105, 8.0)], [(r["weight_kg"], r["rpe"]) for r in rows])
        self.assertIn("Edited in Hevy", workout_saves.read(saved["client_workout_id"])["sync_note"])

    def test_unsent_server_changes_win_over_a_hevy_edit(self):
        saved = self.post()
        self.backup()
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE workout_saves SET local_revision=2,backup_state='queued' WHERE client_workout_id=?", (saved["client_workout_id"],))
        edited = {**self.body(saved), "id": "hevy-1", "title": "Changed in Hevy"}
        self.assertEqual(("server_wins", saved["record_key"]), hevy_links.handle_hevy_workout(edited))
        row = workout_saves.read(saved["client_workout_id"])
        self.assertEqual("queued", row["backup_state"])
        self.assertIn("replaced by this app", row["sync_note"])
        self.assertEqual(2, self.count("logged_sets", "hevy_workout_id=?", (saved["record_key"],)))

    def test_a_matching_workout_while_sending_is_skipped_not_imported_twice(self):
        saved = self.post()
        self.hevy.create_workout.side_effect = httpx.ReadTimeout("slow")
        self.backup()
        self.assertEqual("needs_check", workout_saves.read(saved["client_workout_id"])["backup_state"])
        arrived = {**self.body(saved), "id": "late-1"}
        self.assertEqual(("pending_match", saved["record_key"]), hevy_links.handle_hevy_workout(arrived))
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": [arrived]}
        self.backup(minutes=5)
        self.assertEqual("late-1", workout_saves.read(saved["client_workout_id"])["hevy_workout_id"])
        self.assertEqual(("echo", saved["record_key"]), hevy_links.handle_hevy_workout(arrived))
        self.assertEqual(1, self.hevy.create_workout.call_count)

    def test_an_unknown_hevy_workout_is_imported_under_its_own_id(self):
        self.assertEqual(("import", "other-1"), hevy_links.handle_hevy_workout(
            {"id": "other-1", "title": "Elsewhere", "start_time": START, "end_time": "2026-10-09T16:00:00Z",
             "exercises": [{"exercise_template_id": "x", "sets": [{"type": "normal", "weight_kg": 50, "reps": 5}]}]}))

    def test_a_delete_event_archives_and_an_archived_workout_is_not_brought_back(self):
        saved = self.post()
        self.backup()
        self.assertEqual(("archived", saved["record_key"]), hevy_links.handle_deleted("hevy-1"))
        self.assertEqual(("cleared", saved["record_key"]), hevy_links.handle_deleted("hevy-1"))
        self.assertEqual(("archived", saved["record_key"]), hevy_links.handle_hevy_workout({**self.body(saved), "id": "hevy-1"})[:1] + (saved["record_key"],))
        self.assertEqual(("unlinked", "never-seen"), hevy_links.handle_deleted("never-seen"))


class TestMigration(LocalFirstCase):
    """Rows saved before ADR 0003 are given a record key and a backup state once; running it again changes nothing."""

    def legacy(self, state, hevy_id=None, keep_sets=True):
        saved = self.post()
        cid = saved["client_workout_id"]
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE workout_saves SET record_key=NULL,backup_state=NULL,backed_up_revision=NULL,sent_hash=NULL,"
                         "next_backup_at=NULL,state=?,hevy_workout_id=? WHERE client_workout_id=?", (state, hevy_id, cid))
            if not keep_sets:
                conn.execute("DELETE FROM logged_sets")
        return cid

    def snapshot(self):
        with closing(get_db()) as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM workout_saves ORDER BY client_workout_id")], \
                   conn.execute("SELECT COUNT(*) FROM logged_sets").fetchone()[0]

    def test_complete_with_a_hevy_id_is_backed_up_under_the_hevy_id(self):
        cid = self.legacy("complete", "old-hevy")
        workout_saves.initialize()
        row = workout_saves.read(cid)
        self.assertEqual(("old-hevy", "backed_up", "complete"), (row["record_key"], row["backup_state"], row["state"]))

    def test_remote_saved_gets_its_missing_local_records_then_is_backed_up(self):
        cid = self.legacy("remote_saved", "old-hevy", keep_sets=False)
        workout_saves.initialize()
        row = workout_saves.read(cid)
        self.assertEqual(("complete", "backed_up", "old-hevy"), (row["state"], row["backup_state"], row["record_key"]))
        self.assertEqual(2, self.count("logged_sets", "hevy_workout_id=?", ("old-hevy",)))

    def test_sending_and_uncertain_saves_are_kept_and_checked_never_resent(self):
        for state in ("sending", "uncertain"):
            with self.subTest(state=state):
                cid = self.legacy(state, None, keep_sets=False)
                workout_saves.initialize()
                row = workout_saves.read(cid)
                self.assertEqual(("complete", "needs_check", cid), (row["state"], row["backup_state"], row["record_key"]))
                self.assertEqual(2, self.count("logged_sets", "hevy_workout_id=?", (cid,)))
        self.backup(minutes=500)
        self.hevy.create_workout.assert_not_called()

    def test_prepared_and_rejected_rows_get_a_key_and_nothing_else(self):
        for state in ("prepared", "rejected"):
            cid = self.legacy(state)
            workout_saves.initialize()
            self.assertEqual(cid, workout_saves.read(cid)["record_key"])

    def test_running_it_twice_changes_nothing(self):
        self.legacy("complete", "old-hevy")
        self.legacy("sending", None, keep_sets=False)
        workout_saves.initialize()
        once = self.snapshot()
        workout_saves.initialize()
        twice = self.snapshot()
        self.assertEqual([{k: v for k, v in r.items() if k != "updated_at"} for r in once[0]],
                         [{k: v for k, v in r.items() if k != "updated_at"} for r in twice[0]])
        self.assertEqual(once[1], twice[1])


if __name__ == "__main__":
    unittest.main()
