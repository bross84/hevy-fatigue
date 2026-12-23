# Controlled Phase 1 cutover and rollback

## Current deployment configuration

PR #70 was merged as `eb76a99`; GitHub published `sha-eb76a99`. The operator
completed final backups, populated the dedicated logging volume, started the
combined app from that published image, verified Cloudflare access and exact
preservation of every original database table, then explicitly enabled workout
writes. The combined app is healthy; old Rackbook remains stopped.

The canonical tracked configuration is now `deploy/production.compose.yml`,
reproducing the operator's resolved three-file server configuration exactly.
See `deploy/README.md` for read-only comparison, current server-file provenance
and the GitHub-first update workflow. This tracking correction itself does not
restart/recreate anything, edit server files or alter data. Root development
Compose and the historical write-disabled cutover template are not production
configuration. New configuration changes must be reviewed through GitHub first.

The remainder records earlier preparation instructions and rollback procedures;
its historical authorization/status statements are not the current deployment
state. Do not rerun earlier backup/staging steps over existing data.

## Historical cutover preparation

Current state: return to testing/review. The operator restored both original
apps after a temporary stop. No combined app was deployed and no final staging
was reported. The new logging volume exists and was verified empty. Do not run
the stop/backup/staging sequence again until release is separately authorized.
Physical tablet/PWA acceptance remains explicitly deferred by the user. Code
acceptance and an authorized GitHub commit/release workflow precede future
cutover work; a manually transferred uncommitted image is not the release path.

These instructions prepare a later operator-controlled switch. Do not run them
against production as part of implementation or testing. Keep access on the
existing private network; retain container `hevy-fatigue`, port 8125 and its
existing network/CasaOS configuration.

## Reviewed configuration, not yet applied

`docker-compose.cutover-review.yml` is an additive, initial write-disabled
override for the repository Compose file. Render it only during this review;
no `up`, `down`, restart, volume creation or service stop is authorized yet.
It requires Compose support for `!reset`; local Compose is v5.6.1 and the
operator reports homelab Compose v5.4.0. The final merged homelab validation
returned exit code 0. No configuration was applied.

| Item | Reviewed value |
| --- | --- |
| Project / container | `hevy-fatigue` / `hevy-fatigue` |
| Image | Required `PHASE1_IMAGE`: reviewed immutable image ID or repository digest; never infer from `latest` |
| Host storage | External existing `hevy-fatigue_hevy-data` at `/data` |
| Logging storage | External dedicated `hevy-fatigue_training-data` at `/training-data`; created and verified empty, not populated |
| Host database / key | `/data/hevy_fatigue.db` / `/data/app.key` |
| Logging database | `/training-data/rackbook.db` |
| Bridge | `/data/hevy_fatigue.db` |
| Network | External existing `hevy-fatigue_hevy-net` |
| Port | Existing 8125 to container 8000 |
| Write policy | Literal `HEVY_WRITES_ENABLED=0`, `RACKBOOK_READ_ONLY_PREVIEW=1` |
| Build / pull | Inherited build removed; `pull_policy: never` |

The override's external declarations refuse empty replacement volumes or a new
network. The logging volume must later be deliberately staged with the final
SQLite snapshot before any start; neither old Rackbook storage nor its key is
mounted writable into the combined app. The host keeps its original data/key
volume. `PHASE1_IMAGE` must exist on the deployment host before a future start;
the development machine's image ID is not evidence that it exists there.

The prepared image has now been loaded (not started) on the homelab as
`hevy-fatigue:phase1-cutover-20261031-233737`. The operator verified server image
ID `sha256:ced9a086530c228f1bea17f7f704ab2fbfca7e073d9ecb07be49b33f28f46801`,
matching the local reviewed artifact, Linux/amd64 and `HEVY_WRITES_ENABLED=0`.
That image is now superseded by later review fixes and must not be selected for
deployment. A future `PHASE1_IMAGE` must identify the release built from the
reviewed committed revision. Loading an image does not stage the logging volume
or authorize a service start. See training-verification.md for historical image
tests/checksum and the current review status.

Local config rendering confirmed both blockers remain set even with an
environment file containing `HEVY_WRITES_ENABLED=1`. Enabling real writes later
requires an explicit reviewed configuration change to both blockers; an `.env`
edit alone cannot enable this override. No write-enabling override is supplied.

Production's active host Compose file is
`/var/lib/docker-data/AppData/hevy-fatigue/docker-compose.yml`. The old Rackbook
uses its sibling `rackbook/docker-compose.yml` plus
`rackbook/docker-compose.fatigue-bridge.yml`. Host environment names show no
extra user-configured variables beyond `DB_PATH` and `TZ`; it has an `icon` label
that the repository base file does not contain. Preserve this label and all
CasaOS metadata by using the active host Compose as the base for the future
override, rather than replacing it with the repository base. The override now
explicitly adds the logging mount even when the deployed base lacks that mount.
The operator's active-file render confirms `restart: unless-stopped`, the
existing port/mount/network values, the `icon` service label, and top-level
CasaOS keys `author`, `category`, `hostname`, `icon`, `index`, `is_uncontrolled`,
`port_map`, `scheme` and `title`. Keep the current icon, custom title
`hevy-fatigue`, index `/`, port map `8125`, scheme `http`, empty hostname and
category `self`. The CasaOS launcher scheme describes its local port; it does
not replace or reconfigure the external Cloudflare HTTPS endpoint. Preserve
the unshared author/uncontrolled values by inheritance, not by inventing them.
A local merge fixture verified complete CasaOS/label preservation, unchanged
port/restart and the added logging mount against the reported structure,
including the empty IPAM object. The operator's merged homelab render passed
with exit code 0. This does not verify image availability or staged-volume contents.

The operator confirms Hevy-Fatigue uses Cloudflare, while Rackbook uses Tailscale.
The combined app retains the existing Cloudflare host origin, with training at
`/training/log`; no Tailscale or Cloudflare routing change is planned. Current
Tailscale serve routes are `https://ubuntu-server.taildbe131.ts.net/` to
`http://localhost:8126`, and port 8444 to `http://127.0.0.1:3001`. Leave both
routes and the existing Cloudflare tunnel untouched during review and cutover
unless a separately authorized requirement arises. Old-service retirement is
not authorized by this review.

For local render only (using a private env file that sets `PHASE1_IMAGE`):

```sh
docker compose --env-file /path/to/review.env -f /var/lib/docker-data/AppData/hevy-fatigue/docker-compose.yml -f /path/to/docker-compose.cutover-review.yml config --quiet
```

This validates syntax, not the existence or contents of external volumes/images.

## Draft transfer on each device

First inventory every device, browser profile, private session and installed
home-screen app actually used. Record its exact origin, including scheme and
port: LAN, Tailscale and HTTPS shortcuts may each have separate storage. Do not
infer that an empty draft at one address means another address/profile is empty.
The final target origin is the existing Cloudflare host origin plus `/training/log`;
the mocked preview origin is only for practice and is not the transfer target.
The old Tailscale origin and new Cloudflare origin have independent browser
storage and service-worker registrations. The old root-scoped worker cannot
control the Cloudflare host. Do not delete site storage or unregister workers
during this review. At cutover open the Cloudflare training URL directly on both
devices and replace an old Rackbook shortcut if used; its old `/log` URL and root
manifest do not identify the new `/training/log` app. Verify the new training
manifest starts `/training/log` with app scope `/` and the worker scope is `/training/` on the Cloudflare
origin.

For the current review, do not save workouts, discard drafts, reload an open
old editor or remove home-screen apps. In each already-open old page, this
optional console snippet reads only the known draft keys and reports presence;
it makes no API calls and changes no storage:

```javascript
(() => {
  const read = key => {
    try { return {value:JSON.parse(localStorage.getItem(key)), invalid:false}; }
    catch (_) { return {value:null, invalid:true}; }
  };
  const workout=read('logDraft'), editor=read('mesocycleEditor');
  const form=document.getElementById('editor');
  console.log({
    origin:location.origin,
    workoutDraftPresent:!!workout.value,
    workoutDraftUnreadable:workout.invalid,
    workoutHasIdentity:!!workout.value?.client_workout_id,
    workoutHasFrozenRequest:!!workout.value?.frozenSave,
    storedEditorPresent:!!editor.value,
    storedEditorUnreadable:editor.invalid,
    editorCurrentlyOpen:!!form && !form.hidden
  });
})();
```

Also ask whether Save was ever attempted for each retained draft. The absence of
an identity/frozen request is not evidence of non-delivery: the old logger has no
durable save journal. A timeout, closed page or lost response from an old save is
a blocking ambiguity. Preserve the draft and investigate the existing remote
workout and local records read-only before transfer/resubmission. Importing it
and assigning a UUID does not deduplicate a previous unjournaled remote save.

| Device / profile / exact origin | Workout present | Old save ever attempted / outcome | Open unsaved editor | Export retained / verified | Final import verified |
| --- | --- | --- | --- | --- | --- |
| Dev PC / existing browser / `https://ubuntu-server.taildbe131.ts.net` | None, operator confirmed | No uncertain outcome reported | None, operator confirmed | Not needed while empty | Not needed while empty |
| One tablet / existing browser or shortcut / same Tailscale HTTPS origin | None, operator confirmed | No uncertain outcome reported | None, operator confirmed | Not needed while empty | Not needed while empty |

The operator reports only those two devices and nothing unfinished in Rackbook.
This is device-owner confirmation, not automated access to either device's
storage. Recheck both immediately before cutover if Rackbook is used again.

