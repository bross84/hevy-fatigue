"""#192: the app's own exercise pictures. All image bytes here are made up; no real picture belongs in this repo."""
import base64
import json
import os
import shutil
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

warnings.filterwarnings("ignore", category=ResourceWarning)

_IMPORT_DIR = tempfile.mkdtemp()
os.environ.setdefault("RACKBOOK_DB_PATH", os.path.join(_IMPORT_DIR, "import.db"))

from fastapi.testclient import TestClient  # noqa: E402

from rackbook import database  # noqa: E402
from rackbook import exercise_pictures  # noqa: E402
from rackbook import main  # noqa: E402
from tools import export_pictures  # noqa: E402

START = b"\xff\xd8\xff" + b"start-bytes"
FINISH = b"\xff\xd8\xff" + b"finish-bytes\x00\x01"
CARD = b"\xff\xd8\xff" + b"card"


def b64(data):
    return base64.b64encode(data).decode()


def body(start=START, finish=FINISH, card=CARD):
    return {"start": None if start is None else b64(start), "finish": b64(finish), "card": b64(card)}


class PicturesCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.tmp, "t.db")})
        env.start()
        self.addCleanup(env.stop)
        # Tests see only the shipped pictures they make themselves, never the ones committed to the repo.
        self.bundle = Path(self.tmp) / "bundle"
        self.bundle.mkdir()
        patch = mock.patch.object(exercise_pictures, "BUNDLE_DIR", self.bundle)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        with database.get_db() as db:
            db.execute("INSERT INTO hevy_exercise_cache (id, title) VALUES ('tpl', 'Squat'), ('local-made-here', 'My Lift')")

    def stored(self):
        with database.get_db() as db:
            return db.execute("SELECT COUNT(*) FROM exercise_pictures").fetchone()[0]

    def test_save_lists_and_serves_the_three_pictures(self):
        r = self.client.put("/exercise-pictures/tpl", json=body())
        self.assertEqual(200, r.status_code, r.text)
        entry = r.json()
        self.assertTrue(entry["loop"])
        self.assertEqual({"tpl": entry}, self.client.get("/exercise-pictures").json()["pictures"])
        for which, data in (("start", START), ("finish", FINISH), ("card", CARD)):
            got = self.client.get(f"/exercise-pictures/tpl/{which}?v={entry['v']}")
            self.assertEqual(data, got.content, which)
            self.assertEqual("image/jpeg", got.headers["content-type"])
            self.assertEqual("nosniff", got.headers["x-content-type-options"])
            self.assertEqual("private, max-age=31536000, immutable", got.headers["cache-control"])

    def test_one_picture_has_no_start_and_no_loop(self):
        r = self.client.put("/exercise-pictures/tpl", json=body(start=None))
        self.assertFalse(r.json()["loop"])
        self.assertEqual(404, self.client.get("/exercise-pictures/tpl/start").status_code)
        self.assertEqual(FINISH, self.client.get("/exercise-pictures/tpl/finish").content)

    def test_replacing_changes_the_version(self):
        first = self.client.put("/exercise-pictures/tpl", json=body()).json()
        second = self.client.put("/exercise-pictures/tpl", json=body(finish=CARD)).json()
        self.assertNotEqual(first["v"], second["v"])
        self.assertEqual(CARD, self.client.get("/exercise-pictures/tpl/finish").content)
        self.assertEqual(1, self.stored())

    def test_remove_and_remove_again(self):
        self.client.put("/exercise-pictures/tpl", json=body())
        for _ in range(2):
            r = self.client.delete("/exercise-pictures/tpl")
            self.assertEqual((200, {"removed": True}), (r.status_code, r.json()))
        self.assertEqual({}, self.client.get("/exercise-pictures").json()["pictures"])
        self.assertEqual(404, self.client.get("/exercise-pictures/tpl/card").status_code)

    def test_refused_requests_store_nothing(self):
        self.assertEqual(404, self.client.put("/exercise-pictures/nope", json=body()).status_code)
        bad = (
            {**body(), "finish": "not base64!"},
            body(card=b"\x89PNG-not-a-jpeg"),
            body(start=b"GIF89a"),
            body(finish=b"\xff\xd8\xff" + b"0" * 1_000_000),
        )
        for payload in bad:
            r = self.client.put("/exercise-pictures/tpl", json=payload)
            self.assertEqual(422, r.status_code)
            self.assertIsInstance(r.json()["detail"], str)
        self.assertEqual(422, self.client.put("/exercise-pictures/tpl", json={**body(), "card": "A" * 1_400_001}).status_code)
        self.assertEqual(0, self.stored())

    def test_only_the_three_named_pictures_can_be_read(self):
        self.client.put("/exercise-pictures/tpl", json=body())
        self.assertEqual(422, self.client.get("/exercise-pictures/tpl/version").status_code)

    def test_rows_survive_a_second_init(self):
        self.client.put("/exercise-pictures/tpl", json=body())
        database.init_db()
        self.assertEqual(1, self.stored())

    def test_an_exercise_made_here_can_have_pictures(self):
        r = self.client.put("/exercise-pictures/local-made-here", json=body(start=None))
        self.assertEqual(200, r.status_code, r.text)

    def test_usage_counts_workouts_not_sets(self):
        with database.get_db() as db:
            for start, number in (("2026-01-01T10:00:00Z", 1), ("2026-01-01T10:00:00Z", 2), ("2026-01-08T10:00:00Z", 1)):
                db.execute("INSERT INTO logged_sets (workout_start, exercise_template_id, set_number, set_type) "
                           "VALUES (?, 'tpl', ?, 'normal')", (start, number))
        self.assertEqual({"tpl": 2}, self.client.get("/exercise-pictures").json()["usage"])

    def test_the_page_is_served_fresh(self):
        r = self.client.get("/pictures")
        self.assertEqual(200, r.status_code)
        self.assertEqual("no-cache", r.headers["cache-control"])
        self.assertIn("Exercise Pictures", r.text)


    # ── Pictures shipped with the app ──

    def ship(self, key, title, start=True):
        folder = self.bundle / key
        folder.mkdir()
        for which, data in (("start", START), ("finish", FINISH), ("card", CARD)):
            if which != "start" or start:
                (folder / f"{which}.jpg").write_bytes(data)
        path = self.bundle / "index.json"
        entries = json.loads(path.read_text()) if path.exists() else []
        entries.append({"id": key, "title": title, "folder": key, "v": "shipped", "loop": start})
        path.write_text(json.dumps(entries))

    def test_shipped_pictures_match_by_id_then_by_name(self):
        self.ship("tpl", "Another name")
        self.ship("someone-elses-id", "my lift", start=False)
        pictures = self.client.get("/exercise-pictures").json()["pictures"]
        self.assertEqual({"v": "shipped", "loop": True, "bundled": True}, pictures["tpl"])
        self.assertEqual({"v": "shipped", "loop": False, "bundled": True}, pictures["local-made-here"])
        self.assertEqual(FINISH, self.client.get("/exercise-pictures/local-made-here/finish").content)
        self.assertEqual(404, self.client.get("/exercise-pictures/local-made-here/start").status_code)

    def test_an_upload_wins_and_removing_it_brings_the_shipped_one_back(self):
        self.ship("tpl", "Squat")
        mine = b"\xff\xd8\xff" + b"mine"
        self.client.put("/exercise-pictures/tpl", json=body(start=None, finish=mine))
        self.assertNotIn("bundled", self.client.get("/exercise-pictures").json()["pictures"]["tpl"])
        self.assertEqual(mine, self.client.get("/exercise-pictures/tpl/finish").content)
        self.assertEqual(404, self.client.get("/exercise-pictures/tpl/start").status_code)
        self.client.delete("/exercise-pictures/tpl")
        self.assertEqual(FINISH, self.client.get("/exercise-pictures/tpl/finish").content)

    def test_a_listed_folder_outside_the_shipped_folder_is_not_read(self):
        (self.bundle.parent / "finish.jpg").write_bytes(FINISH)
        (self.bundle / "index.json").write_text(json.dumps(
            [{"id": "tpl", "title": "Squat", "folder": "..", "v": "x", "loop": False}]))
        self.assertEqual(404, self.client.get("/exercise-pictures/tpl/finish").status_code)

    def test_export_copies_uploads_into_the_shipped_folder(self):
        self.client.put("/exercise-pictures/local-made-here", json=body())

        def get(path):
            return self.client.get(path).content

        self.assertEqual(["My Lift"], export_pictures.export(get, self.bundle))
        self.assertEqual(FINISH, (self.bundle / "my-lift" / "finish.jpg").read_bytes())
        self.client.delete("/exercise-pictures/local-made-here")
        entry = self.client.get("/exercise-pictures").json()["pictures"]["local-made-here"]
        self.assertTrue(entry["bundled"])
        self.assertEqual([], export_pictures.export(get, self.bundle), "shipped pictures are not exported again")


if __name__ == "__main__":
    unittest.main()
