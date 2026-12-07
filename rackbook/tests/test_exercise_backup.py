"""Phase 2 of ADR 0003: an exercise made here is usable before Hevy has it. Every outcome of the exercise backup,
the wait for workouts that use it, and the ID translation at Hevy's edge. Temporary SQLite and a mocked Hevy client only."""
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

from rackbook import exercise_backup, exercise_creation, hevy_backup, hevy_links, local_exercises, main, workout_saves  # noqa: E402
from rackbook.database import get_db, init_db  # noqa: E402
from rackbook.hevy_client import CreatedWithoutId, WorkoutNotSent  # noqa: E402
from rackbook.tests.test_hevy_backup import entry, status_error  # noqa: E402


class ExerciseCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.tmp, "t.db"), "HEVY_WRITES_ENABLED": "1",
                                           "RACKBOOK_READ_ONLY_PREVIEW": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.api = TestClient(main.app)
        self.api.__enter__()
        self.addCleanup(self.api.__exit__, None, None, None)
        self.hevy = mock.Mock()
        self.hevy.list_exercise_templates.return_value = []
        self.hevy.create_exercise_template.return_value = "hx-1"
        self.hevy.create_workout.return_value = {"id": "hw-1"}
        self.hevy.list_workouts.return_value = {"page": 1, "page_count": 1, "workouts": []}
        self.data = exercise_creation.CreationInput(request_id=uuid.uuid4(), title="Low Pin Bench", exercise_type="weight_reps",
                                                    equipment_category="barbell", muscle_group="chest", other_muscles=["triceps"])
        self.key = str(self.data.request_id)

    # helpers
    def make(self, data=None):
        data = data or self.data
        return exercise_creation.create(data)

    def run_exercises(self, minutes=0, factory=None):
        return exercise_backup.run_once(factory or (lambda: self.hevy), now=datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=1))

    def run_worker(self, minutes=0):
        return hevy_backup.run_once(lambda: self.hevy, now=datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=1))

    def row(self, key=None):
        with closing(get_db()) as conn:
            return dict(conn.execute("SELECT * FROM exercise_creations WHERE id=?", (key or self.key,)).fetchone())

    def hevy_copy(self, hevy_id="hx-1", **changes):
        return {"id": hevy_id, "title": self.data.title, "type": "weight_reps", "equipment": "barbell", "primary_muscle_group": "chest",
                "secondary_muscle_groups": ["triceps"], "is_custom": True, **changes}

    def save_workout(self, key=None, **changes):
        data = entry(exercises=[{"exercise_template_id": key or self.key, "title": "Low Pin Bench",
                                 "sets": [{"type": "normal", "weight_kg": 100, "reps": 5, "rpe": 8}]}], **changes)
        r = self.api.post("/hevy/workouts", json=data)
        self.assertEqual(200, r.status_code, r.text)
        return data["client_workout_id"]


