# Phase 1 verification — 2026-10-31

## Host lifecycle migration — local, #150

The host and training Python suites passed (546 and 679 tests), as did the three
required host JavaScript checks and all 47 training JavaScript checks. Focused
tests cover lifecycle order, shared sender, shutdown on failure and all six
preview fixture combinations. An isolated Docker image built and served both
host and training pages. A disposable mocked plan-change preview loaded its
planned workout and coaching history in a browser. Physical devices and deployed
data were not checked; no deployment was performed.

## Deployed configuration reconciliation

PR #70 merged as `eb76a998bfff57273e20508a3e6fc42f5b2ec8ee`; its GitHub image build
succeeded and published digest
`sha256:b6a4799f644714cf5379f6bbb5138cbf9d101ab58bfe0b8d0d7fdedee6aa5f22`.
The operator deployed that image, validated the running write-disabled app and
then explicitly enabled workout saving (`HEVY_WRITES_ENABLED=1`,
`RACKBOOK_READ_ONLY_PREVIEW=0`). Health is healthy; old Rackbook remains stopped.
No workout was submitted by deployment/enablement commands.

Final backups are at `/var/backups/hevy-phase1/final-20261102T004309Z-25328c25`.
The host snapshot SHA-256 is
`f060dda30fe8ba975171e77fc99081361feb67df9a4fc7a1e17c2d5a39a1dbfc`;
logger snapshot is
`dd262f59e3cb81da203378af58f2ff9cb54a99adcbdfa390d780288d9e1fc694`.
Operator's post-start audit confirmed both integrity checks, the matching host
key, and exact preservation of every original table. Host has 95 check-ins,
307 workout sessions and 4277 logs; logger has 104 sets, 14 TS rows, 7 completion
links, 13 snapshots and 2 shadows. Only the empty save journal was added.
Deployed LAN pages/browser checks passed; the operator confirmed Today, Plans
and Log Workout through authenticated Cloudflare. Tablet/PWA checks remain deferred.

The user requested correcting the configuration tracking gap without restarting
the app or changing data. `deploy/production.compose.yml` now represents the
captured active CasaOS stack, including all metadata, external storage/network,
image digest, healthcheck and approved write flags. Local Compose rendering
equals every field in the user-supplied server capture, without ignored fields
or normalization beyond JSON object key order. Canonical resolved JSON hash is
`f5a8c0389ff14452f63ff94f43305be04e7e204bb541dca2bcd8ffb38d221281`.

Added read-only validation/comparison tooling, eight drift/safety regressions
and PR CI coverage. Deployment files are excluded from application images.
This reconciliation changes Git-tracked files only; it does not claim to have
replaced the active server source files or recreated the container. See
`deploy/README.md` for the exact provenance and future GitHub-first workflow.

The following sections are earlier review/preparation evidence, not current
deployment authorization or status.

## Merge-readiness review — 2026-11-01

The user requested preparing the integration branch for merge, while keeping
deployment and real Hevy writes on hold. Fetched `origin/main` remains `5bef649`;
it is an ancestor of the reviewed integration commit `25bba2b`, so no rebase or
conflict resolution is needed. No additional application correctness issues were
found in the reviewed storage, credential, startup, save/recovery and host-sync
boundaries. Application code is unchanged by this merge-preparation follow-up.

Added `.github/workflows/integration-checks.yml` for PRs targeting main and
manual test dispatch. It has read-only repository permissions, no registry login
or publisher, and builds only a disposable test image. Tests run without external
network access, real credentials, production mounts or published ports. The
existing image-publishing workflow is unchanged; merging main would trigger it,
so this task prepares a PR without merging or dispatching publication.

The exact proposed CI commands passed locally: 74 host/integration tests, 467
logging tests with one existing expected failure, all 25 JavaScript files under
Node 22, and repeated startup/mounted asset/schema/preview write-block checks.
Workflow YAML, trigger/permission structure and embedded smoke-script syntax
were validated. Previous mocked browser and production-copy evidence remains
applicable because this follow-up changes only CI and documentation. GitHub's
hosted check result is separate and must be read from the PR, not inferred from
local results. No branch-protection rules or production settings were changed.

The initial hosted integration check passed, but the separate CodeQL alert gate
flagged case-sensitive script-extraction regexes in imported test harnesses.
These operate on trusted repository fixtures, not user HTML. Replaced the 14
duplicated extractors with a shared test-only helper that recognizes mixed-case
tags, closing whitespace and ignored closing-tag attributes. Added a regression proving mixed-case script bodies
are checked and invalid JavaScript still fails instead of being skipped. All
existing behavioral assertions remain intact. No alerts were dismissed or
suppressed; the PR's rerun determines the hosted security result.

Tablet/PWA checks remain explicitly deferred. Final fresh backups and logging
volume staging remain later release tasks. The superseded manually staged image
must remain unused. Existing standalone apps remain the production entry points.

## Earlier review and branch publication authorization

After the final testing/review pass, the user authorized committing the reviewed
changes and pushing only `codex/rackbook-integration` to GitHub. This does not
authorize a merge to main, image publication or production deployment. The
existing GitHub image workflow triggers only on pushes to main or manual
dispatch, not this branch push. Existing apps and databases remain in use for
the next workout; no production configuration is changed by branch publication.

The user confirmed both original apps are running again after a temporary
operator-controlled stop/restart. No combined app was deployed. The final-backup
and logging-volume staging block was not reported as run; the dedicated volume
was created and verified empty. Earlier image transfer/volume preparation was
premature release preparation, not a substitute for reviewed Git provenance.
The manually loaded `phase1-cutover-20261031-233737` image is superseded by the
review fixes below and must not be used for deployment. Do not continue the old
manual release sequence. A future release requires the user's code acceptance,
commit/push authorization and a build from the reviewed committed revision.

Latest local review results:

- 74 host/integration tests passed locally and in the Python 3.14 container.
- 467 imported tests passed locally and in the container, retaining the one
  documented pre-existing expected failure.
- All 24 JavaScript check files passed.
- Fresh mocked happy-path and recovery browser flows passed with no unexpected
  JavaScript errors. The permanent happy-path check now also verifies the actual
  `/training/` worker registration, no dashboard control, and the credential-error
  path to shared host Settings. All new temporary browser servers were stopped.
- Local Docker build/startup tests passed, with outbound networking disabled,
  temporary data and no production mounts.
- Host calculation functions/modules and pinned trial model remain preserved;
  paired guidance is synchronized, source Rackbook checkout remains clean, and
  `git diff --check` passes. No databases, keys or private exports are added to Git.

The review found and fixed one additional integration bug: preview middleware
matched standalone `/hevy/` paths but missed the host's `/training` prefix.
It now removes the mounted root before matching. The regression covers valid
and invalid POST/PUT/PATCH/DELETE requests through combined, standalone and
nested mounts, checks that neither client nor journal is touched, and retains
GET access. The real client's write-policy check was already blocking outbound
writes; this restores the earlier preview rejection as a second layer.
Also corrected Recent's obsolete instruction to paste a key into its disabled
form; its browser error path now directs users to host Settings.

No further actionable integration issues identified in this scoped review.
The user explicitly keeps physical tablet/touch, background alarm/wake-lock and
installed HTTPS PWA checks deferred. Those are not counted as passed. The
dev-PC walkthrough and production-copy/backup checks below already passed.
Final writer-quiesced backups, logging-volume population, image publication and
actual-origin post-deployment checks are future release tasks, not testing gates
to execute before committing. Nothing was committed, pushed or deployed.

## Earlier implementation and preparation evidence

Branch: `codex/rackbook-integration`, based on fetched main `5bef649`.
Source Rackbook: `2e31728`. The source working tree remains clean.

| Check | Result |
| --- | --- |
| Host baseline | 45 Python tests passed; existing CJS passed |
| Source Rackbook baseline | 467 tests; 1 failure, 1 expected failure; all 21 CJS passed |
| Final host/integration Python suite | 73 passed after the six review fixes |
| Imported Rackbook Python suite | 467 run; passed with the original 1 expected failure |
| JavaScript | All 24 CJS files passed: 21 imported, host monitoring, draft transfer and recovery UI |
| Monitoring fixture | Full daily/pattern response exactly matches isolated fetched baseline |
| Normal and full mocked Hevy sync | Exact local RPE remains 5; no local-set duplication or host input substitution |
| Container | Python 3.14 build passed with existing pinned host dependencies |
| Python 3.14 regressions | Review fixes: all 73 host/integration and 467 imported tests passed (original 1 expected failure retained) |
| Container startup | Both fresh schemas, repeated initialization, all mounted pages/assets, scoped manifest and client write block passed |
| Automated browser | Happy path and recovery: Headless Edge, 390×844 touch; expected mock saves/completions, no application JavaScript errors |
| Physical device / actual deployed volumes | Not performed; operator checks remain |

The source baseline failure was the legacy replay's expectation of score `0` for
an incomplete check-in. The current fetched host returns `None`; its imported
test now asserts that exact value while retaining date/future exclusion and
source-database hash checks. The original expected failure remains in
`rackbook/tests/test_session_route.py`; it was not introduced by this integration.

Recovery tests cover stable freeform/planned retries, changed-payload conflict,
concurrent database claims producing one remote call, timeout/lost response,
interrupted sending, committed remote acknowledgement plus local failure,
transaction rollback and replay-safe finalization, matching/mismatching read-only
reconciliation, optional trial/sync/status failures and late results that cannot
reopen completed entries. Mounted recovery endpoints are exercised directly.

Startup/data tests cover fresh and existing copies, repeated initialization,
distinct schemas, same-path rejection, WAL-consistent exclusive backups,
unchanged nonempty trial/shadow payloads, and shared encrypted credentials with
inactive logging credential rows preserved. The pinned recovery model and pure
Hevy payload builder are byte-identical to the source checkout.

Draft tests cover workout/editor round trips, exact weights/TS/notes/plan refs,
UUID persistence and frozen end time, invalid input leaving storage unchanged,
replacement confirmation, expired timers, storage failure and no API effects.

The automated phone flow submits the host check-in, opens Plans, deep-links a
workout into the logger, uses touch weight/reps keypad and RPE picker, completes
sets with a TS, switches units without changing completed kg, checks plates,
leaves/returns/reloads with the same timer and UUID, saves through a mock below
the route layer, verifies one completion and next pending day, opens Progress and
RPE Charts, returns to host Settings and tests unknown-hash handling. Screenshots
are generated under ignored `artifacts/phase1/` by the browser script. Third-party
host chart CDN requests were blocked for this isolated browser run; local
training chart assets were exercised. Existing host chart JavaScript regression
checks passed separately.

The Docker smoke container used no external network, no published port and tmpfs
databases only. It was removed after verification. The local preview uses only
temporary databases and a mock Hevy client. No real Hevy account was used, no
production database/key was copied, and no homelab deployment was changed.

The first container regression run was restarted with stack diagnostics after
appearing stalled; it was progressing through repeated SQLite schema creation on
Docker's slower temporary filesystem. The diagnostic run completed all 467 tests
in about 208 seconds. Final focused container checks use a tmpfs temporary directory.

Remaining controlled-cutover checks:

1. Verify deployed revisions, real volume/network names, consistent final
   database backups and matching key-file backups.
2. Compare production-copy record counts, latest TS, active plan/completion links,
   trial hashes and daily/pattern outputs at the same cutoff.
3. Export/import drafts on every device and verify the home-screen origin.
4. Run the physical-phone/tablet checklist, including alarm/wake lock, scrolling,
   keypad-to-set tapping, per-exercise units and installed-PWA worker scope.
5. Enable real workout writes only as the deliberate controlled cutover step.

Host repository guidance reserves commits for Brian's review; implementation is
left uncommitted, with no push or deployment. See [cutover](training-cutover.md)
for the separate before-write and after-write rollback procedures.

## Review fixes and second review

All six confirmed issues were corrected with regression coverage:

1. Stale-plan and TS validation rejections are durable journal records; explicit
   correction creates a new identity and uses current edits. Field-validation
   errors before the route also offer safe correction, without treating a
   timeout or a bare missing journal as proof of rejection.
2. Disabled writes and missing credentials are typed preflight failures. They
   leave the same identity/payload prepared and resumable. Generic post/response
   errors remain uncertain and cannot be automatically reposted.
3. Callers omitting a UUID receive non-success HTTP statuses for rejection,
   uncertainty and preflight failures. Known remote saves retain their successful
   response even when local finalization is pending. API rejection detail is
   preserved with the active credential redacted.
4. Workout imports validate string-valued logger inputs, movement identities,
   timestamps, cached reference shape and frozen requests before replacing
   storage. Invalid files leave the destination unchanged.
5. Editor drafts retain cleared/null numeric fields through export/import and
   restoration; malformed objects are rejected. Saving a prescription still
   requires its usual validation. Transfer controls sit above the editor so its
   sticky save bar cannot cover them.
6. Repeated finalization releases its write transaction before status refresh can
   write through a second connection. The regression uses a short SQLite busy
   timeout and verifies the refresh update actually succeeds, without duplicate
   sets or TS records.

The second review also added identity guards: delayed save or recovery callbacks
cannot clear a different draft loaded in the meantime. Existing same-ID payload
conflicts and uncertain-save protections remain in force.

The new phone-width recovery script exercises real server plan rejection,
request-field rejection, correction after reload, fresh identities/payloads,
unfinished editor restoration and export/import replacement confirmation. It
creates exactly two mock workouts and one plan completion, leaves plan data
unchanged during transfer, and reports no browser JavaScript errors. Its preview
uses temporary databases and a mocked client below routes and stops automatically.
Screenshots are under ignored `artifacts/phase1-recovery/`.

Final review-fix results: 73 host/integration tests passed locally and in the
Python 3.14 container; all 467 imported tests passed in both runtimes with the
original expected failure retained. All 24 JavaScript files passed. Both browser
flows passed. The rebuilt local image is `hevy-fatigue:phase1-review-fixes`.
Its network-isolated startup check verifies mounted pages/assets, repeated
initialization, database separation, prepared write-policy rejection and a
non-success response for legacy callers. Test containers and mock browser
servers were stopped and removed after verification; no production deployment,
commit or push occurred.

Second-review result: no remaining blockers identified in the scoped automated
review. Host monitoring functions are unchanged apart from startup wiring; its
monitoring modules/schema and the pinned trial model remain unchanged. Physical
device checks and production-copy/volume/key verification above still gate the
controlled cutover.

## Production preflight evidence (operator supplied)

The operator reported the dev-PC mock walkthrough passed; tablet acceptance is
deferred. No physical-device pass is inferred from this result.

Production inspection identifies host revision `1ce09768eda5252fc8bcc6c87768b8793d1b7470`,
image `sha256:a1d63ef2b1eef067ace922b438333b3073101536605541e151bcec9587145c97`,
volume `hevy-fatigue_hevy-data`, network `hevy-fatigue_hevy-net`, port 8125.
The difference from integration baseline `5bef649` changes only two documentation
files. Rackbook uses image
`sha256:c3ca2e3aff6c94928aa1c14eca1dd118a6b1cc408b5c7e3cff34f48b1dc95bf4`,
volume `rackbook_rackbook-data`, network `rackbook_default`, port 8126; its deployed
source revision remains unknown. Its host bridge mounts the host volume read-only.

Operator-created SQLite backup snapshots are under
`/var/backups/hevy-phase1/20261101T025736Z` on the homelab. Both reported integrity
`ok`, source/copy key equality, restrictive backup permissions and successful
read-only credential decryption in network-isolated containers (host: two
encrypted settings; logger: one; zero failures; both Hevy credentials encrypted).
No credential contents were shared.

| Snapshot | SHA-256 | Selected counts |
| --- | --- | --- |
| Host | `96cfcc96c57f1586d2d6fc9bc9b254783ec44345214e97c686cfc0308836db3e` | 307 workout sessions, 4277 workout logs, 94 readiness rows |
| Logger | `dd262f59e3cb81da203378af58f2ff9cb54a99adcbdfa390d780288d9e1fc694` | 104 local sets, 14 TS rows, 7 completions, 4 plans, 13 trial snapshots, 2 trial shadows |

These are preflight backups taken with the writers running, not final cutover
snapshots. No service stop,
deployment, production configuration change or Hevy write was performed by this
preflight. Existing production write-policy flags were absent in the supplied
inspection; this does not establish that the old standalone logger blocks writes.
The combined mock and all verification containers keep real Hevy writes disabled.

### Production-copy verification result

The operator downloaded the backup archive over SSH to the private directory
`C:\Users\bross\hevy-phase1-verification`, outside both repositories. Local
verification matched both database SHA-256 values above. Inputs were mounted
read-only; only separate working copies were initialized. Original backup copies
remained unchanged. No production service was contacted by the verification run.

`tools/verify_production_copy.py` ran current workspace code with the previously
verified image runtime (`sha256:ae23d6663362f82feffa160d3831aacb0244bee78b0f4c464bf76bc03c86ac15`),
Docker networking disabled, no published ports, a read-only container root and
an additional Python socket-connect guard. Both write-policy flags blocked real
Hevy writes. It initialized the combined application twice and resolved the
shared host credential successfully without printing it or contacting Hevy.

Results:

- Every existing host row remained identical, including settings and imported
  monitoring inputs.
- Every existing logging data row remained identical: all 104 sets (including
  21 RPEs below 6), 14 TS rows, 7 completion links, 4 plans with one active,
  cached references, assignments, soreness and body measurements.
- All frozen trial rows/hashes remained identical, including 13 snapshots,
  2 shadows, 10 starts and 2 skips. No observations were generated.
- The only new table was the empty `workout_saves` journal.
- One existing metadata value, `rpe_chart_source`, changed because the Windows
  checkout's user CSV has CRLF line endings and production's has LF. Both hashes
  were verified against those byte variants, all 520 RPE chart rows were exactly
  equal, and every other logging setting was unchanged. This is an explained
  fingerprint update, not a change to RPE percentages.
- Full daily/training-load and pattern responses matched the deployed host
  revision's code on the same snapshot at fixed cutoffs 2026-10-30, 2026-10-31
  and 2026-11-01, with no normalization or omitted response fields.

The first strict run flagged the metadata change; it was investigated rather
than ignored. The second run passed with the narrow byte-variant/table-equality
check above. Private report, working databases and full response comparisons are
under `C:\Users\bross\hevy-phase1-verification\runs\check-02`; no personal data,
database files or keys were added to the repositories. Disposable verification
containers removed themselves on exit.

Production-copy and backup preflight passes. Remaining operator gates include
final fresh snapshots after writer quiescence, per-device draft handling,
tablet/PWA acceptance (deferred by the user), and review of the exact cutover
Compose volume/network configuration. Rackbook's source SHA is still unknown;
its deployed image ID above is recorded. Nothing was committed, pushed or deployed.

### Deployment configuration and device-handling review

Added `docker-compose.cutover-review.yml` as a review-only initial configuration.
Local Compose v5.6.1 successfully rendered the merged configuration; assertions
verified the original project/container name, port 8125, external production host
volume/network names, separate external logging volume, original host key path,
removed inherited build and no implicit image pull. Both real-write blockers are
literal values and stayed disabled even when the render's env file requested
`HEVY_WRITES_ENABLED=1`. No Docker objects were created or changed by this render.
The operator reports homelab Compose v5.4.0 and supplied the active host
Compose/CasaOS render. Existing restart, icon label, CasaOS metadata keys, port,
volume and network match the documented configuration. A local merge fixture
verified metadata/label inheritance and the added logging mount against that
reported structure; unshared metadata values were represented by test sentinels,
not assumed production values. The operator then ran the full write-disabled
override against the active host Compose using homelab Compose v5.4.0;
`config --quiet` returned exit code 0. Deployment configuration review passes.
No image was pulled, volume created, configuration applied or service changed.
Image availability, final logging-volume staging and final quiesced backups
remain later cutover steps; this result is not deployment approval.

The operator clarified that the host uses Cloudflare and prefers to retain that
address for the combined app. Rackbook's existing Tailscale root proxy targets
8126; the separate 8444 proxy targets 3001. Neither route needs changing for the
combined Cloudflare endpoint. Device transition is from old Tailscale Rackbook
to Cloudflare `/training/log`, with no draft transfer needed while empty. Old
Tailscale service workers cannot control the distinct Cloudflare origin.

Draft-transfer and recovery JavaScript checks were rerun and passed. The runbook
now covers separate origin/profile inventories, competing drafts, open old
editor preservation and unjournaled old-save ambiguity. The operator confirms
only this PC and one tablet used the old Tailscale HTTPS origin, with nothing
unfinished. No transfer/export is needed while both remain empty; recheck if the
old logger is used again before cutover. No device-storage inspection is implied.

### Deployment image preparation

