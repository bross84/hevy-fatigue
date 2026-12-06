# Plan: the server keeps the workout, Hevy keeps a backup (#145)

Written 2026-12-05 for an implementing agent. Read all of it before editing anything. Read
`CLAUDE.md`, `docs/hevy-context.md` and `docs/training-integration.md` first, as the repository requires.

## What Brian decided

Brian is the athlete and the repository owner. He is not a developer: report to him in plain training terms.

1. **The server saves first.** A workout saved on the Log page is saved on this server and counts in
   stress, history and recommendations right away. Hevy gets a copy afterward.
2. **Hevy down at save → back up later.** The save still succeeds. The Hevy copy is sent in the
   background and retried. The Log page says "Saved · backing up to Hevy".
3. **Sent but no answer → check, never resend.** If Hevy may have received a create but didn't confirm
   it, run a read-only lookup for an exact match and link it if found. Otherwise mark it "Hevy backup
   needs a check" with a manual **Send again** button. Never repost a create automatically.
4. **Two-way sync.** A change on the server is sent to Hevy as a full replacement (`PUT`). A change made
   in Hevy comes back through the events feed and is applied here.
5. **Conflicts → server wins.** If Hevy and the server both changed, the server's version is re-sent to
   Hevy, and the Session Log notes that a Hevy edit was replaced. Exact RPEs are never lost.
6. **Deletions → archive.** Deleted in Hevy: the workout leaves lists and stress, but a hidden archived
   copy is kept here and can be restored. Deleted on the server: Hevy's API has no delete, so the app
   tells Brian to delete the Hevy copy by hand.
7. **Workouts first.** Phase 1 covers workouts. Phase 2 covers new exercises. Phase 3 moves the exercise
   picker and history reads off Hevy and adds a Hevy switch.

## Hard rules for the implementing agent

- **Work only in the `dev` worktree** (`.claude/worktrees/dev`). Never touch `main`.
- **Never commit or push** unless Brian says so in chat for that phase. When he does, use one commit per
  phase on `dev`, a conventional message such as `feat(saves): local-first workouts (refs #145)`, and
  re-check the branch (`git branch --show-current` must print `dev`) right before committing.
- **Never use the real Hevy account or a real database in tests.** Use temporary SQLite and mock the
  client below the routes. `HEVY_WRITES_ENABLED` stays `0` everywhere except Brian's own cutover.
- **Never print** keys, encrypted values or key-file contents.
- **Keep the two databases apart.** The host (`DB_PATH`, SQLAlchemy) and logging (`RACKBOOK_DB_PATH`,
  sqlite3) never share tables. Host code reaches logging only through `training_integration.py`.
- **Never regenerate frozen trial records.** Keep TS pinning, TM behavior, low exact RPEs, canonical
  weights, keypad stability, timers, and marking a microcycle day complete only after the save.
- **Stop points** are marked **STOP**. At each one, report and wait for Brian's explicit answer.
- Use `trainingUrl` for training requests in the browser, package-relative imports, and the client
  factory from `credentials.py` for any Hevy client (never read or copy keys yourself).
- After any scripted edit to a big file (`static/index.html`, `rackbook/log.html`), check that no function is
  defined twice. `static/index.html` uses CRLF line endings: keep them.

## Words used below

- **Record key**: the ID that every local record of one workout is filed under. For workouts saved
  after this change, it is the save's `client_workout_id` (a UUID made by the Log page). For everything
  saved or imported before, it stays the Hevy workout ID. Past records are never rewritten.
- **Hevy link**: the Hevy workout ID stored next to a record key once Hevy has a copy.
- **Backup state**: where the Hevy copy stands: `queued`, `sending`, `backed_up`, `needs_check`,
  `rejected`, or `off` (writes disabled).

Existing columns named `hevy_workout_id` (logging tables) and `WorkoutSession.hevy_workout_id` /
`WorkoutLog.workout_id` (host) **keep their names** and now hold the record key. Renaming them would
touch dozens of queries for no gain. Document this in the ADR and in GLOSSARY.md.