Export one file per origin/profile and keep both source and destination drafts
until verified. Do not merge competing device drafts by importing over one
another; preserve each export and decide which draft to continue. Inspect a
replacement prompt deliberately. Exports contain workout details: keep them in
private device storage, not Git or chat attachments. Re-export after subsequent
edits before the eventual final snapshot. No draft absence/export/import is
certified until checked on that actual device/profile.

Before stopping Rackbook, finish its workout or export the draft on **every
phone/tablet/browser profile**. Storage belongs to the old origin and is not
accessible from the new address. Run this small helper in the old Rackbook page's
browser console; it reads only the identified workout/timer/unit keys and never
calls Hevy or modifies the old repository:

```javascript
(() => {
  const draft = JSON.parse(localStorage.getItem('logDraft'));
  if (!draft) throw Error('No workout draft on this device.');
  const data = {draft, unit:localStorage.getItem('unit') || 'kg',
    restSecs:localStorage.getItem('restSecs'), restEnd:localStorage.getItem('restEnd'),
    restTotal:localStorage.getItem('restTotal')};
  const blob = new Blob([JSON.stringify({version:1,type:'workout-draft',data},null,2)],
    {type:'application/json'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
  a.download='rackbook-workout-draft.json'; a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
})();
```

The inspected source does **not** persist current microcycle editor changes and
clears old editor backups at page load. Save the plan normally before leaving
the old editor. A plan save does not complete a workout. If a current editor
snapshot is present in browser storage from an earlier version, export only that
known key (never dump all localStorage):

```javascript
(() => {
  const data=JSON.parse(localStorage.getItem('mesocycleEditor'));
  if (!data) throw Error('No stored editor draft. Save the open plan before leaving.');
  // Accepted current shape: {plan, wi:0, si:<selected day>, assignmentCatalog:{...}}.
  if (!data.plan || !Array.isArray(data.plan.weeks))
    throw Error('Retired editor format. Keep this backup and save the plan in the old editor.');
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify({version:1,type:'microcycle-editor',data},null,2)],{type:'application/json'}));
  a.download='rackbook-editor-draft.json'; a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
})();
```

The combined app no longer has a **Transfer device draft** panel (removed
2026-12-13): there is no Export draft JSON button or Import file picker on Log
Workout or the microcycle editor, so a draft cannot be moved onto the new origin
from the app. Finish and save every workout, and save open plans, before
stopping Rackbook. Anything exported with the helper above is an archive only.
Keep it until the saved workout and exact local records are verified.

If a transferred draft has a pending save, use its recovery status first. A
`remote_saved` draft offers local retry. An `uncertain` draft needs the existing
Hevy workout ID for read-only reconciliation. Do not start a new save identity
merely because the response was lost. Definite rejections expose an explicit
correction action. This includes local plan/TS validation failures. Correction
retains the edited sets but creates a new save identity and a fresh payload.
If writes are disabled or credentials are missing, the attempt stays prepared:
fix the configuration and use **Resume prepared save** with the original identity.
Do not reinterpret older uncertain records as prepared based only on an error
message.

## Operator checklist

1. Record the **deployed** source/image revisions of both containers. Inspect
   actual mounts (`docker inspect hevy-fatigue` and `docker inspect rackbook`),
   existing network, CasaOS metadata and paths. Do not assume volume names from
   development. Record the container environment without sharing secret values.
   Confirm which volume owns `/data/app.key` for each service.
2. Create consistent timestamped backups of both databases using SQLite's backup
   API, including WAL content. Use `tools/backup_sqlite.py SOURCE NEW_BACKUP` in a
   runtime that can read the volume. It refuses to overwrite a destination and
   runs `PRAGMA integrity_check`. Keep each matching key file with its respective
   backup, with restrictive permissions. Never print key contents. A database
   dump alone is insufficient to restore encrypted host settings. If Settings
   says the saved key can't be read with the current key file, the wrong or a
   new key file is mounted: restore the matching file and restart. The saved
   values are left untouched, so this always recovers them; saving the key again
   also works but leaves older encrypted settings tied to the old file.
3. Finish/export each device's drafts using the preceding instructions. Save
   unsaved old microcycle edits before navigating away. Record daily/pattern
   outputs from the current host for the same cutoff date and data.
4. Stop the **old Rackbook writer** and keep its container/volumes recoverable.
   Do not delete anything. Stop the host briefly for its final database/key
   snapshot if settings are being changed. Retain the original host volume and
   encryption key together.
5. Make the final consistent logging snapshot with the backup API after the old
   writer is stopped. Copy that snapshot into a **new dedicated logging volume**
   as `rackbook.db`. Do not mount the original logging volume writable in both
   applications. Keep the old snapshot/key pair as rollback material.
6. Build the reviewed revision. Confirm Compose resolves the **existing host
   volume**, not a newly named empty replacement. The combined service mounts
   existing `hevy-data:/data` and separate `training-data:/training-data` with
   `DB_PATH=/data/hevy_fatigue.db`,
   `RACKBOOK_DB_PATH=/training-data/rackbook.db`,
   `HEVY_FATIGUE_DB_PATH=/data/hevy_fatigue.db`, `TZ=America/New_York`.
   First start with `HEVY_WRITES_ENABLED=0`. Preserve existing tunnel/network
   access, name, port 8125 and CasaOS metadata. Use an override with `external:
   true`/`name:` for discovered existing volumes where needed; inspect
   `docker compose config` before starting.
7. Run `tools/data_inventory.py` against before/after **copies** and compare
   counts, latest TS values, active plan, completion links and trial hashes.
   Startup legitimately adds journal/schema/migration setting rows and may
   deactivate a fully completed plan; investigate all other differences.
   Existing trial payload hashes must remain identical. Check the logger's
   previous sets and exact low RPEs. Check cache/exercise references and units.
   The verified preflight also identified an LF/CRLF-only `rpe_chart_source`
   fingerprint change: accept this only when both fingerprints match the chosen
   CSV byte variants, every RPE chart row is identical, and other settings are
   preserved. Do not dismiss arbitrary setting changes as metadata.
8. Verify the same daily and pattern outputs against the captured host baseline,
   at the same date/cutoff and with unchanged check-ins/Hevy data. The deterministic
   fixture regression is additional evidence, not a replacement for this
   deployed-data check. Ensure same-day training remains excluded where intended.
9. Confirm on each device that no unfinished workout was left on the old origin
   (drafts can no longer be imported; see above).
   Uninstall/re-add an old home-screen shortcut if it points to the old origin.
   The combined training manifest starts `/training/log` with app scope `/`, so Menu links to the
   dashboard stay inside the installed app. Its worker scope is still `/training/` and cannot own the
   root dashboard. A shortcut added before the scope change keeps the old scope: delete it and add it
   again from a training page.
10. Perform the phone checklist below with mocked/disposable data first. Only
    after save-recovery regressions pass and all operator checks succeed, set
    `HEVY_WRITES_ENABLED=1` for the controlled cutover. Confirm the shared host
    credential through Settings; never re-enter it into logging storage.
11. Keep the old deployment stopped, with source, image and backup/key pair
    available. Record the cutover timestamp and first combined-app workout ID.
    No deletion or automatic retirement is part of this phase.

For volume copies, mount the old volume read-only and a separate backup directory
or new destination volume. Example **inside a maintenance Python container**:

```sh
python /app/tools/backup_sqlite.py /old-data/rackbook.db /backup/rackbook-final.db
python /app/tools/data_inventory.py /backup/rackbook-final.db
```

Do not use `cp rackbook.db` against an actively written SQLite database while
ignoring its WAL. Copying the already closed, verified backup artifact to the new
volume is safe. Volume names and maintenance-container commands must use the
actual names established in step 1.

## Physical phone/tablet checklist

Record device/browser/version separately from automated browser results:

1. Today → submit/review check-in → Plans.
2. Load a selected pending day; confirm that loading/discarding does not complete it.
3. Enter weight/reps/RPE by touch. Tap set completion with keypad open and verify
   the tapped row stays under the finger. Verify TS pins e1RM.
4. Switch page and per-exercise kg/lb; completed canonical weights stay fixed.
   Inspect plates and warm-up removal.
5. Start timer, leave and return; reload and restore the same draft/identity.
   Test the alarm and wake-lock behavior on the physical device.
6. Save once. Confirm exact local sets, TS/TM and one plan completion; next pending
   day appears. Check a low RPE remains exact after normal and full monitoring sync.
7. Use disposable mocks to exercise uncertain-save and local-finalization recovery.
8. Open Progress, Recent, Stress and RPE Charts; return to Today and Check-in History.
   Settings must open the host tab. Revisit the optional trial only through Settings.
   Movement stress is `rackbook-stress-v2` (84-day history-aware reference e1RM):
   back-off-heavy sessions score lower than under v1 and session bands shift. That
   is intended, not a regression. Nothing is stored; rollback restores v1 scoring.
9. AI Coach week proposals (mocked or disposable data first): ask the coach for a concrete
   week, confirm the proposal card shows a diff and that Save as draft creates one inactive
   microcycle (repeat clicks reuse it) and never changes or activates the active plan.
   The new `plan_proposals` table is additive and harmless to roll back.
   AI Coach plan changes (mocked or disposable data first): ask the coach to change the active
   plan, confirm the card lists the change day by day and that nothing changes before Accept.
   After Accept, the plan shows the change, stays active or inactive as it was, and finished days
   are untouched; Undo restores it exactly. A change written before a builder edit must be refused
   as stale. The new `plan_changes` table is additive. Rolling back keeps accepted changes in the
   plans (they are ordinary plan edits) but removes Undo; the stored previous versions stay in the
   table if they are needed by hand.