The operator built and exported the uncommitted workspace as
`hevy-fatigue:phase1-cutover-20261031-233737`, platform `linux/amd64`; the homelab
reports `x86_64`. Local inspection verified `HEVY_WRITES_ENABLED=0` in both the
Docker image configuration and the saved archive. Archive checksum and OCI
index/platform/config identity chain were independently checked. The missing
nonsecret preparation manifest was recreated alongside the archive outside Git.

- Local OCI index/image ID: `sha256:ced9a086530c228f1bea17f7f704ab2fbfca7e073d9ecb07be49b33f28f46801`.
- Linux/amd64 manifest: `sha256:03090aea57045caf16f2b720f2605560c6b7837138c20244702cf3503d3130a9`.
- Image configuration: `sha256:3fdf02cdab53c5c4a1614a013e6d1871126ef7b412e5ae2b6a908f52ff3ec6bd`.
- Export SHA-256: `532fe6982237fe99f43c7cfdd99d6ccc50b519cd61c5b7901fb81426054157ee`.
- Private directory: `C:\Users\bross\hevy-phase1-verification\image-20261031-233737`.

No container was started for the build/export step. The operator then transferred
the archive over SSH, reported `sha256sum --check` passed, loaded the image into
the homelab image store, and verified Linux/amd64 and disabled-write defaults.
The server image ID exactly matches the local OCI index ID above. Image import
did not start or replace a service.

Final isolated local verification of that exact immutable image passed: 73 host
tests, 467 logging tests with the original expected failure, repeated combined
startup, mounted pages/assets, distinct database schemas and training manifest
scope. A valid combined save request with both blockers active stayed prepared
with a disabled-write reason and created zero logged sets. All checks used
disposable data, no network access, no published ports or persistent volume
mounts; test containers removed themselves on exit.

Initial harness runs forced preview mode over mocked-save tests and were
incompatible with their intended request paths; normal test settings passed.
A further logging run with a read-only container root could not create the
legacy replay's temporary fixture under packaged data. Repeating with a writable
disposable container layer passed, without changing any test assertions or
application code. Those initial logs remain separate under ignored artifacts.

Image preparation and staging pass. Final writer-quiesced backups and actual
logging-volume staging remain future authorized cutover steps. Depending on
Docker's image store, a loaded image may
be identified by its OCI index or image configuration digest; verify the archive
and configuration identity rather than assuming the two digests are equivalent.
No commit, registry push, service stop or deployment occurred.

## RPErx / RPEact implementation verification — 2026-11-04

Local-only change; no commit, push, image publication or deployment. Existing
operator documentation/deployment edits present at task start were preserved.
All API/browser fixtures use temporary SQLite and mocked Hevy below routes.

| Check | Result |
| --- | --- |
| Host/integration Python suite | 78 passed; new regressions cover target/actual recovery with one remote post, target hash conflicts, pre-upgrade frozen hash compatibility, migration twice with unchanged historical rows, and invalid/nonfinite targets. |
| Logging Python suite | 468 run, OK with the existing one expected failure; added Recent target/actual response and mismatched-history protection assertions. |
| JavaScript | All 25 `tests/*.cjs` and `rackbook/tests/*.cjs` files passed; real rendered controls plus real LS calculation verify easier/harder effort, original target, fixed completed/manual loads, undo/redo and redraw. Transfer covers separate Rx/actual and frozen-payload target validation. |
| Mock browser happy path | Headless Edge: 390x844 touch and 1280x900 desktop. Separate controls, low/decimal actual effort, canonical weights, reload, one successful mock save, one plan completion, Recent showing both values, scoped worker and zero unexpected JS errors. Desktop direct typing verified independently of touch picker. |
| Mock browser recovery | Stale-plan correction, request-model rejection correction, retained pending identity, local recovery and unfinished editor transfer passed; zero JS errors. |
| Docker build/startup | BLOCKED locally: `docker build --tag hevy-fatigue:rpe-tracking-check .` could not connect to `dockerDesktopLinuxEngine` (pipe absent). No test image was built or started; container verification remains a release gate. |
| Physical device / deployed data | Not performed; existing normal-workout and physical PWA/tablet acceptance remain pending. |

Initial sandboxed Python attempts stalled in TestClient (including early errors)
and were stopped after the complete replacement runs passed outside the sandbox.
These are execution-environment limitations, not accepted baseline application
failures. The inherited expected failure remains unchanged. No assertions were
weakened. Disposable localhost previews were stopped after verification.

Behavior: Rx remains the authored target; actual drives subsequent LS weights
and existing actual-effort consumers. Completing a set with empty actual copies
the target, preserving the old no-extra-tap default; this is not an explicit RPE
confirmation flag. Historical prescriptions remain null. New targets are local
metadata, not sent to Hevy or inserted into host monitoring tables. Frozen trial
records and model rules are unchanged. Release/rollback follow-up is recorded in
training-cutover.md; session/block guidance and nutrition are outside this change.

Publication follow-up: the user authorized commit/push without local Docker.
The original LSe1RM toggle was verified unchanged; an added regression proves
that off preserves both e1RM and TM bases despite actual-RPE edits, and on
restores the previous actual-set basis. Targeted logger checks pass. Local
Docker is not a requirement for branch publication; container checks can run
in existing GitHub CI. No deployment is authorized by branch publication.

## Restored latest update workflow — 2026-11-04

The user explicitly requested restoring `docker compose pull && docker compose
up -d`. Production now uses the repository's published `latest`, with no
`pull_policy: never`. Rendered before/after comparison found exactly two changed
fields: service image and pull policy. All volume definitions/mounts, database
and key paths, settings/write flags, container identity, port, network and CasaOS
metadata match exactly. No app or model code changed.

All 10 read-only deployment configuration tests passed, including rejection of
blocked pull policies, incorrect images/local builds, storage swaps, changed
settings, changed ports and extra services. No local image build/start or real
DB experiment was performed. CI performs the existing broader verification.
The operator already reported fresh integrity-checked host/logging backups and
the matching host key. This records configuration preparation; server application
and physical-device acceptance must be reported separately after the operator
installs the tracked file and recreates the app.

## Descriptive session review verification — 2026-11-04 (local only)

The preceding latest/RPE release is operator-reported healthy: separate RPE
fields and the original toggle work, and existing data/settings remain intact.
That acceptance does not establish deployment or device acceptance of this new
session-review implementation. Existing unrelated local documentation edits
were preserved. No commit, push, publication or deployment occurred here.

| Check | Result |
| --- | --- |
| Host/integration suite | 81 passed. New coverage verifies one remote post across local failure/retry, rollback of review and all required local effects, durable original plan revision, frozen snapshot conflict protection, read-only review retrieval and ambiguous metadata rejection. Legacy hash compatibility remains covered. |
| Logging suite | 477 run, OK with one inherited expected failure. Nine new pure review tests cover original sets/reps, omissions/additions and removed movements, changed targets, copied/unknown/unrated effort, TS/back-off comparability, actual completion order, missing data and no invented ad hoc/legacy baseline. |
| JavaScript | All 26 files passed. New actual capture/display tests verify immutable loaded prescriptions through edits/deletion, original set IDs, suggested/manual loads, RPE provenance, reload/transfer validation, safe text rendering and nonblocking review-fetch errors. Existing real LS on/off and TM/e1RM adjustment, canonical weight, keypad, timer, confirmation and recovery assertions remain intact. |
| Mocked browser | Headless Edge 390x844 touch and 1280x900 desktop passed: separate fields, reload, one mock save and completion, preserved original prescription, entered versus copied effort, post-save description, Recent review retrieval and no unexpected JS errors. Separate fault/correction/unfinished-transfer recovery checks passed. |
| Visual QA | Inspected the rendered phone review with expanded set evidence; original/actual values, units, unknown data and descriptive limitations render without page overflow. Screenshot is ignored under artifacts/phase1/session-review-phone.png. |
| Docker | No local build/start, per the user's explicit preference. Container verification can run in existing PR CI after separately authorized publication; no local container result is claimed. |
| Physical device / deployed data | Not performed for this follow-up. No real Hevy workout or production database was used for testing. |

The review is versioned session-description-v1 and read-only after atomic local
commit. Original loaded targets/fixed loads/notes, plan identity/revision, RPE
curve and set identities are retained alongside actual evidence. No historical
prescriptions are reconstructed and no frozen trial rows are rewritten. Legacy
pending identities/payloads remain compatible. Ad hoc sessions explicitly have
no initial full-session baseline. Copied or unknown effort does not supply
performance estimates; like-for-like endpoint change requires matching reps,
effort, role and set type. Estimates are not fatigue measurements. Cross-session
comparisons and block/program changes are not implemented in this increment.

Publication follow-up (2026-11-05): the user authorized committing and pushing
this session-review change, opening a PR and checking GitHub CI. Merge, image
publication on main and deployment are separate from this authorization.

## Optional weight-source verification — 2026-11-05 (local only)

The user requested only that e1RM/TM selection no longer be forced. No new rep/
load progression rules or bodyweight calculations were introduced. Selecting an
active tile again leaves both unselected, stops automatic loads for that movement
and disables LS while preserving the remembered preference. Existing lifts keep
their existing selection and calculation behavior.

- Host/integration: 81 passed, including legacy frozen-save identity and recovery.
- Logging: 480 run, OK with the inherited one expected failure. New API/migration
  checks verify the off preference survives initialization and stays per movement,
  and the new column preserves every prior row/default. Manual-basis evidence
  remains compatible with actual-performance review tracking.
- JavaScript: all 27 checks passed. New real-control/calculation checks exercise
  deselecting e1RM and TM by mouse/keyboard, stopped LS/base calculations, unchanged
  supplied/manual/completed weights, and restoration on selection. Transfer and
  session capture preserve the off/manual state without changing frozen shapes.
- Mocked browser: phone/desktop acceptance passed, including both tiles off,
  disabled LS, RPE edits leaving weights fixed, reload, stored preference, fresh
  workout load, ordinary save/review and Recent. Recovery browser scenarios also
  passed with no unexpected JavaScript errors. Desktop screenshot inspected.
- Physical-device/deployed-data checks were not performed for this follow-up.
  No real database or Hevy account was used. Local Docker build/start was omitted
  per the user's preference; container CI can run after authorized publication.

Existing unrelated documentation edits were preserved. No commit, push, image
publication or deployment occurred in this implementation. Disposable mocked
preview servers were stopped after verification.

Publication follow-up (2026-11-05): the user authorized commit/push, opening
a PR and checking GitHub CI for this change. Merge/publication on main and
server deployment remain separate actions.

## Provisional session recommendations — 2026-11-05 (local only)

The user authorized building session suggestions, four feedback actions and
actual-outcome tracking without automatic programming changes. Existing unrelated
local documentation edits were preserved. No commit, push, publication or server
deployment occurred. All experiments used temporary databases and mocked Hevy.

| Check | Result |
| --- | --- |
| Host/integration | 85 passed. Coverage includes frozen legacy hashes, exact accepted/modified intent versus different actual sets/reps/entered RPE, unchanged input programming, foreign-link rejection before remote I/O, decision locking after freeze, conflict protection, atomic outcome rollback/finalization and one remote post across retries. Advisory metadata is excluded from Hevy requests. |
| Logging | 495 run, OK with one inherited expected failure. Fifteen new service tests cover immediate check-in-based tentative reductions, missing/stale/future data, history beyond seven workouts, read-only host queries, exact-local precedence, effort confirmation, capacity trends, manual-weight exclusions, immutable snapshots, append-only/idempotent/concurrent decisions, dismissal versus deferral, and later check-ins without rewriting captured evidence. |
| JavaScript | All 28 files passed. Actual advisory controls exercise Accept/Modify/Dismiss/Not now, unchanged workout prescriptions, recorded modified intent, stable links, no automatic repost after errors and frozen-save behavior. Recovery correction drops links bound to the rejected UUID; failed storage preserves the original identity and links. Existing source-off/LS/TS/TM, low RPE, canonical units, keypad/timers and save confirmation assertions remain intact. |
| Mocked browsers | Phone 390x844 and desktop 1280x900 passed. The browser records Not now then modified one-set intent, keeps the two-set workout intact, saves once and reports actual two sets differing from intent. Post-save review and Recent retain the linked decision and preserved prescription. Existing recovery/correction/unfinished-transfer flows passed. No unexpected JavaScript errors. |
| Visual QA | Inspected expanded provisional advice/decision controls on phone and the existing review follow-up. Screenshots remain ignored under artifacts/phase1. |
| Docker | No local build/start per the user's explicit preference. Container verification remains available in existing GitHub PR CI after authorized publication; no current container result is claimed. |
| Physical device / deployed data | Not performed for this follow-up. No real Hevy account or production databases were used. |

Initial Windows fixture cleanup failures were corrected by explicitly closing
stdlib SQLite handles, without weakening behavioral assertions. A repeated
browser run against an already-completed disposable fixture was reset to a fresh
mock server rather than changing its expected behavior. Temporary previews were
stopped after verification. No new unresolved application failure was accepted.

The seven-workout finding: main.py applies .limit(7) only to the dashboard recent
session list. /api/workouts/recent uses a separate count parameter (default 12).
Full and incremental import loops already walk through page_count. No import
history cap was changed. The advisory policy reads up to 90 days of stored local
and imported exercise history, excludes current/future training, and uses recent
rep-matched observations under its own explicitly provisional criteria. Missing
imported history is labelled, not silently treated as an empty training history.

Policy is provisional-session-v1. All thresholds are named product constants,
not validated personalized limits. Feedback currently adapts repetition through
dismissal and supplies later evidence; there is no automatic physiological-model
training or causal effectiveness claim. Advice does not require the legacy
12-marked-TS gate. Outcomes compare exact acknowledged intent with saved work;
acceptance alone is never an outcome. Later daily check-ins are read-only view
context and cannot regenerate historical trial/recommendation snapshots. All
original host monitoring models, cutoffs and trial timing/records are preserved.

Publication follow-up: the user authorized commit/push, opening a PR and
checking GitHub CI for this feature. Main merge, image publication and server
deployment remain separate actions.

## AI training-history coaching — 2026-11-05 (local only)

Implemented Review my training and persisted follow-up conversations using the
existing encrypted key, model selection and OpenRouter proxy. All automated
experiments use disposable databases, mocked Hevy and mocked provider responses.
No real database, API key, remote AI call, commit, push, merge or deployment is part
of this implementation. Unrelated existing documentation/deployment edits remain.

Reference pack reviewed at abstract/publication-record level on 2026-11-05:
- ACSM (2009), Progression models in resistance training for healthy adults:
  https://pubmed.ncbi.nlm.nih.gov/19204579/
- Larsen et al. (2021), subjective/objective autoregulation systematic review:
  https://pubmed.ncbi.nlm.nih.gov/33520457/
- Moesgaard et al. (2022), volume-equated periodization systematic review/meta-analysis:
  https://pubmed.ncbi.nlm.nih.gov/35044672/ ; abstract cross-checked against the
  authors' institutional record at https://researchprofiles.ku.dk/da/publications/effects-of-periodization-on-strength-and-muscle-hypertrophy-in-vo

These are bounded general principles with explicit applicability limitations,
not support for app-specific cutoffs or an individual phase-transition date.
Coaching prompts require report dates/fields for numerical claims and supplied
reference IDs/URLs for literature claims. The browser verifies citation destinations
and strips unknown clickable URLs/executable markup. Mocks verify evidence arithmetic
and plumbing, not the scientific accuracy of arbitrary live model prose.

Verification: all 12 new coaching tests passed, including >7 workouts, exact-local
precedence, sparse/incomplete monitoring, six-month boundaries, manual/unknown and
copied-target exclusions, rep/RPE comparability, context-size omissions, read-only
logger evidence, immutable capture, prior excerpts, stored model/follow-up, duplicate
message and stale sequence rejection, provider setup/error/partial failures and
logging availability. Full host/integration and logging suite results follow below.
All 28 existing JavaScript files passed. Mocked coaching browsers passed at 390x844
and 1280x900, including review generation, follow-up/reload persistence, original
evidence, interrupt/reload without another AI request, supplied-only clickable
references, markup sanitization and no horizontal overflow. Existing mocked workout
and save-recovery browser flows also passed. Temporary preview servers are stopped
by their harnesses. Screenshots remain ignored under artifacts/coaching.

Initial sandboxed tests could not open Windows sandbox temporary files; rerunning
outside that sandbox on the same isolated fixtures resolved the environment issue.
A test initially assumed the standalone logger initialized the separately owned save
journal; it now checks the actual logger tables for unchanged training. Browser
checks wait for initial review loading and distinguish clickable a[href] links from
labelled unverified anchor text. Behavioral expectations were not weakened.

No local Docker build/start per the user's standing preference. Physical-device,
production-data and live AI assessment quality/cost have not been verified. No
fatigue model or logging behavior was changed. Human review remains necessary.

Final automated results: 97 host/integration tests passed; 495 logging tests
passed with one inherited expected failure; all 28 JavaScript files passed.
Final mocked coaching phone/desktop rerun, existing training browser and recovery
browser checks passed. No listeners remained on preview ports 18127/18128/18129.

Publication follow-up: the user authorized committing/pushing the AI training
review changes, opening a PR and checking GitHub CI. Merge and deployment remain
separate actions. Unrelated local edits are excluded from the feature commit.

## AI model selector and value options — 2026-11-05 (local only)

Read-only catalog verification: https://openrouter.ai/api/v1/models . Official
OpenAI model/pricing guidance also checked at
https://developers.openai.com/api/docs/models and
https://developers.openai.com/api/docs/pricing . OpenRouter IDs and its listed
rates are authoritative for this integration; provider-specific charges may vary.
No user API key or training data was sent during catalog verification.

Snapshot USD per 1M input/output tokens:
- openai/gpt-6.1-terra: 1 / 5 (new-browser default)
- openai/gpt-6-luna: 0.10 / 0.50
- anthropic/claude-haiku-5.5: 0.10 / 0.50
- deepseek/deepseek-v4.1-flash: 0.045 / 0.50
- qwen/qwen3.8-flash: 0.15 / 0.47
- google/gemini-3.8-flash: 0.825 / 4.125
- openai/gpt-6.1-sol: 2 / 10
- anthropic/claude-sonnet-5.5: 2 / 10

No training-specific quality ranking is claimed. Budget/balanced/higher-cost labels
are selection aids, not proof of superior coaching or an exact per-review bill.
Existing saved/custom IDs are preserved; no automatic model replacement occurs.
Mocked phone/desktop browser checks passed for fresh default, removed preset and
custom retention, budget-price updates, selection persistence and actual selected
model recorded on review/follow-up turns. Existing saved evidence, interrupted
response handling and reference sanitization browser checks also passed. No new
unit tests merely mirror the preset list. All 28 JavaScript files passed.
Full Python suite results are recorded below when complete. No local Docker per
the user's standing preference; live provider quality/cost, physical devices and
deployed-data verification remain unperformed. No commit, push or deployment is
part of this local update; unrelated existing edits are preserved.

Final selector regression results: 97 host/integration tests passed; 495 logger
tests passed with the inherited expected failure; all 28 JavaScript files passed;
mocked coaching browser checks passed at 390x844 and 1280x900. No live AI calls.

Publication follow-up: the user authorized committing/pushing the model selector
refresh, opening a PR and checking GitHub CI. Merge and deployment remain separate
actions; unrelated local deployment/documentation edits are excluded.

## Approved dashboard layout — local verification, 2026-11-06

Changed the host page/navigation only; logger/model/save behavior and unrelated
edits were preserved. The preceding task supplied a passing baseline; this pass
again verified 102 host tests, 495 logger tests (one inherited expected failure),
and all 29 `tests/*.cjs`/`rackbook/tests/*.cjs` files without weakening assertions.

Browser evidence:

- `tools/check_dashboard_layout_browser.py`: actual shipped Chart.js, populated
  temporary history with an intentional gap, exact API-to-chart smoothed values,
  spanGaps=false, real ranges/themes, 2560x1440 three-column layout, tablet two
  columns, phone one column, 320–2560px overflow checks, drawer focus/Escape/inert
  restoration, persistent Settings hash, unchanged check-in prompt/form, and
  matching host-to-logger navigation passed with no browser errors.
- `tools/check_coaching_browser.py`: mocked saved reviews, follow-ups, model
  selection, sanitization and interrupted-response recovery passed at 390/1280px.
- Existing training/save/recovery and six-exercise logger browser tools passed,
  including one mocked completed save/plan completion, frozen recovery, notes,
  loader selection, reordering and responsive timer/UUID/weight preservation.
- Local Docker build and isolated, network-disabled startup verification cover
  the final page and existing `/training` assets/write guards. No image publication
  or production container/volume/configuration change is part of this pass.