---

## Step 0: preflight (STOP)

1. `git -C .claude/worktrees/dev status`. If #198's changes are still uncommitted, **STOP** and ask
   Brian: "#198 (Recent merged into Workouts) is still uncommitted. Commit it to dev before #145 starts?"
   Don't mix #198 into #145's work. Proceed only after #198 is committed or Brian says otherwise.
2. Run the full verification list from `CLAUDE.md` and record any baseline failures in your notes, so
   later failures can be told apart from them.

## Phase 1: workouts are local-first

### 1.1 Record the decision

- Add `docs/adr/0003-server-first-hevy-backup.md` in the style of 0002: status, the decision (the seven
  points above), why (Hevy outages, RPEs below 6 lost in Hevy, moving off Hevy long-term), what stays
  (frozen payload, `sending` before each create, no automatic repost of a create, read-only full-match
  lookup), considered options (keep Hevy-first: rejected; drop Hevy now: rejected, too early), and the
  record-key naming note.
- Replace this sentence block in **both** `CLAUDE.md` and `AGENTS.md` (keep them identical):

  > Every combined UI save supplies a persisted UUID and frozen payload. Commit sending before remote
  > I/O, remote ID before local effects, and all required local records plus journal completion
  > atomically. Never automatically repost sending or uncertain attempts. Reconciliation is read-only and
  > requires a full match. Trial and monitoring refresh run after required local commit and are nonblocking.

  with:

  > Every combined UI save supplies a persisted UUID and frozen payload. The server copy comes first:
  > all required local records plus journal completion commit atomically under the save's record key
  > before any Hevy I/O (ADR 0003). Hevy is a backup. Commit sending before each Hevy create, store the
  > Hevy ID only as a link, and never automatically repost a create that is sending or needs a check.
  > The Hevy lookup is read-only and requires a full match. Hevy updates are full PUT replacements and
  > may retry. Trial and monitoring refresh run after the required local commit and are nonblocking.

- Add **Record key**, **Hevy link**, **Backup state** and **Archived workout** to `GLOSSARY.md`.

### 1.2 Logging schema (rackbook/workout_saves.py `initialize()`)

Add columns to `workout_saves` with idempotent `ALTER TABLE ... ADD COLUMN` (follow the existing
migration pattern; `initialize()` must stay safe to run twice):

| column | meaning |
|---|---|
| `record_key TEXT UNIQUE` | key every local record uses |
| `backup_state TEXT` | `queued` / `sending` / `backed_up` / `needs_check` / `rejected` / `off` |
| `backup_attempts INTEGER NOT NULL DEFAULT 0` | sends or lookups tried |
| `next_backup_at TEXT` | when the worker may try again |
| `backup_error TEXT` | plain message for the UI, never a payload or credential |
| `local_revision INTEGER NOT NULL DEFAULT 1` | bumps on every server-side change |
| `backed_up_revision INTEGER` | revision Hevy last confirmed |
| `sent_hash TEXT` | hash of `normalized()` of the body Hevy last confirmed (echo detection) |
| `sync_note TEXT` | "Edited in Hevy on …" / "A Hevy edit on … was replaced by this app's copy" |
| `archived_at TEXT`, `archive_reason TEXT`, `archive_snapshot TEXT`, `hevy_delete_pending INTEGER DEFAULT 0` | archive (1.9) |
| `previous_hevy_ids TEXT` | JSON list of Hevy IDs this save was linked to before a restore |

Migrate existing rows once, in one transaction:

- `complete` → `record_key = hevy_workout_id`, `backup_state = 'backed_up'`, `backed_up_revision = 1`,
  `sent_hash` from the frozen `hevy_payload`.
- `remote_saved` → run the **old** `finalize` once (records keyed by the Hevy ID), then as `complete`.
- `prepared` or `rejected` → `record_key = client_workout_id`; they go through the new path on next save.
- `sending` or `uncertain` → `record_key = client_workout_id`. Write their local records now (1.3),
  then set `backup_state = 'needs_check'`. The lookup (1.4) links them. Never repost them.

