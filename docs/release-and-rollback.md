# Release and rollback

The current rules. The original switch-over steps and every release note up to 2026-12-26 are history in
[archive/training-cutover.md](archive/training-cutover.md); the test evidence for them is in
[archive/training-verification.md](archive/training-verification.md).

## Normal update

1. Finish and save any open workout, and save open plans. Drafts live on the device and cannot be moved.
2. If the release changes stored data, back up first (below).
3. On the server:

   ```sh
   cd /var/lib/docker-data/AppData/hevy-fatigue
   docker compose pull && docker compose up -d
   ```

4. Open the dashboard and the Log page and check that the latest workout and the active plan are there.

`deploy/production.compose.yml` is the tracked server configuration. Changes to storage, settings, ports, the network
or CasaOS metadata go through a GitHub pull request first; `deploy/README.md` has the read-only comparison with the
server. Never use `down -v`, `docker volume prune` or a volume removal as part of an update.

To stop all Hevy traffic during a release or an outage, use Settings → Hevy backup → Paused. Saves keep working and the
queue resumes when it is switched On.

## One app process only (#148)

The container must run a single uvicorn process (the Dockerfile `CMD` has no `--workers`). At startup
`training/workout_saves.initialize()` marks every save still in "sending" as needing a check, which is only right when no
other process could be mid-save, and the host's sync lock (`main._sync_lock`) lives in one process's memory. Do not add
`--workers` or run two copies against the same volumes.

## Backups

Back up all of these together, and keep the image that was running with them:

| What | Where in the container |
| --- | --- |
| Host database | `/data/hevy_fatigue.db` (`DB_PATH`) |
| Host encryption key | `/data/app.key` |
| Logging database | `/training-data/rackbook.db` (`RACKBOOK_DB_PATH`) |
| Rest-alert key | `/training-data/rest-alert-vapid.pem`, if it exists |

- Copy databases with `python /app/tools/backup_sqlite.py SOURCE NEW_BACKUP`. It includes writes not yet merged into the
  main file, refuses to overwrite and checks the result. Do not use `cp` on a database that is in use.
- A host database without its matching key cannot read the saved Hevy and AI keys. If Settings says a saved key can't be
  read, the wrong key file is mounted: restore the matching file and restart. The saved values are never rewritten.
- Restrict access to backups and never print the contents of a key file.

## Rollback

