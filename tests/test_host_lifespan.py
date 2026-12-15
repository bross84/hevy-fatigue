import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class HostLifespanTests(unittest.TestCase):
    def run_isolated(self, script, *args):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'),
                   'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
                   'HEVY_FATIGUE_DB_PATH': str(Path(folder) / 'host.db'),
                   'FERNET_KEY_PATH': str(Path(folder) / 'app.key'),
                   'HEVY_BACKUP_WORKER': '0', 'HEVY_WRITES_ENABLED': '0'}
            result = subprocess.run([sys.executable, '-c', script, *args], env=env,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_host_order_sender_and_exception_cleanup(self):
        self.run_isolated('''
from fastapi.testclient import TestClient
from unittest.mock import patch
import main
from rackbook import rest_alerts

events = []
sender = object()
def start(app):
    events.append('alerts start')
    app.state.active_rest_sender = sender
async def stop(app):
    events.append('alerts stop')
with patch.object(main, 'startup', side_effect=lambda: events.append('startup')), \\
     patch.object(rest_alerts, 'start', side_effect=start), \\
     patch.object(rest_alerts, 'stop', side_effect=stop):
    try:
        with TestClient(main.app):
            events.append('serving')
            assert main.training_app.state.active_rest_sender is sender
            raise RuntimeError('test shutdown')
    except RuntimeError as exc:
        assert str(exc) == 'test shutdown'
assert events == ['startup', 'alerts start', 'serving', 'alerts stop'], events
''')

    def test_preview_fixture_layers(self):
        script = '''
import importlib, sys
from fastapi.testclient import TestClient
from rackbook.database import get_db

preview = importlib.import_module('tools.' + sys.argv[1])
import main
from tools.preview_app import _preview_seeds
assert [fn.__name__ for fn in _preview_seeds] == sys.argv[2].split(','), _preview_seeds
with TestClient(preview.app) as client:
    assert client.get('/training/log').status_code == 200
    with get_db() as db:
        assert db.execute("SELECT 1 FROM hevy_exercise_cache WHERE id='sq'").fetchone()
        if sys.argv[1] == 'plan_change_preview':
            assert db.execute("SELECT COUNT(*) FROM hevy_exercise_cache WHERE id IN ('rdl', 'face')").fetchone()[0] == 2
    if sys.argv[1] == 'weekly_compact_preview':
        assert client.get('/mock/weekly-size').status_code == 200
    if sys.argv[1] in ('coaching_preview', 'dashboard_preview', 'joint_preview', 'plan_change_preview'):
        from database import DailyReadiness
        with main.SessionLocal() as db:
            assert db.query(DailyReadiness).count() > 0
'''
        previews = {
            'preview_app': 'seed',
            'coaching_preview': 'seed,seed_coaching',
            'dashboard_preview': 'seed,seed_dashboard',
            'joint_preview': 'seed,seed_joint_rise',
            'plan_change_preview': 'seed,seed_coaching,library',
            'weekly_compact_preview': 'seed,seed_coaching,seed_large_week',
        }
        for module, seeds in previews.items():
            with self.subTest(module=module):
                self.run_isolated(script, module, seeds)

    def test_preview_seed_failure_stops_alerts(self):
        self.run_isolated('''
from fastapi.testclient import TestClient
from unittest.mock import patch
from tools import preview_app
from rackbook import rest_alerts

def fail():
    raise RuntimeError('fixture failure')
preview_app._preview_seeds.append(fail)
with patch.object(rest_alerts, 'stop', wraps=rest_alerts.stop) as stop:
    try:
        with TestClient(preview_app.app):
            raise AssertionError('startup should fail')
    except RuntimeError as exc:
        assert str(exc) == 'fixture failure'
    stop.assert_awaited_once_with(preview_app.app)
''')


if __name__ == '__main__':
    unittest.main()
