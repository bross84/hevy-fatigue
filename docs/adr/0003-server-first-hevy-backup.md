# The server saves the workout first and Hevy keeps a backup

Status: accepted 2026-12-05 (issue #145). Phase 1 (workouts) implemented in the working tree; exercises (Phase 2) and the
exercise picker, history reads and a Hevy switch (Phase 3) follow.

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
(`rackbook/hevy_links.py`).

## Consequences

- Saving no longer needs Hevy or its credential.
- A Hevy edit is accepted into the workout's sets, but training maxes, check-ins and microcycle completion are not
  recalculated from it.
- A full Hevy re-sync re-applies app-saved workouts afterward, so the server copy wins.