Test-harness correction: the first dashboard fixture imported database models
before setting temporary paths and created a local fixture file. A read-only audit
found exactly its 30 generated check-ins, 10 mock sessions and 120 mock sets, zero
nonfixture sessions/sets and no coaching conversations. It was preserved under
ignored `artifacts/dashboard-layout/initial-fixture.db`, not left at the default
DB path. The helper now imports the temporary preview first and asserts the actual
SQLAlchemy bind matches DB_PATH before startup. Subsequent runs leave no root
database and use only disposable synthetic data. No real Hevy/provider call was
made. Old mobile bottom-nav CSS conflicts were corrected before final acceptance.

Screenshots/logs are ignored artifacts under `artifacts/dashboard-layout/` and
`artifacts/dashboard-*.log`. Physical tablet/PWA, deployed-data and real-account
acceptance remain unperformed. No commit, push, publication or deployment by this
task. Prior authorization/history below belongs to its respective follow-up.

## Approved logger layout — local verification, 2026-11-06

Implemented only the approved logger/workspace and its navigation, preserving the
host dashboard and concurrent motivation work. Baseline: 97 host tests and 495
logger tests passed (one inherited expected failure); all then-existing requested
JS checks passed. A transient startup annotation error appeared while another chat
was editing motivation; that chat corrected it before final verification. It is
not recorded as a baseline logger failure. A repeated save-flow check against an
already-consumed mock plan was rerun against fresh disposable preview databases.

Final checks on the combined checkout:

- `python -X utf8 -m unittest discover -s tests`: 102 passed.
- `python -X utf8 -m unittest discover -s rackbook/tests -t .`: 495 passed,
  including the inherited expected failure.
- Every `tests/*.cjs` and `rackbook/tests/*.cjs`: 29 files passed, retaining
  all existing behavioral assertions.
- `python -X utf8 tools/check_training_browser.py`: phone/desktop keypad,
  Rx/actual, weight-source toggles, timer/reload, one mocked remote save and one
  plan completion passed; no imported logger browser errors.
- `python -X utf8 tools/check_training_recovery_browser.py`: durable rejection,
  explicit correction, model validation, reconciliation/finalization and editor
  transfer passed; no browser errors.
- `python -X utf8 tools/check_logger_layout_browser.py`: six movements/23 sets,
  repeated template identities, 80px weight inputs at 2560x1440, simultaneous open
  exercises, independent notes, card/loader replacement, responsive reparenting,
  canonical weights, timer/UUID continuity, menu focus/Escape, real grip reorder
  and reload passed across 390–2560px; no browser errors. The check exposed/fixed
  lost pointer capture on DOM reorder and stale detached-loader ownership.
- Local `docker build -t hevy-fatigue:logger-layout-local .` passed. An isolated
  `--network none --read-only` run with temporary `/tmp`, `/data` and
  `/training-data` verified repeated startup, new logger assets, separate schemas,
  `/training/` worker scope, write rejection and zero save journals. No production
  container, volume, account, credential or database was used.

Logs/screenshots are local ignored artifacts under `artifacts/`, including
`logger-layout/logger-desktop-2560.png`. Host charts in browser acceptance have
their external CDNs intentionally blocked; this does not verify those charts.
Physical tablet/PWA/alarms/wake-lock and deployed-data checks remain unperformed.
No commit, push, image publication, deployment or production restart occurred.

## Session motivation check-in — local verification, 2026-11-06

Completed the optional session-level motivation question/reason/note and AI review
context. Concurrent logger-layout and pre-existing deployment/documentation edits
were preserved; this follow-up does not claim ownership of those edits. No real
Hevy account, production databases or live AI calls were used.

- Host/integration: 102 passed. New cases cover exact-once local motivation,
  exclusion from Hevy, atomic rollback and finalize without remote repost,
  unanswered/zero semantics, frozen payload conflicts, request validation and
  unchanged legacy hashes. Coaching evidence tests verify the exact answer and
  note reach the provider system context and compare the complete monitoring
  diagnostics snapshot before/after the motivation record: unchanged.
- Logging: 495 passed with one inherited expected failure.
- JavaScript: all 29 files passed. The new control test covers unanswered/zero,
  reasons/notes, draft restore, unchanged sets, late timing (including undo),
  frozen controls and clearing. Transfer tests retain the answer and reject
  invalid score/type/reason/note/timing before modifying storage.
- Mocked training browser: passed phone/desktop. Motivation remains after reload,
  sets stay unchanged, saved review displays the reason/note, and a newly captured
  host AI report contains the exact saved motivation record. Existing Rx/actual,
  source toggles, canonical weights, timer/UUID, one remote save and plan completion
  checks remain intact. No unexpected browser errors.
- Mocked AI coaching phone/desktop and save-recovery browser flows passed.
- Targeted reruns passed after the final transfer/timing assertions. git diff
  --check passed. Disposable preview servers were stopped by their harnesses.

Only saved workouts enter AI history. Unfinished motivation stays in the device
draft, and discarded/skipped sessions remain unknown. recorded_at/timing are
client-reported, not verified prospective measurements. Motivation remains separate
from all daily/pattern/trial models and weight adjustments. Existing frozen review
snapshots are not rewritten. No local Docker was run for this motivation task,
consistent with the user's standing preference; concurrent layout verification
is documented separately above. Physical-device/deployed-data acceptance remains
unperformed. No commit, push, publication or production deployment occurred.

The previous attempt to launch broad tests was not executed because automatic
approval review could not complete due to a usage limit. After the user's request
to resume, authorized isolated runs completed successfully as recorded above.

Publication follow-up: the user authorized commit/push, opening a motivation-only
PR and checking GitHub CI. The logger layout, its drag/loader/navigation changes,
layout assets/checker, and unrelated documentation/deployment edits are excluded.
Merge and production deployment remain separate actions.

PR isolation check: exported only the staged tree to a disposable ignored directory.
All 29 JavaScript files and the mocked phone/desktop workout browser flow passed
without logger-layout assets, navigation, rails, loader or drag hooks.

## Dashboard alignment and consistent exercise widths — 2026-11-06

Local verification of the approved follow-up:

- Host: 102 Python tests passed.
- Logger: 495 Python tests passed, with the one inherited expected failure.
- JavaScript: all three host checks and all 26 rackbook CJS checks passed.
- Mocked dashboard browser: equal card widths, matching heights per row,
  fatigue/readiness placement, card content containment, advisory spanning,
  700/1100/1900px boundary behavior, themes, real shipped Chart.js rendering,
  range changes, missing-data gaps, drawer focus/hashes and training links passed.
  Viewports include 320–2560px; screenshots are in artifacts/dashboard-layout/.
- Mocked logger browser: six movements/23 sets, equal card edges/widths capped
  at 880px, compact weight inputs, mixed collapsed/expanded cards, 1100/1900px
  boundaries, selection, notes, single loader ownership, real drag/reload,
  preserved weights/UUID/timer and frozen-save protection passed.
- Existing mocked phone workout/save, recovery and coaching browser checks passed.
- Local Docker build passed. A network-disabled, read-only container with only
  temporary /data, /training-data and /tmp passed two startup cycles, health,
  revised HTML/CSS/JS assets and separate host/logger schema checks. Hevy writes
  were disabled. No real account or real databases were used.

Physical-device/PWA and deployed-data acceptance were not performed. Publication
and merge are tracked in the associated PR; no production server update was
performed by the coding agent.

## Chart-focused dashboard — 2026-11-06

Local automation for the approved compact-readiness/chart-first composition:

- 102 host Python tests and 495 logger tests passed; the one inherited expected
  failure remains unchanged. All 29 JavaScript checks passed.
- The dashboard browser check passed at 320–2560px, including 700/1100/1200/1900/
  2000px boundaries. It checks compact populated and missing-data summaries,
  full-width Fatigue Trend, equal secondary chart panels from 2000px, stacking
  below that, secondary cards after all charts, content containment and advisory
  spanning. Real shipped Chart.js, history/gaps, range/theme controls, drawer
  focus, hashes, Settings/check-in and training links passed without page errors.
- Mocked logger geometry, drafts/UUIDs, weights, notes, loader selection,
  reordering/reload, timer and frozen-save checks passed. The existing phone
  workout/save and coaching browser checks passed.
- Recovery browser checks passed unchanged on a second isolated run. The first
  run, concurrent with local Docker startup/other acceptance checks, unexpectedly
  returned complete instead of rejected in the stale-plan fixture. No assertion
  or application code was changed to make it pass; the cause is unconfirmed.
  This observed transient is recorded separately from the expected Python failure.
- Docker was initially unavailable/starting. Once ready, the local image built
  successfully. Two startup cycles in a read-only, network-disabled container
  with temporary stores passed health, revised page/asset, separate schemas and
  preview write-guard checks. No live data/accounts were used.

Physical-device/PWA and deployed-data acceptance remain pending. Publication
and merge are tracked in the associated PR. No direct server update was performed.
Prior logger width fixes and unrelated local edits were preserved.

Publication snapshot check: all 29 JavaScript checks and the mocked dashboard
browser check passed again in an isolated worktree based on current main. A
fixture/theme-refresh race found during that check was fixed by keeping the
synthetic readiness summary in the browser-only cached payload before redraw;
geometry and behavior assertions were retained. No production renderer changed.

## Required engagement check-in and weekly Coach — local, 2026-11-06

Implemented required motivation + optional note, removed the reason dropdown,
added confirmed pre-session context and one automatic opening review per planned
week. End-of-week review remains manually requested, with a persistent Coach
conversation using linked actual work and the opening discussion. No fatigue,
pattern/trial model or automatic programming changes. Historical reasons and
legacy frozen payloads remain compatible. Existing unrelated layout/docs edits
were preserved. All data and provider experiments are synthetic/disposable.

- Host/integration: 107 passed. New cases cover current confirmed motivation in
  opening evidence without a saved workout, unchanged full monitoring snapshot,
  missing/wrong-day/late check-in rejection, immutable repeated captures, closing
  eligibility, manual-mark uncertainty, opening discussion in closing context,
  required confirmation, changed-answer rejection, frozen-edit protection,
  atomic check-in/workout linkage and legacy payload hashes.
- Logging: 495 run, OK with the inherited expected failure.
- JavaScript: all 30 files passed. Required-rating controls cover zero, optional
  note, no reason, confirmation/invalidated edits, restore, late timing and freeze.
  Weekly helper tests cover selected model, split SSE chunks, cached/pending no
  repost, missing settings and safe explicit navigation. Prior assertions remain.
- New mocked weekly browser: passed. Current check-in did not alter monitoring
  diagnostics. Day 1 triggered one AI request; reload/day 2 caused none. After two
  normal mocked saves, the explicit closing action produced the second request;
  a follow-up discussion produced the third and survived reload. The saved plan
  contents remained unchanged. Phone and desktop screenshots were inspected.
- Existing mocked workout, coaching phone/desktop and save-recovery browser checks
  passed with temporary databases and mocked Hevy/OpenRouter. Required check-in
  input was added to fixtures. Durable rejection coverage explicitly retains a
  legacy frozen stale-plan payload, rather than weakening recovery assertions.

An initial context-budget regression was fixed by resolving the default budget
at call time; the unchanged omission test and final full suite passed. The plan
selector test gained its new weekly-link dependency and assertion. No behavioral
assertion was removed to obtain a passing result. Temporary servers are stopped
by their harnesses; artifacts remain ignored under artifacts/weekly-coaching.
No live API calls, production databases, local Docker build/start, commits,
pushes or deployments were performed. Live-provider cost/quality and physical
PWA/deployed-data checks remain separate. Existing frozen review evidence is not
rewritten, and failed/uncertain weekly responses require explicit discussion/retry.

Publication preparation: Brian explicitly authorized commit/push and a PR. The
feature was isolated onto `codex/weekly-coaching` from current main (`fc8e5bf`),
excluding local layout and deployment edits. Revalidation on that branch passed
107 host tests, all 30 JavaScript files and the mocked weekly browser flow.
Initial sandboxed Python/browser attempts could not use their local test servers;
the same checks passed with local test thread/socket access. GitHub CI provides
the isolated container verification; no local Docker or production action.

## Saved daily interpretation and personal range — local, 2026-11-06

Implemented on top of the merged motivation/weekly coaching behavior while
preserving unrelated local layout/deployment edits. All tests/providers/history
are synthetic or disposable; no real account/database or OpenRouter traffic.

- Full host/integration suite: 113 tests passed (six new daily/range tests).
  Exact raw/legacy replay fields remain unchanged; chart windows produce identical
  ranges for overlapping dates. Coverage tests include sparse/missing/ineligible
  observations, prior-only percentiles, window expiry, immutable original rows,
  same-day workout exclusion, partial ratings, future rejection, failed/missing
  AI configuration, frozen revisions after edits/deletion, selected model,
  mocked streaming/follow-up persistence, duplicate sequence rejection and
  unchanged full monitoring diagnostics/logger database bytes during review.
- Logger suite: 495 run, OK with the inherited expected failure.
- All 31 JavaScript files passed. New daily transport/UI coverage verifies restore
  without billing, duplicate prevention, selected model, literal provider text,
  saved Coach links, changed revisions, interrupted responses without automatic
  resend, missing settings and deletion. Chart assertions retain smoothed gaps,
  raw overlay values, 0–20 axis, point-specific shading, coverage and missing-band
  behavior. Existing behavioral assertions remain intact.
- New real-chart mocked browser passed at phone/desktop widths: daily save starts
  exactly one interpretation; reload makes none; Coach follow-up saves/reloads;
  changed ratings create a new evidence version; missing settings preserve the
  successful edit; an explicit interrupted response persists and is not reposted.
  Exactly three mocked provider calls (initial, follow-up, explicit revised call).
  Stored plans and full diagnostics after the rating edit stayed unchanged by AI.
  Provider HTML is literal text in the daily card; no executable node is inserted.
  The same shipped Chart.js renders raw/smoothed lines and historical range.
- Existing mocked weekly opening/closing workflow, coaching phone/desktop,
  save-recovery and responsive dashboard/real-chart checks passed. Dashboard
  checks cover 320–2560px, themes, chart ranges, missing-data gaps and navigation.
  Daily phone/desktop screenshots were inspected under artifacts/daily-coaching.

The first browser edit check exposed the existing log modal using the class open
while CSS requires active. Fixed those two class calls so the existing editor
works; the test then uses its visible number input and actual Save Changes action.
No assertion was weakened to pass. Follow-up targeted 22 Python tests plus daily/
chart JS and the final daily browser flow passed after tightening the discussion
cutoff (prior review excerpts must precede the check-in date) and adding compact
prior programming-discussion context.

No local Docker per the user's standing GitHub-first workflow preference. Future
PR CI must perform the container build/startup check. Disposable browser startup
initialized both existing databases successfully; no new schema/configuration.
No commits, pushes, PRs or deployments were performed for this local change.
Live-provider response quality/cost, physical PWA and deployed-data acceptance
remain separate operator checks in training-cutover.md.

Publication preparation: Brian explicitly authorized commit/push and a PR for
this feature. Isolated on codex/daily-ai-interpretation from current main d3c9f60,
excluding unrelated workspace edits, dependency changes, layout assets and prior
release documentation. The newer main-branch script-extraction test fix is retained.
GitHub integration CI will supply container build/startup verification.

## Automatic daily interpretation recovery (follow-up to #87)

The dashboard starts a missing interpretation for today's saved check-in. It
restores completed or pending turns on reload. Retry appears only after failure
and uses the saved turn sequence to avoid duplicate requests. The dashboard no
longer displays the old rule advice. Raw scores and the historical range remain
available.

All 31 JavaScript checks passed. The mocked daily browser flow verified opening
a previously saved check-in, one automatic request, reload without another
request, setup failure, interrupted response, successful explicit Retry, and
the absence of legacy advice. Container startup and Python suites run in PR CI.

The weekly browser regression initially caught an extra daily request when a
direct Coach link loaded dashboard data in the background. Automatic recovery
now runs only when the dashboard is active. The daily and weekly mocked browser
flows both passed after the correction.

The daily and weekly mocked browser checks passed for the Coach asset revision.
The daily preview served an older shared Coach interface at the original URL
and confirmed the dashboard bypasses it and completes the daily flow.
Targeted daily and readiness JavaScript checks passed. Production was not used.

Pending Retry verification. All 114 host tests and 31 JavaScript checks passed.
The mocked browser recovered an earlier day's pending interpretation from its
saved AI Coach link. The API regression verifies that a recent or mismatched
turn is rejected, explicit stale Retry sends once, and the late original
response cannot overwrite the interrupted turn. The weekly browser flow passed.
The preview's temporary-database guard caught an import-order error before
startup. The fixture import order was corrected and the browser check passed.

Compact recommendation verification. The mocked daily browser flow passed,
including explicit Retry, historical recovery and saved follow-ups. Phone and
desktop previews were inspected. The compact card does not render the provider
report or capture metadata. API tests cover the accepted recommendation format,
an invalid long response, prior conversation preservation, and the absence of
fixed-rule advice from current daily context. The weekly browser regression and
all 31 JavaScript checks passed. No live provider or production data was used.

Inline recommendation verification. The mocked daily flow confirmed one
recommendation section inside Readiness, with the Coach link and Retry working.
The responsive dashboard check passed after tightening tablet card padding.
Phone and desktop previews and the targeted readiness and daily Coach
JavaScript checks passed.

## Daily check-in dialog (local, 2026-11-07)

- Mocked Edge at 390 and 1440px verifies that Today waits for explicit opening,
  Close receives initial focus, Tab wraps in both directions, and Escape, Close
  and backdrop clicks restore the trigger. A Settings deep link stays usable.
  The daily coaching check verifies focus returns to the dashboard heading
  after a save hides the trigger.
- Host Python ran 113 tests. Rackbook ran 495 with one inherited expected
  failure. All 31 JavaScript checks passed. The mocked phone workout save,
  save recovery, and daily, weekly and general coaching checks passed.
- Existing logger layout browser failure reproduced separately. Its fixture
  leaves motivation unconfirmed, so the ninth set remains blocked and progress
  reads 8 of 23. Its assertion was retained.
- Docker build and startup could not be verified because the Docker Desktop
  Linux daemon was unavailable. Mock previews initialized both disposable
  databases. Physical PWA and deployed-data checks remain separate.

## Today overview layout (local, 2026-11-07)

- Mocked Edge verified 320–2560px, including the 1400px overview breakpoint,
  check-in action proximity, keyboard focus restoration, the mobile Log Workout
  route, and current Pattern stress before the full-width Fatigue Trend.
  Real Chart.js range, theme and missing-day checks passed. Reviewed the
  390px missing and 2560px populated overview captures.
- Dashboard UI assertions preserve separate pattern signals, exact soreness
  labels, continuous fills, and unknown observations. Host Python ran 113
  tests, Rackbook ran 495 with one inherited expected failure, and all 31
  JavaScript checks passed. The mocked daily check-in and Coach flow passed.
- The Impeccable detector engine and Docker Desktop Linux daemon were
  unavailable. Physical PWA and deployed-data checks remain separate.

The follow-up score display passed the dashboard UI and mocked Edge checks.
The numeric fixture renders `6.0 / 20`, and the unavailable-score assertion
expects a dash by itself. The mocked daily check-in and Coach flow passed.

## Mobile next set (local, 2026-11-07)

- Mocked Edge checked the 48px completion target at 320, 390 and 767px and
  the desktop table at the 768px breakpoint. Warm-ups completed before
  motivation without starting rest. The inline form kept its focus across a
  card refresh, then returned focus to the enabled completion control.
  Completing the set retained the same button position and DOM identity.
- The mocked workout and recovery saves, weekly and daily coaching, general
  Coach, and responsive dashboard checks passed. The separate 23-set logger
  layout fixture now uses the real motivation confirmation before attempting
  its ninth set, resolving the previously recorded fixture failure.
- Host Python ran 113 tests, Rackbook ran 495 with one inherited expected
  failure, and all 31 JavaScript checks passed. Docker build and startup
  remain unverified because the Linux daemon was unavailable. Physical iOS
  and deployed data remain operator checks.

## Mobile save recovery (local, 2026-11-07)

- Mocked Edge exercised normal save, an acknowledged upload with a failed
  local transaction, and a lost Hevy acknowledgement. At 320, 390 and 767px
  the recovery states hid the regular save button, kept the running rest
  timer visible, and showed the correct 48px primary action after reload.
- A failed status lookup kept the draft and offered a status check. After
  reconnection, verification linked the matching workout. Both local
  finalization and verification completed the original save with one mock
  workout and one plan advancement. The stale-plan and field-validation
  correction browser checks passed.
- Host Python ran 113 tests, Rackbook ran 495 with one inherited expected
  failure, and all 31 JavaScript checks passed. Docker Desktop’s Linux
  daemon was unavailable. Physical iOS and deployed data were outside
  the verification run.

## Combined UI review batch (local, 2026-11-07)

Retested the four UI changes together on main at `d13b521`. The dashboard
browser checks preserve the AI training recommendation inside Readiness
alongside the numeric summary. All 31 JavaScript checks, 115 host Python
tests, and the mocked dashboard, logger, Coach, workout save and recovery
flows passed. Rackbook retained its inherited expected failure. GitHub
Integration checks cover the container build and startup.