10. Weekly coaching call (mocked or disposable data first): finish every day of a microcycle and
    open the Log page with nothing else planned. One "Weekly coaching call" should start by
    itself above Planned workout; a reload must not resend it, and AI being unavailable must
    leave Run it back and logging available. Accept as next week (on a proposal in the call)
    and Run it back must each create one next microcycle (program numbering continues), make it
    active, and leave the finished week unchanged; Undo must restore the previous state until
    the new week is trained or edited. If the next week was built by hand instead, the call runs
    at its day-1 check-in. Day 1 no longer starts a separate opening review. The new
    `microcycle_successors` table is additive. Rolling back keeps the created weeks as ordinary
    plans and restores the old opening/closing reviews; saved calls remain readable in AI Coach.
    Microcycles finished more than 14 days earlier get a call only on request.
11. Skip day (mocked or disposable data first): on the log page choose a microcycle with an open
    day, press "Skip this day" with a note, confirm the microcycle shows as finished with the day
    marked Skipped, then load the next microcycle's day 1 and confirm its check-in. The skipped
    microcycle's review should start first and mention the skipped day and note as not trained.
    The two new `mesocycle_completions` columns are added on first start and default to
    `completed`; rolling back leaves them unused and older code would show a skip as a manual mark.
12. Failure reasons and rolling windows (mocked or disposable data first): make a daily
    recommendation fail (a mocked provider error, or a reply that breaks the format) and confirm
    the Readiness card says why instead of only "Response failed", that Retry still works and
    nothing is resent automatically, and that a turn saved before this build shows the old message.
    The host `coaching_turns` table gains a nullable `failure` column on first start; rolling back
    leaves it unused and nothing is lost. Coach evidence now groups pattern stress and workload in
    rolling 7-day windows ending today (the old Monday weeks and `weekly_workload` are gone from new
    reports; saved conversations keep the evidence they were frozen with). Nothing else is stored.

## Rollback

**Before any new combined-app writes:** stop the combined service and restart the
prior host/logger deployments against their original volumes and matching keys.
Keep the prepared copies for diagnosis. Do not run two logger writers.

**After new writes:** first stop the combined writer and back up its updated
logging database consistently. Preserve new host check-ins/settings and its key
as well. Transfer the updated logging database back to the old logger's intended
volume **before** restarting it. Added journal tables may remain; the old logger
ignores them. Keep the old logger's matching encryption key and original
credential rows (inactive but preserved by the combined app). Confirm record
counts, TS, plans and completion links before resuming. Never restore an older
logging backup over new workouts or repost them from an exported draft.

The old logger does not understand the new save journal. Resolve every pending or
uncertain combined save before using its draft in the old app; otherwise return
temporarily to the combined app for verified reconciliation/local finalization.
Maintain a copy of the updated database and all device exports until recovery is
confirmed. If host data must be restored, preserve its newer check-ins/settings
instead of replacing them with a stale snapshot.

## RPErx / RPEact release follow-up (not deployed, 2026-11-04)

The user authorized committing and pushing this follow-up without local Docker.
Local Docker is not required for publication of the branch; existing GitHub CI
can verify the container runtime. Before a separately authorized deployment, back
up both databases with matching rollback key material under the existing procedure.
Logger startup adds only nullable `logged_sets.target_rpe`; it does not backfill
historical targets or alter monitoring tables. Keep the new logging database and
all pending journals on rollback; do not remove the column or restore an older
snapshot over newer saves. Older code does not record new target values.

Pending/frozen saves from before this upgrade must retain their UUID and payload.
Do not replace them to add targets: the server preserves legacy hashes and can
finish their existing local effects with an unknown prescription. Before changing
versions, preserve/export unfinished device drafts and resolve ambiguous saves
using the existing read-only reconciliation procedure. Verify the physical
PWA/tablet controls separately: Rx 6, actual 5 and then 7 should retain Rx 6 and
the performed weight while moving eligible next-set suggestions up/down. Check
reload and Recent history during the next authorized normal workout; do not
create a production test workout. No deployment or device acceptance occurred here.

## Routine latest-based updates (2026-11-04, supersedes image-pin steps above)

The user authorized restoring `docker compose pull && docker compose up -d`.
Use the reviewed `deploy/production.compose.yml` with the latest image and no
`pull_policy: never`; initial installation must retain the existing external
volumes, network, project identity and all settings. After installing it once,
future published app updates require only pull and up from the server's existing
Compose directory. No `down -v`, volume removal or database reset is needed.

The operator has reported fresh integrity-checked backups of both databases and
the matching host key for this update. Preserve these and the old image; do not
repeat backup work solely because the image reference changes. Finish/export
active workout drafts before recreation. Verify running health and existing
history/settings afterward, followed by the RPE controls; normal workout/device
acceptance remains separate. Rollback can select a known old image with the same
current volumes; never overwrite newer workouts with a stale database snapshot.

## Session-review release follow-up (local only, 2026-11-04)

Routine deployment continues to use latest with pull/up; do not restore digest
pins or pull_policy: never. This follow-up adds the logger-only `session_reviews`
table. Existing DB/key paths, external volumes, settings and host monitoring are
unchanged. Old histories/frozen trials are not backfilled. Keep newer logging
records and pending journals on rollback; older application images do not record
session-review evidence, and a stale backup must not overwrite newer workouts.

Finish or export active workout drafts before updating. Existing drafts and
frozen save identities remain valid and must not be replaced to add snapshots;
those without a captured initial prescription show review unavailable. On new
sessions, confirm original prescriptions survive edits/deletions/reload, LS on/
off still governs next-set weights, and saving completes the plan once. Verify
the description after normal save and from Recent; use mocks for fault recovery
and do not create a production test workout. Physical-device acceptance and
actual deployment of this change are pending. No commit/push/deployment occurred
as part of local implementation.

## Optional weight-source release follow-up (local, 2026-11-05)

Use the normal latest-based update workflow after a separately authorized
publication/deployment. Startup adds exercise_refs.auto_weights with default 1;
existing records/settings remain intact and no databases or keys move. No
historical workouts/trials/reviews are regenerated. No local container build or
production data experiment is needed for this UI/preference change.

On the device, tap the selected e1RM/TM tile again: neither should be selected,
LS should be disabled, and supplied weights should remain unchanged through
RPE edits and reload. Loading another session for that exercise should remember
the choice. Another exercise should retain its settings. Selecting either source
again should restore the existing auto/LS behavior without changing completed or
fixed/manual weights. Use mocks for fault recovery; verify a normal save/review
without producing a test Hevy workout. Preserve pending save identities before
rollback; older images cannot parse new manual-basis review evidence in pending
requests. Keep the current logger database rather than restoring a stale copy.

## Provisional advice release follow-up (local, 2026-11-05)

Use the existing latest pull/up workflow after authorized publication. This
follow-up adds three logger-only advisory tables; existing databases, volumes,
credentials/settings, models, frozen trials and source-selection boundaries are
unchanged. Finish/export active drafts as usual. Legacy frozen requests remain
valid without advisory links and must not receive replacement save identities.
No real-account experiment or extra production test workout is part of release.

Device acceptance: complete a daily check-in, load a fresh planned session, open
its provisional advice and inspect evidence/date/uncertainty. Accept and Modify
must only record intent; sets/reps/weights/program must stay unchanged until the
user edits them. Dismiss collapses repeat similar advice; Not now can be reopened
on the same record. Reload must retain the recorded decision. Source-off and LS
on/off weight behavior must remain intact. Advice unavailability must not block
ordinary logging. Refresh reads recorded decisions, not a fresh evaluation after
changed inputs. Current evidence is immutable and labelled as such.

During the next normal save, verify one Hevy workout and one journal completion,
with exact actual dose separate from the chosen intent. Review/Recent should show
matches/mismatches and only later date-only check-ins in the follow-up window.
Use disposable mocks for interrupted decision responses, concurrent decisions,
rejected-identity correction, failed local outcome commit and reconciliation.
Linked outcome failure leaves local completion pending and must never cause a
remote repost. Keep current databases and all pending identities on rollback;
older images do not understand advisory links. Do not restore stale snapshots
over newer workouts. Physical-device/deployed acceptance of this follow-up is
pending; local implementation did not restart or deploy production services.

## AI training-review release follow-up (local, 2026-11-05)

No deployment is part of implementation. After separately authorized release, use
the existing latest-based pull/up workflow and retain both databases/key material.
Startup adds only host coaching_conversations and coaching_turns tables; no logger
migration or rewrite of existing workouts, plans, trials or settings is required.
The old image can ignore the additive tables; preserve current databases and any
pending workout-save identities during rollback. Never restore stale workout data
merely to remove AI conversations. Conversation history and evidence are personal
training data stored with the host database.

On the deployed device, open AI, retain the existing model/key settings and choose
Review my training. Confirm evidence date/window, known session counts, actual
movement exposure intervals and unknown historical targets before assessing advice.
Confirm it distinguishes an inferred phase from a recorded goal. Discuss a goal or
proposed phase, reload, and reopen the saved review on another device. Both turns
and original evidence date must survive without another provider request. A new
review should include recent training and bounded previous conversation excerpts.
Verify no plan/workout inputs change. Interrupted responses should be labelled and
not resent. Physical device, live-provider quality/cost and deployed-data acceptance
remain separate checks; do not create test Hevy workouts for this feature.

## AI model selector release follow-up (local, 2026-11-05)

