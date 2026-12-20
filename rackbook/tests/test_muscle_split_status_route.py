"""POST /api/muscle-split-status (#342): the microcycle-setup missing-split note reads the
host's exercise mapping cards only through the registered host_reader provider; logging
never imports exercise_mappings or muscle_groups directly."""
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

_IMPORT_DIR = tempfile.mkdtemp()
os.environ.setdefault("RACKBOOK_DB_PATH", os.path.join(_IMPORT_DIR, "import.db"))

from rackbook import host_reader, main  # noqa: E402


class FakeHost:
    def __init__(self, statuses):
        self.statuses = statuses
        self.calls = []

    def mapping_status(self, titles):
        self.calls.append(list(titles))
        return {t.strip().lower(): self.statuses.get(t.strip().lower(), 'unmapped') for t in titles if t and t.strip()}


class BrokenHost:
    def mapping_status(self, titles):
        raise RuntimeError('dashboard db unavailable')


class MuscleSplitStatusRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["RACKBOOK_DB_PATH"] = os.path.join(self.tmp, "test.db")
        self.client = TestClient(main.app)
        self.addCleanup(host_reader.register, None)

    def test_registered_host_reports_status_by_title(self):
        host_reader.register(FakeHost({'squat (barbell)': 'set', 'bench press': 'fallback'}))
        r = self.client.post('/api/muscle-split-status', json={'titles': ['Squat (Barbell)', 'Bench Press', 'New Move']})
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual({'squat (barbell)': 'set', 'bench press': 'fallback', 'new move': 'unmapped'}, r.json())

    def test_no_host_registered_shows_no_note_for_any_title(self):
        host_reader.register(None)
        r = self.client.post('/api/muscle-split-status', json={'titles': ['Squat (Barbell)']})
        self.assertEqual(200, r.status_code)
        self.assertEqual({}, r.json())

    def test_a_host_read_failure_shows_no_note_instead_of_an_error(self):
        host_reader.register(BrokenHost())
        r = self.client.post('/api/muscle-split-status', json={'titles': ['Squat (Barbell)']})
        self.assertEqual(200, r.status_code)
        self.assertEqual({}, r.json())

    def test_blank_titles_list_is_empty(self):
        host_reader.register(FakeHost({}))
        r = self.client.post('/api/muscle-split-status', json={'titles': []})
        self.assertEqual(200, r.status_code)
        self.assertEqual({}, r.json())


if __name__ == '__main__':
    unittest.main()
