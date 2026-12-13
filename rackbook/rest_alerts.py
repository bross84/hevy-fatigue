"""Device-scoped, single-attempt rest notifications in the logging database."""
import asyncio
import base64
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .config import database_path
from .database import get_db

MAX_LATENESS = 60
log = logging.getLogger(__name__)


def key_path():
    return database_path().with_name("rest-alert-vapid.pem")


def initialize():
    with get_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL, auth TEXT NOT NULL, created_at REAL NOT NULL,
                last_success_at REAL);
            CREATE TABLE IF NOT EXISTS rest_alerts (
                id INTEGER PRIMARY KEY, subscription_id INTEGER NOT NULL
                    REFERENCES push_subscriptions(id) ON DELETE CASCADE,
                due_at REAL NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','sent','cancelled','failed','expired')),
                created_at REAL NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS rest_one_pending
                ON rest_alerts(subscription_id) WHERE status='pending';
            CREATE INDEX IF NOT EXISTS rest_due ON rest_alerts(due_at) WHERE status='pending';
        """)
        db.execute("BEGIN IMMEDIATE")
        path = key_path()
        if path.exists():
            return
        private = ec.generate_private_key(ec.SECP256R1())
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                tmp.write(private.private_bytes(serialization.Encoding.PEM,
                          serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
                tmp.flush()
                os.fsync(tmp.fileno())
            # Initialization holds the logging DB write lock until the complete key is visible.
            os.replace(tmp.name, path)
            log.warning("Rest alert VAPID key was generated. Subscriptions made with an earlier key stop "
                        "working; turn rest alerts on again on each device.")
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def public_key():
    private = serialization.load_pem_private_key(key_path().read_bytes(), password=None)
    point = private.public_key().public_bytes(serialization.Encoding.X962,
                                              serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(point).decode().rstrip("=")


def valid_endpoint(endpoint):
    # Only send to browser push providers, never to arbitrary client-supplied hosts.
    try:
        url = urlsplit(endpoint)
        host = url.hostname or ""
        return (url.scheme == "https" and url.port in (None, 443)
                and url.netloc == host + (":443" if url.port else "")
                and not url.fragment and url.path.startswith("/")
                and (host in ("fcm.googleapis.com", "web.push.apple.com")
                     or host.endswith((".push.apple.com", ".push.services.mozilla.com",
                                       ".notify.windows.com"))))
    except ValueError:
        return False


def subscribe(endpoint, p256dh, auth):
    with get_db() as db:
        db.execute("""INSERT INTO push_subscriptions(endpoint,p256dh,auth,created_at)
            VALUES (?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET
            p256dh=excluded.p256dh, auth=excluded.auth""", (endpoint, p256dh, auth, time.time()))


def unsubscribe(endpoint):
    with get_db() as db:
        db.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (endpoint,))


def cancel(endpoint):
    with get_db() as db:
        db.execute("""UPDATE rest_alerts SET status='cancelled' WHERE status='pending'
            AND subscription_id=(SELECT id FROM push_subscriptions WHERE endpoint=?)""", (endpoint,))


def schedule(endpoint, remaining_seconds, exercise_title, next_set_label, automatic=False):
    now = time.time()
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        sub = db.execute("SELECT id FROM push_subscriptions WHERE endpoint=?", (endpoint,)).fetchone()
        if sub is None:
            return False
        db.execute("UPDATE rest_alerts SET status='cancelled' WHERE subscription_id=? AND status='pending'",
                   (sub["id"],))
        body = ", ".join(filter(None, (exercise_title, next_set_label)))
        # Leave a short window for the visible logger to claim the completion.
        due = now + remaining_seconds + (2 if automatic else 0)
        row = db.execute("""INSERT INTO rest_alerts(subscription_id,due_at,title,body,status,created_at)
            VALUES (?,?,?,?,'pending',?)""", (sub["id"], due, "Rest's up", body, now))
        return row.lastrowid


def claim_foreground(endpoint, alert_id):
    # The worker transitions out of pending before any network I/O. A late
    # claim or an old tab cannot cancel a newer rest or duplicate a sent push.
    with get_db() as db:
        return db.execute("""UPDATE rest_alerts SET status='cancelled'
            WHERE id=? AND status='pending' AND subscription_id=(
                SELECT id FROM push_subscriptions WHERE endpoint=?)""",
            (alert_id, endpoint)).rowcount == 1


class RecordingSender:
    def __init__(self):
        self.calls = []

    def __call__(self, subscription, payload):
        self.calls.append((subscription, payload))
        return 201


def web_push(subscription, payload):
    from pywebpush import WebPushException, webpush
    from py_vapid import Vapid
    signer = Vapid.from_file(private_key_file=str(key_path()))
    # py-vapid's strict contact regex rejects HTTPS paths. Only use this
    # signer with the fixed project contact below, never a supplied subject.
    signer.conf["no-strict"] = True
    try:
        result = webpush(subscription_info=subscription, data=json.dumps(payload),
                         vapid_private_key=signer,
                         vapid_claims={"sub": "https://github.com/bross84/hevy-fatigue"},
                         ttl=30, headers={"Urgency": "high"}, timeout=5)
        return result.status_code
    except WebPushException as exc:
        return exc.response.status_code if exc.response is not None else 0


def send_test(endpoint, sender):
    with get_db() as db:
        row = db.execute("SELECT p256dh,auth FROM push_subscriptions WHERE endpoint=?",
                         (endpoint,)).fetchone()
    if not row:
        return {"status": "missing"}
    if isinstance(sender, RecordingSender):
        return {"status": "preview"}
    try:
        code = sender({"endpoint": endpoint, "keys": dict(row)},
                      {"title": "Rest alert test", "body": "Your rest alerts are connected.", "test": True})
    except Exception as exc:
        log.warning("Rest alert test failed: %s", type(exc).__name__)
        return {"status": "failed"}
    if code in (404, 410):
        return {"status": "missing"}
    return {"status": "accepted" if 200 <= code < 300 else "failed", "code": code}


def deliver_due(sender):
    while True:
        now = time.time()
        with get_db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE rest_alerts SET status='expired' WHERE status='pending' AND due_at<?",
                       (now - MAX_LATENESS,))
            row = db.execute("""SELECT a.*, s.endpoint,s.p256dh,s.auth FROM rest_alerts a
                JOIN push_subscriptions s ON s.id=a.subscription_id
                WHERE a.status='pending' AND a.due_at<=? ORDER BY a.due_at LIMIT 1""", (now,)).fetchone()
            if row is None:
                return
            # A crash during delivery leaves a terminal failure, never a replayable row.
            db.execute("UPDATE rest_alerts SET status='failed' WHERE id=?", (row["id"],))
        subscription = {"endpoint": row["endpoint"], "keys": {"p256dh": row["p256dh"], "auth": row["auth"]}}
        try:
            code = sender(subscription, {"title": row["title"], "body": row["body"]})
        except Exception as exc:
            log.warning("Rest alert delivery failed: %s", type(exc).__name__)
            continue
        if not 200 <= code < 300:
            log.warning("Rest alert delivery failed: push service answered %s", code)
        with get_db() as db:
            if code in (404, 410):
                log.warning("Rest alert subscription removed: push service answered %s", code)
                db.execute("DELETE FROM push_subscriptions WHERE id=?", (row["subscription_id"],))
            elif 200 <= code < 300:
                db.execute("UPDATE rest_alerts SET status='sent' WHERE id=?", (row["id"],))
                db.execute("UPDATE push_subscriptions SET last_success_at=? WHERE id=?",
                           (time.time(), row["subscription_id"]))


def start(app):
    sender = getattr(app.state, "rest_alert_sender", None)
    if sender is None:
        record_only = any(os.getenv(flag) == "1" for flag in ("RACKBOOK_READ_ONLY_PREVIEW", "REST_ALERTS_RECORD_ONLY"))
        if record_only:
            log.warning("Rest alerts use the recording sender (RACKBOOK_READ_ONLY_PREVIEW or "
                        "REST_ALERTS_RECORD_ONLY is set): nothing will reach any phone.")
        sender = RecordingSender() if record_only else web_push
    stop = asyncio.Event()

    async def run():
        while not stop.is_set():
            try:
                await asyncio.to_thread(deliver_due, sender)
            except Exception:
                log.warning("Rest alert delivery check failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass
    app.state.rest_alert_stop = stop
    app.state.rest_alert_task = asyncio.create_task(run())
    app.state.active_rest_sender = sender


async def stop(app):
    app.state.rest_alert_stop.set()
    await app.state.rest_alert_task