`initialize()` keeps turning a leftover `sending` into `needs_check` (it used to become `uncertain`).

### 1.3 New save order (rackbook/workout_saves.py)

Rewrite `save(entry, client)` and `finalize`:

1. `prepare(entry)`: unchanged. It freezes the payload, validates it, and builds the Hevy body and TS rows.
2. **One transaction** (`BEGIN IMMEDIATE`): write every required local record under
   `record_key = client_workout_id`: `set_log.record`, `session_review.record`, `motivation.record`,
   `session_rpe.record`, `session_checkins.link_workout`, `session_advice.record_outcomes`,
   `training_max.record`, `mesocycles.complete`, `soreness.record`. Then set `state = 'complete'`,
   `backup_state = 'queued'` and `next_backup_at = now`. These are the same calls `finalize` makes today,
   only with the record key instead of the Hevy ID.
3. After the commit, each wrapped so a failure never undoes the save: `stress_service.invalidate`,
   `fatigue_trial.record_skips` / `complete_workout(record_key)`, the host write (1.5), then wake the
   backup worker (1.4).
4. Return `status()` with `backup_state`. A repeated save with the same UUID returns the stored status
   and never writes twice (keep the payload-hash check).

If the transaction fails, nothing is saved and the route returns an error. Saving again with the same
UUID is safe. The `credentials`/`client()` lookup moves out of `save()`: saving no longer needs Hevy at all.

Remove `finish_or_pending` and the `remote_saved` / `uncertain` branches from the new path. Keep
`reconcile` only as the manual "link this Hevy workout" action (1.4).

### 1.4 Backup worker (new rackbook/hevy_backup.py)

A small service with `run_once(client_factory, now=None)`, plus a daemon thread started from host
startup. Tests call `run_once` directly and never start the thread. It processes due rows
(`next_backup_at <= now`, `archived_at IS NULL`) one at a time, under a module lock.

**Create** (`hevy_workout_id IS NULL`, `backup_state = 'queued'`):

1. If writes are disabled (`HEVY_WRITES_ENABLED != '1'` or `RACKBOOK_READ_ONLY_PREVIEW == '1'`), set
   `backup_state = 'off'` and make no call. Rows in `off` go back to `queued` when writes are enabled
   (check at worker start).
2. Get the client. Missing credentials: stay `queued`, `backup_error = 'Add the Hevy key in Settings'`, back off.
3. Claim with `UPDATE ... SET backup_state='sending' WHERE ... AND backup_state='queued'` and **commit
   before** calling Hevy.
4. `create_workout(frozen hevy_payload)` and classify the outcome:
   - Success with a non-empty ID → **link** (below).
   - `WorkoutNotSent`, `httpx.ConnectError` or `httpx.ConnectTimeout` (nothing reached Hevy) → back to
     `queued`, `backup_attempts += 1`, back off.
   - HTTP 400/401/403/404/405/413/415/422 → `rejected`, with `rejection_reason()` as `backup_error`.
   - Anything else (timeout after sending, 429, 5xx, bad response) → `needs_check`.
   - Back-off schedule: 1, 5, 15 and 60 minutes, then every 60 minutes.
5. **Link**: in one transaction, store `hevy_workout_id`, set `backed_up_revision = local_revision`,
   `sent_hash`, `backup_state = 'backed_up'` and clear `backup_error`. Then call
   `training_integration.relink(hevy_id, record_key)` (1.6) without blocking.

**Update** (`hevy_workout_id` set and `local_revision > backed_up_revision`):

- Build the full body from the current local copy (same builder as `prepare`) and add
  `update_workout(workout_id, body)` to `rackbook/hevy_client.py` (`PUT /v1/workouts/{id}`, same
  write gate as `create_workout`, raise `WorkoutNotSent` when disabled).
