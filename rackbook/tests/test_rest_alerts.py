import asyncio
import base64
import concurrent.futures
import os
from pathlib import Path
import tempfile
import threading
import time
import types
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

    def test_real_signing_and_encryption_before_http(self):
        from requests import Response
        result = Response()
        result.status_code = 201
        subscription = {"endpoint": DEVICE, "keys": {
            "auth": base64.urlsafe_b64encode(os.urandom(16)).decode().rstrip("="),
            "p256dh": alerts.public_key()}}
        with patch("requests.sessions.Session.send", return_value=result) as send:
            self.assertEqual(201, alerts.web_push(subscription, {"title": "Test"}))
        request = send.call_args.args[0]
        self.assertEqual(DEVICE, request.url)
        self.assertTrue(request.headers.get("Authorization"))
        self.assertEqual("aes128gcm", request.headers["Content-Encoding"])
        self.assertEqual("30", request.headers["TTL"])
        self.assertEqual("high", request.headers["Urgency"])

    def test_diagnostics_preserve_pending_rest(self):
        self.schedule()
        for code, status in [(201, "accepted"), (403, "failed"), (410, "missing")]:
            self.assertEqual(status, alerts.send_test(DEVICE, lambda *_: code)["status"])
        self.assertEqual(["pending"], self.statuses())

    def test_automatic_completion_has_one_owner(self):
        with patch.object(alerts.time, "time", return_value=100):
            first = alerts.schedule(DEVICE, 5, "", "", automatic=True)
            second = alerts.schedule(DEVICE, 5, "", "", automatic=True)
        self.deliver(106)
        self.assertFalse(alerts.claim_foreground(OTHER, second))
        self.assertFalse(alerts.claim_foreground(DEVICE, first))
        self.assertTrue(alerts.claim_foreground(DEVICE, second))
        self.assertFalse(alerts.claim_foreground(DEVICE, second))
        self.deliver(108)
        self.assertEqual([], self.sender.calls)
        with patch.object(alerts.time, "time", return_value=110):
            third = alerts.schedule(DEVICE, 5, "", "", automatic=True)
        self.deliver(117, lambda *_: self.assertFalse(alerts.claim_foreground(DEVICE, third)) or 201)
        self.assertEqual(["cancelled", "cancelled", "sent"], self.statuses())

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

    def test_unavailable_endpoint_logs_status_and_removal_without_secrets(self):
        self.schedule()
        with self.assertLogs(alerts.log, "WARNING") as logged:
            self.deliver(105, lambda *_: 410)
        text = "\n".join(logged.output)
        self.assertIn("410", text)
        self.assertIn("removed", text)
        for secret in (DEVICE, "fixture-key", "fixture-auth"):
            self.assertNotIn(secret, text)
        self.assertFalse(alerts.schedule(DEVICE, 10, "Bench", ""))

    def test_other_failures_log_status_and_stay_failed(self):
        self.schedule()
        with self.assertLogs(alerts.log, "WARNING") as logged:
            self.deliver(105, lambda *_: 403)
        text = "\n".join(logged.output)
        self.assertIn("403", text)
        self.assertNotIn(DEVICE, text)
        self.assertEqual(["failed"], self.statuses())
        self.assertTrue(alerts.schedule(DEVICE, 10, "Bench", ""))

    def test_sender_exception_logs_class_name_only(self):
        self.schedule()

        def broken(subscription, payload):
            raise ConnectionError(subscription["endpoint"])

        with self.assertLogs(alerts.log, "WARNING") as logged:
            self.deliver(105, broken)
        text = "\n".join(logged.output)
        self.assertIn("ConnectionError", text)
        self.assertNotIn(DEVICE, text)
        self.assertEqual(["failed"], self.statuses())

    def test_recording_sender_startup_warns(self):
        for flag in ("RACKBOOK_READ_ONLY_PREVIEW", "REST_ALERTS_RECORD_ONLY"):
            with self.subTest(flag=flag), patch.dict(os.environ, {flag: "1"}):
                app = types.SimpleNamespace(state=types.SimpleNamespace())

                async def run():
                    with self.assertLogs(alerts.log, "WARNING") as logged:
                        alerts.start(app)
                    await alerts.stop(app)
                    return logged.output

                output = asyncio.run(run())
                self.assertIn("recording sender", "\n".join(output))

    def test_real_sender_startup_is_quiet(self):
        with patch.dict(os.environ, {"RACKBOOK_READ_ONLY_PREVIEW": "0", "REST_ALERTS_RECORD_ONLY": "0"}):
            app = types.SimpleNamespace(state=types.SimpleNamespace())

            async def run():
                with self.assertNoLogs(alerts.log, "WARNING"):
                    alerts.start(app)
                await alerts.stop(app)

            asyncio.run(run())

    def test_new_key_generation_warns_once(self):
        alerts.key_path().unlink()
        with self.assertLogs(alerts.log, "WARNING") as logged:
            alerts.initialize()
        text = "\n".join(logged.output)
        self.assertIn("turn rest alerts on again", text)
        self.assertNotIn("PRIVATE KEY", text)
        with self.assertNoLogs(alerts.log, "WARNING"):
            alerts.initialize()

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
                self.assertEqual({"status": "preview"}, client.post(prefix + "test", json={"endpoint": DEVICE}).json())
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