## Automatic microcycle review — local, 2026-11-08

The closing review of a finished microcycle now starts at the first confirmed pre-training
check-in after its last session, with or without a plan on that workout (the opening review
still follows at a planned day 1). One automatic attempt, never resent, never blocks logging;
the manual request remains. Evidence changes since the previous record (movement progress
status, saved-proposal outcomes, stress-index evidence) are also in new coach reports.

- Host/integration: 210 passed (includes the end review accepting the offered plan and the
  new progress and proposal-outcome evidence).
- Logger: 534 passed, 1 expected failure (as before). 15 new cases cover the trigger: first
  check-in only, unplanned workouts, 14-day window edges, unfinished or empty plans, the last
  day's own check-in, after-working-sets check-ins, reload stability, manual marks, archived
  plans, most recent of several, offset-aware times and no extra writes.
- Browser logic: 35 `.cjs` files passed, including `test_closing_review_ui.cjs` (order,
  no plan needed, once per page load, failure isolation, started and frozen drafts, reload).
- Mocked browser: `tools/check_weekly_coaching_browser.py` passed at 390px: opening once, no
  review when the last day was saved, one automatic closing review at the next planned
  check-in followed by that day's opening review (4 mocked AI calls in total), reload and the
  manual link reuse it, fatigue snapshot and programming unchanged.
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real
  data. The 14-day window and "first check-in only" rule are product choices to confirm in use.

## Skip day — local, 2026-11-08

A microcycle day can be skipped (finished for plan progress, recorded as skipped, never trained, no
Hevy call). It lets a microcycle finish so its closing review starts at the next check-in, and the coach
is told the day was not trained. Proposal-outcome timing is now reported in days.

- Logger: new `rackbook/tests/test_skip_day.py` (15 cases): skip and undo, notes, last-day finish and
  deactivation, conflicts (completed, skipped, unknown, archived), manual-completion actions never
  touching a skip, a skipped day not trainable until restored, only its own row written, upgrade of an
  older table, the routes (no Hevy client call), and the check-in rule (a skip finishes the microcycle,
  a draft started before the skip still gets the review, no relaxation for real workouts).
- Host: end review lists `skipped_sessions` and keeps manual-mark counts separate; proposal outcomes show
  `sessions_skipped` and `finished_with_skips`.
- Browser logic: `test_log_plan_selection.cjs` extended (cancel, note sent, undo, failure, all days
  resolved); all `.cjs` files run.
- Mocked browser: `tools/check_weekly_coaching_browser.py` covers skipping via the UI, no AI call from the
  skip alone, then the skipped microcycle's review followed by the next opening review (6 mocked calls in
  total).
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real data.

## Rolling stress windows and failure reasons — local, 2026-11-08

Pattern stress and workload in the coach evidence moved from Monday calendar weeks to rolling 7-day windows
ending on the report date, and a failed or interrupted AI turn now stores and shows why.

- Host: `tests/test_coaching_patterns.py` checks windows for a Monday, Thursday and Sunday report date
  (boundaries, contiguous, none partial, older than 63 days excluded), a Thursday and the previous Friday
  sharing one window, the typical range excluding the latest window, and the report's `workload_windows`
  (oldest window `partial`). `tests/test_coaching_stream.py` covers each provider-side reason and that
  two-parameter recorders are unchanged. `tests/test_daily_coaching.py` covers the exact format rule named,
  a provider error event through the real relay, an HTTP error before streaming, no reason on a complete
  turn, and the `coaching_turns` column added to an older table without losing rows.
- Browser logic: `tests/test_daily_coach_ui.cjs` shows a stored reason, renders it literally, and keeps the
  old message for a turn with none.
- Full runs: host 227 tests, logger 549 (1 expected failure, as before), all 35 `.cjs` files.
- Mocked browser: `tools/check_daily_coaching_browser.py` passes with the changed daily card script and
  page (it does not itself trigger a failure card; that is covered by the `.cjs` test).
- Not run: Docker build/startup, physical phone/tablet, deployed or real data, a live model.

## AI Coach in the main menu — local, 2026-11-08

AI Coach moved from the Tools group to Overview, directly after Dashboard, in the shared menu
(`rackbook/static/app-menu.js`) and the dashboard's hand-written sidebar. Logger top bars now show it
without opening More. Routes, the `#ai` tab and the Coach itself are unchanged. The menu script is
versioned (`?v=2`) on every logger page so a cached copy cannot keep the old menu.

- `tests/test_app_menu.cjs` (dashboard sidebar identical to the shared list) and all 35 `.cjs` files pass;
  host 227 and logger 549 (1 expected failure, as before) Python tests pass. `test_progress_ui.cjs` resolved
  script tags to files without dropping a `?v=` query, so it now strips it for the file lookup only.
- Mocked preview, checked in the browser pane at phone width: the dashboard drawer lists AI Coach second;
  a logger page's top bar shows it as the second visible link and it opens `/#ai`, which activates the AI tab.
  `tools/check_dashboard_layout_browser.py` and `tools/check_logger_layout_browser.py` pass.
- Not run: Docker build/startup, physical phone/tablet, deployed or real data.

## Week text in the builder — local, 2026-11-09

The Microcycle Builder's **Write week as text** reads a typed week (`Week N Day N`, `#movement`, sets
with RPE and callouts), previews it with every problem by line, and loads one week into the builder
or saves several as inactive drafts. Callouts are stored on planned sets and shown as labels in the
builder and on the Log page; weights are unchanged. Details: hevy-context.md, "Writing a week as text".

- Baseline before the change: host 244, logger 579 (1 expected failure), all 34 `.cjs` files passed.
- After: host 244 passed; logger 626 passed, 1 expected failure (as before). New: 31 reader cases
  (`test_week_text.py`: notation, callouts, exact matching, never guessing, line-numbered problems),
  16 route/model cases (`test_week_entry.py`: preview writes nothing, choices, all-or-none drafts,
  callouts kept through Save plan, an older plan with a completed day still editable). That last
  case fails without the `save_plan` comparison fix.
- Browser logic: all 35 `.cjs` files passed, including the new `test_week_text_ui.cjs` (`#` search
  window, inserting a movement, labels written back in the notation). `test_mesocycle_ui.cjs` now
  gives its Log-page sandbox the new helper script; its assertions are unchanged.
- Mocked browser (`tools.preview_app`, browser pane): `#` search listed and inserted the exact
  name; preview showed the `*` problem on line 5 and a choice for an unmatched name; after fixing,
  one week loaded unsaved, saved inactive with callouts and TM90 kept, and Day 1 on the Log page
  showed "Plan: 1x3@8 TS, 3x5@7 BO TM90" and "Plan: 5x4@6 DDP". At 375px the dialog fit with no
  sideways scroll, and two weeks saved as two inactive drafts with the active plan unchanged. The
  search list missed movements loaded after typing began; fixed and rechecked.
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real data.

## Square done tick on every set row — local, 2026-11-12

The full-width Mark set done bar under each phone set row is replaced by a 48px square tick at the end
of the set's own line, at every width. Phone rows hide the second-unit and stress columns, which remain
from 768px. The next unfinished working set gets an outlined row and a filled tick at every width; it
was previously highlighted only below 768px. The check-in reminder drops to its own line under the row.
Tapping, the rest timer, the check-in requirement and saving are unchanged.

- Mocked preview at 320, 375, 700, 767, 768 and 1024px: no sideways scroll. Each set takes one line, so
  a 4-set exercise is about half as tall and its plate loader fits on the first phone screen. Ticking
  set 3 turned it green, moved the outline to set 4, started rest, and the loader followed to set 4.
- `tools/check_training_browser.py` now asserts the 48×48 tick on the weight box's line, with the
  reminder below it (replacing the old full-width >200px assertion). It passes, with no browser errors.
  `tools/check_weekly_coaching_browser.py` passes.
- Baseline failure at the time: `tools/check_logger_layout_browser.py` stopped at the
  `#loggerLoader > .loader` count at 2560px, both on the untouched HEAD files and with this change.
  It passed in the later run below.
- Host 244 passed; logger 626 passed with 1 expected failure (as before); all 35 `.cjs` files passed.
- Not run: Docker build/startup, physical phone/tablet, deployed or real data.

## Tablet layout, plate strip, numbers line and swap — local, 2026-11-12

Approved follow-ups to the workout screen review. Tablets from 600px get the tablet layout (it was
768px). A plate strip sits above the rest timer, with a fixed-height plates line on the number pad.
e1RM/TM/LSe1RM/stress fold into one numbers line. "⋯" → Swap exercise is new. Details:
hevy-context.md, "Plate strip, numbers line and swap".

- Mocked preview and mocked Edge at 320, 375, 390, 599, 600, 700, 768, 1024 and 1280px: no sideways
  scroll, one line per set, strip shown below 1100px and hidden from 1100px. With touch, typing
  125 on the number pad showed "2×25 + 1×2.5 per side". The 5 key kept its exact position after typing
  and after Next moved to Reps. One page error (Session advice re-inserted relative to the moved tiles
  on a phone→tablet resize) was found and fixed.
- Swap, mocked: after ticking the top set, swapping to another movement kept the ticked set on Squat
  and moved three unticked sets with reps/RPE and blank weights. Weights were entered, every set
  ticked, and the mocked save completed. The session review listed Squat (1 done, 3 omitted) and the
  new movement separately. New `rackbook/tests/test_log_swap.cjs` covers replace-in-place, the split,
  all-ticked, same movement and save-recovery cases.
- Test harness changes: `test_log_collapse.cjs` and `test_log_keypad.cjs` sandboxes gained no-op
  `paintNumbers`/`matchMedia`/`paintPlates` stubs. Their assertions are unchanged.
  `check_training_browser.py` uses the 599/600px breakpoint and opens the folded numbers line on the
  phone before checking the weight-source tiles, which are otherwise hidden there.
- Passed: host 244; logger 626 with 1 expected failure (as before); all 39 `.cjs` files; mocked browser
  checks for training, recovery, weekly coaching, logger layout and dashboard layout.
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real data.

## Day check-in: motivation and pattern soreness — local, 2026-11-12

Pre-workout soreness moves from four exact-title exercise cards to one Squat/Press/Hinge panel in the
top check-in; motivation stays at the top on phones. Details: hevy-context.md, "Day check-in".

- Reproduced before the change: mocked Log-page run with the real title list showed the rating only on
  the four exact titles; `Squat (Barbell)`, `Pause Squat (Barbell)`, `Bench Press (Barbell)`,
  `Deadlift (Barbell)`, `Romanian Deadlift (Barbell)`, `Leg Press`, `Bicep Curl (Dumbbell)` got nothing.
  The rewritten `test_log_soreness.cjs` failed before the fix.
- After: host 244 passed; logger 626 passed, 1 expected failure (as before); all 38 `.cjs` files pass.
- Changed assertions, both stating the new agreed rule: `test_log_soreness.cjs` (per-card controls
  replaced by the day panel; "do not guess mappings" holds because the panel uses no exercise mapping)
  and `test_mesocycle_ui.cjs` (a rating for a pattern without its lift was dropped, now kept; added a
  check that a cleared pattern is never sent).
- Mocked browser: `tools/check_training_browser.py` (390px touch) now rates Squat and Hinge pain on a
  `Squat (Barbell)` day, uses Go to check-in, and checks the posted payload and stored
  `/training/workout-soreness/{id}`; passes. `tools/check_logger_layout_browser.py` passes. Browser
  pane at 768x1024 and 375x812: one check-in at top, no soreness on cards, no sideways scroll.
- Rebased onto the tablet layout/swap change (#104): `logger-layout.js` cache key is now v=5 and the
  browser check uses the 599px phone breakpoint. After the rebase: host 244 passed; logger 626 passed,
  1 expected failure (as before); all 36 `.cjs` run by the release list passed. Mocked browser:
  logger layout, weekly coaching and recovery pass. Two checks changed to fit the new check-in, with no
  behavior assertion removed: weekly coaching expects the new reminder wording, and recovery confirms
  the phone check-in is already open rather than tapping its header (that tap now closes it).
- Baseline failure: `tools/check_training_browser.py` fails at the stored motivation-row assertion
  both on unchanged main (340670c) and on this branch, so it is not caused by this change.
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real data.

## Log page redesign: one exercise at a time — local, 2026-11-13

Issue #110 on `feat/logger-redesign`; details in hevy-context.md, "Log page redesign".

- Passed: host 244; logger 626 with 1 expected failure (as before); all 37 release-list `.cjs`, including
  the new `rackbook/tests/test_log_redesign.cjs` (exercise advance, superset hand-off and rest, no-bar
  plate plans, Target text, plate-free titles).
- Mocked browser, all passing: training, training recovery, logger layout, dashboard layout, weekly,
  daily and AI coaching, plan proposal. `check_training_browser.py` passes on a fresh preview server; a
  rerun on the same server fails at its first step because the mock plan's day is already complete.
- Browser checks changed to the new screens, with no behavior assertion removed:
  `check_training_browser.py` reaches warm-ups, session advice, the RPE target and the weight-source tiles
  through the Warm-up, Info and Targets buttons, checks the Finish sheet's exercise line and See more
  table, and checks the long session review is hidden (its saved content is still asserted through the
  API). `check_training_recovery_browser.py` expects the header countdown (`#restPill`) to stay visible in
  recovery instead of the bottom rest block. `check_logger_layout_browser.py` keeps the six-card, 80px
  weight-column assertions at 1900px and up; below that it asserts the strip lists six exercises and one
  card is shown (at most 880px wide from 1100px), and waits for the side loader to return after resizing.
- Headless Edge screenshots against the mocked preview at 800×1280 and 390×844 (touch): strip, button
  row, Target column, Reps @ RPE, number pad RPE row, Info, Targets and Plates sheets, header countdown,
  plate strip with pounds and the Finish sheet with See more. No page errors.
- Found and fixed while checking: the RPE picker opened under the Targets sheet; a tap on a low weight box
  could open and immediately close the number pad (now ignored for a tap that started on the box).
- Not run: Docker build/startup (daemon not running), physical phone/tablet, deployed or real data.

## Gym fixes on the Log page — local, 2026-11-14

Details in hevy-context.md, "Gym fixes on the Log page".

- Passed: host 248; logger 626 with 1 expected failure (as before); every `tests/*.cjs` and
  `rackbook/tests/*.cjs`. `test_log_redesign.cjs` adds strip-card initials and look-alike label checks.
- Assertions changed to the new wording or layout, none removed: `test_log_keypad.cjs` key order (Clear
  and Next swapped); `test_mesocycles.py` checks the page heading `Plans`.
- Mocked browser, all passing: logger layout, training recovery (the countdown stays visible, now in the
  bottom bar), dashboard layout, plan proposal, and training on a fresh preview server.
- Mocked preview, measured at 375×812: bottom bar 133px; rest countdown 104×56 in the bar and counting;
  kg/lb 44×44; set-type 40×44; row buttons 44px tall; no sideways scroll. At 1000×760 the bar is one
  77px row. Dashboard choice Dark with the system light, and Light with the system dark, both applied on
  Log and Progress; Auto followed the system.
- Check-in order: `test_log_soreness.cjs` and `check_training_browser.py` assert soreness comes before
  Confirm check-in (both pass; the browser check on a fresh preview). In the phone preview, answering
  Squat mild and Hinge none, then motivation and Confirm, folded the box to "Check-in ✓ · Willing · Squat
  mild · Hinge none".
  Found on the owner's phone: reopening a confirmed check-in and tapping "Check-in confirmed" left it
  open. Fixed; `check_training_browser.py` now reopens the check-in, taps the button and expects it folded.
- Not run: the number pad by touch in the preview (the mouse uses the system keyboard path; the keypad
  is covered by `test_log_keypad.cjs` and the training browser check), Docker build/startup (daemon not
  running), physical phone/tablet, deployed or real data.

## Gym-night fixes on the Log page — local, 2026-11-14

Details in hevy-context.md, "Gym-night fixes on the Log page".

- Passed: host 248; logger 626 with 1 expected failure (as before); every `tests/*.cjs` and
  `rackbook/tests/*.cjs`.
- Assertions changed to the requested behavior, none removed: `test_log_collapse.cjs` now expects a
  blank, `unrated` actual RPE after ticking; `test_log_redesign.cjs` uses 0.1 kg for "cannot be loaded"
  (1 kg now loads as 2×0.5) and adds pull-up (1.75 kg) and 0.5 + 0.25 kg barbell checks;
  `check_logger_layout_browser.py` expects a blank actual RPE; `check_training_recovery_browser.py`
  enters actual RPEs before ticking (its TS set needs one to save).
- Mocked browser passing: logger layout, training recovery.
- Baseline failure, also on unchanged main with a fresh preview server: `check_training_browser.py`
  times out tapping "Mark set done" after the Targets sheet (line 149).
- Mocked preview at 375×812: ticking the last Squat set moved to Bench (it stayed on Squat before the
  fix); the rest sheet stayed open through two +15 taps with a live title; a tap on Finish workout right
  after Skip was ignored; ticking two of four warm-ups then Warm-up rebuilt only the remaining two; a
  3 s rest booked the beep, re-booked after ±15 and ended cleanly with no page errors.
- Phone-photo fixes: `test_log_keypad.cjs` fake input gains a `classList` stub and two checks (the number
  is marked for replacement; no text selection); replacement typing (105 → 12.5, 5 → 8) passes unchanged.
  Preview at 375×812: no visible or hidden input under 16px; the reps box ring covers reps and RPE; typing
  5 replaced 2; the unit buttons fit at 52px with no overflow; one clean "Rest over" box with and without
  a plate strip.
- Mockup changes (approved 2026-11-15): `test_log_redesign.cjs` adds progression-chip checks (DDP, Myo,
  BO + TM90 with TS left out, DS + AMRAP, none) and clock checks (0:00, 47:12, 1:05:09, ticks every second).
  All suites above re-run and passing; logger layout and training recovery browser checks passing.
  Preview at 375×812: clock "47:12" beside the title; rest box "Next rest 3:00"; its sheet offered Start,
  "Squat (Barbell) rest 3:00 ▾" and "Default rest 3:00 ▾"; choosing 2:30 there saved Squat's rest and
  the box read 2:30; in a running rest, Keep stayed hidden until +15 twice, then "Keep 3:00 for Squat
  (Barbell)" saved 180 s and read "kept ✓" with the sheet still open; with a second exercise at 1:30,
  selecting it showed "Next rest 1:30" and going back showed 3:00; the chip row started "DDP", then
  "BO · TM90", and the DDP chip opened the plan line with its meaning.
- Not run: Docker build/startup (daemon not running), physical iPhone (sound with silent switch and with
  music, lock screen, page zoom and the rest box), deployed or real data.

## Tap guard after a sheet closes — local, 2026-11-15

- `rackbook/tests/test_log_ghost_taps.cjs`: taps inside the closed sheet's area are ignored for 0.45 s; a ✕
  above it, scripted clicks, and taps after 0.45 s work; opening a sheet clears the guard.
- `tools/check_training_browser.py` updated for the intended d07b3e9 change: a ticked set's blank actual RPE
  shows "Choose RPEact" and is saved as `unrated` (not `copied_target`). A 0.5 s pause before ticking a set
  where the RPE sheet just closed matches the guard.
- With those, the check passes end to end, except one assertion skipped in a scratch copy: after about
  7–8 pm Eastern the AI evidence window (local "today") misses the check-in because the workout start is in
  UTC (the known evening-date issue, not from this change; the line itself is unchanged).
- Every .cjs, rackbook Python tests (1 expected failure, baseline), check_logger_layout_browser and
  check_training_recovery_browser passed. Not checked on a phone.

## Data-safety fixes — local, 2026-11-15

Automated, mocked Hevy client and temporary SQLite only; no real account or database.

- `tests/test_full_sync_preserves_entries.py`: Full Sync keeps typed-in sRPE, confirmed modality/duration and
  verified marks; a Full Sync that fails on page 2 keeps the saved copy through a second failure, and the next
  Sync Now restores everything. Both tests fail on the previous code.
- `rackbook/tests/test_log_draft_safety.cjs`: refused storage warns once and clears on recovery; another-tab
  change warns; Remove last set confirms first and mentions a ticked set.
- `rackbook/tests/test_config_paths.py`: unset and mismatched `HEVY_FATIGUE_DB_PATH` are reported.
- Results: host 250 OK; rackbook 629 OK (1 expected failure, existing baseline); every .cjs OK;
  check_logger_layout_browser and check_training_recovery_browser passed.
- **Baseline failure, not from this change:** `tools/check_training_browser.py` times out on unchanged main
  (d07b3e9) and with these changes alike: a Targets panel's scrim stays over the first working set's tick.
- Not run: Docker build. Not checked on a phone: the storage warning (private-window Safari) and the confirm.

## One local training day — local, 2026-11-16

Details in hevy-context.md, "One local training day".

- Passed: host 250 (249 + the new importer test); logger 633 with 1 expected failure (as before); every
  `tests/*.cjs` and `rackbook/tests/*.cjs` (37).
- New tests for an 11:35 pm Eastern workout (`2026-11-16T04:35:00Z`): AI evidence includes its
  motivation check-in and dates the session the 15th, and the previous day's report (the daily same-day
  cutoff) excludes it; Progress plots it on the 15th; the session-advice follow-up sees no check-in for
  the 16th at 11:35 pm but does at 12:35 am; the importer dates the Hevy copy the 15th; the helper covers
  summer time, naive UTC, plain dates, blanks, `TZ=UTC` and an unrecognized `TZ`. The coaching, Progress
  and advice tests fail on the previous code; the importer test guards behavior that was already right
  with `TZ` set.
