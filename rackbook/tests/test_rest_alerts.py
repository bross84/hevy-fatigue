import concurrent.futures
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from rackbook import main, rest_alerts as alerts
from rackbook.database import get_db

DEVICE = "https://web.push.apple.com/test-device"
OTHER = "https://fcm.googleapis.com/test-tablet"


class RestAlertsTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(folder) / "logging.db")))
        alerts.initialize()
        self.sender = alerts.RecordingSender()
        for endpoint in (DEVICE, OTHER):
            alerts.subscribe(endpoint, "fixture-key", "fixture-auth")

    def schedule(self, endpoint=DEVICE, seconds=5, now=100):
        with patch.object(alerts.time, "time", return_value=now):
            self.assertTrue(alerts.schedule(endpoint, seconds, "Bench Press", "set 3 of 5"))

    def deliver(self, now, sender=None):
        with patch.object(alerts.time, "time", return_value=now):
            alerts.deliver_due(sender or self.sender)

    def statuses(self):
        with get_db() as db:
            return [r[0] for r in db.execute("SELECT status FROM rest_alerts ORDER BY id")]

    def test_replace_cancel_and_device_scope(self):
        self.schedule()
        self.schedule(seconds=20)
        self.schedule(OTHER)
        alerts.cancel(OTHER)
        self.deliver(106)
        self.assertEqual([], self.sender.calls)
        self.deliver(120)
        self.deliver(121)
        self.assertEqual(["cancelled", "sent", "cancelled"], self.statuses())
        self.assertEqual(1, len(self.sender.calls))
        sub, payload = self.sender.calls[0]
        self.assertEqual(DEVICE, sub["endpoint"])
        self.assertEqual({"title": "Rest's up", "body": "Bench Press, set 3 of 5"}, payload)

    def test_key_and_overdue_alerts_survive_restart(self):
        key = alerts.public_key()
        self.schedule()
        self.schedule(OTHER, seconds=6)
        alerts.initialize()
        self.assertEqual(key, alerts.public_key())
        self.deliver(166)
        self.assertEqual(["expired", "sent"], self.statuses())

    def test_unavailable_endpoints_removed_and_failures_terminal(self):
        for status, endpoint in ((404, DEVICE), (410, OTHER)):
            self.schedule(endpoint)
            self.deliver(105, lambda *_: status)
            self.assertFalse(alerts.schedule(endpoint, 10, "Bench", ""))
        alerts.subscribe(DEVICE, "key", "auth")
        self.schedule()
        self.deliver(105, lambda *_: 503)
        self.deliver(106)
        self.assertEqual(["failed"], self.statuses())
        self.assertFalse(self.sender.calls)

    def test_claim_committed_before_worker_io(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_send(*args):
            entered.set()
            release.wait(5)
            return self.sender(*args)

        self.schedule(now=time.time() - 5)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            first = pool.submit(alerts.deliver_due, slow_send)
            self.assertTrue(entered.wait(5))
            try:
                alerts.deliver_due(self.sender)
            finally:
                release.set()
            first.result()
        self.assertEqual(1, len(self.sender.calls))

    def test_routes_with_recording_sender(self):
        with patch.object(main.app.state, "rest_alert_sender", self.sender, create=True):
            with TestClient(main.app) as client:
                prefix = "/api/push/"
                self.assertTrue(client.get(prefix + "vapid-public-key").json()["public_key"])
                subscription = {"endpoint": DEVICE, "keys": {"p256dh": "key", "auth": "auth"}}
                self.assertEqual(204, client.post(prefix + "subscription", json=subscription).status_code)
                payload = dict(endpoint=DEVICE, remaining_seconds=30, exercise_title="Bench", next_set_label="")
                self.assertEqual(204, client.put(prefix + "rest-alert", json=payload).status_code)
                self.assertEqual(204, client.request("DELETE", prefix + "rest-alert", json={"endpoint": DEVICE}).status_code)
                self.assertEqual(422, client.put(prefix + "rest-alert", json={**payload, "remaining_seconds": -1}).status_code)
                self.assertEqual(204, client.put(prefix + "rest-alert", json={**payload, "remaining_seconds": 1}).status_code)
                deadline = time.monotonic() + 5
                while not self.sender.calls and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertEqual(1, len(self.sender.calls))
                self.assertEqual(204, client.request("DELETE", prefix + "subscription", json={"endpoint": DEVICE}).status_code)
                self.assertEqual(404, client.put(prefix + "rest-alert", json=payload).status_code)
