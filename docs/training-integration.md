# Phase 1 integration and release record

This branch combines Hevy-Fatigue monitoring and the workout logging workflow.
Production cutover is a separate action. No homelab services or source deployment
were changed during implementation.

## Provenance and baseline

| Source | Revision |
| --- | --- |
| Hevy-Fatigue starting local main | `7a82eb8` |
| Hevy-Fatigue fetched remote main, integration baseline | `5bef649275e81c589937786010ba854ea24a04f9` |
| Workout logger source (`531BBB-AR`) | `2e317280b07051e104c37a1126b8eff9c98b1d37` |
| Integration branch | The `codex/` integration branch, since merged as PR #70 |

Both starting worktrees were clean. Remote main was fetched before creating the
branch. The host baseline passed 45 Python tests and its JavaScript checks.
`531BBB-AR` is the logger source checkout's local directory name; the origin is
recorded in [the archive](archive/README.md). The logger's baseline ran 467 tests: one failure, one expected failure; every CJS
check passed. The failure was the legacy replay assertion that an incomplete
host check-in has fatigue score `0`. Current host monitoring correctly returns
`None`. Its imported regression asserts that exact current behavior, retaining
date freezing, future exclusion and source-file preservation assertions.

Tests initially stalled inside the Windows sandbox's TestClient execution;
verification used an execution context supporting the test client's local
threads/sockets. The installed host test runtime is Python 3.12; container
verification retains the project's Python 3.14 and pinned dependencies.

## Boundaries

`training/` contains MIT-attributed source services, HTML, CSVs, icons, local chart
vendors, legacy planner and trial/replay helpers. `training/LICENSE` retains the
original license; imported vendor attribution remains in `static/vendor/README.md`.
Internal imports are package-relative. Assets resolve from package files.

The host explicitly initializes its own SQLAlchemy schema, then the logging
schema, RPE CSV, single-week migration, placeholder cleanup, completed-plan
deactivation and journal recovery. Paths must identify distinct files, including
symlink/hardlink aliases. Logging uses stdlib sqlite3 and `RACKBOOK_DB_PATH`;
monitoring uses SQLAlchemy and `DB_PATH`. Settings and similarly named tables
remain independent. Source database files, encryption keys and `.env` were never
copied into this repository.

The host lifespan calls the existing synchronous `startup()` before starting
rest alerts and sharing the sender with mounted training; it stops alerts on
shutdown. Mounted training does not run its own lifespan. Disposable preview
seeds run after host startup in their registration order.

`credentials.py` retains the host encryption format and legacy plaintext
migration. Both clients/importer use the host credential, with the existing
file/environment fallback. Imported credential routes write only to the host;
old logging credential rows are inactive. The logging key is unnecessary in the
combined deployment, but stays in the old rollback backup.

Encryption key file protection (2026-11-14): the plaintext migration only rewrites
values that are not shaped like encrypted tokens. A saved key encrypted with a
different or missing key file is never overwritten; reads raise
`StoredKeyUnreadable`, both Settings pages say the key can't be read with the
current key file, and the key test reports not ok. If the key file is missing
while encrypted settings exist, a new file is still created (fresh installs are
unchanged) and a warning is logged without key material; restoring the original
file recovers every saved value. Covered by `tests/test_shared_credentials.py`.

Monitoring calculation files and input selection are unchanged. A deterministic
fixture containing same-day training, missing ratings and a monitoring gap was
run against an isolated archive of `5bef649` and this application; the full daily
and pattern response matched exactly. The regression fixture is
`tests/fixtures/monitoring-baseline.json`. Local exact sets never enter the host
tables. Saving requests the existing locked sync entry point after local commit;
sync/trial failures cannot fail the save. Hevy publication delays remain pending.

Trial observations, pinned model and shadow hashes are retained. The bridge
uses explicit `HEVY_FATIGUE_DB_PATH` and opens SQLite read-only. No historical
backfill or shadow regeneration occurs. Offline tools run as package modules;
the legacy host replay uses a separate offline process with the selected host
repository as its working directory, without import-path manipulation.

## Retained inventory