- Changed without removing an assertion: `test_session_advice.py` now fixes the clock through
  `session_advice.local_today` instead of replacing `date`.
- `check_training_browser.py` still stops at its known baseline failure (line 149, "Mark set done" after
  the Targets sheet, blocked by the panel overlay), on this branch and on unchanged main (d07b3e9) with a
  fresh preview server, so it does not reach the motivation-evidence assertion. That step was checked
  instead through the same API on fresh mocked previews: a workout with a motivation check-in saved at
  05:00 UTC on the 16th appeared in new AI evidence both with the server's own zone (Eastern, 12:00 am)
  and with the server at `TZ=America/Los_Angeles` (9 pm on the 15th, evidence window ending the 15th),
  which is the late-evening case that failed before.
- Not run: Docker build/startup (daemon not running), physical phone, deployed or real data.

## Log page bug fixes (local, 2026-11-16)

- `rackbook/tests/test_log_open_bugs.cjs`: picker re-download once per opening on a missed search,
  Refresh from Hevy button (waits while a check runs, works repeatedly),
  sheet lifted above a 364px keyboard and following its height, dropped on blur/close, set rows still
  page-scrolled, key message wording.
- `rackbook/tests/test_phone_fit.cjs`: `viewport-fit=cover` on all 11 pages, 16px boxes, messages above
  the bar (fade, sticky, ✕, a fading old message never removes a newer one), no Finish scroll-to-top.
- `test_phone_fit.cjs` also checks the four editor openers call `showEditor` (and nothing else does);
  `test_mesocycle_ui.cjs` stubs `showEditor` like `renderEditor`. Mocked Plans page at 375x812: after
  Edit plan the editor is at the top of the screen (it started at 796px of 812 before).
- `rackbook/tests/test_log_keypad.cjs`: its fake fields gained `closest()` (real elements have it), and
  `test_log_draft_safety.cjs` reads the shown message through `shownMessage()`; no assertion changed.
- Host 252 OK, rackbook 636 OK (1 expected failure), every `.cjs` OK, `check_logger_layout_browser`,
  `check_training_recovery_browser` and `check_training_browser` passed. Mocked preview at 375x812: a
  Finish error showed above the bar without moving the page, ✕ dismissed it, a missed picker search
  checked Hevy once and Refresh from Hevy checked again.
- Not run: Docker build/startup, physical phone. The keyboard lift needs an iPhone check: automation
  can't open a real phone keyboard. Also check the swipe-strip spacing and landscape on the iPhone.

## Log page day preview (local, 2026-11-17)

- New rackbook/tests/test_log_day_preview.cjs: Preview day / Hide preview button (starts closed,
  aria-expanded), one row per movement, week-text shorthand, notes,
  "No sets yet", nothing tappable, placed under the Workout day picker.
- Mocked preview at 375x812: the start card shows Preview day between the Workout day picker and
  Load selected workout; tapping it opens the day's movement and sets and the button reads Hide preview.