After separately authorized publication, use the unchanged latest pull/up workflow.
This selector refresh has no schema or credential migration. On an existing device,
confirm its saved model remains selected (as Custom model if no longer a preset).
Select a budget preset, check its input/output price hint and reload to confirm
selection persistence. The next review turn should record that exact ID. A new
browser with no saved preference should default to GPT-6.1 Terra. Provider access
and actual live costs remain separate checks; no production AI requests were used
for verification. Existing review evidence/history and workout behavior are retained.

## Dashboard release acceptance (local, 2026-11-06)

After a separately authorized release, verify the host at 2560x1440: the left
navigation matches Log Workout; readiness/pattern stress, central charts and recent
sessions occupy independent columns. Verify tablet two-column and phone one-column
layouts, drawer close/Escape, Settings/AI/history hashes, and host-to-training links.
Check Light/Dark/Auto, tonnage/RPE load/set-count and chart ranges without losing
the actual data. Confirm missing check-ins remain gaps/unknown and joint warnings
remain visible when the existing model supplies them. The original check-in form
and its automatic prompt remain unchanged.

Test physical PWA safe areas, touch controls, rotation, chart interaction and a
normal check-in separately; automated desktop-browser evidence does not satisfy
device acceptance. No storage/schema migration or draft clearing is required.
Rollback restores the prior host page while retaining both databases, keys,
training UUIDs and frozen save payloads. No production restart, publication or
deployment is authorized by this local implementation.

## Compact logger release acceptance (local, 2026-11-06)

Implementation/testing is local only. Do not publish, deploy or restart production
as part of this change. After separately authorized release, confirm the new
`/training/static/logger-layout.js` and `.css` are served with the logger; the
network-only `/training/` worker requires no cache/storage migration. Keep existing
drafts/localStorage intact, especially UUIDs and frozen/uncertain saves.

On the 2560x1440 desktop, verify left navigation, compact set columns, exercise
outline and selected loader/history/notes. Open multiple exercises, select two
instances of the same movement, edit a note, drag an exercise and reload. Confirm
order, notes and the same save identity survive. At tablet/phone widths, verify
the original controls return once, with no duplicate/missing loaders. Check drawer
close/Escape, touch keypad and Next, units, TS/TM, Rx/actual, and timer continuation
after rotating/resizing/returning to the PWA. These physical-device checks remain
pending; browser automation is separate evidence. Use the next normal workout for
real-save acceptance, never a test Hevy workout.

There is no logger schema migration in this UI pass. If reverting its code, retain
both databases, keys and existing drafts/frozen save payloads; follow the existing
post-write rollback rules rather than clearing storage or reposting an attempt.

## Motivation check-in release follow-up (local, 2026-11-06)

After separately authorized release, keep the latest pull/up update workflow.
Startup adds the logger-only session_motivation table; there is no host-schema,
credential or model migration. Finish/preserve pending drafts and keep both current
databases and key material. Existing frozen requests without motivation remain
valid. Pending requests containing motivation require this version to preserve
that metadata; retain their identities and do not automatically repost on rollback.

Device acceptance: load a normal session and confirm motivation starts unanswered.
Select a rating/reason/note, reload, and confirm preservation without changes to
sets, loads or fatigue scores. Clear returns it to unknown. During the next normal
workout, save once and check the answer in its review/Recent. Start a new AI training
review and inspect motivation_checkins for the saved answer/reason/note. Existing
AI review evidence must not change silently. Motivation edited after a working set
was marked complete is labelled as later context. No production test workout is
needed; live-device/deployed-data acceptance remains pending.

## Dashboard alignment follow-up acceptance (2026-11-06)

This approved local UI follow-up replaces the uneven dashboard column stacks
with equal-width cards aligned by row and moves Fatigue Trend to the first row
beside Readiness. It also gives every desktop logger exercise card the same
capped width without changing compact inputs or the left-hand navigation.

After a separately authorized publication, use the normal latest pull/up workflow
from the existing server Compose directory; this change needs no server edits,
SSH work by the coding agent, database migration, key changes or storage reset.
Retain current databases, keys, drafts and frozen save identities on rollback.

On the actual tablet/PWA and desktop, check equal card edges, aligned row bottoms,
Fatigue Trend placement, chart readability and menus at the real browser zoom.
Check long exercise names and mixed expanded/collapsed logger cards, compact set
inputs, keypad, timer return and rotation. Automation used disposable mock data;
physical-device and deployed-data acceptance remain pending.

## Chart-focused dashboard acceptance (2026-11-06)

This presentation-only follow-up supersedes the equal-card dashboard composition.
Readiness becomes a compact summary; Fatigue Trend spans the dashboard, with the
other charts side by side on wide desktops and stacked on smaller screens.
Pattern stress and Recent sessions remain below them. Left navigation, existing
model data, chart controls and logger behavior are retained.

For a future separately authorized release, retain the standard latest-image
pull/up workflow. No direct server edits, migration, volume/key change or draft
reset is needed. Verify the actual desktop/tablet/PWA at its normal zoom:
compact summary and check-in state, readable axes/legends, responsive chart
stacking, range/signal controls, themes and navigation. Use the next normal
workout for live-data acceptance; do not create a production test workout.
Physical-device and deployed-data acceptance remain separate from automation.

## Required motivation / weekly Coach acceptance (local, 2026-11-06)

After separately authorized publication, retain the existing latest pull/up flow.
Startup adds only logger session_checkins. Host conversation schemas, keys and
existing logger tables remain intact. Keep all original database/key rollback
material and pending UUID/payloads. Older frozen saves without checkin_required
continue normally; do not inject new defaults into them. A new-format pending
request should finish on a version supporting its confirmed-check-in contract.

On the next normal workout, choose motivation and optionally a note, then Confirm
check-in. There is no reason dropdown. Confirm daily check-ins, fatigue scores,
RPE/loading/toggles and completed weights remain unchanged. On day 1 of a fresh
planned week, inspect the automatic opening review and its current observation.
Reload and use another device without generating a duplicate response. AI/key
failure must allow logging after local confirmation; reconnect before upload.
Do not create production test workouts or force real API failures to verify this.

At normal week completion, manually choose Review this week with AI Coach from
Plans or the logger's completed-week view. Confirm linked actual sessions, manual
marks and opening discussion are distinguished. Discuss the next week in that
saved conversation, reload, and verify persistence. No plan edits occur merely
from a review or follow-up. This is tied to planned week identities, not calendar
weeks, and only runs with the app open. Physical devices/live-provider quality,
cost and deployed-data acceptance remain unverified for this local follow-up.

## Daily interpretation and historical range acceptance (local, 2026-11-06)

Use the normal reviewed GitHub/image update workflow when this feature is released.
There is no new schema or production configuration change. Keep existing rollback
material; no new backup/cutover/service replacement is requested by this change.

After deployment, submit a normal daily check-in with the existing AI key/model.
Check that ratings save, then a short AI daily interpretation appears with its
capture/model/status and Discuss with AI Coach link. Reload must retain it without
another automatic request. Discuss a follow-up and reload the Coach conversation.
A previously saved check-in without an interpretation should start automatically
when today’s dashboard opens. A changed rating should create new current evidence
without rewriting the old
review. Unchanged ratings should reuse their existing version. Daily AI failure
must leave the check-in and workout logger usable; interrupted responses must not
automatically repost. Retry appears after a failure and disappears after success.

Fatigue Trend should show prior usual-range shading once coverage is sufficient
(14 eligible observations spanning 28 days in the prior 84 days), otherwise state
what is collecting. Check raw combined dashed line, smoothed solid line, 0–20 axis,
missing-day gaps, tooltip raw values and personal range count. Fixed Optimal/
Recovery bands are removed from this chart. Subjective/objective/combined scores
remain in Readiness. Old numerical advice is available in diagnostics only.
Confirm fatigue/pattern/trial results, motivation separation, saved programs,
RPErx/act, manual weights and the automatic-adjustment toggle remain unchanged.
Physical PWA/live-provider/deployed-data checks are operator acceptance, separate
from mocked browser/regression verification. No automatic programming changes.