All source backend routes remain under `/training` with their suffixes and
models, except additive save-recovery fields and the retired 5/3/1 designer routes
(removed 2026-11-27, #136). `training-routes.txt` lists them.

| Pages | Assets/services |
| --- | --- |
| `/training/log` | Touch keypad, timers, per-exercise units, plate loader, TS/TM, local drafts |
| `/training/microcycles`, `/training/mesocycles` | Single-week builder, activation, manual and saved completion |
| `/training/api/plan-proposals/preview`, `/save` | AI Coach week proposals: read-only preview, explicit save as an inactive draft (`docs/adr/0001-ai-proposals-become-drafts.md`) |
| `/training/api/plan-changes/preview`, `/accept`, `/{change_id}/undo` | AI Coach plan changes to an existing microcycle: read-only preview, applied only on the athlete's Accept tap, one-tap undo (`docs/adr/0002-coach-plan-changes-need-a-tap.md`) |
| `/training/api/weekly-call` (+ `?latest=1`), `/{plan_id}`, `/preview`, `/next-week`, `/run-it-back`, `/undo` | Weekly coaching call: which finished microcycle is due or, with `?latest=1`, the latest finished one regardless (for the Dashboard card); Accept as next week (creates and activates it on the athlete's tap), repeat the finished week unchanged with no AI ("Repeat this week" in the UI), and Undo while the new week is untouched (ADR 0002) |
| `/training/recent` | Retired (2026-12-05, #198): redirects to host `/#workouts`, whose Session Log took over its history and soreness edits |
| `/training/workout-record/{hevy_workout_id}` | Read-only: one saved workout as recorded here (order, warm-ups, planned and exact RPE) and whether soreness is editable, for the host Session Log |
| `/training/progress` | Bodyweight, e1RM and strength score |
| `/training/rpe-charts` | General and observed charts, assignments and historical chart import |
| `/training/pictures` | Unlisted tool page (not in the menu): add, replace, remove and undo this install's start and finish pictures (#192); pictures shipped in `training/bundled_pictures/` show underneath them |
| `/training/exercise-pictures`, `/{key}`, `/{key}/{start,finish,card}` | Index and workout counts (GET), save or remove one exercise's pictures (PUT, DELETE), and one JPEG, cached for good because its address carries the version |
| `/training/stress`, `/training/stress/details` | Existing stress model, history and relationships |
| `/training/trial` | Stored prospective observations and frozen shadows |
| `/training/legacy` | Retired (2026-11-26): redirects to host `/#settings`, where the trial toggle now lives |

Packaged assets include all six HTML pages, both RPE CSVs,
Chart.js/Hammer/zoom vendors, stress-chart helper, PWA icons, manifest and worker.
The worker remains network-only and its default scope is `/training/`. The manifest's app scope is `/`
(start page `/training/log`): the shared Menu links every training page to dashboard tabs such as
`/#workouts`, and an installed iPhone app opens links outside its scope in a browser view. App scope and
worker scope are independent; widening the first does not change the second.

Logging data retained: `logged_sets`, exercise refs, TS/TM history, RPE tables and
assignments/history, cached templates, body measurements, microcycle documents,
aliases/backups/completion links, soreness, trial observations/shadows/notes and
all original legacy program/block/session tables. Startup adds the save journal;
it does not merge these with host tables.

Browser source keys identified: `logDraft`, `unit`, `restSecs`, `restEnd`,
`restTotal`, `mesocycleEditor` and the editor's retired `.weeks`, `.blankDays`,
`.beforeBlankDays` variants. The source currently deletes editor drafts on load;
the combined app persists editor drafts. Only the current `mesocycleEditor`
shape is imported, never an unvalidated retired migration backup. Combined keys
use `training.` prefixes. Legacy theme/unit preferences are also namespaced.

## Save contract (server first; ADR 0003, #145 Phase 1)

The server saves a workout first. Hevy gets a backup copy afterwards from a background worker.
Hevy being slow, down or unconfigured never delays, blocks or loses a save.

The combined UI persists a UUID before save and freezes the payload (including end time) before the
request. `prepare` writes the frozen journal row (canonical hash, validated input, Hevy-normalized
payload, TS rows). `save` then writes every required local record in one `BEGIN IMMEDIATE`
transaction, filed under the **record key** (the save's UUID for new saves; the Hevy ID for older
workouts), and marks the row `complete` with `backup_state='queued'`. If that commit fails nothing is
saved (HTTP 500) and the same UUID is safe to retry. Optional steps run after the commit and never
change the result: stress invalidate, trial skips/completion, the host dashboard write and a worker
wake. `save` never calls Hevy.

Record key and Hevy link: `workout_saves.record_key` is the key every local table uses (the columns
still called `hevy_workout_id` hold it). `workout_saves.hevy_workout_id` is the real Hevy ID, set only
once Hevy has a copy. Code that calls Hevy, or matches Hevy history, translates through
`training/hevy_links.py`.

Backup states: `queued`, `sending`, `backed_up`, `needs_check`, `rejected`, `off`.
`training/hevy_backup.py` (`run_once`, started by host `startup()` unless `HEVY_BACKUP_WORKER=0`):

- Create: claim `sending` and commit before Hevy is called. Success links the Hevy ID. A write that
  was never sent, or a connection failure, re-queues with back-off (1, 5, 15, then 60 minutes).
  HTTP 400/401/403/404/405/413/415/422 is `rejected` with Hevy's reason and is not retried. Anything
  else (timeout, 5xx, unreadable reply) is `needs_check`. A `sending` row left by a crash becomes
  `needs_check` at startup. Nothing is ever created from `needs_check`.
- Needs check: read-only lookups at 1, 10, 60, 60 minutes (at most 5 automatic), matching the full
  normalized body. Exactly one match links; none or several do not. **Check Hevy** looks now
  (`POST .../{UUID}/backup/check`). **Send again** (`POST .../{UUID}/backup/send-again`) is the
  athlete's explicit tap and is the only way a create happens after `needs_check` or `rejected`.
- Update: a changed local copy is sent as a full `PUT` (safe to retry). A 404 means the Hevy copy is
  gone: `needs_check` with "Hevy copy not found".
- `HEVY_WRITES_ENABLED=0` marks new saves `off`; turning it on queues them.
- `python -m training.hevy_backup --report` prints counts by state (no workout content).

Importer rules for a workout that comes back from Hevy (`hevy_links.handle_hevy_workout`): archived
workouts are skipped; our own echo (hash equals `sent_hash`) is skipped; when the server has unsent
changes the server wins, a PUT is re-queued and `sync_note` says so; otherwise a Hevy edit is
accepted (exact RPEs kept when position, reps and type match and Hevy's RPE is empty or the one we
sent); a body matching a `sending`/`needs_check` save is skipped and a lookup is requested; anything
else imports under its Hevy ID. A delete in Hevy archives the workout. A full sync downloads the
whole history first (any Hevy failure changes nothing), then in one transaction rebuilds it and
`replay_local_workouts` re-applies every app-saved workout that is not archived (the server copy
wins). A workout not rebuilt is put back, and archived if Hevy answers 404 for it (#380). After every sync, normal or full, successful or failed,
`catch_up_local_workouts` writes the dashboard copy of any saved workout still missing it, for example
one saved while a full sync held the host database (#383). Archived workouts are moved out of the live tables on both sides so no query
changes; **Restore** brings them back (after a Hevy delete it queues a new create and remembers the
old ID in `previous_hevy_ids`). Hevy's API cannot delete, so deleting here archives and tells the
athlete to delete the Hevy copy by hand.

History reads (exercise state, progress, stress) merge Hevy history with this app's own saved sets,
each workout once. If Hevy fails they use this app's sets alone and return `history_note`
("Hevy unavailable; showing this app's saved sets").

Recovery routes: `GET /training/workout-saves/{UUID}`, `POST .../{UUID}/finalize`,
`POST .../{UUID}/reconcile` with `{"hevy_workout_id":"existing-id"}` (manual full-match link),
`POST .../{UUID}/backup/send-again`, `POST .../{UUID}/backup/check`. Pending drafts stay frozen;
rejections can explicitly unlock a corrected draft with a new identity. Old API callers may omit the
UUID; they get an individual journal entry and a normal 200 once saved here.

Deterministic plan/TS/payload validation failures for UUID callers are journaled as `rejected` before
the local commit. Field-level request validation occurs before route execution. Missing credentials
no longer block a save; the backup waits as `queued` ("Add the Hevy key in Settings").

## Exact RPEs on the dashboard (#231)

`importer.logged_exact_rpes` reads `logged_sets` (`set_type`, `reps`, `rpe`, in row order) for one record key through a
read-only connection; any error or no rows means none. `apply_workout` uses it for workouts dated on or after
`exact_rpe_start`, so every path that writes the dashboard copy (save, catch-up, relink, full-sync replay, accepted Hevy
edit) gets the same result. The logger commits `logged_sets` before each of them.

Sets are matched by position across the whole workout, warm-ups included, not by set number or exercise ID, which can
differ between the two copies. Nothing is taken unless both copies have the same number of sets, and each value also
needs the same set type and reps. Weight is not compared, because pound uploads are rounded. The value goes to
`workout_logs.exact_rpe` only when the incoming RPE is empty; the body sent to Hevy is unchanged.

## Verification commands

```powershell
python -X utf8 -m unittest discover -s tests
python -X utf8 -m unittest discover -s training/tests -t .
node tests/test_recommendation_ui.cjs
node tests/test_draft_transfer.cjs
node tests/test_save_recovery_ui.cjs
Get-ChildItem training/tests/*.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE) { throw $_.Name } }
docker build -t hevy-fatigue:phase1-local .
python -X utf8 -m uvicorn tools.preview_app:app --host 127.0.0.1 --port 18127
# Separate terminal, uses only the disposable mocked preview above:
python -X utf8 tools/check_training_browser.py
# Self-owned fresh mock server; stopped automatically after recovery acceptance:
python -X utf8 tools/check_training_recovery_browser.py
```

The preview mock replaces the Hevy client below the routes. Ordinary builds also
block outbound workout creation inside that client unless
`HEVY_WRITES_ENABLED=1`; `RACKBOOK_READ_ONLY_PREVIEW=1` blocks it regardless.
Never enable writes to inspect a copied production database.

Final results and remaining checks up to 2026-12-26 are recorded in
[archive/training-verification.md](archive/training-verification.md); newer evidence and the release and rollback
rules are in [release-and-rollback.md](release-and-rollback.md). The original draft transfer and switch steps are in
[archive/training-cutover.md](archive/training-cutover.md).

Before the original switch-over, a one-time check verified the operator's
20261101T025736Z backup hashes, started disposable copies twice, fingerprinted all
existing rows and compared full host outputs against archived deployed code at
three fixed dates. It ran with networking disabled and read-only input mounts, and
passed. Private working copies/reports belong outside Git.

Latest review: preview middleware now matches app-relative paths for mounted
and nested logging requests, rejecting preview writes before the client/journal
while retaining reads. The Recent credential-error screen directs users to
shared host Settings. Host/integration count is now 74; see the current status
at the top of archive/training-verification.md. Both old services are running again;
the previously staged uncommitted image is superseded and must remain unused.
The user authorized and completed branch publication as `25bba2b`, then requested
merge preparation. A PR-only test workflow now verifies the Python suites, all
JavaScript checks and write-disabled container startup without image publication.
Merge/deployment and real Hevy writes remain on hold. Tablet acceptance is deferred.

Current state supersedes that earlier hold: the user authorized PR #70's merge,
GitHub image publication, cutover and write enablement. Production runs the
`eb76a99` release by digest, with the old standalone logger stopped. The exact running
configuration is tracked in `deploy/production.compose.yml`, distinct from the
write-disabled root development configuration. Read-only comparison with the
operator's captured CasaOS stack reports no differences. See `deploy/README.md`
for provenance and the GitHub-first update workflow; this tracking correction
does not restart containers, alter server files or change application data.

## RPErx / RPEact follow-up (local, 2026-11-04)

`EntrySet.target_rpe` carries the prescription into the frozen journal payload
and required atomic local set write. Existing `rpe` continues to mean actual
for Hevy, exact local history, stress, TS/TM and trend calculations. Startup
adds nullable `logged_sets.target_rpe` using a PRAGMA-guarded migration; existing
rows are preserved without inferring prescriptions. Requests lacking a target
omit the new null field before hashing, preserving legacy frozen-save identity.
New targets participate in the payload hash, including conflict protection.

The logger has separate accessible Rx/actual controls. Completion retains the
existing copy-target-if-blank default; actual can be entered before completion
or corrected afterward. Blank actual cleared after completion stays unrated.
The original target stays visible across actual edits, undo/redo and reload.
Completed/manual loads are unchanged. Draft transfer preserves both fields and
validates the new field in frozen payloads. Recent exposes the target only when
local/remote sets match the existing movement/count/reps/type checks; legacy
history retains its actual-only display. No host monitoring or trial rules change.

## Production update workflow (2026-11-04)

At the user's request, routine updates return to published `latest` followed by
`docker compose pull && docker compose up -d`. The deployment contract now
requires the correct latest image and an unblocked default pull policy. Existing
separate external volumes, database/key paths, settings and write guards retain
their strict checks. No application or model behavior changes in this follow-up.

## Frozen session evidence and descriptive review (local, 2026-11-04)

`session_review.py` owns explicit snapshot/evidence request models, pure review
calculation and read-only retrieval. `session_reviews` is an additive logger-only
table initialized by logger startup. Finalization writes its snapshot/actual/
versioned review in the same transaction as exact sets, TS, plan completion,
soreness and journal completion. Failure rolls back required local effects;
retry finalizes without reposting. New metadata participates in frozen identity;
absent new optional fields are stripped to preserve pre-upgrade request hashes.
No existing rows or frozen trials are regenerated.

`static/session-review.js` captures independent loaded-plan/repeated-workout
prescriptions and displays the read-only review. Set IDs survive deletion,
undo/reload/transfer; original missing sets stay in the snapshot and extra sets
receive new IDs. Original notes, fixed weights, plan revision/identity and RPE
curve are retained. Auto-weight calculation only gains passive suggested-load
recording. Actual RPE source and completion time are captured without extra
required taps. The LS toggle, manual/completed load stability and TS/TM remain
unchanged. Transfer validates both live and frozen metadata.

The review distinguishes original from final targets, completed work, omitted
and added working sets, and unknown data. Explicitly entered effort with a stored
percentage can supply e1RM estimates; copied targets are identified and excluded.
Endpoint change requires matching reps, effort, role and set type. Timing orders
the endpoints; completion spacing is not measured rest. Ad hoc and pre-upgrade
sessions do not receive invented initial plans. This increment does not compare
against prior sessions or produce block/programming changes.

## Deselectable e1RM/TM weight sources (local, 2026-11-05)

`auto_weights` is an additive, PRAGMA-guarded exercise_refs column with default
1, distinct from the unused legacy auto column. API models/store round-trip the
flag. Defaults preserve every existing movement's basis, LS choice, units,
rounding/rest/bar/chain settings and TS/TM data. Clicking an active source tile
disables automatic weights; clicking either tile when unselected enables it.
baseFor returns no calculation basis while disabled, including when LS was
previously on. No supplied/completed/manual weight is rewritten on deselection.

The logger persists autoWeights in drafts and consults the saved movement flag
for older drafts without that field. Draft transfer validates/preserves it.
Session capture uses the existing evidence shape with basis manual, no automatic
suggestion and LS off in this state. Extending that enum does not change legacy
serialized defaults or frozen-save hashes. Logging, actual RPE, TS/TM tracking
and descriptive reviews continue independently of weight-source selection.

## Provisional session advice (local, 2026-11-05)

New logger tables session_advisories, advisory_decisions and advisory_outcomes
hold immutable suggestions, append-only decisions, and separately observed saved
training. Startup initializes them idempotently. The host is opened read-only
through HEVY_FATIGUE_DB_PATH for bounded fixed queries of daily_readiness and
imported exercise history. No credentials/settings are copied or returned, and
no host table is changed. Exact local rows take precedence for matching workout
IDs; imported history without set-role provenance is supporting context, not a
capacity estimate. Dashboard/API display limits do not truncate these sources.

POST /training/session-advice captures one snapshot per save UUID/movement before
that movement starts. Current, incomplete and unavailable check-ins are distinct.
POST /training/session-advice/{recommendation_id}/decisions accepts four actions
with UUID idempotency, optional reason, explicit modified intent and optimistic
last-decision checking. Events are not overwritten. Accept/Modify never mutate a
plan or workout. Advice is provisional, versioned and evidence-labelled. Dismiss
reduces repeat suggestions for seven days; Not now only collapses this one.
Evidence is frozen at capture and is not silently regenerated by a refresh.

WorkoutEntry.advisory_links freezes exact recommendation/decision IDs with the
persisted request UUID. Absent links are omitted before hashing for legacy save
compatibility. Ownership, duplicate and decision-parent checks precede remote
I/O; foreign links are durably rejected. Decisions lock once a save journal
exists. Explicit correction of a rejected draft drops old advice links only after
successful new-identity persistence; sending/uncertain attempts never reset or
repost automatically. Advisory identifiers/reasons never enter the Hevy payload.

Required actual-dose records join exact sets, session review, TS, plan completion,
soreness and journal completion in one local transaction. Retry/finalize/reconcile
retain the existing remote-ID-first and read-only full-match guarantees. Outcome
records preserve decision versus execution, including different set/rep/RPE
results, omitted movements, ambiguous identities and late recorded timing. No
training improvement or causal adherence is inferred from a matching dose. Recent
and post-save review enrich the frozen training outcome with a read-only later
check-in; the next check-in may be incomplete and is never treated as zero.
Future feedback only associates a matched dose with the exact frozen decision,
not a later unacknowledged decision event. No historical trial is regenerated.

## AI coaching context and conversations (local, 2026-11-05)

Host routes: GET/POST /api/ai/conversations; GET
/api/ai/conversations/{conversation_id}; POST
/api/ai/conversations/{conversation_id}/messages. Creation accepts a UUID and
freezes the report once. Messages accept UUID, message, model and expected_sequence;
server-side history is authoritative. The legacy /api/ai/chat remains compatible.
No trainingUrl calls are needed for these host-owned routes; logger paths and
network-only worker scope remain unchanged.

coaching.py separates evidence and conversation logic from routes. All three
conversation creators (review, daily, weekly) save through coaching.save_conversation,
and finish_turn records turn outcomes in a short-lived session (daily turns without a
usable recommendation are failed; only pending turns are updated, so Retry stays safe).
coaching_stream.py decides how a streamed reply ends (complete/failed/interrupted) from
plain text chunks with no network client; main.py only opens the provider connection.
Wire format and never-resend behavior are unchanged. Reports cover
six calendar months, not seven displayed workouts: exact local records override
imports by remote workout identity. Role/target/provenance gaps remain explicit.
Full-window summaries precede limits of 12 recent sessions/preserved prescriptions,
six raw exposures per movement, 10 saved plans (active first), 40 advisory decision
rows, and excerpts from three prior reviews/four completed turns. Character limits
remove older detail with notices, never silently change summary totals; oversized
remaining summaries fail clearly rather than send a misleading partial assessment.
Daily observations are date-only. Pretraining soreness is a distinct 0–3 input;
raw trial input may be read, but predictions/completions are never regenerated.

Host conversation tables remain separate from logger tables. Appends use optimistic
sequence checking and a short SQLite BEGIN IMMEDIATE transaction, committed before
provider I/O. Provider responses finalize through a separate short-lived host
session. Status is complete only after the provider's final marker and successful
persistence; partial/provider-error/failed-start attempts retain their own statuses.
Duplicate message IDs, stale sequence and pending messages are rejected before
provider calls. Lost responses require read-only reload; no automatic replay.
Crash-left pending turns remain visible; start a new review if they cannot finish.
New conversations include historical excerpts labelled as unverified prior claims,
not evidence that suggestions were applied or effective. Stored evidence dates
never advance silently during a follow-up.

The existing key storage and selected OpenRouter model are reused. No additional
credentials or settings are copied into logger storage. AI failure does not block
training. The UI strips executable markup, remote images and unknown reference
links; supplied references remain clickable. This does not establish factual
correctness of a model's prose. Review its claims against visible report fields.

## AI model catalog follow-up (local, 2026-11-05)

AI_MODEL_OPTIONS remains a curated static list in the vanilla host page; no new
runtime catalog dependency or route is introduced. Presets now carry display name
and base input/output price metadata, checked 2026-11-05 against OpenRouter's
public catalog. All listed models expose text output and /api/v1/chat/completions.
The model-price hint updates on both preset and custom changes. Removed/unknown
saved IDs retain their exact value via the custom field rather than being migrated.
The new-browser frontend default and backend legacy default are both
openai/gpt-6.1-terra. Explicit model IDs still take precedence, and saved review
turns continue recording the actual selected model. No routing or reasoning
parameter changes, model benchmarks, credential requests or billable tests added.

## Logger workspace follow-up (local, 2026-11-06)

`logger-layout.js` is a view controller over the existing logger. It receives draft,
card and save/render callbacks; it owns no calculation, database or remote-save
logic. Desktop uses instance-scoped selection, compact set inputs, previous cached
performance, existing exercise notes and an outline. The real loader and timer/save
controls are reparented, not cloned, and returned before redraw or narrower layouts.
The wide layout starts at 1900px to leave room for the 768px set table and two tool
rails. The grouped left navigation starts at 1100px; mobile retains touch geometry.
All existing training links/assets remain under `/training`; host destinations use
allowlisted hashes, including `/#settings`. No new frontend dependency is required.

`tools/check_logger_layout_browser.py` starts/stops its own mocked temporary app
on 127.0.0.1:18129. It loads six browser-local movements/23 sets, including repeated
template IDs, and verifies notes, loader replacement/selection, canonical weights,
Rx/actual completion, timer/UUID continuity across 390–2560px, real grip reordering
and reload. No Hevy workout is created by that check. The existing save/recovery
acceptance scripts still verify remote-mock publication and local finalization.
The design study retains unslop attribution in the stylesheet (Damir Sokolovsky,
@heydamir, CC BY 4.0). No release/deployment action is part of this follow-up.

## Dashboard navigation/layout follow-up (local, 2026-11-06)

The host's `static/index.html` now shares the logger's grouped left-navigation
design while retaining native host tab/hash handlers. The dashboard has three
independent columns at desktop widths >=1900px, a two-column tablet grid and a
single phone stack. Existing canvas/card nodes stay owned by their original
renderers; CSS changes their layout rather than copying or rebuilding charts.
All six dashboard cards and conditional joint advisories remain. The current-date
heading, sentence-case labels, calmer palette and 44px chart controls complete the
approved visual pass. Host Settings/AI/history and training navigation remain
accessible through the drawer or fixed rail; model and save logic are unchanged.

The new `tools/dashboard_preview.py` imports `tools.preview_app` before database
models and asserts that the SQLAlchemy bind matches the disposable DB_PATH.
`tools/check_dashboard_layout_browser.py` starts/stops this fixture on port 18130,
uses the shipped Chart.js in place of its matching CDN import, and verifies actual
canvas rendering, gaps, range/theme controls, responsive navigation and logger
links. No new runtime dependency, bundler, provider call or production action.

## Motivation check-in contract (local, 2026-11-06)

WorkoutEntry adds optional motivation: strict integer level 0..4, optional reason
fatigue/stale/life_stress/other, note up to 500 characters, optional timezone-aware
recorded_at and timing before_working_sets/after_working_sets/unknown. This is
coaching context, not a fatigue-model input. The new session_motivation table is
created idempotently only in logger SQLite. No existing tables are merged or
rewritten. Nullable/absent motivation is removed before canonical save hashing;
old journal payloads keep their exact identities.

The record commits in the existing required-local-effects transaction before
journal completion. It is excluded from the outgoing Hevy payload. Retry/finalize
retains remote-ID-first behavior and records exactly once. Session-review responses
add nullable motivation (with saved_at), including legacy/ad-hoc review responses.
Draft transfer validates live and frozen motivation data; malformed types, reasons,
notes or timestamps reject before replacement. Clearing resets the whole answer;
zero is an explicit Eager response. The frozen-save controls cannot change intent.

The host reads motivation_checkins through the read-only logger connection, with
client timing explicitly distinguished from server persistence time. Existing
six-month bounds, frozen conversation snapshots and context-size notices apply.
The assistant receives the recorded score/reason/note directly, separate from raw
daily ratings and pre-movement soreness. No new endpoints or external fetches are
required. Checks compare full monitoring snapshots before/after an answer to verify
unchanged fatigue output. Save recovery and exact local RPE behavior remain intact.

## Approved dashboard alignment and logger widths (2026-11-06)

Implemented the follow-up mockup after user approval: equal dashboard columns,
row-aligned cards and Fatigue Trend immediately beside Readiness on tablet and
desktop (immediately after it on phones). Replaced the three DOM column wrappers
with one ordered set of the existing cards; IDs, renderers, chart datasets and
API requests are preserved. Desktop uses three equal columns, tablet/narrower
desktop two, phone one. Minimum row sizes grow with wrapped content rather than
clipping it. The advisory remains conditional and spans all columns.

All logger exercise cards explicitly fill the same capped 880px column, including
mixed expanded/collapsed movements. The left navigation, compact set inputs,
loader ownership, timers, draft/save identity and training behavior are retained.
Only layout files, associated browser acceptance checks and release documentation
were updated in this follow-up. No database or schema migration is introduced.

## Chart-focused dashboard composition (2026-11-06)

After mockup approval, replaced the oversized Readiness card with a compact
summary strip and made the three charts the dashboard's primary content.
Fatigue Trend occupies a full row; the other two charts share a wide desktop
row at 2000px and above, stacking below that breakpoint. Pattern stress and
Recent sessions are retained below the charts. DOM order follows that reading
order, with the same IDs and existing render functions. Left navigation and
all logger files remain unchanged in this follow-up. No backend/model, schema,
storage, credential, API or save behavior is changed.

Mocked browser acceptance now checks this composition instead of requiring all
six cards to have equal widths: compact populated/missing readiness, full-width
trend, aligned equal secondary charts on wide screens, readable stacked charts,
secondary content placement, containment and navigation across 320–2560px.

## Required check-in and weekly review integration (local, 2026-11-06)

POST /training/session-checkins accepts session UUID, timezone-aware workout_start,
MotivationInput and optional planned_session. The logger-owned session_checkins
table is initialized idempotently. Confirmation validates plan membership and
returns weekly_review_eligible only for incomplete day 1 with a pre-working-set
response. Frozen save journals reject check-in edits. Data stays separate from
monitoring tables and frozen trial records; no new Hevy payload fields are added.

WorkoutEntry adds nullable checkin_required (literal true). Absent legacy flags
are omitted before hashing. Current UI supplies true, checks local confirmation
before working sets/new saves, persists the confirmed observation before freeze,
and validates it server-side before remote I/O. Required finalization links the
session check-in to the remote ID in the existing local transaction. Frozen legacy
payloads bypass new requirements; no identity replacement or automatic repost is
introduced. Draft transfer validates the added confirmation/flag shape.

POST /api/ai/week-reviews accepts plan_id, start/end kind and opening session UUID.
weekly_coaching.py reads logger data read-only; the host owns conversation storage.
UUIDv5(plan ID + kind) deduplicates captures and concurrent requests. The normal
server-owned /messages endpoint sends the initial assessment with sequence zero;
existing turns, including uncertain/failed ones, are never automatically resent.
A missing key or interrupted response is visible without changing workout inputs.
GET /api/settings/ai adds default_model for the logger's fallback selection. Since
2026-12-01 default_model is the model saved on the server in host Settings (and the
logger no longer reads the browser's ai_preferred_model); see docs/hevy-context.md.

Plan days can be skipped: POST/DELETE /training/api/mesocycles/{plan_id}/sessions/{session_id}/skip
(optional note, 200 characters) record or restore a skip in mesocycle_completions (new outcome and note
columns). A skip resolves the day for progress but is not a workout: no Hevy call, null Hevy id, excluded from
saved-workout and manual-mark counts. The end-kind week review lists skipped_sessions. closing_review compares
a skip with the check-in's confirmation time, not its workout start.

The check-in response also carries closing_review ({plan_id, name, completed_on} or
null; additive, absent from old clients' view): the finished microcycle whose look-back
review is due at this confirmed pre-working-set check-in. It is the most recently
finished plan (every session has a completion), whose last session started before this
check-in and within 14 days, with no other check-in started since. The browser then
requests the normal end-kind review; nothing about the host endpoint, UUIDv5 identity or
no-resend rule changed. The check-in need not belong to a plan.

Opening evidence includes the confirmed current observation even without a saved
workout. Closing capture requires all planned sessions completed/explicitly marked;
actual dose comes only from linked workouts. Its opening discussion includes the
first and latest five completed turns, bounded to 4000 characters per message.
Context budgets include the weekly section and retain existing omission notices.
Motivation is raw engagement context and cannot change fatigue or infer performance.

The app menu is defined once in /training/static/app-menu.js. Every logger page draws it
(the Log page as the grouped slide-out sidebar; the other pages as a top bar with Dashboard,
AI Coach, the Training pages and Settings visible, and Monitoring and Docs behind More).
AI Coach sits in Overview, second after Dashboard, rather than under Tools. The dashboard
keeps its own sidebar for in-page tab buttons and badges; tests/test_app_menu.cjs fails if
it drifts from the shared list. Model trial stays out of the main menu.

AICoach is the one shared vanilla script for the Coach's browser code, at
/training/static/ai-coach.js. It reads every Coach reply stream (dashboard chat, daily and
weekly reviews) and starts weekly reviews (reviewWeek), including the automatic closing review. Host
AI requests use /api/ai; logger requests use trainingUrl. Explicit completed-microcycle
links use /?coaching_week=...&coaching_kind=end#ai. The host replaces that request
with a saved conversation link after capture, preserving reload/follow-up behavior.
Links from opening assessments use coaching_conversation UUID with #ai. No new
framework, scheduler, model tool permission or automatic program-writing API.

## Daily interpretation integration (local, 2026-11-06)

Host-only daily_coaching.py reuses CoachingConversation/CoachingTurn; no new table
or migration and no logger write. POST /api/ai/daily-reviews accepts explicit date,
requires an existing nonfuture DailyReadiness record, and freezes a compact report
at UUIDv5(date + SHA256 of canonical date/eight rating fields). Concurrent captures
resolve to one identity. GET /api/ai/daily-reviews/{date} returns only the current
rating version or null, never captures/sends. Saved conversations remain accessible
through existing Coach routes, with Daily check-in labels in the conversation list.

The client starts after successful POST/PUT readiness, independent of scoring and
save success. It shares AICoach.reviewPrepared (selected/default model, existing
expected_sequence=0 turn protection and SSE persistence). Repeated captures/tabs
cannot automatically resend existing turns. If an edit arrives during a response,
the client rechecks the current identity afterward. Dashboard load starts an
interpretation for today’s saved check-in if no attempt exists. An explicit Retry
rechecks the current identity and uses the recorded turn count. It can follow
failed/interrupted turns, but cannot resend pending or completed turns. A failed
start without a turn is remembered by conversation ID in browser storage when
available. The check-in remains saved if the provider is unavailable.
The existing log editor's open/active CSS class mismatch was fixed so rating edits
can actually open the modal; stress fields remain untouched.

Daily evidence includes exact current ratings, raw/smoothed scores, causal personal
range/coverage and recent daily scores. Training evidence ends before the check-in
date using existing deduplicated Hevy/local reporting. Compact context retains
four sessions, recent exercise summaries, 14 prior daily observations, motivation,
current saved plan intent and bounded prior programming-review discussions. Context
is capped at 36k characters with explicit omissions. Original check-in/trial/plan
records are not modified. Full/weekly review excerpts exclude daily conversations
so daily summaries do not crowd out prior programming discussions. Daily brief
separates tiredness/recovery/engagement, considers spacing/performance, rejects
low-fatigue-only load increases and treats the historical band as descriptive.
The daily reference pack additionally identifies Saw et al. (2016),
https://pmc.ncbi.nlm.nih.gov/articles/PMC4789708/; it does not validate app thresholds.

readiness_context.historical_ranges decorates a chronological replay without
altering any original field. Previous 84 days, eligible smoothed values only,
linear 10th/90th percentiles, median, observation count, observed span and missing/
ineligible count. A point requires 14 observations over 28 days; its own value and
future values cannot shift its range. GET /api/readiness/combined-history adds
historical_range and historical_position after replay, before days slicing. Raw
combined data remain available even when smoothed eligibility is insufficient.

A daily conversation can expose retry_pending_turn_id after its first unfinished
interpretation has been pending for five minutes. The conversation messages route
validates the ID, age, daily evidence type and sequence under the same write
transaction that appends the replacement. A normal send still rejects pending
turns. Late responses cannot change a superseded turn. The dashboard and the
saved Coach conversation both require an explicit click.

Daily recommendations use a versioned conversation identity and the existing
training context, including recent performance, session spacing and check-ins.
Fixed-rule recommendation fields are excluded from the new daily evidence.
The first completed turn must contain a recognized action and a single-line
reason of at most 300 characters (the brief asks the model for 160, because models
overshoot character counts; the reply is stored unchanged, never truncated).
Any other deviation, such as text around the JSON or extra keys, is saved as
failed and can be retried. A failed or interrupted turn also stores a short plain-text
`failure` reason (the broken format rule, or what the provider or connection did), which
the daily card and the AI chat page show; see `docs/hevy-context.md`. The conversation presents the validated response as readable
text. Subsequent messages retain the normal Coach discussion format.

The dashboard reuses the recommendation section inside Readiness when refreshing
the score card. This keeps the displayed state available while the normal
daily review lookup refreshes it.

## Daily check-in dialog behavior (local, 2026-11-07)

The Today prompt opens a native modal dialog on request. The dialog owns
keyboard focus and closes if a host hash change takes the user away from Today.
Direct links to Settings and other views open without the prompt interrupting
navigation. The existing check-in and coaching requests are reused.

## Today overview layout (local, 2026-11-07)

The stable Check in button lives inside Readiness, outside the summary renderer,
so a refresh preserves the dialog's focus target. Pattern stress uses a semantic
table for the existing continuous gauges, labels and missing observations.
The original chart sequence, full-width Fatigue Trend and 2000px split for
the secondary charts are retained. The mobile Log Workout link uses
`/training/log`, the same route as desktop navigation.
The Readiness renderer adds `/ 20` beside a numeric daily score and omits
the denominator when the score is unavailable.
The AI training recommendation has a stable mount inside Readiness, so
refreshing the numeric summary preserves the recommendation and its controls.

## Mobile next-set layout (local, 2026-11-07)

Superseded 2026-11-12: the motivation form stays in the top check-in; a locked
set shows Go to check-in instead (see "Day check-in" below).
The mobile layout moved the existing motivation form between its overview
disclosure and the next working set. A card refresh returns and reattaches the
same form, preserving the focused field. The completion button keeps its
height and DOM identity as the next set advances. Motivation confirmation
uses the existing device and server paths. Warm-ups still use the existing
set handler and expire without starting rest. The mobile disclosure reuses
the session advice panel and desktop returns it to its original location.
The logger versions its changed assets so a cached script stays paired with
the corresponding page markup.

## Mobile save recovery (local, 2026-11-07)

The recovery panel follows the logger header and owns the mobile status
message and save visibility. An acknowledged save offers the existing
finalize route. An uncertain save offers a status read and explicit
reconciliation of an existing workout ID. Recovery controls serialize
requests in the panel, and an unavailable status leaves a read-only check
available. The rest bar retains its timer and controls.

## Day check-in (local, 2026-11-12)

Pre-workout soreness is one Squat/Press/Hinge panel in the Log page's top
check-in beside motivation, stored in the existing `session_soreness` slots
(`squat`, `bench_press`, `deadlift`). `buildEntry` sends every answered pattern
via `sessionSorenessPayload`, independent of exercise titles; no route, model,
table or interpretation changed. `logger-layout.js` (v=3) keeps the motivation
form in place and gives locked mobile sets a Go to check-in button. Details:
hevy-context.md, "Day check-in".


## Stabilization and exercise creation (local, 2026-11-20)

Additive interfaces:
- ExerciseState.previous_workout_start_time dates the displayed previous sets,
  independently of the session supplying e1RM. PreviousSet.weight_kg preserves
  original history weights for display. Existing fields/consumers remain supported.
- GET /training/exercise-creation/options supplies allowed Hevy types, equipment,
  muscles and whether creation is enabled. GET /template/{id} under that prefix
  reads metadata for duplication.
- POST /training/exercise-creation accepts a persisted request_id UUID, title,
  exercise_type, equipment_category, muscle_group, other_muscles and optional
  source_id. GET /{request_id} returns status; POST /{request_id}/reconcile performs
  read-only remote lookup and local finalization, never a remote POST.
- exercise_creations is initialized idempotently in the logger database. Frozen
  payload, pre-request catalog IDs, preference snapshot, state and remote identity
  protect retries across browser reloads/server restarts. Different payloads cannot
  reuse an ID; active same-name requests cannot issue another remote creation.
- Creation checks HEVY_WRITES_ENABLED and RACKBOOK_READ_ONLY_PREVIEW in the service
  and real client. UI disables create when options report it unavailable. Required
  creation fields/enums are validated server-side; SQL is parameterized.

Hevy's current public schema was read at https://developers.hevy.com/openapi.json
on 2026-11-20: POST /v1/exercise_templates wraps fields in `exercise` and returns
`id` (the documented numeric ID is normalized to text). The live reply has differed
(#214: the exercise was created in Hevy but the app reported "uncertain"), so the
client also reads `id` nested under `exercise_template`, `exercise_templates` (one
entry) or `exercise`, and a bare reply only when it is a number, 8-hex or UUID ID. A
2xx reply with no readable ID logs its shape (keys/type only) and raises
CreatedWithoutId; the service then immediately runs the same read-only full-match
reconciliation, completing on exactly one new matching custom template and otherwise
staying uncertain. It never reposts. No new credentials, SDK,
framework or host database tables are introduced. Existing workout save and trial
contracts remain unchanged. Catalog creation supports Hevy's template types; it
does not add new duration/distance entry controls to the existing weight/reps logger.

Reconciled backlog (updated with owner acceptance on 2026-11-22):

| Report / issue | Local status | Remaining acceptance |
|---|---|---|
| Phone history / #110 | Implemented inline with date and unmatched sets | Owner: displays and works; presentation can improve |
| kg equipment / false shortage | Implemented; exact kg retained, lb label rounded only | Actual equipment comparison |
| Loader missing / #109, #110 | No-bar override; visibility checked across widths | Owner: visual loader works; report exact movement if recurrence |
| Next set / #109, #110 | Includes warm-ups; gate separate | Gym workflow confirmation |
| Low pin bench 250 lb | Fixture trace completed; not reproduced | Original source/TS/TM/manual load and prescription |
| Create/duplicate exercise | Implemented with independent movement identity | Authorized real-account acceptance after review |
| Rest persistence | Explicit failure and retry; serialized preference saves | Owner confirms persistence |
| Rapid timer taps | manipulation touch action; repeated-tap browser check | Owner: no zoom; Keep-row shift fixed locally, retest pending |
| Close controls / #130 | Close added; focus restored; new-dialog guard fixed | Owner: menu closes; VoiceOver/progression-sheet checks remain |
| Script caching / #149 | Static responses now no-cache | Deployed asset check after authorized release |
| Music interruption | Sound removed in #156 | Owner: timer no longer interrupts music; lock-screen alerts separate |
| Home Screen / #109 | Owner suspects Wi-Fi; no speculative app fix | Reopen only if recurrence on a healthy connection |
| Lock-screen notifications | Separate feature; not implemented | Product/platform decision |

Closed #121 concerned input-font zoom, not repeated timer taps. #145's local-first
architecture, native rewrite, repository cleanup and new coaching features remain
outside this stabilization batch. Do not close unresolved reports based on code alone.

## Silent rest timer follow-up (2026-11-20)

At the owner's request, rest countdowns no longer create an AudioContext, request
a playback audio session or schedule beeps. The visible countdown, per-exercise
rest, adjustments, Keep/retry, completion indication and supported vibration
remain. This supersedes the preceding note that playback mode was unchanged.
Reload the Log page after a future authorized release to replace any already-open
page running the old audio code. No deployment or lock-screen alert feature is
included; physical iPhone/music acceptance remains outstanding.


## Owner acceptance and UI follow-up (2026-11-22)

Merged #155/#156 and owner-confirmed deployment supersede the earlier local-only
status and outstanding music check. The shared creation editor now uses a filtered
name search with explicit selection; unmatched text cannot submit, and source
loading locks the form. No endpoint, save payload or strength-reference changes.
The timer reserves Keep's layout space, preserving temporary adjustment semantics.
These two UI fixes are local, pending release and phone acceptance.

[#157](https://github.com/bross84/hevy-fatigue/issues/157) records the checked owner
acceptance and remaining testing. #109/#110/#130/#149 now link that status and remain
open for their unverified scope. See archive/training-verification.md for full evidence.

Create and Duplicate now have distinct entry flows: Create has blank details and
no source picker; Duplicate requires a searched, selected source and prefills its
details. An uncertain remote attempt still opens recovery from either action.
Mocked browser checks cover mode switching, required selection and recovery;
physical acceptance remains open in #157. These changes are still local.

Delivery update (2026-11-22): Brian authorized committing, pushing and opening a PR
for this follow-up on `codex/exercise-search-timer-controls`. Earlier local-only
statements describe pre-review validation. Deployment and remaining physical/real-Hevy
acceptance are still pending; #157 remains open.


## Swipe-to-delete regression (2026-11-22, local)

Inline previous-session history became the last child of each set wrapper. Swipe
binding and translation still used lastElementChild, so the history text received
the gesture handler instead of the actual set row. Both now select .set explicitly;
the delete action selects .delbtn. Existing pan-y scrolling, set-entry handlers,
delete semantics and history rendering are unchanged.

The mocked browser regression failed before this fix (no open swipe row) and passes
afterward. Native emulated touch swipes reveal Delete, translate the set row rather
than its history, and remove only the selected set. Physical iPhone acceptance is
still required. No live workout, commit, push or deployment was performed.


## Sticky exercise selector (2026-11-22, local)

Below the wide desktop workspace, the exercise-card strip sticks to the viewport
top once scrolled there. It retains horizontal scrolling, a solid theme background,
and top safe-area padding. Menus and sheets remain above it. Selecting an exercise
scrolls its heading clear of the measured strip height; focused set inputs also
clear the strip when the keypad is open. The existing wide desktop outline remains.
Logger CSS/JS asset versions were bumped. No weight, RPE, save or timer logic changed.

After release, check phone vertical/horizontal scrolling, switching exercises,
keypad input visibility, menu/sheet overlap and landscape safe areas. Local browser
checks cover pinned position at 390/1024 px, selection clearance and widths through
2560 px. Phone/tablet screenshots inspected. Real iPhone acceptance remains pending.
No commit, push or deployment was performed in this follow-up.

Delivery update: owner authorized commit, push and PR for the swipe and sticky
selector fixes on `codex/swipe-sticky-exercises`. The local-only statements above
describe validation before publication. Server deployment and phone acceptance
remain pending. No strength-reference policy change is included.


## Concise coaching reviews (2026-11-23, local)

The weekly call no longer offers Run it back: the label was mistaken for a review
retry. The card offers AI Coach and the builder; a coach proposal still requires
Accept. Existing repeat successors and Undo remain supported, with plain wording
that describes a repeated week. No existing plan or saved review is rewritten.

General training reviews and weekly-call prompts now request at most 200 prose
words: Overall, three Trends bullets (e1RM, Volume, Stress), and Next week with
one keep/change/insufficient-evidence decision and its reason. Details,
alternatives and follow-up questions are not solicited by default. Missing scored
sets are not proof of skipped work or poor compliance; rolling stress/progress
windows must not be presented as week-over-week measurements. The prose budget
is a model instruction, not truncation or a guarantee; proposal JSON is separate.

The existing weekly context size guard is unchanged. On preparation failure the
card links to a fresh AI Coach discussion instead of a conversation that may not
exist, and explains that no next week was created. New reviews use the new brief;
old frozen replies remain unchanged. No deployment, commit or push is included.


## Dashboard weekly review notice (2026-11-23, local)

A notice above Readiness uses GET /training/api/weekly-call and the host's saved
conversation GET. It says Weekly review ready only for a completed latest reply;
a finished week without a reply says Week complete — ready to review. Pending
and interrupted/failed turns have distinct wording. Links open the saved Coach
conversation, or explicitly start the due weekly review when clicked. Rendering
never generates a review or changes a plan. No due call (including after next-week
setup), or an unavailable lookup, hides the notice. Dashboard refresh/tab entry
and window focus refresh status; overlapping responses cannot overwrite newer data.
The existing 14-day rollover eligibility and active-plan rules remain unchanged.

Superseded (2026-12-07) by the Week in review card below, which replaces this notice box entirely.

## Week in review card and next-week guidance (2026-12-07, local)

`#weekly-review-card` (`static/weekly-review.js`) replaces the small notice above. New host route
GET /api/weekly-review/{plan_id} (`weekly_review.py`) wraps `coaching.build_report` read-only and returns
only the computed fields the card draws (microcycle sessions/sets, check-in min–max, per-pattern stress vs.
usual, lift-trend counts, evidence gaps). The card picks which plan id to request from GET
/training/api/weekly-call; when that is null it falls back to GET /training/api/weekly-call?latest=1
(new, ignores the 14-day call window and any existing next week, read-only like the existing GET).

Below the computed review, a **Next week** section embeds the weekly coaching call's own conversation
permanently on the card (2026-12-07, superseding the first cut of this section, which only read the latest
turn and linked out to the AI Coach tab for any reply) — reading the whole conversation
(GET /api/ai/conversations/{call_id}, the host's existing route) and POSTing complete replies, newest first until
one holds a usable week (#389), to
the existing POST /training/api/weekly-call/{plan_id}/preview for both the plan diff and a new additive
`weekly_summary` field (parsed by `training/weekly_summary.py` from a `weekly-summary-v1` block the
weekly-call prompt now also produces: verdict, a two-sentence take, a watch line, per-movement reasons;
display text only, hidden from the AI Coach chat bubble like the existing plan-proposal/plan-change
blocks, never stored in a plan). `weekly_call.preview` additionally returns `day_changes`: a per-day diff
of the proposal against the *finished source microcycle*, distinct from the existing active-plan `_diff`
the plain draft-preview screen uses.

Every turn renders as a chat bubble, same visual style as the AI Coach tab (`.wr-chat-*` CSS, a smaller
sibling of `.ai-chat-*`), using that tab's own `_aiMarkdown`/`_aiEscapeHtml` renderers rather than a second
implementation. `_aiMarkdown` gained an optional `referenceUrls` parameter (default: read the AI Coach tab's
own open conversation, unchanged for its existing call sites) so this card's reply-link checking uses the
weekly call's own evidence references, not whatever the AI Coach tab happens to have open. The call's own
first turn always carries its fixed starting instructions, not something the athlete said, so only turns
after it ever render as a "you" bubble. A reply box below the messages lets the athlete keep talking: Send
(or Enter) POSTs the typed text to the existing POST /api/ai/conversations/{id}/messages with
`expected_sequence` set to the turn count already read, streams the reply with `AICoach.readStream` (the AI
Coach tab's own reader, not reimplemented), then reloads the card. The box is disabled when no conversation
exists yet for this week (the route 404s until one is prepared) or while a turn is still pending.

Buttons call only existing weekly-call routes, and only on an explicit tap: Plan next week and Try again
call `AICoach.reviewWeek` (the same call-start code the Log page uses; `reviewWeek` gained an optional
`expectedSequence` parameter, default 0 and unchanged for existing callers, so a failed/interrupted turn
can be explicitly retried without changing when the Log page's own automatic call-start may resend).
Accept as next week, Repeat this week and Undo POST to .../next-week, .../run-it-back and .../undo
respectively. After any action, or after sending a reply, the card reloads the whole card from the server
rather than assuming the new state locally. "Talk it through" and its link to the AI Coach tab are gone —
the conversation is inline now, so there is nowhere left to go to. The repeat-without-AI button reads
**Repeat this week** (not "Run it back" — see the concise-coaching-reviews note above: that label was
already rejected once, for being mistaken for a review retry).


## Compact completed-week evidence (2026-11-23, local)

This supersedes the earlier note that the approximately 79k weekly rejection
remains. New weekly reviews use weekly-evidence-v2: readable metadata plus
compact_details with lossless shared values and column/row tables. detail_ref
points into compact_details.data; $ref indexes its shared array. Identical captured
RPE charts, prescriptions and other repeated structures are stored once. Set
occurrences and order, nulls, exact numeric values, differing prescriptions,
review findings and untrusted notes are preserved. coaching_compact.unpack is the
reference decoder. Existing saved conversations are neither migrated nor rewritten.

All progress/volume/stress calculations still run on full source data first.
Completed-week normalized sessions and linked/plan-associated check-ins are
protected before historical trimming. Existing historical omissions are recorded;
the completed week's plan, actual sets and session reviews are never trimmed.

The half-budget rejection is replaced by a measured shared budget: at most 160k
characters of frozen evidence (400k since 2026-12-08), and the existing 220k total message limit (460k since 2026-12-08) including
instructions, live planning and the maximum accepted 12k first user message.
The send route checks the actual request again before recording a pending turn.
A preparation budget failure saves no conversation and sends no provider request;
retrying after this release can therefore prepare a previously rejected week.
Pending/interrupted/provider-uncertain requests retain existing no-auto-resend rules.
No route/request/schema migration, training-record write, or additional AI call.


## Strength-reference recency (2026-11-24, local; #159)

Owner-approved policy: automatic historical e1RM references must be within the
last 90 elapsed days, inclusive at the boundary. The logger exercise-state route
applies that cutoff; old Previous sets remain visible. Undated, invalid and future
history cannot supply an automatic load. Analytical callers of the pure history
builder retain their existing behavior unless they request an as-of cutoff.

Saved TS records are preserved. A TS older than 90 days (or without a usable date)
requires the visible "Use pinned TS for this workout" action before it supplies
e1RM/TM. Confirmation is stored only in the device draft and bound to the workout
UUID, movement and exact TS values/date; reload preserves it, a changed TS or new
workout does not. There is no silent fallback around a stale pin. TS age/date is
shown. No usable recent reference prompts manual starting-weight entry; subsequent
movement-specific completed actual RPEs still supply LSe1RM when enabled.

Unfinished automatic loads from ineligible references are cleared, including on
draft restoration. Manual, completed, warm-up and automatic-off weights are
preserved. Frozen saves are not recalculated or refreshed. No schema migration,
historical rewrite, credential change, monitoring/trial change or deployment.
The original 250 lb incident remains unconfirmed; #159 stays open for review.


Delivery update (2026-11-24): Brian authorized commit, push and a PR for
`codex/strength-reference-recency`. Earlier local-only statements describe
pre-publication validation. Deployment and physical acceptance remain pending.


## Unified look (2026-11-25, local; #167)

Training pages link `/training/static/theme.css?v=1` (package-relative static
mount) for the shared palette and page chrome instead of an inline copy. The
dashboard (`static/index.html`) keeps its own variable names with the same
values and adds `--on-accent`. `.close-x`, `.sheet-head`, `.dialog-head` and
`.picker-actions` are shared classes in theme.css; `.sheet-close` and
`.panel-close` stay on the Log buttons as hooks for tests. Cache versions:
logger-layout.css v15, exercise-create.js/.css v3. The phone-only
`.previous-summary` line replaces the per-set `.previous-inline` element; set
rows and swipe-to-delete are unchanged. No routes, storage or service-worker
scope changed.

## Local exercise catalog (2026-11-25, local; #168)

`training/local_exercises.py` owns the `local_exercises` table (logging database only). Exercise
creation writes the local record with the `sending` journal row, before remote I/O, then links the
confirmed Hevy ID; `HevyClient.sync_exercise_cache` mirrors every Hevy template into it by Hevy
ID. A sync copy of an exercise that a pending creation later confirms is folded into the app
record. `init_db` backfills from `exercise_creations` and `hevy_exercise_cache`. Workouts, plans
and references keep Hevy IDs (#145). Routes: `GET /exercises/local`; `GET /exercises` adds
`local_id`.

## Shared page menu (2026-11-26, local; #128)

`app-menu.js` (v3) has two variants. `data-app-menu="sidebar"` is unchanged and used
only by Log's own `#loggerNav`. `data-app-menu="shell"` (training pages other than
Log, plus host Docs and Diagnostics, which load `/training/static/app-menu.js`)
moves the `<nav>` into a generated `<aside id="appNav">` with a ✕, adds
`#appNavScrim` and a `#appMenuButton` "Menu" button in the page header, and sets
`body.has-app-nav`. Below 1100px it is a slide-out (main/`[data-app-main]` made
inert while open; Escape, ✕ and scrim close it); from 1100px it is a fixed 224px
sidebar (240px from 1900px) and main is offset beside it. Its styles are injected
by the script, so host pages need no theme.css. The old top-bar "More" variant and
the `.app-header .app-nav` styles in theme.css (v2) are removed. No routes,
storage or service-worker scope changed.

## Trial switch moved to Settings (2026-11-26, local; #132)

The Performance model trial card is now on the host Settings tab (`static/index.html`,
`<script id="trial-settings">`). It calls the unchanged `GET`/`PUT /training/fatigue-trial/settings`
and `GET /training/fatigue-trial/dashboard` through `trainingUrl`. `training/index.html` (the old
multi-tab settings page) is deleted and `GET /training/legacy` returns a no-cache redirect to
`/#settings`. Its other sections were redundant: the Hevy key already lived in host Settings,
Exercise sync is in the Log and Plans pickers, and its Theme and kg/lbs controls affected nothing
else. The lbs control wrote `"lbs"` while Log reads `"lb"`. training.js no longer checks for that
page's `#themeSelect`. No storage, trial timing or service-worker scope changed.

## Builder movement replacement (2026-11-28, local, #204)

`training/mesocycles.html` extends the existing picker and edits the selected
movement in the browser draft. The existing revision-checked plan `PUT` saves
it and compares trained and skipped prescriptions in the same transaction.
There are no new routes or schema changes. The browser and Coach have separate
implementations because the builder can edit an unsaved draft and the Coach
applies a revision-pinned change to a saved plan. The mocked browser check
compares the two saved prescriptions for the default replacement.

Log's Preview day holds swaps in memory for each pending day on the start screen. It uses Log's
exercise picker and blocks loading a staged swap if the plan revision changed or the day was
finished after the preview. On load, session capture records the saved prescription before the
swap is applied to the normal Log draft. The plan link is retained for completion on workout save.

## Planned rep ranges (2026-11-29, local; #203)

`PlannedSet` and coach set proposals accept optional `reps_max` above `reps`,
up to 100. Existing fixed sets serialize as before. The logger draft retains the
range beside actual reps, including across reload and draft transfer. The
captured prescription and saved session review carry the bounds. Completed
reps and exact effort continue through the existing workout save, monitoring
and trial paths. Automatic ranged loads still require a strength reference and
an RPE chart cell for the upper bound. An absent maximum is omitted from
serialized prescriptions so pre-upgrade frozen workout identities keep their
canonical hash.

The review records whether all the movement's prescribed working sets matched
their set identities and roles, reached the upper bound at a usable load, and
had entered RPE at or below both original and final targets. The coach can use
one such session for a load suggestion after checking recorded loads and
recent recovery. It can propose a range through the existing week-proposal
and plan-change blocks. A load suggestion is prose and the athlete controls
weight entry.

## Exercise Metrics session trends (2026-11-29, local; #190)

`GET /api/exercises/metrics?exercise_id=…` returns `load_trend` and `e1rm_trend`, each with status,
percentage change when available, `sessions_per_group`, `eligible_sessions`
(capped at four) and `lookback_days`. Both compare the latest two eligible
sessions with the two before them within 90 elapsed local days, inclusive.
Load reads merged local and imported working weights without an RPE filter.
e1RM uses the Movement Trends chart's
estimator and verified imported session scope. Chart ranges are independent.
The coach continues to use its separate e1RM assessment. No provider call or
SQLite schema change is required.

## Exercise detail and builder trends (2026-11-29, local, #212)

The Exercises detail reuses the Movement Trend card and selects the movement
by exercise ID. The two chart endpoints match IDs case-insensitively, as the
detail route does. A late response cannot replace a newer chart selection.

The builder requests only the visible day's exercise IDs from the read-only
host endpoint `POST /api/exercises/trends`, in batches of up to 30. It reuses
results while editing and applies the same trend calculations and labels as
Exercises. New movements can show a working-load trend from local logs before
they have imported history. The response does not become part of the plan draft.

## Program Builder weight settings and set entry (#217)

The plan JSON carries optional `weight_basis`, `ls_e1rm` and `e1rm_source`
fields per movement. The source stores the selected exercise ID and its label.
The fields survive editor and workout draft transfers and are captured in the
original session prescription. Absent fields are omitted from saved JSON and
frozen workout identities. There is no SQLite migration.

With an alternate source, Log reads the trained movement's own Previous sets
and separately reads the selected movement's historical estimate. The estimate
obeys the existing recency cutoff and a missing estimate leaves starting load
manual. A TS completed during this workout still anchors its e1RM, and the
LSe1RM switch still controls use of checked sets from the trained movement.
The TM percentage belongs to the trained movement. Plan overrides are local
to the workout and leave the movement's saved Log defaults in place.

## Finish comparison and next-day load (2026-11-29, local, #208)

The read-only movement stress preview provides `next_day_load` as saved and
checked-draft stress for the seven local dates leading into tomorrow. Saved
history at the draft's exact start time is excluded when the draft has scored sets.
Finish uses checked sets,
counts each movement template once, and shows the workout's share of the total
for those movements. It identifies unavailable stress and missing usual baselines.
The calculation uses the training app's existing stress scores without changing the host
readiness, pattern or trial models. Session capture and the read-only review
endpoint remain available for saved evidence. Log and Recent no longer render
the separate review.

## Local-first workouts (2026-12-05, local; #145 Phase 1)

See "Save contract" above and `docs/adr/0003-server-first-hevy-backup.md`. Host side:
`training_integration.py` gained `hevy_decision`, `record_key_for_hevy`, `link_for_hevy`,
`pending_match`, `apply_hevy_update`, `record_local_workout`, `relink`, `replay_local_workouts`,
`catch_up_local_workouts`,
`hevy_deleted`, `delete_workout`, `restore_workout`, `list_archived`, `backup_info`. Host
`WorkoutSession.source` is `hevy` (default), `app` or `hevy_deleted`; `archived_workouts` holds
snapshots. Host routes: `GET /api/workouts/archived`, `POST /api/workouts/archived/{key}/restore`,
`POST /api/workouts/{key}/delete`. The two databases stay separate; the host reaches logging only
through `training_integration.py`.

## Local-first exercises (2026-12-06, local; #145 Phase 2)

See ADR 0003 (Phase 2). Interface changes, all under `/training`:
- `POST /exercise-creation` saves the exercise and queues its Hevy copy. It never calls Hevy and works with
  `HEVY_WRITES_ENABLED=0` and in preview. The reply has `exercise_id` (the record key: the local ID), `hevy_id` (null
  until Hevy has it), `backup_state` (`queued`, `sending`, `backed_up`, `needs_check`, `rejected`, `off`),
  `backup_error` and `message`. `state` repeats `backup_state`.
- `POST /exercise-creation/{id}/reconcile` is the read-only **Check Hevy** look (409 unless a check is needed);
  `POST /exercise-creation/{id}/send-again` is the athlete's explicit resend (409 unless the backup needs a check or
  was rejected). Neither is called automatically.
- `GET /exercise-creation/template/{id}` reads the copy-from details from the local catalog (by record key or Hevy ID);
  only an exercise missing locally falls back to Hevy.
- `GET /exercises` lists the picker; each entry adds `made_here`, `in_hevy` (0 while Hevy lacks it), `backup_state` and
  `backup_error`. An exercise made here is listed under its local ID only. `GET /exercises/local` adds `backup_state`,
  `backup_error` and `made_here`.
- `exercise_creations` gained `local_keyed`, `backup_state`, `backup_error`, `backup_attempts`, `lookup_attempts` and
  `next_backup_at`, added idempotently at startup; `state` is `complete` for every row. `exercise_backup.recover()`
  turns an interrupted `sending` into `needs_check`.
- Hevy IDs for an exercise appear only in: `exercise_creations.remote_id` and `local_exercises.hevy_id` (the link),
  `hevy_backup._hevy_ready` (workout bodies), `main._local_exercise_history` (no Hevy call), `hevy_links.apply_hevy_update` (translated
  back), and `HevyClient.sync_exercise_cache` (skips Hevy copies of exercises made here). The host database is unchanged.

## Local reads and the Hevy switch (2026-12-06, local; #145 Phase 3)

See ADR 0003 (Phase 3). Interface changes:
- `GET /training/hevy/workouts` (same shape) reads this server's data and never calls Hevy: `ids` are record keys for
  workouts recorded here and Hevy IDs for Hevy-only ones. Paging is `page`/`page_size` (at most 10). `page_count` is the
  current page, or one more when another page exists.
- History routes (`/hevy/exercise-state`, `/progress/data`, `/movement-stress/...`) merge Hevy-only history with this
  app's saved sets; `history_note` is always null.
- `GET /training/hevy-backup` returns `{mode, queued, needs_check, rejected, writes_enabled}`; `PUT /training/hevy-backup`
  takes `{mode: on|paused|off}`. Stored as `hevy_backup_mode` in the logging `app_settings`.
- With the mode not `on`: `POST /exercises/sync` and `POST /body-weight/sync` return `{..., skipped: mode}`; the Check Hevy,
  Send again, link and reconcile routes and `POST /rpe-history/import-bs-bridge` answer 409; the worker does nothing.
- Host: `training_integration.hevy_mode()` (default `on`); `_execute`-level gates in `run_incremental_sync` and
  `trigger_sync_full` return `{"status": "paused"|"off"}` before any import or wipe. `host_history.py` (host) is
  registered with `training.host_reader` by `training_integration.enable()`; it reads `WorkoutSession`/`WorkoutLog`
  read-only, excludes `source='app'` sessions, and converts pounds to kg. `recoverable_volume.py` (host) is
  registered with `training.session_advice` by the same `training_integration.enable()` call (#339), as the
  main-muscle recoverable-volume-status provider for live session advice.
- The worker refreshes the picker catalog every six hours (`exercise_catalog_synced_at` in `app_settings`), only when On.

## Rest alerts follow-up (#254, local)

The rest alerts row is offered in the running-rest sheet as well as the idle one,
and enabling alerts mid-rest schedules the current rest. A 404 from the rest-alert
PUT clears the device's `training.restAlertEndpoint` flag and shows a sticky
"Rest alerts stopped on this phone. Turn them on again." message; other sync
errors stay quiet and requests stay serialized. The server logs warnings (status
code or exception class only; never endpoints, keys or key contents) for non-2xx
deliveries, removed subscriptions, a recording-sender startup and a newly
generated `rest-alert-vapid.pem`, after which every phone must enable alerts
again. The timer stays silent, requests use `trainingUrl`, and the worker scope
stays `/training/` and network-only. Routes, storage and schema are unchanged.

## Skip rest placement and undo (#255, local)

Skip rest placement (#255): while a rest runs, the bottom bar shows a plain, muted
"Skip rest" button first, then −15 and +15; the accent `#restMain` button is hidden
then and keeps its place only for Start (idle) and Dismiss (rest over). The header
pill's running-rest sheet styles Skip like −15 / +15. Skipping from either place
shows "Rest skipped" with an Undo button for five seconds. Undo restores the
remaining time, rest total and exercise, restarts the timer, saves, and schedules
the lock-screen alert again. Starting a new rest or ticking a set clears the
pending undo. Rest-over Dismiss, Keep, saved rest times and the silent timer are
unchanged, and no stored keys changed.

## One-tap reps/RPE box (#258, local)

One-tap reps/RPE box (#258): on touch layouts (anything but a wide screen with a fine
pointer) a tap anywhere in a set's reps box, including the gauge or "@7", focuses the
reps field and opens the number pad with its RPE row, exactly like tapping the number.
The separate RPE sheet is not opened from there, the pad does not close and reopen,
and the outside-tap guards treat the RPE part as part of the field. The RPE part is
named "Reps and RPE performed. RPE 7" for screen readers, and the pad's RPE row (tap
again to clear) is where the value is set. The look is unchanged. Desktop keeps the
typeable RPE and its picker; the Targets sheet's RPErx picker is unchanged.

## Rest alert delivery (2026-12-13)

Reproduced VapidException before HTTP in two local images. The corrected Docker
build passed 13 focused server tests including signing and encryption with
intercepted HTTP. All 49 JavaScript checks passed after normalizing CRLF in the
mid-rest test fixture. The disposable Edge check passed opt-in, preview test
suppression, timer changes, reload, cancellation, recorded delivery and opt-out.
Live provider acceptance, physical iPhone sound and deployed data remain untested.
Full offline Docker suites passed with temporary SQLite storage (675 logging and 449 host tests).

## Foreground rest beep checks (2026-12-13)

Docker build and disposable startup passed, with 675 logging tests, 449 host
tests and 50 JavaScript checks. The 390px Edge preview observed three preview
oscillators and three saved low tones on a timed completion after reload.
Simulated session tests covered mixing, unavailable audio, skip, timing and
visibility. Actual iPhone music continuity, audibility and deployed behavior
remain unverified.

## Unified rest alert verification (2026-12-13)

Docker build and mocked startup passed. Offline tests passed for logging
(676), host (449) and JavaScript (50). Edge at 390px verified one settings
row, all five modes, mid-rest changes, reload and skip. Automatic produced
three oscillator starts and no recorded push while visible, then one recorded
push and no additional tones with simulated hidden state. Only explicit both
produced both. Tests covered stale, cross-device, repeated and worker-owned
claims. No real phone, live provider or deployed-data checks were performed.

2026-12-14 - On the mocked Docker preview, Edge at 390 x 844 passed the RPE button width, label fit, scroll to 10 and performed 7 versus target 8 checks. The original browser script also fails later on a null session-review ID.

### Workout set alignment

Mocked Edge checks at 375, 393, 430 and 1024 px confirmed centered targets and borderless active rows. The sticky selector test expects y=0 and also fails with the original CSS. Docker mock startup returned HTTP 200 for /training/log.

### Weigh-ins read by the host, and their background refresh (#392)

Weigh-ins stay in the logging database (`body_measurements`). The host reads them only through
`training_integration.weigh_ins()`, which returns `[]` before the host has started or when the read fails; the
dashboard then shows logged weights. The host's `bodyweight_choices` table (answers saved before #401) is kept
but no longer read.

### Exercise library read by the host (#396)

The Settings picker for bodyweight exercises needs the library, which stays in the logging database. The host
reads it only through `training_integration.bodyweight_exercises()`, which returns `[]` before the host has
started or when the read fails; Settings then offers only logged exercises that already count. The athlete's
choices are in the host table `bodyweight_exercises`.

### Bodyweight rules for training stress (#394)

The training stress index needs the host's Settings choices. `training/host_reader.bodyweight_kind(template_id,
title)` asks the registered provider (`host_history.bodyweight_kind`, which builds `bodyweight_load.stress_kinds`)
for `'added'`, `'assisted'`, `'partial'` or `None`. Without a provider, or when it fails, a library bodyweight
exercise is `'partial'`. The host reads the library's titles only through `training_integration.bodyweight_titles()`,
which returns `{}` before the host has started or when the read fails. Weigh-ins are read as above; training code
still imports no host modules.

The Hevy backup worker refreshes weigh-ins (read-only) at most every 6 hours while the Hevy switch is On: page 1,
or every page when none are stored. It records `body_weight_synced_at`, waits an hour after a failure and does
nothing in the read-only preview. Opening the Progress page still syncs everything.