- All tests/*.cjs and rackbook/tests/*.cjs, check_logger_layout_browser and check_training_recovery_browser pass.
- Not run: Docker build/startup, or a real phone.

## Workout stabilization and custom exercises (local, 2026-11-20)

Automated evidence (no real account or real database):

- Host: `python -X utf8 -m unittest discover -s tests` — 252 passed.
- Logger: `python -X utf8 -m unittest discover -s rackbook/tests -t .` — 648 tests,
  OK with one pre-existing expected failure (legacy BBB percentage prescription).
- All 46 JavaScript files under tests/ and rackbook/tests/ passed, including the
  required recommendation, transfer and save-recovery checks. New
  test_log_stabilization.cjs covers canonical kg, whole-pound display, unchanged
  physical equipment, real shortages and the low-pin-bench source investigation.
- New test_exercise_creation.py covers persistent sending before remote I/O,
  concurrent requests, idempotence, uncertain no-repost, full-match reconciliation,
  ambiguity/pre-existing-ID exclusion, remote-ID-first local recovery, independent
  duplicate history/preferences, validation, write/preview blocking at service and
  client, route responses, catalog availability and static no-cache headers.
- test_exercise_state.py additionally verifies exact historical kg and that a newer
  unrated session keeps its own date while e1RM comes from an older rated session.
- check_logger_layout_browser.py passed (390–2560 px, loader ownership, notes,
  reordering, reload, weights, draft identity, timer, no browser errors).
- check_training_recovery_browser.py passed (stale-plan/model-validation correction,
  recovery, unfinished-editor transfer, exactly-once completion).
- check_training_browser.py passed against a self-owned tools.preview_app: complete
  mocked workout save, motivation/soreness, Rx/actual RPE, next plan day, worker
  scope, shared credentials routing, no unexpected browser errors.
- New check_stabilization_browser.py passed: inline dated history and unmatched
  sets; warm-up focus; kg/lb labels with unchanged canonical weight; navigation
  close; rapid timer adjustments; failed Keep then successful retry; preview
  creation blocking; duplicate prefill; uncertain creation across reload followed
  by read-only reconciliation (one POST); actual Plans picker creation and catalog
  refresh without automatic plan modification.
- Screenshots inspected under artifacts/stabilization/: phone-history.png,
  phone-plates.png, phone-create.png and desktop-history.png.
- `git diff --check` passed. No behavioral assertions were weakened: the existing
  picker test accounts explicitly for its two new actions while retaining refresh
  and empty-state checks.

Environment/baseline distinctions:
- Sandboxed TestClient/preview startup hung; those processes were stopped and the
  same disposable tests passed outside that restriction. This was not classified
  as an application test failure. A preview invocation without Python UTF-8 failed
  on the host's existing emoji startup message; rerun with -X utf8 passed.
- Docker engine is unavailable (dockerDesktopLinuxEngine named pipe missing).
  Docker build/container startup remain unverified; application startup was checked
  through the isolated preview and TestClient. No existing container was touched.

Not automated / not claimed fixed:
- Physical iPhone taps, keyboard, music coexistence, silent switch, screen locking,
  and deployed asset/data checks. The owner suspects Wi-Fi for Home Screen failure.
- Original 250 lb low-pin-bench instance: an actual 240 lb e1RM + doubles @8 does
  not produce that recommendation in the fixture. Existing TS/TM precedence and
  fixed/manual inputs are preserved, not guessed away.
- Music playback mode remains unchanged; lock-screen push notifications are not
  implemented. Real-account custom-exercise creation was deliberately not tested.
- GitHub issues were read and reconciled in training-integration.md; no issue
  comments, closures, commits, pushes, deployment or production changes occurred.


## Owner acceptance and UI follow-up (2026-11-22)

PRs [#155](https://github.com/bross84/hevy-fatigue/pull/155) and
[#156](https://github.com/bross84/hevy-fatigue/pull/156) are merged. Their Python,
JavaScript, container/startup and CodeQL checks passed. The image for merge
3d885ee was [published successfully](https://github.com/bross84/hevy-fatigue/actions/runs/44843135025).
Brian confirms the server is up to date. This supersedes the earlier local-only
release status; no deployment was performed in this follow-up.

Owner-reported phone acceptance: the silent countdown leaves music alone; rapid
adjustments do not zoom; history displays (usable, but presentation could improve);
the visual loader works; menu closing works; rest settings persisted. This is
physical-use evidence, distinct from mocked browser coverage. It does not certify
VoiceOver, screen locking, every equipment combination or a real Hevy creation.

Local follow-up, awaiting review/release and phone testing: Start from now searches
exercise names with tappable matches and no-match feedback
in the shared Log/Plans editor. Template loading locks selection to avoid races;
unconfirmed search text cannot be submitted. Creation identity, recovery and
independent history rules are unchanged. The timer reserves the Keep row so its
appearance and saving/retry labels do not move the adjustment buttons.

Still open: phone acceptance of these two UI changes; real-account create/duplicate
and independent history; original low-pin-bench source evidence; warm-up/next-set
workflow; physical kg/lb/custom-bar/chains/no-bar checks; deployed asset revalidation;
VoiceOver/progression-sheet details in #130. Lock-screen alerts remain unimplemented.
Home Screen failure is suspected Wi-Fi; investigate only if it recurs on a healthy
connection. Do not interpret history acceptance as approval of every #110 redesign
item. Broader #109/#110 tickets remain open.

Local follow-up validation (2026-11-22; mocked services and disposable databases):
- Host: 252 tests passed. Logger: 648 tests passed with the same one expected failure.
- All 47 JavaScript test files passed.
- check_stabilization_browser.py passed: search/no matches/case-insensitive result
  selection, duplicate prefill, recovery with one POST, and identical timer-button
  bounding boxes before/after Keep appears. Phone/desktop search screenshots inspected.
- check_logger_layout_browser.py, check_training_recovery_browser.py and
  check_training_browser.py all passed; no browser errors.
- Local Docker engine is still unavailable (missing dockerDesktopLinuxEngine pipe),
  so new changes have not had a local container build. Hosted container success above
  applies to merged #155/#156, not to this uncommitted follow-up.
- Tracker updates: #109/#110/#130/#149 comments and new acceptance checklist
  [#157](https://github.com/bross84/hevy-fatigue/issues/157); all remain open for testing.
- No real account test, commit, push or deployment was performed for this follow-up.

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

Validation: host 252 passed; logger 648 passed with one existing expected failure;
all 47 JavaScript files passed. Stabilization (including native emulated touch),
layout, save recovery and full mocked workout browser checks passed. Local Docker
build/startup remains blocked by the unavailable dockerDesktopLinuxEngine pipe;
mocked application startup passed. Physical phone testing remains outstanding.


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

Sticky-navigation validation: all 47 JavaScript checks passed, including a new
focused-field clearance assertion; mocked layout, stabilization, save recovery
and full workout checks passed with no browser errors. Host 252 tests passed.
Local Docker build/startup remains unavailable (missing Docker engine pipe).
Logger validation: 648 tests passed with one existing expected failure.

Delivery update: owner authorized commit, push and PR for the swipe and sticky
selector fixes on `codex/swipe-sticky-exercises`. The local-only statements above
describe validation before publication. Server deployment and phone acceptance
remain pending. No strength-reference policy change is included.


## Concise coaching review verification — 2026-11-23

Local only; no commit, push, production database access or deployment.

- Host unittest suite: 252 passed.
- Logger unittest suite: 648 tests, OK with one existing expected failure.
- Required three host JavaScript checks and every rackbook/tests/*.cjs: passed.
- New tools/check_review_copy_browser.py: mocked phone (390px) and desktop
  (1280px) review/error states passed; no repeat button, correct Coach/builder
  destinations, no logger POST, and no horizontal overflow. Screenshots inspected
  under artifacts/review-copy. Fixture prose checks display only, not model quality.
- Existing tools/check_weekly_coaching_browser.py: blocked before weekly review at
  its first save, because #confirmSave stays hidden. The unchanged HEAD script
  reproduces the same failure (artifacts/review-browser-baseline.log); assertions
  were not weakened. Its weekly expectations were updated for the removed action.
- Sandboxed Python/preview attempts stalled; suites and focused browser checks
  ran with approved sandbox escalation. Deprecation warnings remain.
- Docker build/startup blocked: Docker Desktop Linux engine pipe unavailable.
  No container startup occurred. Complete this gate before release.
- Real-provider adherence to the requested 200-word format, actual weekly data,
  and physical-phone acceptance remain unverified. Existing replies are retained;
  the weekly context-size guard is unchanged.


Dashboard-notice follow-up: required host JavaScript checks and all logger .cjs
checks passed again. Extended check_review_copy_browser.py passed saved-ready,
not-yet-generated, interrupted and absent-call states with mocked GETs, phone and
desktop screenshots and overflow checks. Python logic is unchanged since the
252/648-test pass above. Docker remains unavailable as recorded above. Physical
phone/provider acceptance and deployment remain pending; no commit or push.


## Completed-week context budget fix — 2026-11-23, local

- Synthetic three-session, six-movement, four-set fixture with captured RPE charts:
  raw weekly context 184,334 characters (old threshold approximately 79,000);
  final complete frozen report including history 74,629 characters. The actual
  mocked provider request fits the existing total-message limit.
- Lossless round-trip checks preserve charts, plan/prescription differences,
  every set occurrence/order, precise weights, warm-ups, RPE 3.5, null ratings,
  long Unicode notes, marker-shaped user data and repeated movement IDs/titles.
- Route regression reaches one completed provider turn; stale-sequence resend is
  refused, frozen evidence is reused, logger bytes stay unchanged. Missing review
  keeps actual sets and null prescription/review. Oversized live state saves no
  conversation; a subsequent normal preparation succeeds.
- Historical trimming regression preserves the complete week's normalized sets
  and linked check-in, while full-data progress/stress/workload summaries match.
  Exact total-request boundary passes and one extra character fails.
- Full host suite: 258 tests passed before the last added edge cases. Final
  coaching-specific suite: 148 tests passed, including the additional cases; see
  compact-final-tests.log.
  Full logger suite: 648 tests, OK with one existing expected failure. Required
  host JS checks and every rackbook/tests/*.cjs passed.
- tools/check_weekly_compact_browser.py: real local preparation and saved review,
  mocked provider, dashboard entry -> AI review -> logger -> dashboard ready ->
  saved discussion; exactly one provider call, three completed workouts, zero
  plan changes. Phone/desktop captures under artifacts/weekly-compact.
- The preview deliberately omits its unrelated daily check-in so daily AI calls
  cannot contaminate the weekly request count. No real Hevy/provider/database used.
- Existing broader weekly browser save-dialog baseline failure remains as recorded
  above. Docker build attempted again but Linux engine pipe is unavailable, so
  Docker build/startup remains blocked. No production or physical-device checks.
- No commit, push or deployment. Actual KBR1.2/model comprehension is release
  acceptance, not claimed by mocked-provider testing.


Delivery update (2026-11-23): Brian authorized commit, push and a PR for the
concise reviews, dashboard notice and compact weekly evidence on
`codex/weekly-review-context`. Earlier local-only notes describe pre-publication
validation. Deployment, Docker verification and actual KBR1.2 acceptance remain
pending. The unrelated low-pin-bench investigation is excluded from this PR.


## Low-pin-bench investigation (2026-11-22)

The earlier stabilization test had a false-positive assertion: CSV RPE keys were
strings such as `8.0`, whereas the lookup requested `8`. Missing lookup returned
null, and null multiplied by the conversion factor compared as zero. Corrected
the fixture to normalize numeric keys, load the production lookup/rounding code,
and require a finite positive recommendation with exact expected results.

With the bundled table, a 240 lb basis and normal 5 lb increments gives 215 lb for
2 @8 and 230 lb for 2 @10; 2 @8 with 2.5 kg increments gives 97.5 kg. These are
controlled cases, not a reconstruction of the owner's unknown target RPE.
A saved 275 lb TS gives 250 lb for 2 @8 even if the history reference is 240 lb.
Alternatively, an earlier completed 235 lb x2 @6 drives the next 2 @8 to 250 lb
through movement-specific LSe1RM. Fixed plan weights are marked manual and are
not recalculated. These possibilities are reproduced, not established causes.

The first-set auto path uses this exercise template ID's saved TS or last-session
reference (TM applies its configured percentage); later sets can use their own
movement's last eligible completed set. Saved session review may retain original
plan weights, suggestion, manual flag and basis, but not the entire TS/reference
snapshot. Need the original workout/date, target RPE, whether any working set had
already been completed, and where the roughly 240 lb figure was shown. No real
account/database was accessed; no recommendation formula changed. All JavaScript
checks pass after the regression correction. No commit, push or deployment.


## Strength-reference recency verification (2026-11-24)

- New fixed-clock Python cases cover exact 90-day inclusion, older exclusion,
  missing recent RPE, invalid/missing/future dates, preserved previous sets and
  unchanged analytical history without a cutoff.
- New JS cases cover stale TS confirmation, same-workout reload, new workout UUID,
  changed TS, TM, manual/completed preservation and subsequent actual-RPE LS use.
  Existing calculation fixtures now explicitly date their eligible references.
- Full host suite: 260 passed (artifacts/recency-host-tests.log). Full logger suite:
  652 passed with one existing expected failure (artifacts/recency-logger-tests.log).
- All 42 rackbook/tests/*.cjs and the three required host JavaScript checks passed.
- tools/check_reference_recency_browser.py passed at 390 and 1280 px: visible
  confirmation, blank stale automatic load, explicit TS use, actual page reload,
  changed-reference invalidation, manual-entry notice and no horizontal overflow.
  Screenshots inspected under artifacts/reference-recency. Existing mocked
  stabilization browser suite also passed with no page errors.
- Sandboxed Python tests stalled, consistent with the previously documented
  environment issue; stopped and reran successfully with approved escalation.
  The new focused pure tests also passed inside the sandbox.
- Docker Desktop Linux engine unavailable; build/startup cannot be verified here.
  No real Hevy account/database or physical device used. Phone deployment
  acceptance, Docker validation and issue closure remain pending.
- No commit, push or deployment. Pre-existing investigation/documentation edits
  were retained, including the low-pin-bench fixture trace.


Delivery update (2026-11-24): Brian authorized commit, push and a PR for
`codex/strength-reference-recency`. Earlier local-only statements describe
pre-publication validation. Deployment and physical acceptance remain pending.

PR isolation validation: rebased this feature onto main, excluding unmerged
coaching PR #165. Host suite: 252 passed; logger suite: 652 tests passed with
one existing expected failure. All 42 logger JS files and three required host
JS checks passed. The focused phone/desktop browser check passed again, including
actual reload. Logs: artifacts/recency-pr-{host,logger,browser}.log. Earlier
260-host-test results included the separate coaching work. Docker remains blocked.


## PR #165 merge-conflict resolution (2026-11-24)

Merged main after #166 into codex/weekly-review-context. Conflicts were only
append-only sections in four documentation files; retained both coaching and
strength-reference notes. Application and test files match the combined tree
previously validated in commit 260a785 (260 host / 652 logger tests, one expected
failure); no application conflict or new behavior change. All 42 logger JS files
and the three required host JS checks passed again. Both mocked browser checks
passed: weekly compact review (one provider call, zero plan changes) and phone/
desktop stale TS confirmation including reload. Logs: artifacts/merge165-*.log.
Docker and physical-device limitations remain unchanged. No deployment.


## Unified look verification (2026-11-25, local; #167, #169)

- Host suite 260 passed; logger suite 658 passed (one existing expected
  failure). All 48 tests/*.cjs and rackbook/tests/*.cjs passed after updates:
  test_log_open_bugs.cjs checks the New/Copy row; test_phone_fit.cjs checks the
  16px dropdown rule in theme.css and that Stress/Trial link it.
- All 12 mocked browser checks passed. check_stabilization_browser checks the
  phone summary line, no per-set lines and the new button names.
  check_dashboard_layout_browser waits for the Log menu links (built by script
  after the stylesheets load) instead of counting at once; it still requires
  each link once. check_training_browser needs the mocked preview already
  running on port 18127 (it does not start its own server).
- #169: check_weekly_coaching_browser failed identically on untouched
  origin/main. Three stale steps in the check, no app change: (1) the TS set
  needs a performed RPE, since a blank one saves as unrated and blocks the save
  (#127), so the check now enters RPE 8; (2) it waits 500 ms after that sheet
  closes, because taps there are ignored for 450 ms; (3) the error-path fakes
  use context routes, because the training service worker's requests bypass
  page routes, and the leftover workout draft is cleared so the Log start
  screen (where the call card lives) shows. Passed on repeated runs.
- Removed colour settings the shared theme overrides from the older page
  blocks (Log, Recent, RPE Charts, Stress, Trial) and from the dashboard's
  original slate block; page-only colours (danger, warn, chart series) stay.
- Mocked preview at 375 px (dark and light) and 1280 px (light): dashboard,
  Log, Plans picker, exercise window and Docs; computed colours confirmed
  navy; selected buttons readable in both themes. The only failed requests
  across all pages were the expected empty-data 404s (no check-in today; no
  squat progress data).
- Docker: `docker build -t hevy-fatigue:unified-look-local .` passed. An
  isolated `--network none --read-only` run with temporary /tmp, /data and
  /training-data served /, Docs, Diagnostics, Log, Plans, Progress, theme.css,
  logger-layout.css v15, exercise-create.js v3 and sw.js with 200s, started
  again after a restart, and logged no errors. Container and image removed.
- No real Hevy account, real database or physical device used. No commit,
  push or deployment.

## Shared page menu (2026-11-26, local; #128)

- Host suite: 260 tests OK. Logger suite: 658 OK (1 expected failure). All 48 JS
  test files pass; `tests/test_app_menu.cjs` now requires the shell menu on the
  six training pages, Docs and Diagnostics, and Log's sidebar variant.
- All 12 browser checks pass. `check_training_browser` now opens the phone Menu
  (current page marked, ✕ closes it and returns focus to Menu) before following
  Settings. At 1280px it confirms that Recent, Plans, Progress, Stress, RPE Charts,
  Trial, Docs and Diagnostics show the left menu with Menu hidden, content
  starting right of it, and no sideways scroll. It needs a freshly started mocked
  preview on port 18127: a second run against the same preview fails at the
  first-workout title because the first run already logged that workout.
- Mocked preview at 375px (dark and light) and 1366px: menu opens, closes with ✕
  and Escape, makes the page behind it inert, and every header matches. Two
  existing sideways overflows were fixed: the Diagnostics input tables (20px) and
  the Docs reference tables (10px).
- Docker: `docker build -t hevy-fatigue:shared-menu-local .` passed. An isolated
  `--network none --read-only` run with temporary /tmp, /data and /training-data
  returned 200 for /, Docs, Diagnostics, all seven training pages, app-menu.js v3
  (with the new menu code), theme.css v2 and sw.js. After a restart it was
  answering again, and it logged no errors. Container and image removed.
- No real Hevy account, real database or physical device used. Not committed,
  pushed or deployed.

## Trial switch in Settings (2026-11-26, local; #132)

- Host suite: 260 OK. Logger suite: 658 OK (1 expected failure). All 48 JS test files pass.
  - `rackbook/tests/test_trial_settings.cjs` now drives the Settings card script. It covers load
    failure, a single write per tap, save failure and history. It also checks that the card is on
    the Settings tab, that nothing links to `/training/legacy`, and that `rackbook/index.html` is gone.
  - `test_front_door` and the combined-startup test check the no-cache 307 from
    `/training/legacy` to `/#settings`.
  - `test_phone_fit` drops the deleted page.
- All 12 browser checks pass. `check_training_browser` now confirms the Settings trial card loads
  (enabled, "Off · optional", results link) and that `/training/legacy` opens Settings.
- Mocked preview at 1366px and 375px. Turning the trial on updated the stored setting to
  `enabled: true`, the button changed to "Turn off trial", the history showed, and nothing
  scrolled sideways on a phone.
- Docker: the image built. An isolated `--network none --read-only` run returned 200 for /
  (with the trial card), Log, Trial, `/training/fatigue-trial/settings` and sw.js, and 307 from
  `/training/legacy` to `/#settings`. It answered after a restart and logged no errors. The
  container and image were removed.
- No real Hevy account, real database or physical device used.

## TS trend tracker v4 release evidence (2026-11-26, pending)

- Python: 260 host tests and 659 rackbook tests passed (1 expected failure, as before). Every
  listed and rackbook `.cjs` check passed.
- New/changed unit tests: changed TS reps or RPE still count (12 of 12); a 1@7/1@8/3@7/2@8.5
  wave counts all twelve and a 5% drop with soreness 2 still gives `declining`/`reduce_set`.
  Route test expects `ts-trends-v4`.
- Mocked preview seeded with twelve wave top sets: the Stress page shows 12 / 12 and one
  connected TS e1RM line; the status stays collecting because the mock has no BW/soreness.
- Docker: the image built and started; `/training/health` returned ok and `/training/stress`
  returned 200. Container and image removed.
- No real Hevy account or real database used. Read-only checks of the live app (squat history,
  RPE fit, check-in history) informed the change; nothing was written except Brian's requested
  trial switch-off in Settings.

## Text week entry removal release evidence (2026-11-28, pending)

- Removed (#205): the builder's Write week as text dialog and `#` search, `POST /training/api/week-text/preview`
  and `/drafts`, `week_text.py`, `week_entry.py`, `week-text.js`, the callout fields on planned sets and movements,
  the builder's Callouts line and the Log page's progression chip. Top-set marking and Preview day are kept.
- Python: 323 host tests and 542 rackbook tests passed. Every rackbook and host `.cjs` check passed.
- Tests removed with the feature: `test_week_text.py`, `test_week_entry.py`, `test_week_text_ui.cjs`, and the
  progression-chip and week-text assertions in `test_log_redesign.cjs`, `test_log_swap.cjs`, `test_mesocycle_ui.cjs`
  and `test_phone_fit.cjs`. `test_log_day_preview.cjs` now expects `1x3@8 TS, 2x5@7`.
- New: a plan whose completed day was saved with the old callout fields still lets other days be edited, and a
  real change to the completed day is still refused (`test_mesocycles.py`).
- Docker: the image built. A disposable `--network none --read-only` container with temporary volumes returned 200
  for `/`, `/training/log`, `/training/microcycles` and `/training/health`; the removed week-text route returned 404;
  the log held no errors. The container and image were removed.
- Not run: the mocked browser preview (the built-in browser would not open localhost) and physical-device checks
  (see the removal note in `docs/training-cutover.md`). No real Hevy account or real database used.

## Builder movement replacement release evidence (2026-11-28, local, #204)

- Python in isolated Docker containers with disposable databases: 323 host and
  542 Rackbook tests passed. All 47 host and Rackbook JavaScript checks passed.
- `python -X utf8 -m tools.check_builder_replacement_browser` passed at 390 and
  1280 px using the mocked preview. It covers shared search, exclusion of existing
  movements, cancel and keyboard focus, draft reload, the saved result matching a
  default Coach swap, Add, trained/skipped locks and refusal when the day is
  skipped while the edit is open. The weekly Coach and stabilization browser
  checks also passed.
- Baseline: the stabilization check timed out on the old **Edit plan** button
  label on clean HEAD. It passed after its selector was updated to the existing
  **Edit microcycle** label. Its behavior assertions were retained.
- The Docker image built. The existing write-disabled startup check passed with
  networking disabled, read-only root and temporary mounts. It covered repeated
  startup, mounted routes and assets, separate schemas and the workout write guard.
- Physical-device and deployed-data checks are pending. Verification used mocked
  Hevy and Coach services and disposable databases.

The Log Preview day follow-up passed the same 323 host, 542 Rackbook and 47 JavaScript
checks. The mocked 390 and 1280 px browser runs covered opening and cancelling the
picker, search, swap and Undo, independently selecting days, and loading the replacement
with the original session evidence and saved plan intact. The mesocycle JS check verifies
that a stale preview leaves the draft untouched. The existing stabilization check also
passed. The Docker preview used a separate localhost port and disposable data.

## Planned rep ranges release evidence (2026-11-29, local; #203)

- Python passed in isolated containers with in-memory temporary storage. 323
  host tests and 544 Rackbook tests passed, including range validation,
  coach proposal persistence, and the one-session progression evidence gate.
- All 44 requested JavaScript checks passed. The Log day preview groups ranged
  and fixed sets separately, and the workout payload tests preserve the range
  with the prescription and the performed reps with the actual set.
- Mocked Edge browser coverage used 320, 390 and 1280 px widths. It checked
  Builder validation, Log reload, upper-bound load and planned
  stress, actual reps after completion, and the saved session review.
- After removing the per-set copy buttons, a focused Edge check confirmed that
  `+ Set` duplicates the preceding range, RPE and fixed load, leaves the new
  TS box clear, and allows independent edits at all three widths.
- Docker built and started with isolated temporary databases and networking
  disabled. Both schemas initialized and host, Log and plan routes returned 200.
- Pre-existing browser failure. The broad training script expects the old
  `Plans` sidebar label. The baseline menu already displays `Microcycles`.
  The focused range check completes independently.
- Physical-device and deployed-data checks are pending. No real Hevy account,
  production database or live AI provider was used.

## Exercise Metrics e1RM trend release evidence (2026-11-29, local; #190)

- All 324 host tests, 544 Rackbook tests and 47 JavaScript checks passed.
  The host regression matches the detail API to the coach when local logged
  sets disagree with the Hevy imports and when the chart range changes.
- The Docker build started on the existing localhost port 8135. The preview
  restored the disposable databases and kept the rep-range demo plan.
- Edge verified all four tag states, the fixed trend comparison after a chart
  range change, fit at 320, 390 and 1280 px, and contrast in light and dark.
  Physical-device and deployed-data checks remain pending.

## Exercise Metrics working-load trend follow-up (2026-11-29, local)

- Passed 325 host tests, 544 Rackbook tests and 47 JavaScript checks. The
  detail API regression covers four sessions with low or missing RPE, both
  period boundaries, sparse counts and the preference for exact local sets.
- Docker built and started with separate disposable databases. The local
  preview on port 8135 replaced its predecessor and retained the demo
  snapshot. Mocked Edge checks at 320, 390 and 1280 px verified the fictional
  four-session curl's +20.0% load trend, chart-range independence, sparse
  counts and a supported e1RM badge alongside Load.
- Physical-device and deployed-data checks remain pending.

## Exercise Metrics session trend follow-up (2026-11-29, local)

- Passed 325 host tests, 544 Rackbook tests and 47 JavaScript checks. The
  detail API regression covers four unevenly spaced sessions, including a
  session older than 56 days, and matches the e1RM comparison to the chart.
- Docker built and initialized both schemas in disposable storage. Edge at
  320, 390 and 1280 px checked a mock belted deadlift with one recent session
  and three earlier ones under the old cutoff. Both badges showed a trend
  with no RPE. Chart range changes left both badges fixed and a two-session
  exercise showed an explicit shortfall on each badge.
- Physical-device and deployed-history checks remain pending.

## Exercise detail and builder trends (2026-11-29, local, #212)

- All 325 host Python tests, 544 Rackbook Python tests and 47 JavaScript
  checks passed.
- The trend API regression compares builder and detail summaries from the same
  imported and exact local sets. It covers duplicate IDs, case-insensitive
  lookup, and a movement without history.
- Docker built and started the mocked preview on `127.0.0.1:8135` with
  disposable databases. The API smoke check returned four sessions for the
  seeded squat and zero for an untrained movement.
- Mocked Edge at 390 and 1440 px verified the automatically selected e1RM
  chart, metric and window controls, standalone selection restoration, and a
  second exercise's chart. In the builder it verified both summaries below the
  name, sparse history counts, and day switching.
- The existing rep-range and builder replacement browser checks passed.
- Physical-device and deployed-history checks remain pending.

## Exercise trend 90-day cutoff (2026-11-29, local)

- Passed 326 host tests, 544 Rackbook tests and 47 JavaScript checks. The API
  includes the 90-day boundary, excludes the 91-day session and returns zero
  qualifying sessions for a movement last trained 139 weeks earlier.
- Docker built and started the disposable preview. Edge at 320, 390 and
  1280 px checked both badges on stale and current movements, the four old
  points in the All chart data and the shared builder label.
- Physical-device and deployed-history checks remain pending.

## Program Builder weight settings and set entry (#217)

- Docker built and started a disposable mocked preview at 127.0.0.1:8135.
- Mocked Edge at 390 and 1280 px verified seven additional copies, a single
  preserved TS, stable set control position, explicit source selection and
  clearing, persistence in the builder and Log, TM and LSe1RM overrides, and
  manual entry when the selected source has no usable estimate.
- The existing builder replacement, day preview and reference-recency browser
  checks passed. The three host JavaScript checks and all 41 Rackbook JavaScript
  checks passed. Physical-device and real Hevy history checks remain pending.
- The isolated Docker Python suites passed all 326 host and 544 Rackbook tests.

## Coach microcycle volume and top-set history (#210)

- Host suite passed all 356 tests and the Rackbook suite all 544 tests, including 29 new
  `tests/test_coaching_microcycles.py` checks (grouping by plan and by calendar week,
  planned versus logged sets, skipped and pending days, top-set ties, unloaded and weighted
  lifts, trend agreement with the Exercises tab, context trimming) and one daily-evidence check.
- The three host JavaScript checks and all 41 Rackbook JavaScript checks passed.
- Backend evidence only: no served page, asset or schema changed. Docker build/startup and
  mocked browser checks were not run for this change. A real weekly coaching call against
  deployed data remains pending.

## Finish comparison and next-day load release evidence (2026-11-29, local, #208)

- 323 host tests, 543 Rackbook tests, and all 47 JavaScript checks passed.
  Tests cover the local-date cutoff, duplicate draft history, checked versus
  unticked sets, the share of existing load, and missing stress data.
- The mocked 390px phone browser opened Finish's next-day estimate and saved
  the workout. It verified the save confirmation and Recent had no Session
  review UI, and that the saved coaching evidence remained available. The Finish
  screenshot was inspected and the mocked save-recovery check passed.
  Physical-device and deployed-data checks are pending.
- The existing browser test initially stopped at its pre-existing **Plans**
  selector. Updating that selector to the current **Microcycles** label
  allowed the full regression to pass with its navigation assertion intact.
- Docker built and started with temporary databases, no network and mocked Hevy.
  The next-day stress response returned a score and the workout write guard held.

## Plate loader release evidence (2026-12-04, local, #223 and #215)

- Smith machine movements now show the plate strip and Plates button on the 20 kg bar, and No bar shows the plates per side. Unit and JavaScript checks cover both; physical-device and deployed-data checks are pending.

## Exercise creation reply handling (2026-12-04, local, #214)

- Owner report: a new exercise was created in Hevy, but the app showed "Creation is uncertain".
  Hevy's public schema documents `{"id": 123}`, which the client already read, so the live
  reply differs. It has not been observed, because the real account was not used.
- The client now reads the ID nested under `exercise_template`, `exercise_templates` or
  `exercise`, and a bare number/8-hex/UUID reply. Words such as "Created", empty or boolean
  IDs, ambiguous lists and HTML are refused. An accepted reply with no readable ID logs only
  its shape, and the service runs the read-only full-match lookup at once. It never reposts.
- The host suite passed 375 tests and the Rackbook suite 549, including 4 new checks: every
  reply shape, refused guesses and a log that holds no reply values, immediate completion on one
  full match, and staying uncertain on no match, a partial match, two matches or a catalog failure.
  The 3 host JavaScript checks and all 41 Rackbook JavaScript checks passed.
- Backend only: no served page, asset or schema changed, so Docker build/startup and mocked
  browser checks were not run. Pending: owner creates an exercise on the deployed build, and the
  log line shows the real reply shape if it still reports uncertain.

## Delete saved coaching reviews (2026-12-04, local, #227)

- A trash button beside the Coach tab's saved-review selector opens a "Delete this review?"
  step (Keep it / Delete review, Escape closes). Confirming soft-deletes the review: it
  leaves the selector and the coach's prior-review excerpts, while the record, its turns
  and linked plan changes stay. The owner approved the mockup before building.
- The host suite passed 378 tests (3 new: list/excerpt removal with the record kept and
  idempotent repeat, 404/422 handling; a recent pending reply blocks while a stuck one does
  not; startup adds hidden_at to an existing table without touching rows). The Rackbook
  suite passed 549. All 48 JavaScript checks passed, including the new
  `tests/test_review_delete_ui.cjs` (placement, hidden confirm, Keep it/Escape send
  nothing, busy and empty guards, refusal kept, confirmed delete clears and reloads).
- Mocked browser check (tools.preview_app, temporary databases, port 18199): three practice
  reviews; deleting the shown one left two, showed the next and "Review deleted.", with no
  page overflow at 375px. That check found the selector squeezed to 61px at 375px, cutting off
  the date. With the owner's approval of a phone mockup, at 640px and below the selector now takes
  its own row (311px at 375px) above the trash, Review my training and gear buttons (all 44px).
  At 1024px the bar stays on one row. `tests/test_review_delete_ui.cjs` checks the phone rule;
  all 48 JavaScript checks passed again after it.
  Docker build/startup was not run. Physical-device and deployed-data checks are pending.

## Scoring sessions by content (2026-12-05, local, #200)

- Session-type labels and the Verification Queue are retired from app setting
  `session_labels_retired_start` (set at first startup). Unrated lifting sets are left out and
  shown as "not scored". Runs, rides and classes count once they have a session RPE. Circuits are
  split by their movements' pattern mappings. The owner approved the decisions and the Session
  Log mockup before building.
- The host suite passed 393 tests (15 new in `tests/test_session_scoring.py`). They cover unrated
  sets left out, no Hypertrophy fallback, no minutes for lifting sessions, a run counted only once
  rated, the class and circuit splits, labels and verification ignored, and earlier days unchanged.
  They also cover set counts and `scored_by`, the startup verify being limited to new days and
  idempotent, feel-check eligibility, the session list fields, edit without a label, older days
  keeping their checks, and the importer verifying new days without reading `@8` while still
  reading it before the start. The Rackbook suite passed 549. All 49 JavaScript checks passed,
  including the new `tests/test_session_log_ui.cjs`: queue and label gone, the four filters,
  chips, the two edit fields, and what Save sends.
- Mocked browser check (tools.preview_app, temporary databases, port 18199), seeded with a lift
  (3 of 18 sets unrated), a run with no RPE, a circuit and an older hypertrophy day. The rows
  matched the mockup. Adding RPE 6 to the run under Edit changed it to "Counted as session RPE ×
  minutes" (6 × 32 ÷ 29 = 6.62, split 30/70). The circuit split Knee 25%, Hip 50%, Push 25%. The
  lift's detail scored 15 sets. At 375px the edit fields and filters fit. There were no errors
  besides the expected no-check-in 404.
- Docker: the image built. Startup inside it with throwaway databases wrote
  `session_labels_retired_start` = 2026-12-05, and the image was removed afterwards. Pending: the
  hevy-fatigue-dev container on the real-data copy, and physical-device and deployed-data checks.

## One workout list: Recent merged into the Session Log (2026-12-05, local, #198)

- The Recent page is retired into the dashboard's Session Log. Show Details now has the workout
  description, exercise notes, sets in the order done and Edit soreness. Workouts saved in this app
  also show warm-ups and planned vs exact RPE. The owner chose the options and approved the mockup.
- The host suite passed 396 tests, with 3 new in `tests/test_session_log_detail.py`: order done with
  notes and description, startup adding `description` to an existing table, and import keeping the
  description and exercise notes. The Rackbook suite passed 552, with 3 new `workout_record` tests
  (order, warm-ups, exact and planned RPE, soreness flag, Hevy-only empty, an exercise repeated apart)
  and the Recent route now checked as a redirect. All 49 JavaScript checks passed. In
  `tests/test_session_log_ui.cjs`, Hevy-only and app-saved set lists, the soreness button, and links
  and menu without Recent are new. The suite caught a broken quote in the save-recovery hint, which
  was fixed before the rerun.
- Mocked browser check (tools.preview_app, temporary databases, port 18199), seeded with an app-saved
  "Lower A" (warm-ups, a 5.5 RPE Hevy would drop, unrated RDLs) and a Hevy-only "Upper B". Both matched
  the mockup. Edit soreness saved Squat Moderate and Hinge pain, and the training app read them back.
  The Hevy-only workout had no soreness button. `/training/recent` opened the Workouts tab, and the
  menu had no Recent. At 375px nothing scrolled sideways. The only error was the expected no-check-in
  404.
- Docker: the image built. Inside it with throwaway databases, `/training/recent` returned 307 to
  `/#workouts`, `/training/workout-record/none` returned an empty record, and startup added the
  `description` column. The image was removed afterwards.
- Pending: the hevy-fatigue-dev container on the real-data copy, a full sync to fill older
  descriptions and notes, and physical-device and deployed-data checks.

## Local-first workouts verification (2026-12-05, local; #145 Phase 1)

Automation (temporary SQLite and mocked Hevy clients only; `HEVY_WRITES_ENABLED` stays 0 outside tests that
use a mocked client):

- Host suite 407 passed; logging suite 600 passed; 51 JavaScript files passed. No baseline failures existed.
- New: `rackbook/tests/test_hevy_backup.py` (every worker outcome: link, re-queue with back-off, rejected with
  Hevy's reason, timeout/5xx to needs-check, never creating from needs-check, crash while sending, one-match
  lookup links, none or two matches do not, five automatic lookups, PUT retry, 404 to needs-check),
  `rackbook/tests/test_local_first_saves.py` (save with Hevy down or no key, same UUID twice, record key and Hevy
  link, history once before and after backup, local fallback with a note, archive and restore on the logging
  side, importer decisions, migration of each legacy state run twice), `tests/test_local_first_import.py`
  (host: record key on the dashboard, echo skipped, Hevy edit accepted with low exact RPEs kept, server wins,
  pending match not duplicated, delete archives and restore re-queues, full sync keeps unsent saves and does
  not resurrect archived ones), `tests/test_backup_status_ui.cjs`, `tests/test_workouts_archive_ui.cjs`.
- Old-order tests rewritten to the new rules (assertions kept, expectations moved): `test_hevy_workouts_route`
  (create now follows the worker; Hevy errors become backup states), `test_exercise_refs`, `test_progress_route`,
  `test_stress_route` (a Hevy failure now shows this app's saved sets with `history_note` instead of 502/400),
  `test_set_log` (sets filed under the record key; a failed local write saves nothing), `test_soreness`,
  `test_mesocycles`, `test_training_max`, `test_fatigue_trial` (a Hevy failure no longer stops local records;
  required local failures return 500 and are safe to retry), and 29 cases in `test_training_integration.py`.
  `test_save_recovery_ui.cjs` only gained a `backup` stub for the log page's done screen.
- Mocked browser check (disposable `tools.preview_app` on 127.0.0.1:18127, stopped afterwards; the dev
  container on 8135 was not touched): a mocked save reached the dashboard under its record key with backup
  "off"; Show Details showed Delete workout; Delete moved it to Archived workouts; Restore brought it back.
  The needs-check card was drawn on the Log done screen at 375 px wide. Docker image builds. Container
  startup was not run (no new containers; the existing dev container holds a real-data copy).
- Not automated, needs Brian: real phone and real data. A save with the phone offline then online, Check
  Hevy / Send again against real Hevy, a Hevy edit and delete of a real workout, and the one open risk that
  legacy rows whose sent fingerprint was computed from the frozen payload could look like a Hevy edit if
  Hevy rounds weights differently.

### Record key versus Hevy ID inventory (#145 step 1.8)

Columns named `hevy_workout_id` in logging tables, and `workout_id` / `WorkoutSession.hevy_workout_id` on the
host, hold the **record key**. Real Hevy IDs appear only in the places below.

| Where | Holds | Notes |
| --- | --- | --- |
| `workout_saves.hevy_workout_id` | real Hevy ID | the link; set after Hevy confirms |
| `workout_saves.previous_hevy_ids`, `sent_hash` | Hevy IDs / hash | restore bookkeeping |
| `hevy_backup.py` create/update/lookup | real Hevy ID | translates via `hevy_links` |
| `hevy_links.py` | both | the only translator (`record_key_for_hevy`, `hevy_id_for`, `record_keys_by_hevy`) |
| `main.py` `SavedWorkout.hevy_workout_id`, `/reconcile` body | real Hevy ID | status and manual link |
| `set_log.for_exercise` `hevy_link` | real Hevy ID | LEFT JOIN `workout_saves`; Hevy history matching |
| `stress_index.merge_history`, `rpe_history` | link for Hevy matching, key for local rows | translated, see code |
| `workout_repair.py` | record key | translates the Hevy ID first |
| importer `event.get("id")` / `workout["id"]` | real Hevy ID | translated by `training_integration` before any local use |
| every other `hevy_workout_id` / `workout_id` read (set_log, soreness, session_rpe, session_review, motivation, session_advice, mesocycles, fatigue_trial*, rpe_observed, trial_dashboard, host `main.py` sessions/logs/stress, `importer.apply_workout`) | record key | the key is also the Hevy ID for workouts imported from Hevy only |
| `fatigue_trial.complete(trial_id, hevy_workout_id)` | record key | request field name unchanged |

## Local-first exercises (2026-12-06, local; #145 Phase 2)

- Python: `python -X utf8 -m unittest discover -s tests` 407 OK; `python -X utf8 -m unittest discover -s rackbook/tests -t .`
  630 OK. New: `rackbook/tests/test_exercise_backup.py` (37 cases: every backup outcome, no repost from a check,
  full-match lookups, the read-only catalog snapshot, the wait for workouts, ID translation on Hevy edits, local-only
  history makes no Hevy call, startup recovery, migration of older creations, sync without a second picker entry).
  `test_exercise_creation.py` was rewritten to the local-first rules (14 cases; saving needs no Hevy and no writes flag).
  Temporary SQLite and a mocked Hevy client only. HEVY_WRITES_ENABLED stayed 0 outside the tests that set it for a mock.
- JavaScript: every `tests/*.cjs` and `rackbook/tests/*.cjs` passes, including the new
  `rackbook/tests/test_exercise_picker_ui.cjs`. `test_log_open_bugs.cjs` gained a stub for the shared dialog script.
- Mocked browser check (disposable `tools.preview_app` on 127.0.0.1:18127, stopped afterwards; the dev container on 8135
  was not touched): in read-only preview the New exercise dialog shows the new wording and an enabled "Save exercise";
  saving closed it and listed "Low Pin Bench" with "Not in Hevy yet"; a forced needs-check state showed the red chip
  and the note with Check Hevy / Send again. Docker image builds (test tag removed). Container startup was not run.
- Not automated, needs Brian: real phone and real data. A new exercise saved and logged offline; a workout using it
  waiting, then going out after the exercise reaches Hevy; Check Hevy / Send again against real Hevy; the real Hevy reply
  shape for a created exercise; and the one-time startup migration on a copy of the real database.

## Local reads and the Hevy switch (2026-12-06, local; #145 Phase 3)

- Python: `python -X utf8 -m unittest discover -s tests` 412 OK; `python -X utf8 -m unittest discover -s rackbook/tests -t .`
  635 OK. New: `rackbook/tests/test_hevy_mode.py` (8 cases: default and routes, counts, Paused/Off make no Hevy call and
  keep the queue, manual taps blocked, startup recovery, catalog refresh timing and failure, manual syncs skipped) and
  `tests/test_hevy_switch_local_reads.py` (5 combined-host cases in fresh processes: import stops when Paused/Off and
  resumes, Force Full Sync never wipes, the queue resumes, Recent and history include a Hevy-only workout, a workout
  saved here is not read back from the dashboard copy). Converted to the new rules (Hevy no longer supplies these
  reads): `test_hevy_workouts_route.py` (the Hevy 400/502 cases are gone, replaced by "never calls Hevy" and merge, paging
  and failure cases), `test_progress_route.py`, `test_exercise_refs.py`, `test_stress_route.py`,
  `test_local_first_saves.py`, `test_exercise_backup.py`, `test_soreness.py`, and one assertion in
  `test_training_integration.py` (Recent no longer calls Hevy). They feed history through `rackbook/tests/local_history.py`.
  Temporary SQLite and mocked clients only.
- JavaScript: every `tests/*.cjs` and `rackbook/tests/*.cjs` passes, including the new `tests/test_hevy_backup_setting_ui.cjs`.
- Not automated, needs Brian: the Settings card on a real phone; Recent and history with the Hevy key removed; Paused → On
  against real Hevy; the real database's older Hevy-only workouts showing in Recent (warm-ups are not imported, so only
  working sets show).

## Rest alerts (#237, fixes #236) — local verification, 2026-12-06

| Check | Baseline (matching committed files) | Working dev checkout |
|---|---|---|
| Host Python suite | 415 passed | 415 passed |
| Rackbook Python suite | 635 passed | 640 passed |
| All host and Rackbook Node test files | 53 passed | 55 passed (includes one concurrent session-log check) |

No baseline failures. The five new Python tests exercised scheduling, replacement,
cancellation, separate devices, late alerts across restart, stable keys, 404/410
cleanup, failed delivery, competing workers and the subscription/timer routes.
The Node rest-alert check covered ordered requests, failed connections, unchanged
timer state, notification display and both click destinations.

Docker built the image with the pinned dependency. On 127.0.0.1:8135, a disposable
container ran the mounted host via tools.preview_app with temporary SQLite and a
recording sender. Edge exercised the approved row, opt-in, start, adjustment,
reload, Skip, one recorded delivery from the host worker, and opt-out. The original
hevy-fatigue-dev container was restored with the same ID. No real push went out.

Physical-device and deployed-data checks are pending. Brian's checklist in #237
covers Home Screen setup on live HTTPS, lock-screen sound with speaker and
headphones, uninterrupted music, Silent/Focus, foreground alerts, Skip and timing
changes, tablet isolation and Apple Watch mirroring.

## Arms stress group (2026-12-13, local; #253)

- Biceps/triceps isolation work is a fifth pattern, Arms, with an optional arms soreness rating. The owner
  approved the plan, the three open decisions (one Arms group; close-grip and JM press stay Push; no compound
  spillover yet) and the before/after mockup before building.
- Host suite: 464 tests passed, including 14 new in `tests/test_arms_group.py` (classifier, one-time move of
  unreviewed mappings only, stress split, circuit split, pattern endpoint, arms lane and blank rating, upper
  joint coverage, mapping save total, check-in storage, daily score unchanged, schema upgrade on an old
  database). Before the change the same suite passed with no failures. Updated expectations: the fixed output
  shape now has an `arms` key (`test_hypertrophy_stress`, `test_coaching_patterns`), and the recorded
  monitoring baseline still matches exactly once the new Arms entries are set aside, which are checked to be
  empty for that fixture. A coach-report trimming order bug surfaced and was fixed (the raw-sets note is now
  sized before recent sessions are cut).
- Rackbook suite: 675 ran; the only error is `test_real_signing_and_encryption_before_http`, which needs the
  `pywebpush` package that this machine lacks (unrelated). All 63 JavaScript test files passed.
- Mocked browser check (tools.preview_app, temporary databases, port 18128): the check-in shows Arms below
  Upper Pull; saving Pull 2 and Arms 3 stored `sore_arms` 3 and the Pattern stress card showed Pull
  "Moderate" and Arms "Significant". The mapping editor shows the Arms guide row, slider, split bar and
  "100% Arms" quick set; it sums to 100% and enables Save.
- Docker: hevy-fatigue-dev (real-data copy, port 8136) rebuilt and started cleanly. Startup moved 25
  unreviewed curl/triceps mappings to Arms; 8 mappings reviewed by hand stayed as set (for example EZ Bar
  Biceps Curl and Hammer Curl (Dumbbell)). The Arms lane reported its own load signal. Pending: physical
  device and deployed-data checks.


## Session effort choices (2026-12-13, local)

Built and started the disposable Docker preview on port 8135. Headless Edge at 375 px verified all four Finish choices, numeric pending values, tap-to-clear and row width. Checked the Edit options for a legacy 7.5. Physical devices and deployed data remain unchecked.
Both Python suites passed in disposable Docker containers with networking disabled (449 host and 675 Rackbook). All 47 Rackbook JavaScript scripts and the four host checks for recommendations, drafts, save recovery and Session Log passed locally.

## Compact Workouts cards (2026-12-13)

Mocked Edge preview at 1100, 375 and 320px passed summary taps, keyboard expansion, expanded-only Edit, Cancel, collapse and a mocked verification PUT. Physical devices and deployed data remain unchecked.

Workouts cards (2026-12-13). Docker mocked preview and Edge at 1100, 375 and 320px passed overflow and Edit/Details open-close checks with a synthetic workout. Physical devices and deployed data unchecked.

## Log screen: top Finish, stats row, lb figure, last time — local, 2026-12-13

- Mocked preview (`tools.preview_app`, disposable data) at 375×812 and 1280×800: Finish sits top right in the
  sticky bar with the exercise strip pinned under it; the bottom bar shows Duration / Volume / Sets above the
  plate card; the plate card shows "220 lb" large beside a kg loader line; "Last time · Dec 12 · 8 sets"
  opens to all eight sets with the top set summarised; the phone shows "Last time: 115 kg × 3 @ 6" under
  the set being logged; no Transfer device draft panel on Log Workout.
- Node: `tests/test_recommendation_ui.cjs`, `tests/test_draft_transfer.cjs`, `tests/test_save_recovery_ui.cjs` and
  every `rackbook/tests/*.cjs` pass after updating `test_log_rest_skip.cjs` (bar slice), `test_log_stabilization.cjs`
  (lb is its own `line.lb`) and `test_save_recovery_ui.cjs` (slice end marker).
- `python -X utf8 -m unittest discover -s tests`: 449 tests OK. `-s rackbook/tests -t .`: 675 tests, one error
  (`test_real_signing_and_encryption_before_http`: `pywebpush` is not installed in this local Python; unrelated).
- Baseline failures, identical on a clean checkout of HEAD and unrelated to this change:
  `tools/check_stabilization_browser.py` stops at `Save and add to Hevy` (new-exercise dialog) after its
  last-time and plate-card assertions pass; `tools/check_training_recovery_browser.py` times out filling the
  editor's Reps field before its transfer section (that section was removed with the panel).
- Not checked: physical phone, deployed data, the TS error text through the real Finish flow (the check-in
  gate fires first in the mocked preview).


## Plate maths file release evidence (2026-12-14, local; #146 step 1a)

- Node: new `rackbook/tests/test_plate_math.cjs` and every `rackbook/tests/*.cjs` and `tests/*.cjs` pass.
- `python -X utf8 -m unittest discover -s tests`: 543 tests OK. `-s rackbook/tests -t .`: 679 tests, one error
  (`test_real_signing_and_encryption_before_http`: `pywebpush` is not installed in this local Python; unrelated,
  same as before).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder and started cleanly; it serves
  `/training/static/plate-math.js?v=1` and the logger references it.
- Mocked preview (`tools.preview_app`, disposable data): the logger requests `plate-math.js?v=1`, `platePlan` is the
  shared copy, 100 kg on a 20 kg bar reads 1×25 + 1×15 per side and typing 142.5 kg updates the plate card to
  2×25 + 1×10 + 1×1.25 per side. Console errors (one 404, 422s) are the same as on the previous code.
- Not checked: physical phone, deployed data.

## Warm-up maths file release evidence (2026-12-14, local; #146 step 1b)

- Node: new `rackbook/tests/test_warmup_math.cjs` and every `rackbook/tests/*.cjs` and `tests/*.cjs` pass.
- Python: `-s tests` OK; `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated, as before).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves
  `/training/static/warmup-math.js?v=1`, referenced by the logger.
- Mocked preview (`tools.preview_app`): the logger requests `warmup-math.js?v=1` and `warmupPlan` is the shared
  copy; Warm-up on a 142.5 kg first set with no previous warm-ups adds 57.5×8, 77.5×5, 100×3, 120×1 ahead of the
  working sets. Console errors (404, 422) are the same as before.
- Not checked: physical phone, deployed data, a movement with last session's warm-ups in the real data.

## e1RM and TM maths file release evidence (2026-12-14, local; #146 step 1c)

- Node: new `rackbook/tests/test_e1rm_math.cjs` and every `rackbook/tests/*.cjs` and `tests/*.cjs` pass.
- Python: `-s tests` 546 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves
  `/training/static/e1rm-math.js?v=1`, referenced by the logger.
- Mocked preview (`tools.preview_app`): the logger requests `e1rm-math.js?v=1`. With no history or TS the e1RM tile
  shows "–". After the check-in, ticking the TS set 142.5 kg × 1 and entering RPE 8 shows 337 with "TS" under it,
  matching 142.5 kg in lb / the table's 8|1 percentage. Console: the same 404 and `session-advice` 422 as before,
  and a 409 from saving the mock check-in, which this change does not touch.
- Not checked: physical phone, deployed data, a stale pinned TS and a chosen e1RM source in the browser (covered
  by `test_reference_recency.cjs`, `test_log_weight_source.cjs` and `test_e1rm_math.cjs`).

## Clock and rest-time text file release evidence (2026-12-15, local; #146 step 1d)

- Node: new `rackbook/tests/test_clock_text.cjs` and all 67 `.cjs` files pass.
- Python: `-s tests` 546 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves
  `/training/static/clock-text.js?v=1`, referenced by the logger.
- Mocked preview (`tools.preview_app`): the logger requests `clock-text.js?v=1`; the clock, its screen-reader label
  and the Duration stat tick in h:mm:ss; "Next rest 3:00" and "Default rest 3:00 ▾" show; Start 3:00 counts down
  (2:57 after three seconds). Console: the same 404, `session-advice` 422 and mock check-in 409 as before.
- Not checked: physical phone, deployed data, rest alerts and beeps on a device.

## Save payload file release evidence (2026-12-15, local; #146 step 1e)

- Node: new `rackbook/tests/test_save_payload.cjs` and all 68 `.cjs` files pass. A one-off comparison of the old and
  new `buildEntry` on 38 draft/unit cases (16 saves and every error message) plus the motivation gate was identical.
- Python: `-s tests` 546 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves
  `/training/static/save-payload.js?v=1`, referenced by the logger.
- Mocked preview (`tools.preview_app`, fresh session): loading the mock plan, the motivation gate then the
  unticked-TS rule stop the save; after the check-in, TS 100 kg × 1 @8 and 80 × 5 @5.5 ticked, session RPE Normal,
  Save workout returns `complete` under the draft's UUID with the Hevy backup `queued` (mocked); the stored sets are
  100 × 1 @8 and 80 × 5 @5.5 and Squat's TS is 220.5 lb × 1 @8 (e1RM 236.3). No console errors in this session.
- Not checked: physical phone, deployed data, save recovery after an interrupted save in the browser (covered by
  `tests/test_save_recovery_ui.cjs`).

## Host training-stress file release evidence (2026-12-15, local; #146 step 2a)

- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
  `test_training_integration` (recorded remote baseline), `test_pattern_recovery` (frozen date) and
  `rackbook.tests.test_fatigue_trial_legacy` (frozen-date replay) pass; they failed in a first draft that read the
  clock inside the new module, which is why today's date is now passed in.
- Node: all `.cjs` files pass.
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and `/api/training-load?days=7` returns
  today's ATL 55.31, CTL 50.38, TSB -4.93 and per-pattern loads on the dev data copy.
- Not checked: deployed data.

## Diagnostics and AI prompt files release evidence (2026-12-15, local; #146 step 2b)

- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Node: all `.cjs` files pass.
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder and started cleanly; `/api/diagnostics/snapshot` returns 200.
  Inside the container the previous committed `main.py` and the new one produced byte-identical diagnostics snapshots
  and AI system prompts (77 lines) on the dev data copy.
- Not checked: deployed data, a live AI chat reply.

## Heavy host routes release evidence (2026-12-15, local; #146 step 2c)

- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Node: all `.cjs` files pass.
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder and started cleanly. Inside the container the previous
  committed `main.py` and the new one answered 27 identical requests on the dev data copy: Vol-Fatigue summary
  (a 10-week range and a bad date), the exercise list (all and active), six exercise details and an unknown one, 12
  recent session details and an unknown one, and three refused mapping saves (unknown number, unknown exercise ID,
  percentages not summing to 1). A successful mapping save was not run on the data copy; the existing tests cover it.
- Not checked: deployed data.

## Dashboard AI context file release evidence (2026-12-15, local; #146 step 3a)

- Node: new `tests/test_ai_context.cjs` and all 69 `.cjs` files pass. A one-off comparison of the old page functions
  and the new file on 136 cases (every formatter on 14 kinds of value, the escaper and 65 snapshots with and without a
  check-in, joint states, load and sessions around the 7-day edge) was identical.
- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves `/static/ai-context.js?v=1`,
  referenced by the dashboard.
- Mocked preview (`tools.preview_app`): the dashboard loads `ai-context.js?v=1`; `loadAIContext()` fills the AI Coach
  context panel from the mock snapshot (date, scores, "No sessions in the last 7 days"); the page's `_aiEscapeHtml` is
  the file's escaper. Console: only the usual 404.
- Not checked: physical phone, deployed data, a live AI chat reply.

## Dashboard Session Log text file release evidence (2026-12-15, local; #146 step 3b)

- Node: new `tests/test_session_log_text.cjs` and all 70 `.cjs` files pass. A one-off comparison of the old page
  functions and the new file on 1,647 cases (every chip and note over 540 session states, metric cells, pounds, exercise
  lists and set lists from app-saved and Hevy-only workouts) was byte-identical. A first draft that re-indented the
  functions changed the spacing inside their HTML text, and one call still named the page's `_fmt1`; both were fixed
  before this run.
- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves `/static/session-log-text.js?v=1`.
- Mocked preview (`tools.preview_app`): the dashboard loads `session-log-text.js?v=1`; the mock has no sessions, so two
  sample sessions were drawn in the Workouts tab and showed "Backing up to Hevy", "3 of 18 sets not scored: no RPE"
  and "Counted as session RPE × minutes."; a sample set list showed W 132.3 × 5, 1 220.5 × 3 @8 and its E1RM, volume and
  stress cells. Console: only the usual 404.
- Not checked: physical phone, deployed data.

## Dashboard data helpers file release evidence (2026-12-15, local; #146 step 3c)

- Node: new `tests/test_dashboard_data.cjs` and all 71 `.cjs` files pass. A one-off comparison of the old page
  functions and the new file on 89 cases (state classes, pattern/joint defaults, date labels, trend slices and rolling
  averages, and Vol-Fatigue ranges) was identical.
- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves `/static/dashboard-data.js?v=1`.
- Mocked preview (`tools.preview_app`): the dashboard loads `dashboard-data.js?v=1`; the readiness card and the
  five-row pattern stress table draw; the Vol-Fatigue card's default range is 2026-11-17 to 2026-12-15 (4 weeks).
  Console: only the usual 404.
- Not checked: physical phone, deployed data.

## Dashboard exercise text file release evidence (2026-12-15, local; #146 step 3d)

- Node: new `tests/test_exercise_text.cjs` and all 72 `.cjs` files pass. A one-off comparison of the old page
  functions and the new file was identical on 93 cases (labels, chips, values, chart labels, planned sets) plus 360
  trend-tag cases built in `exerciseTrendSummary`'s real shape (288 of them produce a tag).
- Python: `-s tests` 551 tests, only the 7 Windows-only `test_host_lifespan.py` failures also on `main` (#300);
  `-s rackbook/tests -t .` 679 tests, one error (`pywebpush` not installed in this local Python; unrelated).
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder, started cleanly and serves `/static/exercise-text.js?v=1`.
  The mocked preview has no exercise history, so the Exercises page was viewed read-only on the dev container's data
  copy: the list shows "Today" labels and Push/Knee/Pull chips with their classes; a squat's detail shows "Today" and
  the trend tags "Load · Gaining +7.6%" and "e1RM · Gaining +4.6%". Opening the page started the container's usual
  Hevy read sync into its copy. Console: only the usual 404.
- Not checked: physical phone, deployed data.

## Per-lift RPE charts release evidence (2026-12-17, local; #188)

- Python: new `rackbook/tests/test_lift_charts.py` (12 tests: readiness and the 182-day window, the switch and
  switching back, refusal without enough data, the shared chart past the lift line's range, Progress and pinned-TS
  cutoffs, the TS using the chart a save names, the frozen-payload field). `-s rackbook/tests -t .` 705 tests, one
  error (`pywebpush` not installed in this local Python; unrelated). `-s tests` 565 tests, only the 7 Windows-only
  `test_host_lifespan.py` failures, which also fail on an untouched copy of the branch (#300).
  `test_legacy_journal_payload_hash_stays_compatible` now drops the new optional field like the earlier ones.
- Node: new `rackbook/tests/test_lift_charts_ui.cjs`; all 74 `.cjs` files pass. Six log-page slice tests gained
  shared-chart stand-ins for the new lookups; no assertion changed.
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder and started cleanly. On its data copy (Hevy writes off): RPE
  Charts shows the "Plans … weights with" card; squat (78 sets), bench (71) and deadlift (15) are all ready. Switching
  bench showed the comparison (shared 82.6% vs bench 86.3% at 5 @8) and moved the e1RM tile onto the bench line (253.5
  lb x 3 @8 -> 279.1 lb). On the Log page a loaded workout's cards read "Pinned TS · Nov 29 · Shared chart" with the
  ready note; Use it relabels the card and re-plans after re-reading the e1RM through the new chart (a first build that
  kept the shared-chart e1RM planned 107.5 kg instead of 102.5 kg for a repeat of 226 lb x 3 @7; fixed before release).
  All three lifts were switched back to the shared chart and the test draft removed afterwards.
- Not checked: physical phone, deployed data, a full save from the Log page with a lift chart (covered by tests only).

## Chart comparison card, bent lift charts and tested maxes release evidence (2026-12-18, local; #188, #189)

- Python: new `rackbook/tests/test_rpe_bend_tested.py` (13 tests: the bent share, the bend gate on each side, both
  slopes recovered for a steeper and a flatter top, no bend from sets outside the 182-day window, tested maxes matched
  by local training day under America/New_York, pinning only their own workout, letting a one-effort workout count,
  setting the observed cells' scale, and the add/list/remove routes with their refusals). `-s rackbook/tests -t .` 718
  tests, one error (`pywebpush` not installed locally; unrelated). `-s tests` 565 tests, only the 7 Windows-only
  `test_host_lifespan.py` failures (#300).
- Node: `rackbook/tests/test_lift_charts_ui.cjs` now checks the comparison sentence against the 2026-12-18 squat,
  bench and deadlift gaps and the bend wording; all 74 `.cjs` files pass.
- Docker: `hevy-fatigue-dev` rebuilt from the dev folder. On its data copy every rep column of the four RPE grids is
  74 px with no text cut off. The cards read: squat "matches the shared chart up to 5 reps and is 1–2 points lighter
  at 8–10 reps", bench "2–6 points heavier ... the gap grows with reps", deadlift "within 1 point at every rep count".
  No lift bends yet (2–3 sets at or below 4 reps to failure each; squat: 3 from 3 workouts, 75 from 22 beyond).
  `/training/rpe-table` answered in 0.01 s once cached. A tested max of 385 lb for Squat, Low Bar w/ Belt on Nov 29
  was marked used, set that workout's fitted e1RM to 385 lb (was 378), counted on the squat chart and moved its 10 @8
  gap from −2.0 to −2.7 points; Remove showed an Undo line, Undo restored it, and it was deleted afterwards, leaving the
  card as before.
- Not checked: physical phone, deployed data, a lift whose real data passes the bend gate (covered by tests only).

## Muscle-group icons on the exercise picker release evidence (2026-12-18, local; #192)

- Node: new `rackbook/tests/test_muscle_icon.cjs`; all 54 `rackbook/tests/*.cjs` plus `tests/test_recommendation_ui.cjs`,
  `tests/test_draft_transfer.cjs` and `tests/test_save_recovery_ui.cjs` pass. `test_log_open_bugs.cjs` gains a
  `MuscleIcon` stub only; no assertion changed.
- Python (fresh virtual environment from `requirements.txt` and `requirements-dev.txt` on a second Windows machine):
  `-s tests` 565 tests OK; `-s rackbook/tests -t .` 693 tests OK. No Python file changed.
- Mocked browser (`tools.preview_app`, 375x812): the picker's Squat card shows the figure with the quads highlighted,
  the title and "quadriceps" stay clear of it, and tapping on the figure adds the exercise. `muscle-icon.js?v=1`
  served 200. Console: the known worker-script fetch message and a 422 from `/training/session-advice` on an empty
  mocked workout, both unrelated. The full set of figures was reviewed in a static mockup, light and dark.
- Not checked: Docker build/startup (no Docker on this machine), physical phone, deployed data.

## Dashboard styles file release evidence (2026-12-18, local; #315 step 1)

- `static/dashboard.css` is byte-identical to the removed `<style>` block; the page links it in the same place.
- All 74 `.cjs` tests pass (four now read style rules from the new file). Python: `tests` 576 run, only the 7 known
  `test_host_lifespan` failures (#300); `rackbook/tests` 719 run, only the missing `pywebpush` error.
- Docker dev container serves `/static/dashboard.css?v=1`; the dashboard renders with its styles (checked in the
  browser on the dev container's data copy).
- Not checked: physical phone, deployed data.

## Dashboard escaping release evidence (2026-12-18, local; #326)

- New `tests/test_dashboard_escaping.cjs` passes; all `.cjs` tests pass. Dev container dashboard loads with the
  check-in card and Volume · Fatigue card as before. Not checked: physical phone, deployed data.

## Dashboard Settings and AI Coach chat files release evidence (2026-12-19, local; #315 step 2)

- Moved lines match the removed lines exactly (sorted line comparison; only the three file headers added).
- All `.cjs` tests pass (five now read the new files). Python: `tests` 577 run, only the 7 known
  `test_host_lifespan` failures (#300); `rackbook/tests` 719 run, only the missing `pywebpush` error.
- Dev container (data copy): Settings and AI Coach tabs open and fill in, trial and Hevy backup cards load, no new
  console errors. Not checked: physical phone, deployed data.

## Dashboard Workouts file release evidence (2026-12-19, local; #315 step 3)

- Moved lines match the removed lines exactly (sorted comparison; only the file header added). All `.cjs` tests pass
  (four now also read `static/workouts.js`). Python suites at baseline (7 known `test_host_lifespan` failures, #300;
  missing `pywebpush`). Dev container (data copy): Workouts list, a session's detail and the archive load; no new
  console errors. Not checked: physical phone, deployed data.

## Dashboard Exercises file release evidence (2026-12-19, local; #315 step 4)

- Moved lines match the removed lines (sorted comparison; header added, `pct` and `escHtml` kept in the page).
  All `.cjs` tests pass with no test changes; `tests/test_local_page_assets.py` checks the load position. Python
  suites at baseline (#300; missing `pywebpush`). Dev container (data copy): Exercises table, search and sort, and
  Exercise Metrics list and detail work; no new console errors. Not checked: physical phone, deployed data.

## Dashboard Trends file release evidence (2026-12-19, local; #315 step 5)

- Moved lines match the removed lines (sorted comparison; only the header added). All `.cjs` tests pass
  (`tests/test_recommendation_ui.cjs` now also reads `static/trends.js`); `tests/test_local_page_assets.py` checks the
  load position. Python suites at baseline (#300; missing `pywebpush`). Dev container (data copy): Trends charts and
  their range and signal buttons work; no new console errors. Not checked: physical phone, deployed data.

## Dashboard home cards file release evidence (2026-12-19, local; #315 step 6)

- Moved lines match the removed lines (sorted comparison; only the header added). All `.cjs` tests pass
  (`test_recommendation_ui.cjs` and `test_dashboard_escaping.cjs` now also read `static/dashboard-cards.js`);
  `tests/test_local_page_assets.py` checks the load position. Python suites at baseline (#300; missing `pywebpush`).
  Dev container (data copy): Training Load card, Volume · Fatigue card and its buttons, and today's workout preview
  work; no new console errors. Not checked: physical phone, deployed data.

## Dashboard last screen files release evidence (2026-12-19, local; #315 step 7)

- Moved lines match the removed lines (sorted comparison; only the file headers added). All `.cjs` tests pass
  (`test_dashboard_escaping.cjs` now reads `setStatus` from `static/checkin.js`); `tests/test_local_page_assets.py`
  checks the load order. Python suites at baseline (#300; missing `pywebpush`). Dev container (data copy): check-in
  form, Hevy Sync status, Log tab list and Movement Trend search and chart work; no new console errors. Not checked:
  physical phone, deployed data.

## Auto-sync once release evidence (2026-12-19, local; #328)

- `node tests/test_auto_sync_once.cjs`: two triggers during the key check start one sync; the no-key, key-check
  error, sync error and sync failure paths each clear the flag and a later trigger syncs. Each path fails on a copy
  of the script with the reset removed.
- Mocked preview: three triggers at once started one sync.

## No-cache static files release evidence (2026-12-19, local)

- `tests/test_static_revalidate.py`: the page and every `/static/` file it loads return `no-cache`; an unchanged
  file returns 304. Fails without the change.
- Dev container (port 8136): CSS and scripts return `cache-control: no-cache`; a repeat with the ETag returns 304.

## Program setup movement search release evidence (2026-12-19, local; #334)

- `node rackbook/tests/test_program_setup_ui.cjs`: the grey fill-in completes a prefix match and follows an arrow
  for a mid-name match; before typing, Down shows a setup movement; no match list or list styles remain; the box
  stays one line. All `.cjs` tests pass. Python suites at baseline (7 known `test_host_lifespan` failures; missing
  `pywebpush`, #300).
- Dev container (data copy, port 8136), Conjugate Westside starter: the + box opened in place with the row height
  unchanged (45px before and after); "squ" filled in "Squat, Low Bar w/ Belt" with "1/20"; "low bar" showed
  "→ Squat, Low Bar w/ Belt" with "1/6"; Down stepped to the next match and Enter added it to that box; before
  typing, Down showed "Squat (Barbell)" and hid the placeholder. Nothing saved. Not checked: physical phone,
  deployed data.

## Recoverable volume card release evidence (2026-12-21, local; #340)

- `tests/test_recoverable_volume_card.py`: untrained muscles hidden, signs only when near or past, signs before a
  break left out, ranges only compared with the same counting method, break days, no microcycle.
- `node tests/test_recoverable_volume_card_ui.cjs`: figure, headline, order, bars, range marker, reasons, missing-RPE
  label, empty and failed states, exercise names as text, help stays open on refresh.
- Python suites at baseline (7 known `test_host_lifespan` failures; missing `pywebpush`, #300). All `.cjs` tests pass.
- Dev container (data copy, port 8136): real card at 1600px and 375px, light and dark, no sideways overflow or
  console errors; hover picks out the same muscle in the figure and bars; route answers in about 0.4s. Flagged and
  range looks were checked with made-up rows, because the data copy has none.
- `tools/check_dashboard_layout_browser.py` does not pass on the previous commit either (#356), so it did not finish.
  With its stale limits relaxed, the card positions passed at 2560px and it then stopped at a missing "8 Weeks" button.
- Not checked: physical phone, deployed data.

## AI Coach recoverable-volume release evidence (2026-12-21, local; #341)

- `tests/test_coaching_volume.py` (new): `compact_rows` signs deduped and capped at four per day; `cut_candidates`
  full-credit/tied/half-credit/one-set/near-or-fine/warm-up cases; `proven_extras` accepted-and-fine, a half-credit
  muscle turning near later, not-enough-data, not-in-plan/in-it-twice, plan-already-at-or-past-done-sets, no-credit and
  an uncredited muscle flagging later not blocking it; `day_start` with a named zone, no TZ and a DST change day;
  `accepted_extras` accept+done kept and every excluded case (dismiss/not_now/modify/no decision/accepted-not-done/
  hold/another workout); `finished` no-trained-sessions, an exception giving `unavailable`, the finished plan's own
  day count (not the active plan's), muscles from just after the last trained session (not now), and four-vs-three
  rest days gating cuts; a size check (10 past muscles, full signs and ranges) under 8,000 characters; the BRIEF and
  daily instructions name `cut_candidates`/`proven_extra_sets` and never a plan change from a daily note.
- `tests/test_recoverable_volume_status.py`: `recoverable_volume_replay` at one cutoff equals `recoverable_volume_status`
  at that cutoff with the same window size.
- `tests/test_coaching.py`: general chat and a joint call carry `recoverable_volume`; a weekly `start` and `call`
  carry it in both the digest and full paths; the Week in review card does not; a large completed week's weekly-call
  preparation leaves the logger database file byte-identical and records no plan change; a malformed completion
  timestamp still lets the weekly call prepare, with the section marked `unavailable`.
- `tests/test_daily_coaching.py`: the daily digest and full paths both carry `recoverable_volume` with
  `basis: 'before_checkin'` and `as_of` at that day's local midnight.
- Python suites at baseline (7 known `test_host_lifespan` failures; missing `pywebpush`, #300). All `.cjs` tests pass
  (none touch this feature; it has no route or screen).
- Dev container (data copy, port 8136): clean startup and shutdown-free logs; `/api/recoverable-volume` and
  `POST /api/ai/conversations` both answer 200, and the created conversation's evidence carries a `recoverable_volume`
  section built from the data copy's own history (status `ok`, 10 muscle rows). No AI provider was contacted.
- Not checked: a weekly coaching call against the data copy (its 2026-12-21 copy has no finished microcycle with a
  past-limit muscle and a proven extra set to show one; covered instead by the mocked `finished()` tests above),
  physical device, deployed data.

## Weekly call limit-finding sets release evidence (2026-12-21, local; #358)

- `tests/test_coaching_volume.py`: the add and every `not_adding` reason and their order; done-set, known-range and
  rest-day boundaries; lift and muscle choice, overlap and the two-muscle cap; `planned_volume`; `cut_candidates` by
  day; `next_plan`; next-plan targeting; a failed add step keeping the cuts; `current()` without the new keys; limit
  searches (opening, carrying over, priority, slots, each ending reason, swapped lifts, joint calls); the BRIEF; and a
  made-up run of microcycles through the real replay from the first add to stopping below a learned range.
- `tests/test_lift_directions.py` (new), `tests/test_recoverable_volume_mrv.py` (lifts behind turning points and
  ranges), `tests/test_coaching.py` (the new keys in digest and full weekly calls, logger file byte-identical) and
  `tests/test_recoverable_volume_card_ui.cjs` (the lift names on the card).
- Python suites: host 760 tests and Rackbook 743, at baseline (7 `test_host_lifespan` failures; missing `pywebpush`,
  #300). `test_brief_limits_cuts_and_extras_to_the_supplied_lists` now checks the replacement sentence. All `.cjs`
  tests pass.
- Dev container (data copy, port 8136) rebuilt and started cleanly. `finished()` run read-only for each finished
  microcycle on the copy: adds were proposed, none was unavailable and there were no error lines.
- Mocked preview with made-up rows: the card's lift names wrap without sideways overflow at 1024px and 375px.
- No AI provider or Hevy account was contacted. Not checked: a real coach reply, physical device, deployed data.

## Starting limits and onboarding questions release evidence (2026-12-22, local; #361)

- `tests/test_starting_limits.py` (new): save, load and clear; every validation rule; unreadable values; weekly to
  microcycle conversion; which rows get a starting limit; a failed step leaving the card unchanged; `recent_summary`
  (14-day minimum, clamping, one count per area, copied-target and missing RPEs); all routes, including the 422.
- `tests/test_starting_limits_ui.cjs` (new): every suggestion rule and its order, questions per area, Back and changed
  answers, steps and both ends, failed saves, Undo with and without an earlier value, Not now, opening from Settings.
- `tests/test_coaching_volume.py`: `at_entered_limit` at its boundary, a learned range winning, suggested limits never
  blocking, the reason ending an open search, and `starting_limit` reaching the coach. Its shared fixture now closes the
  session before disposing the engine, because `current()` and `finished()` read a setting.
- `tests/test_recoverable_volume_card_ui.cjs`: the unchanged card without the `starting` key, the offer, both labels, a
  learned range hiding the starting limit, weekly lists, and no redraw while a form is open.
- Python suites: host 789 tests and Rackbook 743, at baseline (7 `test_host_lifespan` failures and one
  `test_rest_alerts` error; missing `pywebpush`, #300). All 80 `.cjs` tests pass.
- Mocked preview at 1280px and 375px, dark and light: both paths, a rejected save, Undo, Edit, Not now, the Settings
  button and a focus refresh halfway through both forms. No sideways overflow at 375px.
- Dev container (data copy, port 8136) rebuilt and started cleanly. Through its API only: save, conversion on the card,
  a rejected save and clearing; no test limit was left. Its page was not opened, because that starts a real Hevy sync.
- No AI provider or Hevy account was contacted. Not checked: a real coach reply, physical device, deployed data.

## Own exercise pictures (2026-12-22, local; #192)

- New: `rackbook/tests/test_exercise_pictures.py` (10 tests) and `test_exercise_pictures_ui.cjs`; updated picker,
  muscle icon, collapse, menu and page-list tests. All image bytes are made up.
- Host suite 789 tests passed with `PYTHONUTF8=1` (without it, 7 `test_host_lifespan` tests fail on Windows console
  encoding). Rackbook 753 tests with one error at baseline (`test_rest_alerts`, `pywebpush` not installed, #300).
  All `.cjs` tests passed.
- Mocked browser checks with drawn placeholder pictures at 1280px and 375px, light and dark: add, swap, failed save,
  save, replace, remove, Undo, a file that is not a picture, different shapes, both card kinds at equal size, a long
  name, the Hevy chip, the Info loop, reduced motion, no sideways overflow.
- `tools/check_training_browser.py` stops at the known wording check (#354); with that line skipped it stops later at
  the saved-workout lookup, the same as on unchanged `main`.

## Retired name, stage 1 wording (2026-12-26, local; #366)

- Wording only: three pages, three messages, the coach's instructions and stress descriptions, and three version tags
  (same calculations; old and new tags are paired in `hevy-context.md`). No rename, setting, filename or data change.
- New: `tests/test_retired_name.py` (served pages and scripts, coach instructions, a fresh report) and a test in
  `tests/test_coaching.py` that a saved conversation with the old tag and wording is returned unchanged.
- Python suites: host 796 tests and logging 759, with only the failures recorded before the change: 7 in
  `test_host_lifespan` (#300) and one `test_rest_alerts` error (`pywebpush` not installed locally). All 81 `.cjs` pass.
- Mocked browser: 9 of 17 checks pass. The other 8 stop at the same place on an untouched copy of main: dashboard
  layout (#356), training (#354), recovery (#353), rep range (as #363), and coaching, logger layout, weekly coaching
  and stabilization (#367).
- Dev container (data copy, port 8136) rebuilt and started cleanly; six pages answered 200, the reworded text is
  served and the image reports the new tags. No workout was saved and no AI message was sent.
- Not checked: a real coach reply, physical device, deployed data.