With `COACH_TOOLS_ENABLED=1` (#304), the daily interpretation is built from the
short digest and the first note may use lookups that end the day before the
check-in. A check-in that showed "Daily context is too large" gets a note on
Retry. The card still shows one action and one sentence. There is no schema
change. Turning the switch off returns new daily notes to the old path, and saved
ones keep the evidence they were frozen with.

Athlete notes (#295): the coach now also reads the athlete's own notes on
plans, planned movements and logged movements. No schema change. Rollback is
the previous image.

Program setup (#316, first half): a new rackbook table `program_setup`, created
on startup, and `/training/api/program-setup` (read, save) plus
`/training/api/program-setup/anchor`. The Microcycles page shows a Program setup
card and the AI Coach tab points to it until a setup is saved. Once saved, the
coach is told it on every message; with nothing saved, requests are unchanged.
Rollback is the previous image: older builds ignore the table, which can be left
in place.

Program setup layout and describe-your-program (#322, #323): no schema change.
The saved setup's format is unchanged, so a setup saved before still opens; the
limit on movements rises from 10 to 40 in a setup, with at most 10 in one
microcycle. A new host route, `POST /api/ai/program-setup/draft`, sends the
athlete's description to the AI provider saved in Settings and returns a setup
to check; it stores nothing and needs a saved key and model. Rollback is the
previous image; a setup saved with more than 10 movements is then refused by
the older build until it is edited down, so roll back before saving one if in
doubt.

Program setup movement search (#334): screen only, no schema or route change.
The + and swap boxes fill in the best match in grey instead of opening a list.
Rollback is the previous image.

If a daily interpretation remains pending for five minutes, reload its dashboard
card or saved AI Coach conversation and use Retry. The saved check-in and
evidence are reused. The Coach conversation can retry a check-in from an earlier
day. A recent pending attempt should offer status only.

For the compact recommendation release, verify that the dashboard shows an
action and one sentence of reasoning after a daily check-in. Open Discuss with
AI Coach for follow-ups and previous saved conversations. A check-in with a
completed older interpretation can receive the new format once. Check a reload
reuses the new saved response and Retry remains available after failure.

Verify the recommendation, reason and Discuss with AI Coach link appear inside
Readiness on desktop and phone. Check Retry in the same area after a failure.

For the daily check-in dialog, verify on the physical PWA that the missing
check-in prompt is visible on Today and tapping it opens the form. Dismiss
using Close or the backdrop, reopen, and submit a normal check-in. Verify a
direct visit to Settings stays on Settings when today's check-in is missing.

On the physical PWA, verify Readiness groups the missing check-in message
and action, Log Workout opens the training logger, and current Pattern
stress appears before Fatigue Trend. On desktop, confirm Fatigue Trend
still spans the analysis area.
When a daily score is available, verify that `/ 20` appears beside the value.

On the phone and the gym tablet (upright and sideways), check the one-exercise
layout: the strip lists every exercise and tapping a card switches; the button
row opens Info, Targets, Note and Plates as sheets; Targets changes the rest in
15-second steps; ticking the last set moves to the next exercise; a superset
alternates without rest until both have done the round; the countdown sits in
the header's top-right; the plate strip shows pounds, is absent on dumbbell
exercises, a smith machine exercise shows it, and "No bar" shows the plates per side; typing reps shows the RPE row
without moving the keys; Finish shows one line per exercise and See more.

On a physical phone, start a normal workout and verify that the next working
set shows the check-in requirement and that a warm-up can be marked done
before confirming. Tap Go to check-in on the set (it jumps to the check-in
at the top), confirm, and tap the 48px
square tick at the end of the set's line. Check that the rest timer starts,
the outline and filled tick move to the next set, the set stays on one line,
and that optional advice is available below the set rows. On the gym tablet,
held both upright and sideways, check the same tick and next-set outline, and
that it shows one line per set (the tablet layout), not the phone layout.
Check the plate strip above the rest timer follows the next set and opens the
loader when tapped, and that the number pad shows the plates for a typed weight
without its keys moving. Tap the numbers line to open and close e1RM/TM. Use
"⋯" → Swap exercise after ticking one set: the ticked set stays and the rest
move to the new lift. Save, then confirm the session review lists both.

If a normal workout needs recovery on a physical phone, verify the rest
timer remains visible and the regular Save action is hidden. Use Finish
local records for a confirmed Hevy save or Check save status for an unknown
outcome. Reconcile only an existing workout that matches the retained draft.

Week text was removed (#205). On the physical PWA open the Microcycle Builder and check that
there is no "Write week as text" button, that New microcycle and Edit plan still work, and that the
Log page's Preview day lists a day's sets such as `1x3@8 TS, 2x5@7`. Open a plan saved earlier and
check that it still loads and saves.

For the day check-in, on the physical tablet and phone start a workout whose squat is not
"Squat, Low Bar w/ Belt" (for example Squat (Barbell)). Check that no exercise card asks about
soreness or motivation, that the check-in at the top shows motivation then Pattern soreness with
Squat, Press and Hinge, and that Go to check-in on a locked set jumps there. Rate Squat and tick
Hinge pain, confirm, finish, then open the saved workout's soreness edit in Recent: Squat and Hinge
pain are shown and Press is blank.

## Stabilization release gate (2026-11-20; local only)

No commit, push, image publication or production restart is authorized by this
implementation. Keep existing container identity, port, network, volumes, keys
and rollback material. Before a separately authorized release:

- Back up the logger database with the normal release procedure. Startup adds
  exercise_creations without rewriting existing workout/trial records.
- Keep the workout write/preview flags unchanged. Saving an exercise no longer needs
  them (it is local); the Hevy copy of a new exercise respects the same flags,
  including client-layer preview protection (ADR 0003, Phase 2).
- Resolve or retain any sending/uncertain exercise-creation journals before
  rollback. After Phase 2 an exercise made here is filed under its local ID in the
  workout, set and training-max records, so rolling back to an older build also
  needs the exercise's Hevy ID mapped back first (`local_exercises.hevy_id`). An older build cannot expose their recovery UI; never delete those
  records or blindly recreate an exercise after rollback. Reconciliation is
  read-only against Hevy and requires a full new-template match.
- Verify training static assets revalidate, exact kg survives a display-unit
  switch, phone history is readable, a warm-up advances the highlight, and rest
  settings persist into the next workout. Use a reviewed disposable environment
  for destructive/failure testing, never production databases.
- Complete Docker build/startup and physical iPhone acceptance before declaring
  release readiness. Music/lock-screen behavior is not certified by browser
  automation. Home Screen failure is currently suspected to be local Wi-Fi.

## Silent rest timer follow-up (2026-11-20)

At the owner's request, rest countdowns no longer create an AudioContext, request
a playback audio session or schedule beeps. The visible countdown, per-exercise
rest, adjustments, Keep/retry, completion indication and supported vibration
remain. This supersedes the preceding note that playback mode was unchanged.
Reload the Log page after a future authorized release to replace any already-open
page running the old audio code. No deployment or lock-screen alert feature is
included; physical iPhone/music acceptance remains outstanding.


## Owner acceptance and UI follow-up (2026-11-22)

The historical 2026-11-20 local-only gate above has been superseded for #155/#156:
PRs merged, hosted container/startup checks passed and Brian confirms the current
image is running. Music, rapid-tap zoom, history display, loader visibility, menu
closing and persistent rest have owner acceptance. See training-verification.md.

This follow-up has not committed, pushed or deployed its search and Keep-row fixes.
Before a separately authorized release, retain existing container/network/volume
identity and rollback material. No schema change is added here. Reload Log/Plans
after updating; then verify source search/selection and rapid +/- taps while Keep
appears, saves and retries. Real-account creation, independent duplicate history,
physical equipment cases, warm-up progression and deployed asset revalidation
remain open in [#157](https://github.com/bross84/hevy-fatigue/issues/157).
Keep the exercise-creation journal and uncertain-response rollback precautions above.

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

After an authorized update, reload Log. On the phone, swipe a set left, tap Delete,
verify adjacent sets remain, and check vertical scrolling plus weight/reps entry.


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


## Concise review release checks (2026-11-23, pending release)

After an authorized release, reload both dashboard and Log page. Confirm a finished
week has no Run it back button, AI Coach/builder links work, and proposed next weeks
still require Accept. Existing repeated weeks must retain compatible Undo behavior.
Check a newly generated review for Overall, e1RM/Volume/Stress, and one next-week
recommendation with its reason; older saved replies intentionally remain unchanged.
Check a size-limit error offers a fresh discussion rather than a missing saved call.
The context size limit itself is unchanged. Verify actual provider concision and
phone readability separately from mocked browser tests. No schema migration or
production-data rewrite is required; rollback uses the prior reviewed image and
preserves existing databases/keys. No production cutover is authorized here.


Dashboard notice acceptance: after release, confirm a due week appears above
Readiness, a completed reply says Weekly review ready and opens the saved review,
and an ungenerated review has distinct wording. Setting up next week should hide
the notice on returning to the dashboard. Check on a physical phone; merely
viewing the dashboard must not generate an AI request or create a plan.


## Compact weekly review release gate (2026-11-23)

After authorized deployment, open the previously rejected completed week from its
review link. A preparation-only rejection has no saved conversation to replace;
normal preparation can now run. Verify one completed review and the dashboard
ready notice, then reopen it in Log/AI Coach and confirm no duplicate generation.
Accept remains necessary for next-week setup. Never automatically retry a pending
or interrupted provider turn or rewrite an existing frozen review. Check KBR1.2
and actual model comprehension separately from synthetic/mock acceptance.

No data migration or production-record modification is required. Build/startup
verification remains blocked until Docker Desktop is running. Rollback to the
prior reviewed image preserves both databases and keys; compact frozen reviews
remain versioned evidence and their existing saved replies remain readable.
No deployment is authorized by this implementation task.


## Strength-reference recency release checks (2026-11-24, pending)

After reviewed build/deployment, reload Log. Verify a movement with only history
older than 90 days shows previous sets but asks for a starting weight. Confirm a
recent eligible history reference still fills the normal load. With an old pinned
TS, verify no automatic starting load appears until "Use pinned TS for this
workout" is tapped; inspect its displayed date/value before confirming. Confirm
reload retains approval for that workout and a new workout asks again. Test both
e1RM and TM, manual/done weights and LS adjustment after an actual rated set.
Do not use a production workout as a test upload. Physical phone acceptance is
separate from mocked checks. Keep #159 open until review/release acceptance.

No migration: both databases, TS history, completed records and frozen saves stay
intact. Rollback to the prior reviewed image preserves all data/keys but restores
the old unlimited-age automatic-reference behavior. Docker build/startup must
pass once Docker Desktop is available. This change does not authorize deployment.


Delivery update (2026-11-24): Brian authorized commit, push and a PR for
`codex/strength-reference-recency`. Earlier local-only statements describe
pre-publication validation. Deployment and physical acceptance remain pending.


## Unified look release checks (2026-11-25, pending)

After reviewed build/deployment, on a phone in both Light and Dark: the
dashboard, Log, Plans, Recent, Progress, Stress, Docs and Diagnostics share the
navy colours; accent-filled buttons have readable text; selected range buttons
are readable. On Log, every sheet (RPE, set type, rest, ⋯) and panel (Info,
Targets, Note, Plates) closes with the top-right ✕. With a previous session,
the phone shows one "Last session" line with grouped working sets and no line
under each set; a tablet still shows the Previous column. In exercise search,
"+ New exercise" and "Copy exercise" open the create and duplicate windows.

No migration or data change. Rollback to the prior reviewed image restores the
old colours and labels; databases and keys are untouched. Local Docker
build/startup passed (isolated, no network). This does not authorize deployment.

## Local exercise catalog release checks (2026-11-25, pending; #168)

- Automated: `rackbook.tests.test_exercise_creation` (local record before Hevy, link after, rejected
  resend with the same ID, sync copy and fold-in, startup backfill, routes); full Python and JS
  suites; `tools/check_stabilization_browser.py` (mocked).
- Startup adds `local_exercises` and backfills it; no existing table changes. Rollback: the old
  build ignores the new table. Keep the pre-release database copy as usual.
- After deploy: run Exercise sync once, then check `/training/exercises/local` lists the catalog with
  `in_hevy: true`. Not yet checked on a phone or against deployed data.

## Shared page menu release checks (2026-11-26, pending; #128)

After reviewed build/deployment, on a phone: Recent, Plans, Progress, Stress, RPE
Charts, Trial, Docs and Diagnostics show one Menu button beside the title; it opens
the grouped list with the current page marked, ✕ closes it, and every link works.
On a computer (1100px or wider) the list stays open on the left on every page and
nothing scrolls sideways. Log and the dashboard look as before.

No migration or data change. Rollback to the prior reviewed image restores the old
top menus. This does not authorize deployment.

## Trial switch in Settings release checks (2026-11-26, pending; #132)

After reviewed build/deployment: Settings shows the Performance model trial card with the same
On/Off state as before deployment (the setting is stored, not moved). Turning it off and on
updates the state, "View trial results →" opens the trial page, and the history lists saved
trial workouts. Opening `/training/legacy` (or an old bookmark to it) lands on Settings.

No migration or data change. Rollback to the prior reviewed image restores the old page; the
trial setting and records are untouched. This does not authorize deployment.

## TS trend tracker v4 release checks (2026-11-26, pending)

After reviewed build/deployment: on the Stress page, Squat, Low Bar w/ Belt shows 4 / 12 (it
showed 1 / 12 before) and the TS e1RM line joins all four top sets since 2026-10-16.
`/training/movement-fatigue/{id}` reports `ts-trends-v4`. The trial stays off.

No migration or data change: the tracker recalculates on read. Rollback to the prior reviewed
image restores v3 counting. This does not authorize deployment.

## One app process only (2026-11-27, #148)

The container must run a single uvicorn process (the Dockerfile `CMD` has no `--workers`). Two
things depend on it: at startup `rackbook/workout_saves.initialize()` marks every save still in
"sending" as uncertain, which is only correct when no other process could be mid-save; and the
host's sync lock (`main._sync_lock`) lives in one process's memory, so a second worker could run a
sync at the same time. Do not add `--workers` or run two copies against the same volumes. The
post-save monitoring refresh now uses its own sync's outcome (`main.run_incremental_sync`), so a
sync that was already running leaves the save's monitoring status pending instead of borrowing
another run's result.

## Builder movement replacement release checks (2026-11-28, #204)

After an authorized release, reload Microcycles on the phone or tablet and open a
plan with a trained or skipped day and a pending day. Check that Replace is
disabled on the finished days. On a pending day, search for a different movement,
cancel once, then choose it and save. Reopen the plan and check the movement order,
reps, target RPE, set type and TS. Fixed weights should show Auto and the movement
notes should be blank. Use a disposable plan for the check.

Rollback to the prior reviewed image removes the Replace control. Saved
prescriptions and unsubmitted builder drafts use the existing format.

On Log, use **Preview day** to swap a movement before **Load selected workout**. Check that Undo
restores the original, the loaded draft shows the replacement with automatic weights, and reopening
the saved microcycle still shows the original prescription. Use the disposable preview for the test.

## Planned rep ranges release checks (2026-11-29, pending; #203)

After deploying a reviewed image, create a plan with fixed and ranged sets on
the phone. Add a set after a ranged set, verify it inherits the range, then
save and reopen the microcycle. Confirm Log shows both bounds with an empty
actual reps field. With a strength reference and matching RPE-chart cell,
compare the automatic suggestion to the upper
bound. Enter actual reps and effort and confirm both appear alongside the
original range in the saved session review. Preview range proposals in the
weekly call and AI Coach before accepting any plan changes.

The release adds optional fields to JSON documents and needs no table migration.
Keep the usual backups and export unfinished drafts before a rollback. An older
image loads ranged sets at the lower bound and may drop maxima when saving plan
edits. Finish or export ranged drafts with the range-aware build before rolling
back and defer editing affected microcycles until it is restored.

## Exercise Metrics session trend release checks (2026-11-29, pending; #190)

Open a movement with four sessions spaced unevenly, including missing or low
RPE. Check Load against the heaviest working
loads and e1RM against the verified session estimates in Movement Trends. Each
badge compares the latest two values with the two before them. Check that a
movement with fewer eligible sessions shows its count and that switching chart
ranges leaves both badges fixed. There is no migration or backfill.

Check an exercise with four historical sessions and none in the last 90 days.
Exercises and the builder should show a zero-session shortfall while the All
chart still shows the old workouts. A session exactly 90 days old qualifies.

## Exercise detail and builder trend release checks (2026-11-29, pending, #212)

On the reviewed deployment, open two different exercises from the Exercises
list. Verify that Movement Trend opens directly at e1RM and that the metric
and window controls apply to the exercise on screen. In the program builder,
compare a movement's Load and e1RM summaries with its Exercises detail, then
switch to a day with a newly added movement and check the eligible-session
counts. Include the phone layout. The previous image can read the same plans
and drafts without a data migration.

## Program Builder weight settings and set entry release checks (#217)

On the phone, add seven copies of one set using Additional sets, then add one
set at a time with + Set. Verify the controls stay above the rows and a copied
TS remains unchecked. Save and reopen a movement with an explicitly selected
e1RM source, TM and LSe1RM off. In Log, verify the source and date, the trained
movement's own Previous sets, and manual starting weight when the source is
unavailable. Clear the source in the builder and load a fresh draft to verify
the movement uses its own references. An earlier image can read the same plan
JSON, but saving a plan there drops the new optional settings.

## Coach microcycle evidence (#210)

Evidence-only change: no table, column, route or asset changed, and no logging data is read
beyond the completions and plans the coach report already read. Existing frozen conversations
are unchanged; new reports carry `microcycle_summary` and per-exercise `microcycles`. After
cutover, open one new weekly or daily coach conversation and confirm its evidence has both.
Rollback is reverting the code; nothing needs undoing in either database.

## Finish comparison and next-day load release checks (2026-11-29, #208)

After an authorized update, reload Log and Recent. In a disposable workout on a
phone, open **Finish workout → See more** and check that stress uses the checked
sets. Verify **Going into tomorrow** distinguishes prior history and no history.
Save, confirm **Workout saved**, and check Recent presents the saved sets without
a separate review button. Use disposable data to test save and recovery.

No migration is required. Rollback to the prior image restores the prior Finish
display and Recent review.

## Scoring sessions by content release checks (2026-12-05, #200)

The first startup of this build writes app setting `session_labels_retired_start` with that
day's local date and marks pending sessions on or after it verified. Nothing else in either
database changes, and no logging data is touched. Days before that date keep their label-based
numbers. After an authorized update, open Workouts. Check that the Verification Queue is gone,
that the four filters work and that the next lifting session shows its not-scored count. Then
give a run a session RPE under Edit and confirm the dashboard load rises the next day.

Rollback to the prior image ignores the setting and scores every day by labels again. Sessions
imported meanwhile keep their inferred label, are verified, and have no `@N` session RPE. Keep
the setting on rollback: re-releasing then resumes from the original date. Deleting it would move
the start to the re-release day.

## One workout list release checks (2026-12-05, #198)

Startup adds the nullable `workout_sessions.description` column. No logging table changes. After an
authorized update, run one full sync so older workouts get their descriptions and exercise notes.
Then open Workouts and check Show Details on a workout saved in the app (warm-ups, planned vs did, Edit
soreness) and on one logged only in Hevy. Check that an old `/training/recent` bookmark opens Workouts
and that Log's "See it in Workouts" link works after a save. Rollback to the prior image restores the
Recent page. The extra column is ignored, and soreness saved from either screen is the same record.

## Local-first workouts release checks (2026-12-05, pending; #145 Phase 1)

Prepared and tested locally only. No cutover, service retirement or source-project edit is part of this.

1. Before deploying, back up both databases and the key file: the host database (`DB_PATH`), the
   logging database (`RACKBOOK_DB_PATH`) and the host key file. Keep the old image and these backups
   untouched; they are the rollback material. The first start migrates `workout_saves` in place (new
   columns, record keys, backup states). It is repeatable and keeps every existing row.
2. Start with `HEVY_WRITES_ENABLED=0`. Saves complete and show "Hevy backup is off"; nothing is sent.
3. Turn on `HEVY_WRITES_ENABLED=1` only at Brian's cutover. Save one real workout and check that it
   shows "backed up to Hevy", appears **once** in Hevy and **once** on the dashboard (not twice).
4. Check `python -m rackbook.hevy_backup --report` shows no `needs_check` or `rejected` rows you did
   not expect.
5. Rollback: run `python -m rackbook.hevy_backup --report` first and note anything not yet backed up
   (those workouts exist only in the new databases). Then restore the pre-cutover backups of both
   databases and the key file and start the previous image. Workouts saved after the cutover are in
   the backup copy of the new database if you need them.
6. Real-phone checks stay separate from automation: save with the phone offline then online, a
   Needs-check workout (Check Hevy / Send again), delete and restore a workout, and the Archived
   section on the Workouts tab.

## Hevy backup switch (2026-12-06, local; #145 Phase 3)

- Startup adds nothing to either database: the switch is a row in the logging `app_settings` that appears when it is
  first changed. A missing row means On, so an upgrade behaves as before.
- To stop all Hevy traffic during a release or an outage, use Settings → Hevy backup → Paused (or Off). Saves keep
  working; the queue is kept and resumes on On. Paused and Off also stop the dashboard's Hevy import and make Force Full
  Sync a no-op, so nothing is wiped.
- Rollback: an older build ignores the row and the new routes. Recent and history then ask Hevy again. Workouts and new
  exercises still waiting in the queue stay in the logging database; do not delete them.
- After release, check on a real phone that Recent and history load with the Hevy key removed or the switch Paused, and
  that Paused → On sends the waiting items once.

## Rest alerts (#237)

Rebuild the app image with the pinned pywebpush dependency. Use the existing
single-process host startup. Alongside the Rackbook SQLite backup, preserve
`rest-alert-vapid.pem` from the directory containing `RACKBOOK_DB_PATH`.
The Compose path is `/training-data/rest-alert-vapid.pem` on the existing
training volume. First startup creates the key. Restore it with the logging
database, keeping it private and separate from the host Hevy credential key.
Keep the previous image, databases and keys available for rollback.

Verify a local build using temporary databases and the recording sender in
`tools.preview_app`. A copied-data read-only preview also selects a recording
sender. Set `REST_ALERTS_RECORD_ONLY=1` for isolated startup checks.
After a change of HTTPS origin, enable alerts again on each device that should
receive them. Brian's on-phone acceptance checklist is in issue #237.

Follow-up (#254): the rest alerts row is also in the sheet that opens from the
header pill while a rest is running, so alerts can be turned on mid-workout;
turning them on then schedules the current rest at once. If the server no longer
holds a phone's subscription, the rest-alert PUT answers 404, the phone clears
its "on" flag and shows "Rest alerts stopped on this phone. Turn them on again."
The server now logs warnings (status code or exception class only, never the
endpoint, keys or key contents) for any non-2xx delivery, for a subscription
removed after a 404 or 410, and at startup when the recording sender is selected
by `RACKBOOK_READ_ONLY_PREVIEW` or `REST_ALERTS_RECORD_ONLY`. A new
`rest-alert-vapid.pem` (first start, or a restore without the key) is logged too;
subscriptions made under an earlier key stop working, so each phone must turn
alerts on again. Check the container is not running either recording flag.

Skip rest placement (#255): while a rest runs, the bottom bar shows a plain, muted
"Skip rest" button first, then −15 and +15; the accent `#restMain` button is hidden
then and keeps its place only for Start (idle) and Dismiss (rest over). The header
pill's running-rest sheet styles Skip like −15 / +15. Skipping from either place
shows "Rest skipped" with an Undo button for five seconds. Undo restores the
remaining time, rest total and exercise, restarts the timer, saves, and schedules
the lock-screen alert again. Starting a new rest or ticking a set clears the
pending undo. Rest-over Dismiss, Keep, saved rest times and the silent timer are
unchanged, and no stored keys changed.

## Week in review card release checks (2026-12-07, pending)

No schema change, no new dependency, no new container and no change to the
existing weekly-call routes' behavior — the Dashboard notice box is replaced by
`#weekly-review-card`, one new read-only host route (`GET /api/weekly-review/{plan_id}`)
is added, and `GET /training/api/weekly-call` gains an optional `?latest=1` (also
read-only). Nothing here changes `DB_PATH`/`RACKBOOK_DB_PATH` separation,
`HEVY_WRITES_ENABLED`, or any stress/progress/trial rule. Rollback is the previous
image; no data migration is involved either way.

**Revised same day**: the first cut's Next week section only read the latest turn
and linked "Talk it through" out to the AI Coach tab for any reply. Brian asked
for the conversation to live on the card permanently instead, so it now renders
every turn inline (reusing the AI Coach tab's own `_aiMarkdown`/`_aiEscapeHtml`
bubble rendering and `AICoach.readStream`, not a second implementation) with a
reply box that posts to the same existing `/api/ai/conversations/{id}/messages`
route. No new route, no schema change, same rollback story as above. A static
mockup (`docs/plans/weekly-review-card-chat-mockup.html`) was shown and approved
before this was built.

Verified locally: full `tests/` and `rackbook/tests/` unittest suites, every
required and `rackbook/tests/*.cjs` script including the two new ones
(`tests/test_weekly_review_ui.cjs`, `tests/test_weekly_review_next_week.cjs`),
and `tools/check_review_copy_browser.py` (mocked provider, no real Hevy
account), which clicks Accept, Undo, Repeat this week and now also Send (typing
a reply and getting a mocked streamed response back) against a mocked server,
confirming each posts to its own route only on the tap, then reloads from the
server. Screenshots of every Next week state (not started, ready, ready with no
changes, failed, accepted, repeat used) are in `artifacts/review-copy/`.

Still needs Brian's own check, on his phone, with real data: a full
microcycle's numbers against what he remembers training, light and dark theme,
and one real weekly coaching call carried through Plan next week → a real typed
reply → Accept (or Repeat this week) → Undo, since that exercises the real AI
Coach call-start and send paths (`AICoach.reviewWeek`, the live `/messages`
route) that mocked tests stand in for.

## Rest push verification (2026-12-13)

Preserve the existing signing key and subscriptions. No migration is required.
After an authorized release, reopen the iPhone Home Screen app, open the rest
timer, enable alerts if needed and tap Send test alert. Preview mode suppresses
delivery. For an expired subscription, turn alerts off and back on. If accepted,
check Notification Center, Sounds, Focus, Silent mode and Watch routing. Separately
start a short rest and lock the phone to check delivery and sound at expiry.
Record both results. Rollback uses the previous image and unchanged volumes.

## Foreground rest beeps (2026-12-13)

Ship log.html and static/rest-beeps.js together. No database or container
changes are needed. On iPhone, start music, open an empty workout and tap
the bottom-right timer. Choose Rest beeps and Test three beeps. Check that
the music continues after the third tone, including through gym headphones.
Silent mode can mute ambient sound. Enable beeps and save, then start a manual
rest longer than 15 seconds to check both cues. Verify Skip and adjustments.
Web Push remains independent, so both sounds can occur when both are enabled.
If music stays paused, disable rest beeps and reload Log. The prior image
ignores the preference and can be restored without migrating data.

## Arms stress group release checks (#253)

Startup adds `exercise_mappings.pct_arms` (default 0) and the nullable `daily_readiness.sore_arms`, then once
(app setting `migration_arms_group_v1`) moves unreviewed auto-classified curls and triceps isolation mappings
to 100% Arms. Mappings reviewed by hand are untouched. No logging table changes. After an authorized update,
open Patterns and set any reviewed curl or triceps isolation exercise to Arms if wanted (the "100% Arms" quick
set), then do a check-in with an Arms rating and confirm the Pattern stress card shows an Arms row.

Rollback to the prior image ignores both columns and scores the moved exercises as having no pattern share
(their old Pull/Push share is not restored). To restore it, set those exercises back to Pull or Push in the
prior image's Patterns tab. Keep the columns and the setting on rollback, so a re-release does not move
mappings again.


## Unified rest alert acceptance (2026-12-13)

Release the host, logger and versioned alert and beep scripts together.
Reopen Log after rollout. No schema migration. Rollback to the previous image
restores independent switches, so disable one to avoid a double cue.

On the installed iPhone app select Automatic in the bottom-right timer sheet.
With music playing and Silent mode off, test the tone, then run a short manual
timer with Log visible. Expect three beeps and no notification. Repeat locked
and expect one push after a roughly two-second grace period. Reopen after it
arrives and verify no second sound. Check audio continuity and a last-second
screen lock. Automatic needs connectivity. A lost acknowledgement or a lock
during the handoff can miss the cue. Use Timer beeps for offline workouts.

## Session effort choices (2026-12-13, local)

No migration required. Check all four choices at Finish and in Session Log → Edit. Confirm an older half-point rating survives a duration edit and that set RPE still accepts half points. Roll back with the prior image.

Workouts smoke check. On a phone, tap a long workout title to open and close details. Verify Edit appears only when expanded and Cancel returns to the open workout.

## Week in review day-by-day chart and visible next week (2026-12-13, pending)

No schema change, no new route, no new dependency. `GET /api/weekly-review/{plan_id}` gains a `days` list per
chart microcycle and now limits the chart to the plan's own program block; the AI report is unchanged
(`days` is only requested by the card). The Next week section shows the proposed week from the existing
read-only `/preview` response. Rollback is the previous image. Deployed-data and phone checks are separate from
automation: confirm the chart on real KBR data (the KBR1.3 skipped day should be a dashed slot, the old
BS-BRIDGE week absent) and that a kept week lists its days before Accept.
Also confirm on a phone that a coach reply on the Dashboard card appears as it is written, that scrolling up
mid-reply stays put and shows "Jump to latest", and that the AI Coach tab does the same. No schema, route or
dependency change; rollback is the previous image.

## Host lifecycle (local, #150)

The host now initializes both databases through its lifespan and stops the shared
rest-alert worker on shutdown. No schema or configuration change is required;
rollback is the previous image. Verify host and `/training` startup before any
separate production cutover. Module renames remain deferred.
On an iPhone, open Reps and swipe the RPE row through 10. Check that half steps fit inside their buttons and tapping 8.5 selects that value.

### Workout set alignment

On iPhone, switch exercises and check that the sticky strip clears the exercise heading. Complete a set and verify the bold accent moves to the next working set and targets stay centered.

## Plate maths file (2026-12-14, pending; #146 step 1a)

No schema, route or dependency change. After a release, confirm `/training/static/plate-math.js?v=1` is served
and the logger's plate card still shows plates for a set (the network-only worker needs no cache change).
Rollback is the previous image.

## Warm-up maths file (2026-12-14, pending; #146 step 1b)

No schema, route or dependency change. After a release, confirm `/training/static/warmup-math.js?v=1` is served
and Warm-up still adds sets on a movement with last session's warm-ups. Rollback is the previous image.

## e1RM and TM maths file (2026-12-14, pending; #146 step 1c)

No schema, route or dependency change. After a release, confirm `/training/static/e1rm-math.js?v=1` is served, a
movement with a saved TS shows that TS's e1RM and its usual planned weights, and ticking a TS set updates the e1RM
tile. Rollback is the previous image.

## Clock and rest-time text file (2026-12-15, pending; #146 step 1d)

No schema, route or dependency change. After a release, confirm `/training/static/clock-text.js?v=1` is served, the
workout clock ticks and a rest counts down and alerts as before. Rollback is the previous image.

## Save payload file (2026-12-15, pending; #146 step 1e)

No schema, route or dependency change. After a release, confirm `/training/static/save-payload.js?v=1` is served,
then save a short workout with a TS set and confirm it saves locally first, its sets and RPEs are exact and the TS
updates. A save already frozen on a phone before the release keeps its stored payload and is not rebuilt.
Rollback is the previous image.

## Host training-stress file (2026-12-15, pending; #146 step 2a)

No schema, route or dependency change; the image gains `training_load.py`. After a release, confirm the dashboard's
training load (ATL/CTL/TSB and the pattern loads) matches the values shown just before the release.
Rollback is the previous image.

## Diagnostics and AI prompt files (2026-12-15, pending; #146 step 2b)

No schema, route or dependency change; the image gains `ai_prompt.py` and `diagnostics_snapshot.py`. After a release,
confirm Settings diagnostics loads and an AI chat answer still quotes today's recommendation and training load.
Rollback is the previous image.

## Heavy host routes' service files (2026-12-15, pending; #146 step 2c)

No schema, route or dependency change; the image gains `volfatigue.py`, `session_detail.py`, `exercise_report.py`
and `exercise_mappings.py`. After a release, open the Vol-Fatigue view, a session in the Workouts log, an exercise's
detail page, and save one movement-pattern mapping, and confirm each looks as before. Rollback is the previous image.

## Dashboard AI context file (2026-12-15, pending; #146 step 3a)

No schema, route or dependency change. After a release, confirm `/static/ai-context.js?v=1` is served, the AI Coach
"show context" panel fills in, and a chat message with `<` or `&` in it shows as typed. Rollback is the previous image.

## Dashboard Session Log text file (2026-12-15, pending; #146 step 3b)

No schema, route or dependency change. After a release, confirm `/static/session-log-text.js?v=1` is served, then open
Workouts: the session chips show, and opening a session shows its sets, E1RM, volume and stress as before.
Rollback is the previous image.

## Dashboard data helpers file (2026-12-15, pending; #146 step 3c)

No schema, route or dependency change. After a release, confirm `/static/dashboard-data.js?v=1` is served, the
readiness card and pattern table draw, and the Vol-Fatigue card shows the last 4 weeks. Rollback is the previous image.

## Dashboard exercise text file (2026-12-15, pending; #146 step 3d)

No schema, route or dependency change. After a release, confirm `/static/exercise-text.js?v=1` is served, the
Exercises list shows its "last trained" labels and pattern chips, an exercise's detail shows its trend tags, and the
dashboard's "Up next" card lists the planned sets. Rollback is the previous image.

## Per-lift RPE charts (2026-12-17, pending; #188)

Schema: new Rackbook table `rpe_chart_choices`, created on startup; nothing existing changes. Route: new `PUT
/training/rpe-chart-choices/{lift}`; `GET /training/rpe-table` gains `lifts` and `groups`. Saves may carry an
optional per-exercise `rpe_chart`; shared-chart saves are byte-identical to before. After a release, open RPE
Charts: each main lift shows "Plans … weights with" and, with enough data, "Use it". Every lift stays on the shared
chart until switched. Rollback is the previous image: it ignores the new table, and its lifts plan with the shared
chart. Let any save still retrying finish before rolling back, since a retried save that named a lift chart would no
longer match its frozen copy.

## Bent lift charts and tested maxes (2026-12-18, pending; #189)

Schema: new Rackbook table `tested_maxes`, created on startup; nothing existing changes. Routes: new `GET` and `POST
/training/tested-maxes` and `DELETE /training/tested-maxes/{id}`; `GET /training/rpe-table` lift entries and the
fitted curve in `/training/rpe-observed/...` gain `bend`, `bend_gate` and `tested_sessions`. Saves and frozen
payloads are unchanged. After a release, open RPE Charts: each main lift's card says where its line bends or what it
still needs, and the Tested maxes card is empty until one is added. Rollback is the previous image: it ignores the new
table and fits straight lines again.

## Dashboard styles file (2026-12-18, pending; #315 step 1)

No schema, route or save change. The dashboard's styles now load from `/static/dashboard.css?v=1`. After a release,
open the dashboard and confirm it looks as before. Rollback is the previous image.

## Dashboard escaping (2026-12-18, pending; #326)

No schema, route or save change. Rollback is the previous image.

## Dashboard Settings and AI Coach chat files (2026-12-19, pending; #315 step 2)

No schema, route or save change. The dashboard now also loads `/static/settings.js?v=1`, `/static/ai-chat.js?v=1`
and `/static/trial-backup-settings.js?v=1`. After a release, open Settings and AI Coach and confirm they look and
work as before. Rollback is the previous image.

## Dashboard Workouts file (2026-12-19, pending; #315 step 3)

No schema, route or save change. The dashboard also loads `/static/workouts.js?v=1`. After a release, open Workouts
and a session's detail and confirm they work as before. Rollback is the previous image.

## Dashboard Exercises file (2026-12-19, pending; #315 step 4)

No schema, route or save change. The dashboard also loads `/static/exercises.js?v=1`. After a release, open Exercises
and Exercise Metrics and confirm they work as before. Rollback is the previous image.

## Dashboard Trends file (2026-12-19, pending; #315 step 5)

No schema, route or save change. The dashboard also loads `/static/trends.js?v=1`. After a release, open Trends and
the dashboard charts and confirm they work as before. Rollback is the previous image.

## Dashboard home cards file (2026-12-19, pending; #315 step 6)

No schema, route or save change. The dashboard also loads `/static/dashboard-cards.js?v=1`. After a release, open the
dashboard and confirm its cards work as before. Rollback is the previous image.

## Dashboard last screen files (2026-12-19, pending; #315 step 7)

No schema, route or save change. The dashboard also loads `/static/checkin.js?v=1`, `/static/hevy-sync.js?v=1`,
`/static/log-tab.js?v=1` and `/static/movement-trend.js?v=1`. After a release, open the check-in form, Log, Settings'
Hevy Sync and a Movement Trend and confirm they work as before. Rollback is the previous image.

## Auto-sync once (2026-12-19, pending; #328)

No schema, route or save change. After a release, open the dashboard and confirm one `POST /api/sync` per load.
Rollback is the previous image.

## No-cache static files (2026-12-19, released)

No schema, route or save change. `/static/` responses now carry `Cache-Control: no-cache`. After a release, one
normal reload picks up the new files; afterwards a reload shows each update. Rollback is the previous image.

Cloudflare sits in front of the public address and must pass this header through. Its Browser Cache TTL
(Caching → Configuration) must stay **Respect Existing Headers**; its default replaces the header with
`max-age=14400`, so browsers keep old CSS and scripts for up to 4 hours after a release. Set 2026-12-19. To
check after a rebuild, move or Cloudflare change: on the home network,
`(Invoke-WebRequest -Method Head http://SERVER:8125/static/hevy-sync.js).Headers['Cache-Control']` must print
`no-cache` (the app), and in a signed-in browser the Network tab must show `cache-control: no-cache` on
`hevy-sync.js` (through Cloudflare). A request from a shell that is not signed in gets the Cloudflare Access
sign-in page instead, which has no `Cache-Control`.

## Starting limits (2026-12-22, pending; #361)

No migration and no logging-storage change. One new `app_settings` row, `starting_limits_v1`, appears once someone
saves or taps Not now. New routes under `/api/starting-limits`. The dashboard also loads `/static/starting-limits.js?v=1`,
`recoverable-volume.js?v=2` and `dashboard.css?v=4`. After a release, open the dashboard and confirm the Recoverable
volume card shows the offer or the saved line. Rollback is the previous image; it leaves that one row unused.

## Own exercise pictures (2026-12-22, pending; #192)

One additive logging table, `exercise_pictures`, created at startup; no migration. The Log page loads
`exercise-pictures.js?v=2` and `.css?v=1`. Pictures shipped in `rackbook/bundled_pictures/` come with the image
and are not written to the database, so rolling back removes them. The logging database and its backups grow with each
exercise given pictures. Rollback is the previous image, which ignores the table.