- A PUT replaces the whole workout, so retrying is safe: on any failure stay `queued` and back off. On
  404 (the Hevy copy is gone), set `needs_check` with "Hevy copy not found". On success, set
  `backed_up_revision`, `sent_hash` and `backed_up`.

**Needs check** (read-only):

- Page through `list_workouts` newest first until the workouts are older than the save's start time
  minus one day. Compare `normalized(expected) == normalized(actual)` (reuse `normalized()`), skipping
  IDs already linked to another save.
- Exactly one match → **link**. No match → stay `needs_check` and look again at 1, 10 and 60 minutes
  (at most 5 automatic lookups in total). More than one match → stay `needs_check` with
  "More than one Hevy workout matches; choose one".
- Never create anything from this state automatically.

**Manual routes** in `rackbook/main.py` (explicit request models, service logic in `hevy_backup.py`):

- `POST /workout-saves/{id}/backup/send-again`: only for `needs_check` or `rejected`. This is Brian's
  explicit tap. It runs the create flow once.
- `POST /workout-saves/{id}/backup/link` `{hevy_workout_id}`: full-match link (today's `reconcile`).
- `GET /workout-saves/{id}`: add `backup_state`, `backup_error` and `sync_note` to the response.

### 1.5 The dashboard reads the local save directly

- In `importer.py`, split `_process_workout(db, workout, canonical_map)` into a reusable
  `apply_workout(db, workout, canonical_map, *, workout_key, source)`. The Hevy path calls it with
  `workout_key = <translated id>` (1.6) and `source = 'hevy'`. Hevy-imported behavior must not change.
- Add `source` (`'hevy'` default, `'app'`) to `WorkoutSession` using the `init_db()` column-migration
  pattern #198 used for `description`.
- In `training_integration.py`, add `record_local_workout(record_key, workout)`: open a host session,
  load the canonical map, call `apply_workout(..., source='app')`, run `_fill_srpe_from_log`, commit,
  then `monitoring_status(record_key, 'complete')`, or `'failed'` on error.
- Build `workout` in rackbook from the frozen entry, shaped like a Hevy workout: `id = record_key`,
  title, description, start/end, and exercises with `exercise_template_id`, `title`, `notes` and sets
  (`index`, `type`, `weight_kg`, `reps`, `rpe`). **Use the RPE from the frozen Hevy body, not the exact
  entry RPE.** Exact local RPEs belong only to logging (that's the separate issue #231).
- Replace the post-save `request_monitoring_refresh(remote_id)` call with `record_local_workout`.
  Saving must never wait on a Hevy pull.

### 1.6 Importer translation, echoes and Hevy edits (host)

Add to `training_integration.py` (each a thin call into a new `rackbook/hevy_links.py`):
`record_key_for_hevy(hevy_id)` (linked key, or the Hevy ID itself), `link_for_hevy(hevy_id)` (the
save row or `None`), `pending_match(workout)` (an unlinked save in `sending`/`needs_check` whose
normalized body matches), `relink(hevy_id, record_key)`, and `apply_hevy_update(record_key, workout)`.

In the importer, for every Hevy workout (full and incremental):

1. **Archived**: if the Hevy ID or its record key is archived (1.9), skip it.
2. **Linked app workout**:
   - `hash(normalized(workout)) == sent_hash` → our own echo: skip.
   - Different, and the server has unsent changes (`local_revision > backed_up_revision`, or
     `backup_state` in `queued`/`sending`) → **server wins**: skip applying, make sure the row is
     `queued` for a PUT, and set `sync_note = 'A Hevy edit on <date> was replaced by this app's copy'`.
   - Different, with no unsent server changes → **Hevy edit accepted**:
     - `apply_hevy_update` rewrites that workout's `logged_sets` from Hevy's copy. It keeps each
       local exact RPE where the set still matches by position, reps and type, and Hevy's RPE is
       empty or equals the RPE we sent (reuse the matching rules in `set_log.overlay_exact_rpe`).
     - It updates `sent_hash` and the frozen `hevy_payload`, and sets
       `sync_note = 'Edited in Hevy on <date>'`.
     - Then `apply_workout(..., workout_key=record_key, source='app')` on the host.
     - Training max records, check-ins and microcycle completion are **not** recalculated from a Hevy
       edit. Say so in the docs.
3. **Unlinked, but `pending_match`** → skip importing it (avoids a duplicate) and set that save's
   `next_backup_at = now` so the lookup links it.
4. **Otherwise** → import as today under the Hevy ID.

`relink(hevy_id, record_key)` deletes any host rows filed under the Hevy ID and re-applies the local
copy under the record key. It's the one place a duplicate gets cleaned up.

**Deleted events**: linked app workout → archive with reason `deleted_in_hevy`, or clear
`hevy_delete_pending` if it was already archived here. Unlinked → host archive (1.9) instead of today's
plain delete.

### 1.7 Full sync must not lose app-saved work

`trigger_sync_full` / `initial_import` still wipe and re-import, but:

- Imported Hevy workouts go through the translation in 1.6, so linked ones land under their record keys.
- After the re-import, call `training_integration.replay_local_workouts(db)`, which re-applies every
  non-archived app-saved workout from local records. That covers saves not yet in Hevy, and it means
  the server's copy wins.
- Never touch the archive table. Skip archived Hevy IDs.
- `store_preserved_session_fields` keeps working, because it's keyed by the same column, which now
  holds the record key.

### 1.8 History that still comes from Hevy

Until Phase 3, three logging routes build history from `client.exercise_history(...)`:
`/hevy/exercise-state/{id}` (next-weight recommendations), `/progress/data` and
`/movement-stress/{id}/history`. A workout that isn't backed up yet would be missing from them.

- Add `set_log.with_local_saves(entries, exercise_template_id)`. It appends app-saved sets whose Hevy
  link isn't among the entries' workout IDs (not backed up yet, or not in that page), shaped like Hevy
  entries, in date order. Call it in all three routes, before the existing `overlay_exact_rpe` /
  `merge_history`.
- Change `overlay_exact_rpe` / `overlay_summary_rpe` to match logged rows by **Hevy link** (translate
  the record key through `hevy_links`). New rows are no longer filed under the Hevy ID.
- If the Hevy call fails, these three routes fall back to local history only (logged sets plus
  `with_local_saves`) and say "Hevy unavailable; showing this app's saved sets", instead of failing.

**Inventory task**: `grep -rn hevy_workout_id rackbook/*.py` and `grep -rn "workout_id" importer.py main.py`.
For every read, write in your notes whether it needs the **record key** (local joins: most of them) or a
**real Hevy ID** (calls to Hevy, matching Hevy history). Fix each Hevy-ID use to translate through
`hevy_links`. Known Hevy-ID uses: `workout_repair.py`, `rpe_history.py`, the overlays, `/hevy/workouts`.
Paste the inventory into the phase report.

### 1.9 Archive and restore

Host, in a new table `archived_workouts` in `database.py`: `id`, `workout_key`, `hevy_workout_id`,
`reason` (`deleted_in_hevy` / `deleted_here`), `archived_at`, `session_json`, `logs_json`.

- `archive_host(db, key, reason, hevy_id)` snapshots the `WorkoutSession` row and its `WorkoutLog` rows
  to JSON and deletes them from the live tables, in one transaction. Moving rows out (instead of adding
  an "archived" flag) means no stress, list or chart query needs to change.
- `restore_host(db, archived_id)` puts them back.

Logging, through the `workout_saves` archive columns:

- Archiving moves the workout's `logged_sets` rows into `archive_snapshot` (JSON) and deletes them, so
  per-lift history and stress ignore it.
- Session RPE, review, check-ins, soreness, training max and microcycle completion stay as the history
  of what happened. The archived view lists them. Brian can undo a microcycle completion with the
  existing Undo.

Routes (logging for app-saved workouts, host for Hevy-only ones):

- **Delete workout** (Session Log, Show Details, with a confirm step): archive with reason
  `deleted_here`. If a Hevy copy exists, set `hevy_delete_pending = 1` and show: "Hevy's API can't delete
  workouts. Open Hevy and delete '<title>' from <date> by hand."
- **Restore** (Workouts tab, "Archived workouts (n)", collapsed):
  - `deleted_here` with the Hevy copy still there: put the records back and keep the link (PUT if the
    revision differs).
  - `deleted_in_hevy`, app-saved: put the records back, move the old Hevy ID into `previous_hevy_ids`,
    clear the link, and set `queued`, so the worker makes a new Hevy copy. This is a new
    create from Brian's tap, not a repost.
  - Hevy-only and deleted in Hevy: host rows come back and are marked "not in Hevy". There's no local
    record to back up from.
- The worker and the importer ignore archived rows (1.4, 1.6).

### 1.10 Screens (STOP for a mockup first)

Per Brian's standing rule, show a before/after mockup and get a yes **before** editing any screen.
Mock up:

- **Log page done screen**: "Saved · backing up to Hevy", which changes to "Saved · backed up to Hevy"
  by checking `GET /workout-saves/{id}` a few times. "Hevy backup is off" when writes are disabled.
- **`rackbook/static/save-recovery.js`**: replace the old remote-saved and unknown screens with backup
  states.
  - Needs a check: "Saved here. Hevy backup needs a check", with **Check Hevy** (lookup now) and **Send
    again** (confirm: "Only if this workout isn't already in Hevy").
  - Rejected: Hevy's reason plus **Send again**.
  - Bump its `?v=` cache number.
- **Session Log row chip** (`static/index.html`): "Backing up to Hevy" / "Hevy backup needs a check" /
  "Not in Hevy". The `sync_note` shows in Show Details. Add the **Delete workout** button and the
  **Archived workouts** section.

**STOP** after the mockup. Build only after Brian says yes.

### 1.11 Tests (temporary SQLite, mocked Hevy client only)

Add `rackbook/tests/test_local_first_saves.py`, `rackbook/tests/test_hevy_backup.py`,
`tests/test_local_first_import.py` and a JS test for the new states. Cover at least:

- A save with Hevy unreachable or no credentials: every local record exists under the UUID, the
  dashboard shows the session, `backup_state = 'queued'`, and Hevy was never called.
- Same UUID saved twice → one set of records.
- Worker: success links; `WorkoutNotSent`/`ConnectError` re-queue; 422 → rejected; timeout or 500 →
  `needs_check`; a lookup with exactly one match links; zero or two matches don't; `needs_check` never
  creates; a crash while `sending` becomes `needs_check` on startup.
- PUT retry is allowed; 404 → `needs_check`.
- Importer: echo skipped; Hevy edit applied and keeps exact RPEs below 6; conflict → server wins,
  queued, note set; `pending_match` skipped then linked with no duplicate; deleted event archives.
- Full sync keeps a not-yet-backed-up save and doesn't bring back an archived one.
- Archive/restore round trip on both databases; restoring after a Hevy delete queues a new create.
- Exercise state/progress/stress include a not-yet-backed-up workout once, and once again after it's
  backed up (not twice); with Hevy failing, they fall back to local.
- Migration of each legacy state (1.2), run twice.
- Existing suites still pass. Update assertions that encoded the old order (remote ID before local
  records) to the new rule, and say which ones in the report. Don't weaken any other assertion.

### 1.12 Docs, rollout and rollback

- Update `docs/hevy-context.md`, `docs/training-integration.md`, `docs/training-verification.md` and
  `static/docs.html` (if it describes saving) for the new order, backup states, two-way sync, archive
  and what a Hevy edit does not recalculate.
- `docs/training-cutover.md`:
  - Before deploying, back up both databases and the key file (keep the old rollback material).
  - Turn on `HEVY_WRITES_ENABLED=1` only at Brian's cutover.
  - Check that the first real save shows "backed up to Hevy" and appears once in Hevy and once on the
    dashboard.
  - Rollback is to restore the pre-cutover backups. Workouts saved after cutover come back from Hevy by
    a full sync once they were backed up (their RPEs below 6 survive only in the new build's logging
    database). Before rolling back, list them with `python -m rackbook.hevy_backup --report`, which is
    read-only and prints dates, titles and backup states only.
- Run the whole verification list from `CLAUDE.md`, every `rackbook/tests/*.cjs`, a Docker build and
  startup, and the mocked browser checks (phone and laptop widths). Previews follow the repo rules
  (`127.0.0.1:8135`, the existing dev container), with `HEVY_WRITES_ENABLED=0`.

**STOP: Phase 1 report.** Tell Brian in plain terms what changed, what was verified by automation, what
still needs a real-phone/real-data check, the 1.8 inventory, and any baseline failures. Ask whether to
commit Phase 1 to `dev`. Don't start Phase 2 until he says so.

---

## Phase 2: new exercises are usable before Hevy has them

Start only after Brian approves Phase 1. Re-read this section against the code as it is then.

- **Local first.** `exercise_creation.create` commits the local exercise and its local effects
  (`exercise_refs`, the catalog entry) under the **local exercise ID** in one transaction. The exercise
  can be picked and logged immediately, with no Hevy call and no writes-enabled requirement. The
  duplicate-name check stays.
- **Backup.** `exercise_creations` gets the same backup columns and states as 1.2 (create-only, since
  Hevy's API has no update or delete for exercise templates).
  - Create: claim `sending`, commit, then `POST /v1/exercise_templates`.
  - Uncertain results become `needs_check`. The lookup reuses today's `reconcile` match (exact
    title/type/equipment/muscles, not among `before_ids`). Never repost automatically.
  - On a link, store `hevy_id` through `local_exercises.link_hevy`.
- **Record key for exercises.** New exercises keep the local ID in every record
  (`logged_sets.exercise_template_id`, TM, refs). Older ones keep their Hevy IDs. Calls to Hevy
  translate through the link. A local-only exercise has local history only.
- **Workouts that use a local-only exercise** wait in `queued` with "Waiting for the new exercise to
  reach Hevy". At send time the worker rebuilds the Hevy body with each local exercise ID mapped to
  its Hevy ID, stores that as the new frozen `hevy_payload`, and only then claims `sending`. Exercise
  backups run before workout backups in each worker pass.
- **Renames** change only the server's name. Show "Hevy keeps the original name" next to it.
- Tests, docs, ADR note and the full verification list, as in Phase 1.

**STOP: Phase 2 report**, then wait for commit approval.

## Phase 3: the picker and history move off Hevy, plus a Hevy switch

Start only after Brian approves Phase 2.

- The **exercise picker** reads the local catalog (`local_exercises` plus the mirrored
  `hevy_exercise_cache`). Refreshing from Hevy becomes a background sync, never a page-load requirement.
- **Recent workouts** (`GET /hevy/workouts`, `rackbook/main.py`, and its callers) read saved workouts
  from the server: app saves plus host-imported history.
- **History reads** for exercise state, progress and movement stress come from local data first
  (`logged_sets` plus host `WorkoutLog` for Hevy-only past workouts). They stop calling
  `exercise_history` on page load. The 1.8 merge becomes the main path.
- **Settings → Hevy backup** (host Settings, `/#settings`; mockup first):
  - On (default).
  - Paused: the queue is kept and nothing is sent or imported.
  - Off: no backup and no import. The queue is kept so switching back on resumes it.
  - Show the counts of queued, needs-check and rejected backups.
- Tests, docs (including what still depends on Hevy afterwards), ADR note and the full verification list.

**STOP: Phase 3 report.** Ask whether to commit. Close #145 only when Brian confirms (`closes #145` in
the final commit message, or by hand).

## Out of scope

- Production cutover, container changes, or any deploy (Brian does it from `docs/training-cutover.md`).
- Sending exact RPEs below 6 to the host dashboard (#231).
- Deleting workouts in Hevy through the API (it doesn't exist).