1. Run `python -m training.hevy_backup --report` in the running container and note anything not yet backed up to Hevy.
   Those workouts exist only in the logging database. Images from before 2026-12-26's folder rename use the package's
   earlier name in that command; see [the archive](archive/README.md#the-old-name).
2. Start the previous image (a `sha-…` tag) with the **same volumes**. Older images ignore tables and columns they do
   not know.
3. **Never restore an older database over newer workouts, check-ins or plan edits.** A backup is for a damaged file, and
   even then the current file is copied aside first.
4. Never repost a workout by hand because its backup looks unfinished. Use Check Hevy or Send again on the workout.

## Cloudflare caching

Cloudflare sits in front of the public address. Its Browser Cache TTL (Caching → Configuration) must stay **Respect
Existing Headers**; the default makes browsers keep old CSS and scripts for up to 4 hours after a release. To check after
a rebuild or a Cloudflare change, `/static/hevy-sync.js` must arrive with `Cache-Control: no-cache` both on the home
network (`http://SERVER:8125`) and in a signed-in browser through Cloudflare.

## Release evidence

New entries go here, newest first.

### One 15-day weigh-in rule for body weight, and no question (2027-01-01, local; #401)

- No migration, setting or new table. Rollback is the previous image, which brings back the question, the saved answers
  and the 60-day limit. The `bodyweight_choices` table and its rows are kept, unread.
- Windows with `PYTHONUTF8=1`: host 912 tests pass, logging 791 with the one `test_rest_alerts` error (#300), all 85
  `.cjs` pass. The deployment tests were not run separately.
- Docker: a temporary image built and started (dashboard, Log and Docs answered 200, the removed route 404), then was
  removed. The test suites were not run inside the image.
- Mocked browser: 10 of 17 checks pass. The other 7 stop at the same lines on an untouched copy of the code.
- A drive of the mocked preview at phone and desktop widths passed: a workout with pull-ups and dips showed the body
  weight line with no buttons, and one 16 days after the weigh-in showed no line.
- Docker: the dev copy (port 8136, Hevy writes off) was refreshed from the live databases, rebuilt on its existing
  volumes and started. Read through its API, all 59 workouts with a chosen body weight lift follow the 15-day rule:
  29 include body weight and 30 do not, 11 of those with a weigh-in 16 to 60 days earlier. Its screens were not opened.
- Not checked: physical phone, the deployed app.

### Body weight in the training stress index (2027-01-01, local; #394)

- No migration, setting or new table. Rollback is the previous image, which goes back to the old scores because
  nothing is stored.
- Windows with `PYTHONUTF8=1`: host 915 tests pass, logging 791 with the one `test_rest_alerts` error (#300), which
  an untouched copy also has; all `.cjs` pass.
- Docker: a temporary image built and started (dashboard, Log and Stress answered 200), then was removed. The test
  suites were not run inside the image.
- Mocked browser: 10 of 17 checks pass. The other 7 stop at the same lines on an untouched copy of the code.
- A separate drive of the mocked preview at desktop width passed: the not-counted lines on the Stress page and Log, the
  set tooltip and the Settings sentence.
- Not run: the real Hevy account. Not checked: physical phone, deployed data.

### Stress counts RPEs that Hevy cannot store (2026-12-31, local; #231)

- One additive nullable column, `workout_logs.exact_rpe`, and one setting, `exact_rpe_start`. No backfill. Rollback is
  the previous image, which ignores both. Stress will run higher than older history for a few weeks.
- Windows with `PYTHONUTF8=1`: host 907 tests pass, logging 771 with the one `test_rest_alerts` error (#300), all 85
  `.cjs` pass. The deployment tests were not run separately. No existing assertion changed.
- Docker: the dev copy (port 8136, Hevy writes off) was rebuilt on its existing volumes, started and served the
  dashboard. Stress for its 321 past days was the same before and after. The test suites were not run inside the image.
- A drive of the mocked preview passed: a workout with sets at 5, 6.5, 8 and one unrated showed 1 of 4 sets not scored
  and an average RPE of 6.5. The other mocked browser checks were not run on this version.
- Not run: the real Hevy account. Not checked: physical phone, deployed data.

### Exercise thumbnails on the Exercises page (2026-12-31, local; follow-up to #192)

- Page code only: no migration, setting, route or schema change. Raised versions: `exercise-pictures.js?v=3` and
  `.css?v=2` (dashboard, Log, Exercise Pictures), `exercises.js?v=3`, `dashboard.css?v=6`. Rollback is the previous
  image; pictures already added stay and still show in Log.
- Windows with `PYTHONUTF8=1`: host 887 tests pass, logging 771 with the one `test_rest_alerts` error (#300), all `.cjs`
  pass, including the new `test_exercise_picture_slots_ui.cjs`. One page-asset test follows the raised `?v=` numbers.
- Docker: the dev copy (port 8136, Hevy writes off) was rebuilt on its existing volumes, started and served the new
  files. No picture was added to it. The test suites were not run inside the image.
- A drive of the mocked preview at 375px dark and 1280px light passed: a thumbnail on every row, add both pictures, the
  thumbnail updating, one row open at a time, search keeping it open, the exercise's own page, change, remove, no
  sideways overflow.
- The other mocked browser checks were not run on this version. Not checked: physical phone, deployed data.

### Choose which bodyweight exercises count body weight (2026-12-31, local; #396)

- Adds the host table `bodyweight_exercises` at startup; no other migration. Rollback is the previous image, which
  goes back to pull-ups, chin-ups and dips; the table is a harmless leftover.
- Windows with `PYTHONUTF8=1`: host 887 tests pass, logging 771 with the one `test_rest_alerts` error (#300), all 84
  `.cjs` pass. The deployment tests were not run separately. Two page-asset assertions follow the raised `?v=` numbers.
- Docker: the dev copy (port 8136, Hevy writes off) was rebuilt on its existing volumes, started, and served the
  dashboard and the new exercise list. The test suites were not run inside the image.
- Mocked browser: 10 of 17 checks pass, with the checks that expect a running preview given a mocked one. The other 7
  stop at the same lines on an untouched copy of the code from before the change.
- A separate drive of the mocked preview at phone and desktop widths passed: search, add Push Up, see it in workout
  details and on the Exercises page, remove it, remove and re-add Pull Up, reload Settings, and the switch off and on.
- Not run: the real Hevy account. Not checked: physical device, deployed data.

### Bodyweight sets scored, and body weight in pull-ups, chin-ups and dips (2026-12-31, local; #392)

- Adds the host table `bodyweight_choices` at startup; no other migration. Rollback is the previous image. The
  `bodyweight_sets_start`, `bodyweight_lifts_enabled` and `body_weight_synced_at` settings and that table are harmless
  leftovers, and stress goes back to the old rule because it is worked out on read. Check-ins saved in between keep
  their stored stress.
- Windows with `PYTHONUTF8=1`: host 872 tests pass, logging 767 with the one `test_rest_alerts` error (#300),
  deployment 10, all 84 `.cjs` pass.
- Docker: the dev copy (port 8136, Hevy writes off) was rebuilt on its existing volumes, started and served the
  dashboard. The test suites were not run inside the image.
- Mocked browser: 10 of 17 checks pass. The other 7 stop at the same lines on an untouched copy of the code from before
  the change.
- A separate drive of the mocked preview at phone and desktop widths passed: the weigh-in question answered both ways
  and changed, a rated push-up set scored, the Exercises page for pull-ups, and the Settings switch off and on.
- Not run: the real Hevy account. Not checked: physical device, deployed data.

### Coach lookups on by default, and next week carries the finished week (2026-12-31, local; #288)

- No migration, route or schema change. The default of `COACH_TOOLS_ENABLED` is now on, so an ordinary image update
  switches it on; the production Compose file is unchanged. Rollback is `COACH_TOOLS_ENABLED=0` or the previous image.
  Chats already created from the digest still open on either.
- Windows with `PYTHONUTF8=1`: host 843 tests pass (4 more than before), logging 763 with the one `test_rest_alerts`
  error (#300), deployment 10, all `.cjs` pass.
- Docker: the image built; host 843 and logging 763 (2 skipped) pass inside it; the write-disabled startup check passes.
- Mocked browser: the coaching and weekly compact checks inspect the full report, so they now start their preview with
  the switch off; no assertion changed. The other checks ran with the default, and pass and fail as for #287 above, at
  the same lines.
- Real model, asked by hand in a new check-in chat on the rebuilt dev copy (port 8136): "what should next week look
  like?" carried the finished week forward.
- Not checked: deployed data.

### The proposed week stays through follow-up questions (2026-12-30, local; #389)

- Page code only: no migration, setting, route or schema change. Rollback is the previous image; there is no data
  change to undo.
- Windows with `PYTHONUTF8=1`: host 839 tests pass, logging 763 (1 more than before) with the one `test_rest_alerts`
  error (#300), all `.cjs` pass. The two follow-up card tests (a reply with no plan, a failed question) failed before
  the change.
- Docker: the image built; host 839 and logging 763 (2 skipped) pass inside it; the write-disabled startup check passes.
  The dev container was not rebuilt.
- Mocked browser: the same checks pass and fail as for #287 above, at the same lines.
- Not checked: the card in a real browser, a real model's follow-up reply, deployed data.

### A failed coach message says why (2026-12-30, local; #287)

- No migration, setting, route or schema change. Rollback is the previous image; there is no data change to undo.
  Failure reasons saved by this version still show under the previous one.
- Windows with `PYTHONUTF8=1`: host 839 tests pass, logging 762 with one `test_rest_alerts` error (`pywebpush` not
  installed, #300), all `.cjs` pass. The send-again card test failed on the old code (typed text lost, and the next send
  carried the old turn count).
- Docker: the image built; host 839 and logging 762 (2 skipped) pass inside it; the write-disabled startup check passes.
  The dev container was not rebuilt.
- Mocked browser: coaching, daily coaching, muscle split, reference recency, review copy, weekly compact, rest alerts and
  builder replacement pass. Builder weight settings, dashboard layout, logger layout, rep range, stabilization, training,
  training recovery and weekly coaching stop at the same line with the change and on an untouched copy. Plan proposal
  failed once and passed once on both.
- Not checked: the new card status line in a real browser, a real provider's refusal, deployed data.

### Current tab and home-screen icons on the training pages (2026-12-27, local; #371)

- Icons, page tags and the manifest only, plus `/training/favicon.ico` serving `resources/favicon.png`. That file was an
  `.ico` under a `.png` name and is now a real PNG with identical pixels. No route, setting, worker or stored data
  change, so rollback is the previous image.
- Windows: host 800 tests, logging 762, every `.cjs` passes. The same tests fail as before the change: 7 in
  `test_host_lifespan` and one `test_rest_alerts` error (#300).
- Mocked browser: 9 of 17 checks pass. The other 8 fail as before the change (#353, #354, #356, #363, #367).
  `check_coaching_browser` stopped earlier once on the old code; three more runs of old and new code all stopped at the
  same later line.
- Mocked preview: the dashboard and all seven training pages load the shared tab icon.
- Dev container (data copy, port 8136) rebuilt; it started and the icons and Log page answered 200. No workout or AI
  message sent.
- Not checked: home-screen shortcuts on physical devices, deployed data.

### Cleanup after the rename (2026-12-26, local; #366 stage 4, code part)

- Docs, one test and two deleted files only: `docker-compose.cutover-review.yml` and `tools/verify_production_copy.py`,
  both from the original switch-over. No application code, setting, Compose service, volume, route or stored data
  changed, so rollback is the previous image.
- `RACKBOOK_DB_PATH`, `RACKBOOK_READ_ONLY_PREVIEW` and `rackbook.db` are now permanent exceptions in
  `tests/test_retired_name.py`.
- Windows: host 799 tests, logging 759, deployment 10, all 81 `.cjs`. The same tests fail as before the change: 7 in
  `test_host_lifespan` and one `test_rest_alerts` error (#300). In the Docker image both Python suites pass completely,
  and the write-disabled startup check passes.
- Mocked browser: 9 of 17 checks pass. The other 8 stop at the same line with the same error as before the change (#353,
  #354, #356, #363, #367).
- Dev container (data copy, port 8136) rebuilt; it started and three training addresses answered 200. No workout or AI message sent.
- Not checked: physical device, deployed data. The server steps of stage 4 are separate and not done.

### Logger folder, file names and docs (2026-12-26, local; #366 stage 2, #313)

- Names, comments and docs only. No migration, setting, filename or data change, so rollback is the previous image. The
  list of 202 served routes is identical before and after, and `training/hevy_recovery_model.py` keeps its git blob.
- Windows: host 799 tests (3 more than before), logging 759, deployment 10, all 81 `.cjs`. The same tests fail as before
  the change: 7 in `test_host_lifespan` (console encoding; they pass with `PYTHONUTF8=1`) and one `test_rest_alerts`
  error (`pywebpush` not installed locally, #300). In the Docker image both Python suites pass completely, and the
  write-disabled startup check passes.
- Mocked browser: 9 of 17 checks pass. The other 8 stop at the same line with the same error on an untouched copy of the
  code from before the change (#353, #354, #356, #363, #367).
- Dev container (data copy, port 8136) rebuilt; the dashboard and six training pages answered 200. No workout was saved
  and no AI message was sent.
- Not checked: physical device, deployed data.

### RPE Load counted each day once (2026-12-29, local)

- Chart calculation only: no migration, setting, route or data change. Rollback is the previous image.
- Windows: host 802 tests pass with `PYTHONUTF8=1`; without it the 7 known `test_host_lifespan` encoding failures
  appear. The two new tests failed before the fix.
- Not run: logging tests, `.cjs` tests, Docker build and browser checks (no logging or page files changed). Not checked:
  deployed data.

### Check-in loads use the saved scaling factors (2026-12-29, local)

- Calculation only: no migration, setting or route change; stored check-ins are not rewritten. Rollback is the previous
  image.
- Windows: host 803 tests pass with `PYTHONUTF8=1`. The new test failed before the fix.
- Not run: logging tests, `.cjs` tests, Docker build and browser checks (no logging or page files changed). Not checked:
  deployed data.

### Force Full Sync archives deleted workouts (2026-12-30, local; #380)

- No migration, setting, route or page-script change. Rollback is the previous image; there is no data change to undo.
  Workouts archived by a full sync stay restorable under the previous image.
- Windows with `PYTHONUTF8=1`: host 814 tests (11 more than before), logging 762, deployment 10, all 81 `.cjs`. Nine of
  the ten new behavior tests failed before the change; the app-save one already passed. Eight host tests errored when all
  suites ran at once and passed when their three files ran alone. The one `test_rest_alerts` error (`pywebpush` not
  installed, #300) remains.
- Docker: the image built; host 814 and logging 762 (2 skipped) pass inside it; a network-isolated start-up served the
  dashboard, training page and docs. The dev container was not rebuilt.
- Mocked browser: 8 of 17 checks pass. The other 9 stop at the same line with the change and without it (#353, #354,
  #356, #363, #367, #382).
- Not run: a full sync against the real Hevy account or a real database. Not checked: deployed data.

### A save during Force Full Sync reaches the dashboard (2026-12-30, local; #383)

- No migration, setting, route or page change. Rollback is the previous image; there is no data change to undo.
- Windows with `PYTHONUTF8=1`: host 820 tests (6 more than before), logging 762, all 81 `.cjs`. Five of the six new
  tests failed before the change; the archived-workout one already passed. The one `test_rest_alerts` error
  (`pywebpush` not installed, #300) remains.
- Docker: the image built; host 820 and logging 762 (2 skipped) pass inside it; a network-isolated start-up served the
  dashboard, log, microcycles and docs pages. The dev container was not rebuilt.
- Mocked browser: 8 of 17 checks pass. The other 9 also fail on an untouched copy of the code from before the change.
  Eight stop at the same line; `check_coaching_browser` stops at varying lines on both, including line 72 on both.
- Not run: a full sync against the real Hevy account or a real database. Not checked: physical device, deployed data.

### Sync Now failure message and swap picker Escape (2026-12-30, local; #381, #382)

- No migration, setting or route change. Rollback is the previous image; there is no data change to undo.
- Windows with `PYTHONUTF8=1`: host 820 tests, logging 762, deployment 10, all 82 `.cjs`. The new `.cjs` test failed
  before the fix. The one `test_rest_alerts` error (`pywebpush` not installed, #300) remains.
- Docker: the image built; host 820 and logging 762 (2 skipped) pass inside it; a network-isolated start-up passed the
  startup, mounted page and write guard checks. The dev container was not rebuilt.
- The strengthened `check_builder_replacement_browser` failed before the fix (picker still open after Escape) and passed
  three runs of three after it.
- Mocked browser: 9 of 17 checks pass, 8 on an untouched copy. The other 8 also fail on that copy. Seven stop at the same
  line; `check_coaching_browser` stopped at line 72 in three of four runs and once at line 55.
- A separate drive of the mocked preview at phone and desktop widths passed: the Sync Now failure message with usable
  buttons, the day-preview swap (close button, Escape, choose, undo), mid-workout Swap and Add exercise.
- Not run: the real Hevy account or a real database. Not checked: physical device, deployed data.