class TestCreateBackup(ExerciseCase):

    def test_a_queued_exercise_is_sent_once_and_linked(self):
        self.make()
        self.assertEqual([(self.key, "linked")], self.run_exercises())
        row = self.row()
        self.assertEqual(("backed_up", "hx-1"), (row["backup_state"], row["remote_id"]))
        self.assertEqual([], self.run_exercises(minutes=5))
        self.hevy.create_exercise_template.assert_called_once()
        sent = self.hevy.create_exercise_template.call_args.args[0]
        self.assertEqual(self.data.title, sent["title"])
        self.assertNotIn("source_id", sent)
        with closing(get_db()) as conn:
            self.assertEqual("hx-1", local_exercises.hevy_id_for_key(conn, self.key))
            self.assertEqual(self.key, local_exercises.key_for_hevy_id(conn, "hx-1"))

    def test_sending_is_committed_before_hevy_is_called(self):
        self.make()
        seen = []
        self.hevy.create_exercise_template.side_effect = lambda body: seen.append(self.row()["backup_state"]) or "hx-1"
        self.run_exercises()
        self.assertEqual(["sending"], seen)

    def test_the_catalog_is_read_before_the_write_so_a_look_cannot_claim_an_older_exercise(self):
        self.make()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("older", title="Something Else")]
        self.run_exercises()
        self.assertEqual(["older"], json.loads(self.row()["before_ids"]))

    def test_nothing_is_sent_while_hevy_writes_are_off_and_it_resumes_when_they_are_on(self):
        self.make()
        with mock.patch.dict(os.environ, {"HEVY_WRITES_ENABLED": "0"}):
            self.assertEqual("off", self.run_exercises()[0][1])
        self.assertEqual("off", self.row()["backup_state"])
        self.hevy.create_exercise_template.assert_not_called()
        self.assertEqual("linked", self.run_exercises(minutes=1)[0][1])

    def test_unreachable_hevy_requeues_with_a_backoff(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ConnectError("down")
        self.assertEqual("requeued", self.run_exercises()[0][1])
        self.assertEqual("queued", self.row()["backup_state"])
        self.assertEqual([], self.run_exercises(minutes=0))
        self.assertEqual("requeued", self.run_exercises(minutes=2)[0][1])
        self.assertEqual(2, self.row()["backup_attempts"])
        self.hevy.create_exercise_template.side_effect = None
        self.assertEqual("linked", self.run_exercises(minutes=30)[0][1])

    def test_a_catalog_read_that_fails_sends_nothing(self):
        self.make()
        self.hevy.list_exercise_templates.side_effect = httpx.ConnectError("down")
        self.assertEqual("requeued", self.run_exercises()[0][1])
        self.hevy.create_exercise_template.assert_not_called()

    def test_a_write_that_was_never_sent_requeues(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = WorkoutNotSent("Hevy writes are disabled.")
        self.assertEqual("requeued", self.run_exercises()[0][1])
        self.assertEqual("queued", self.row()["backup_state"])

    def test_hevy_refusing_the_exercise_is_rejected_with_its_reason_and_not_retried(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = status_error(422, "Invalid muscle group")
        self.assertEqual("rejected", self.run_exercises()[0][1])
        row = self.row()
        self.assertEqual("rejected", row["backup_state"])
        self.assertIn("Invalid muscle group", row["backup_error"])
        self.assertEqual([], self.run_exercises(minutes=120))
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_name_hevy_already_has_is_rejected_without_posting(self):
        self.make()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("other", is_custom=False)]
        self.assertEqual("rejected", self.run_exercises()[0][1])
        self.hevy.create_exercise_template.assert_not_called()

    def test_an_uncertain_result_is_never_reposted(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.assertEqual("needs_check", self.run_exercises()[0][1])
        for minutes in (2, 15, 90, 600):
            self.run_exercises(minutes=minutes)
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_server_error_is_uncertain_not_rejected(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = status_error(500)
        self.assertEqual("needs_check", self.run_exercises()[0][1])

    def test_a_look_links_exactly_one_full_match(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_exercises()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy(equipment="dumbbell")]       # not the same exercise
        self.assertEqual("not_found", self.run_exercises(minutes=2)[0][1])
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("a"), self.hevy_copy("b")]   # ambiguous
        self.assertEqual("ambiguous", self.run_exercises(minutes=15)[0][1])
        self.assertEqual("needs_check", self.row()["backup_state"])
        self.assertIn("More than one", self.row()["backup_error"])
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_look_finds_the_copy_and_links_it(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_exercises()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("found")]
        self.assertEqual("linked", self.run_exercises(minutes=2)[0][1])
        self.assertEqual(("backed_up", "found"), (self.row()["backup_state"], self.row()["remote_id"]))
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_copy_that_was_there_before_the_attempt_is_never_claimed(self):
        self.make()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("old", title="Other")]
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_exercises()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("old")]   # same details, but it was in the catalog before
        self.assertEqual("not_found", self.run_exercises(minutes=2)[0][1])

    def test_automatic_looks_stop_after_five(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_exercises()
        self.hevy.list_exercise_templates.return_value = []
        minutes, outcomes = 0, []
        for _ in range(8):
            minutes += 70
            outcomes += [o for _id, o in self.run_exercises(minutes=minutes)]
        self.assertEqual(["not_found"] * 5, outcomes)
        self.assertIsNone(self.row()["next_backup_at"])

    def test_a_reply_without_an_id_is_looked_up_at_once_and_never_reposted(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = CreatedWithoutId("no id")

        def catalog():
            return [self.hevy_copy("found")] if self.hevy.create_exercise_template.called else []
        self.hevy.list_exercise_templates.side_effect = catalog
        self.assertEqual("linked", self.run_exercises()[0][1])
        self.assertEqual("found", self.row()["remote_id"])
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_reply_without_an_id_and_no_match_waits_for_a_check(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = CreatedWithoutId("no id")
        self.assertEqual("not_found", self.run_exercises()[0][1])
        self.assertEqual("needs_check", self.row()["backup_state"])
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_a_missing_key_waits_without_posting(self):
        self.make()

        def no_key():
            raise ValueError("no key")
        self.assertEqual("no_credentials", self.run_exercises(factory=no_key)[0][1])
        self.assertEqual("queued", self.row()["backup_state"])

    def test_a_hevy_exercise_already_linked_to_another_is_not_claimed(self):
        with closing(get_db()) as conn, conn:
            local_exercises.save_created(conn, "other-local", {"title": "Other", "exercise_type": "weight_reps", "equipment_category": "barbell",
                                                               "muscle_group": "chest", "other_muscles": []})
            local_exercises.link_hevy(conn, "other-local", "hx-1")
        self.make()
        self.assertEqual("needs_check", self.run_exercises()[0][1])
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)


class TestManualActions(ExerciseCase):

    def uncertain(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_exercises()
        self.hevy.create_exercise_template.side_effect = None

    def test_check_now_only_looks_and_links_on_one_full_match(self):
        self.uncertain()
        self.assertEqual("needs_check", exercise_creation.reconcile(self.key, lambda: self.hevy)["backup_state"])
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("found")]
        result = exercise_creation.reconcile(self.key, lambda: self.hevy)
        self.assertEqual(("backed_up", "found", self.key), (result["backup_state"], result["hevy_id"], result["exercise_id"]))
        self.assertEqual(1, self.hevy.create_exercise_template.call_count)

    def test_check_now_is_refused_unless_a_check_is_needed(self):
        self.make()
        with self.assertRaises(Exception) as caught:
            exercise_creation.reconcile(self.key, lambda: self.hevy)
        self.assertEqual(409, caught.exception.status_code)

    def test_send_again_posts_once_for_a_rejected_exercise(self):
        self.make()
        self.hevy.create_exercise_template.side_effect = status_error(422, "bad")
        self.run_exercises()
        self.hevy.create_exercise_template.side_effect = None
        result = exercise_creation.send_again(self.key, lambda: self.hevy)
        self.assertEqual(("backed_up", "linked"), (result["backup_state"], result["send_outcome"]))
        self.assertEqual(2, self.hevy.create_exercise_template.call_count)

    def test_send_again_is_refused_for_a_queued_or_finished_exercise(self):
        self.make()
        for _ in range(2):
            with self.assertRaises(Exception) as caught:
                exercise_creation.send_again(self.key, lambda: self.hevy)
            self.assertEqual(409, caught.exception.status_code)
            self.run_exercises()

    def test_the_routes_use_the_athletes_taps_only(self):
        self.uncertain()
        with mock.patch.object(main.hevy_client, "HevyClient", return_value=self.hevy):
            self.hevy.list_exercise_templates.return_value = [self.hevy_copy("found")]
            r = self.api.post(f"/exercise-creation/{self.key}/reconcile")
            self.assertEqual((200, "backed_up"), (r.status_code, r.json()["backup_state"]), r.text)
            self.assertEqual(409, self.api.post(f"/exercise-creation/{self.key}/send-again").status_code)


class TestStartupAndMigration(ExerciseCase):

    def test_a_create_interrupted_while_sending_becomes_a_check_and_is_never_reposted(self):
        self.make()
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE exercise_creations SET backup_state='sending' WHERE id=?", (self.key,))
        exercise_backup.recover()
        self.assertEqual("needs_check", self.row()["backup_state"])
        self.run_exercises(minutes=2)
        self.hevy.create_exercise_template.assert_not_called()

    def test_older_creations_get_a_backup_state_and_stay_usable(self):
        body = json.dumps({"title": "Old Press", "exercise_type": "weight_reps", "equipment_category": "barbell", "muscle_group": "shoulders",
                           "other_muscles": [], "source_id": None})
        with closing(get_db()) as conn, conn:
            for identity, state, remote in (("o-done", "complete", "h9"), ("o-lost", "uncertain", None), ("o-no", "rejected", None)):
                conn.execute("INSERT INTO exercise_creations(id,payload,title_key,state,remote_id,before_ids,preferences,created_at) "
                             "VALUES(?,?,?,?,?,'[]','{}',1.0)", (identity, body.replace("Old Press", identity), identity, state, remote))
        init_db()
        init_db()
        self.assertEqual(("backed_up", 0, "h9"), tuple(self.row("o-done")[k] for k in ("backup_state", "local_keyed", "remote_id")))
        self.assertEqual(("needs_check", 1), tuple(self.row("o-lost")[k] for k in ("backup_state", "local_keyed")))
        self.assertEqual(("rejected", 1), tuple(self.row("o-no")[k] for k in ("backup_state", "local_keyed")))
        with closing(get_db()) as conn:
            self.assertEqual("h9", local_exercises.hevy_id_for_key(conn, "h9"))        # confirmed ones keep their Hevy ID as the key
            self.assertEqual("o-done", conn.execute("SELECT id FROM local_exercises WHERE hevy_id='h9'").fetchone()[0])
            self.assertIsNone(local_exercises.hevy_id_for_key(conn, "o-lost"))         # unconfirmed ones are local-only
            self.assertIsNotNone(conn.execute("SELECT 1 FROM hevy_exercise_cache WHERE id='o-lost'").fetchone())
            self.assertIsNone(conn.execute("SELECT 1 FROM hevy_exercise_cache WHERE id='o-done'").fetchone())

    def test_a_catalog_sync_does_not_list_a_linked_exercise_twice(self):
        self.make()
        self.run_exercises()
        reply = mock.Mock()
        reply.json.return_value = {"page": 1, "page_count": 1, "exercise_templates": [
            {"id": "hx-1", "title": "Hevy's Name", "type": "weight_reps", "equipment": "barbell", "primary_muscle_group": "chest",
             "secondary_muscle_groups": ["triceps"], "is_custom": True},
            {"id": "h2", "title": "Deadlift", "type": "weight_reps", "equipment": "barbell", "primary_muscle_group": "hamstrings", "is_custom": False}]}
        with mock.patch("rackbook.hevy_client.httpx.Client") as client:
            client.return_value.__enter__.return_value.get.return_value = reply
            from rackbook.hevy_client import HevyClient
            self.assertEqual(2, HevyClient("test").sync_exercise_cache())
        listed = {e["id"]: e for e in self.api.get("/exercises").json()}
        self.assertNotIn("hx-1", listed)
        self.assertEqual("Low Pin Bench", listed[self.key]["title"])
        self.assertIn("h2", listed)
        with closing(get_db()) as conn:
            self.assertEqual("Low Pin Bench", conn.execute("SELECT title FROM local_exercises WHERE id=?", (self.key,)).fetchone()[0])

    def test_a_copy_the_picker_already_holds_is_folded_away_on_link(self):
        self.make()
        with closing(get_db()) as conn, conn:
            conn.execute("INSERT INTO hevy_exercise_cache(id,title,primary_muscle) VALUES('hx-1','Low Pin Bench','chest')")
            local_exercises.mirror_hevy(conn, [self.hevy_copy()])
        self.run_exercises()
        with closing(get_db()) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM hevy_exercise_cache WHERE id='hx-1'").fetchone())
            self.assertEqual([(self.key, "app")], [tuple(r) for r in conn.execute("SELECT id,origin FROM local_exercises WHERE hevy_id='hx-1'")])


class TestWorkoutsUsingANewExercise(ExerciseCase):

    def test_the_exercise_is_logged_under_its_local_id_with_no_hevy_call(self):
        self.make()
        cid = self.save_workout()
        with closing(get_db()) as conn:
            keys = {r[0] for r in conn.execute("SELECT exercise_template_id FROM logged_sets")}
        self.assertEqual({self.key}, keys)
        self.assertEqual("queued", workout_saves.read(cid)["backup_state"])
        self.hevy.create_exercise_template.assert_not_called()
        self.hevy.create_workout.assert_not_called()

    def test_the_workout_waits_until_the_exercise_reaches_hevy(self):
        self.make()
        cid = self.save_workout()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")        # the exercise is uncertain
        self.run_worker()
        row = workout_saves.read(cid)
        self.assertEqual(("queued", hevy_backup.WAITING_FOR_EXERCISE, 0), (row["backup_state"], row["backup_error"], row["backup_attempts"]))
        self.hevy.create_workout.assert_not_called()
        self.run_worker(minutes=5)
        self.hevy.create_workout.assert_not_called()                                         # still waiting, still unsent

    def test_exercises_go_first_so_the_workout_is_sent_in_the_same_pass_with_the_hevy_id(self):
        self.make()
        cid = self.save_workout()
        outcomes = self.run_worker()
        self.assertEqual([(self.key, "linked"), (cid, "linked")], outcomes)
        sent = self.hevy.create_workout.call_args.args[0]
        self.assertEqual("hx-1", sent["workout"]["exercises"][0]["exercise_template_id"])
        row = workout_saves.read(cid)
        self.assertEqual("hx-1", json.loads(row["hevy_payload"])["workout"]["exercises"][0]["exercise_template_id"])   # the new frozen payload
        with closing(get_db()) as conn:
            self.assertEqual({self.key}, {r[0] for r in conn.execute("SELECT exercise_template_id FROM logged_sets")})  # records unchanged

    def test_a_waiting_workout_goes_out_once_a_look_finds_the_exercise(self):
        self.make()
        cid = self.save_workout()
        self.hevy.create_exercise_template.side_effect = httpx.ReadTimeout("timeout")
        self.run_worker()
        self.hevy.list_exercise_templates.return_value = [self.hevy_copy("found")]
        self.run_worker(minutes=2)                                                           # the look links the exercise ...
        self.run_worker(minutes=4)                                                           # ... and the workout follows
        self.assertEqual("backed_up", workout_saves.read(cid)["backup_state"])
        self.assertEqual("found", self.hevy.create_workout.call_args.args[0]["workout"]["exercises"][0]["exercise_template_id"])

    def test_workouts_with_only_older_exercises_are_unchanged(self):
        cid = self.api.post("/hevy/workouts", json=entry()).status_code
        self.assertEqual(200, cid)
        self.run_worker()
        self.assertEqual("tpl-squat", self.hevy.create_workout.call_args.args[0]["workout"]["exercises"][0]["exercise_template_id"])

    def test_a_hevy_edit_is_filed_under_the_local_exercise_key(self):
        self.make()
        cid = self.save_workout()
        self.run_worker()
        row = workout_saves.read(cid)
        edited = json.loads(row["hevy_payload"])["workout"]
        edited["exercises"][0]["sets"][0]["reps"] = 6
        workout = {**edited, "id": "hw-1", "exercises": [{**edited["exercises"][0], "title": "Low Pin Bench",
                                                         "sets": [{**edited["exercises"][0]["sets"][0], "index": 1}]}]}
        self.assertEqual(("accepted", row["record_key"]), hevy_links.handle_hevy_workout(workout))
        with closing(get_db()) as conn:
            rows = [dict(r) for r in conn.execute("SELECT exercise_template_id,reps,rpe FROM logged_sets")]
        self.assertEqual([{"exercise_template_id": self.key, "reps": 6, "rpe": 8}], rows)

    def test_the_echo_of_the_backup_is_still_recognised(self):
        self.make()
        cid = self.save_workout()
        self.run_worker()
        copy = {**json.loads(workout_saves.read(cid)["hevy_payload"])["workout"], "id": "hw-1"}
        self.assertEqual("echo", hevy_links.handle_hevy_workout(copy)[0])


class TestHistory(ExerciseCase):

    def history(self, key):
        with mock.patch.object(main.hevy_client, "HevyClient", return_value=self.hevy):
            return self.api.get(f"/movement-stress/{key}/history")

    def test_an_exercise_hevy_does_not_have_has_local_history_only_and_hevy_is_not_called(self):
        self.make()
        self.save_workout()
        self.hevy.exercise_history.side_effect = AssertionError("Hevy must not be called for a local-only exercise")
        r = self.history(self.key)
        self.assertEqual(200, r.status_code, r.text)
        self.assertIsNone(r.json()["history_note"])
        self.hevy.exercise_history.assert_not_called()

    def test_a_linked_exercise_reads_hevy_only_history_by_both_ids_without_calling_hevy(self):
        from rackbook.tests import local_history
        host = local_history.register(self)
        self.make()
        self.run_exercises()
        self.history(self.key)
        self.assertEqual([sorted([self.key, "hx-1"])], host.asked)
        self.hevy.exercise_history.assert_not_called()


if __name__ == "__main__":
    unittest.main()
