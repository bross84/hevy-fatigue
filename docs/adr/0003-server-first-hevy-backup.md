# The server saves the workout first and Hevy keeps a backup

Status: accepted 2026-12-05 (issue #145). Phase 1 (workouts) implemented in the working tree; exercises (Phase 2) and the
the picker, history reads and a Hevy switch are Phase 3 (built).

Supersedes the "remote ID before local effects" order of the combined save. Builds on the frozen-payload save journal.

## Decision

1. **The server saves first.** A workout saved on the Log page is saved on this server and counts in stress, history and
   recommendations right away. Hevy gets a copy afterward.
2. **Hevy down at save: back up later.** The save still succeeds. The Hevy copy is sent in the background and retried. The
   Log page says "Saved · backing up to Hevy".
3. **Sent but no answer: check, never resend.** If Hevy may have received a create but did not confirm it, a read-only
   lookup looks for an exact match and links it if found. Otherwise the save is marked "Hevy backup needs a check" with a
   manual **Send again** button. A create is never reposted automatically.
4. **Two-way sync.** A change on the server is sent to Hevy as a full replacement (`PUT`). A change made in Hevy comes back
   through the events feed and is applied here.
5. **Conflicts: server wins.** If Hevy and the server both changed, the server's version is re-sent to Hevy and the Session
   Log notes that a Hevy edit was replaced. Exact RPEs are never lost.
6. **Deletions: archive.** Deleted in Hevy: the workout leaves lists and stress, but a hidden archived copy is kept here and
   can be restored. Deleted on the server: Hevy's API has no delete, so the app tells the athlete to delete the Hevy copy by
   hand.
7. **Workouts first.** Phase 1 covers workouts, Phase 2 new exercises, Phase 3 the picker, history reads and a Hevy switch.

## Why

- Hevy outages and slow replies used to leave a finished workout in limbo (`uncertain`, `remote_saved`) at the gym.
- Hevy drops RPEs below 6, so Hevy is a lossy copy. The server copy is the complete one.
- Long term the app replaces Hevy. Making Hevy a backup removes the dependence one step at a time.

## What stays

- A persisted UUID and a frozen payload for every UI save.
- `sending` is committed before each Hevy create.
- No automatic repost of a create that is `sending` or needs a check.
- The Hevy lookup is read-only and requires a full match (`workout_saves.normalized`).
- Trial and monitoring refresh run after the required local commit and never block the save.
- The host and logging databases stay separate; host code reaches logging only through `training_integration.py`.

## Considered options

- **Keep Hevy-first (the old order)**: rejected. It ties every save to Hevy being reachable and loses sub-6 RPEs from the
  recorded history.
- **Drop Hevy now**: rejected as too early. Hevy still supplies the exercise catalog, past history and a backup.

## Record-key naming

Every local record of one workout is filed under its **record key**. For workouts saved after this change it is the save's
`client_workout_id` (a UUID). For everything saved or imported before, it stays the Hevy workout ID. Past records are not
rewritten. The **Hevy link** is the Hevy ID stored next to a record key once Hevy has a copy.

Columns named `hevy_workout_id` in the logging tables, and `WorkoutSession.hevy_workout_id` / `WorkoutLog.workout_id` in the
host, keep their names and now hold the record key. Renaming them would touch dozens of queries for no gain. Only code that
calls Hevy or matches Hevy's own history needs a real Hevy ID, and it translates the record key through the link
(`training/hevy_links.py`).

## Consequences

- Saving no longer needs Hevy or its credential.
- A Hevy edit is accepted into the workout's sets, but training maxes, check-ins and microcycle completion are not
  recalculated from it.
- A full Hevy re-sync re-applies app-saved workouts afterward, so the server copy wins.
- A full Hevy re-sync archives imported workouts that Hevy confirms are deleted, and changes nothing if Hevy cannot be
  read (#380).

## Phase 2: exercises made in the app (2026-12-06, #145)

The same rule applies to new exercises: saved here first, usable at once, copied to Hevy later.

- **Local first.** `exercise_creation.create` commits the creation record, the local exercise, its picker entry and
  its preferences in one transaction under the **local ID**, with no Hevy call and without `HEVY_WRITES_ENABLED`.
  The duplicate-name check now runs against the local catalog (which holds a copy of Hevy's catalog from each sync).
- **Record key for exercises.** An exercise made here (`exercise_creations.local_keyed = 1`) keeps its local ID in every
  record (sets, training maxes, refs, workouts, plans). Older exercises and the Hevy catalog keep their Hevy ID as the
  key. Only code that talks to Hevy translates, through `local_exercises.hevy_id_for_key` / `key_for_hevy_id`
  (workout bodies, `exercise_history`, Hevy edits coming back). A local-only exercise has local history only and Hevy is
  not asked about it.
- **Backup of an exercise** (`training/exercise_backup.py`) has the workout backup's states (`queued`, `sending`,
  `backed_up`, `needs_check`, `rejected`, `off`) and rules. It is create-only: Hevy has no update or delete for
  templates. The worker reads Hevy's catalog first (read-only, stored as `before_ids`), claims `sending` and commits,
  then posts. A refused request is `rejected` with Hevy's reason; a name Hevy already has is `rejected` without a post;
  a lost connection before sending re-queues; anything uncertain is `needs_check`. Lookups are read-only, need exactly
  one full match that was not in `before_ids`, and never post. Only the athlete's **Check Hevy** or **Send again** tap
  moves a `needs_check` or `rejected` exercise.
- **Workouts that use a new exercise** are saved at once and wait in `queued` ("Waiting for the new exercise to reach
  Hevy") until the exercise has a Hevy ID. At send time the worker maps each exercise key to its Hevy ID, stores the
  rebuilt body as the new frozen `hevy_payload` (so lookups and the echo check match what was sent), and only then
  claims `sending`. Exercise backups run before workout backups in each pass.
- **A catalog sync** never renames an exercise made here (Hevy keeps the name it was given) and does not list its Hevy
  copy a second time in the picker. There is no rename feature, so the plan's rename item has no code to change; if one
  is added it must change only this app's name.
- **Existing creations** are given a backup state once at startup: confirmed ones keep their Hevy ID as the key;
  unconfirmed ones become usable here and are looked up, never reposted.

## Phase 3: local reads and the Hevy switch (2026-12-06, #145)

- **Reads come from this server.** `GET /hevy/workouts` (Recent) and every history read (exercise state, progress, stress,
  the dashboard stress history) no longer call Hevy. `training/host_reader.py` merges workouts recorded here (read from
  `logged_sets`, so exact RPEs and warm-ups show) with Hevy-only history. Hevy-only history lives in the host tables;
  the host registers `host_history.py` with logging at startup (`training_integration.enable`), so logging never imports
  host internals. Without a host there is no provider and only this app's own saves show. A Hevy copy of a workout
  recorded here is shown once (its Hevy ID is a link, not a second workout). The host does not import warm-up sets, so
  a Hevy-only workout shows working sets only.
- **The picker** reads the local catalog. The worker refreshes it from Hevy every six hours (read-only, only when the
  switch is On); pages never wait on it. The manual refresh and a search miss still ask, and skip while the switch is
  not On.
- **The switch** (`training/hevy_mode.py`, stored in the logging `app_settings` as `hevy_backup_mode`): `on` (default),
  `paused`, `off`. Paused and Off stop every Hevy call from the worker, the catalog refresh, the athlete's Check Hevy /
  Send again / link taps (409), the body-weight sync, the RPE-history import and the dashboard's Hevy import
  (`/api/sync` and `/api/sync/full` return `paused` or `off` before touching or wiping anything; the host reads the mode
  through `training_integration.hevy_mode`). Saving never depends on it. The queue is kept in both modes and resumes when
  switched On. Startup recovery still turns an interrupted `sending` into `needs_check` (never reposted).
- **Counts** for the Settings card: `GET /hevy-backup` returns the mode, queued (including `sending` and `off`),
  `needs_check`, `rejected` (workouts and new exercises together) and whether writes are enabled on this server.
- **Still depends on Hevy:** the backup itself, the Hevy-to-dashboard import and its events (edits and deletes made in
  Hevy), the first sync of a fresh install, the catalog refresh, Check Hevy / Send again, the Test Connection button,
  and the body-weight and RPE-history imports. Everything the athlete does at the bar does not.
