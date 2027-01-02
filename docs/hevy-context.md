# Hevy Fatigue — Project Context Reference

This file is read by the Copilot agent at the start of every task. It contains stable project facts — schema, architecture decisions, known bugs, and hard constraints.

---

## Project Summary

Hevy Fatigue is a personal training load and fatigue monitoring dashboard. It syncs workout data from the Hevy API, combines it with daily subjective check-ins, and produces a readiness score, per-pattern fatigue signals, and AI-assisted guidance.

- Deployed via Docker at `hevy.ghostvoid.site`, used as an iOS PWA
- Intended for eventual public release to the Hevy community
- Development model: Claude (architect) → Copilot (implementer) → Brian (reviewer/committer)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI |
| ORM | SQLAlchemy (Core + ORM) |
| Database | SQLite at `/data/hevy_fatigue.db` inside Docker |
| Frontend | Vanilla JS, single-file `index.html`, Chart.js, marked.js |
| Main nav tabs (current) | Today · Trend · Workouts · Exercises (metrics browser) · Patterns (exercise mappings, canonical names, conflict resolution) · Settings · AI |
| AI tab | OpenRouter, backend proxy, encrypted key storage |
| Deployment | Docker + docker-compose |

---

## Key Files

| File | Purpose |
|---|---|
| `main.py` | FastAPI app, all API routes, fatigue engine |
| `database.py` | SQLAlchemy models, `init_db()`, schema migrations |
| `coaching.py`, `coaching_stress.py`, `coaching_progress.py`, `coaching_outcomes.py` | Read-only AI coach evidence report; stress-index and progress blocks per exercise; saved-proposal outcomes |
| `coaching_equipment.py` | Athlete's available-equipment list (host `app_settings`), given to the coach as `available_equipment` |
| `index.html` | Entire frontend — HTML, CSS, and JS in one file |
| `diagnostic.html` | Engine snapshot / diagnostics page |
| `importer.py` | Hevy API sync logic, session processing pipeline |
| `hevy_client.py` | Hevy API HTTP client, pagination, auth |
| `docker-compose.yml` | Deployment config — contains CasaOS metadata, do not alter |
| `requirements.txt` | Must stay in sync with all imports in `.py` files |

---

## Database Schema

### Tables

| Table | PK | Notes |
|---|---|---|
| `workout_sessions` | `hevy_workout_id` | One row per synced Hevy workout |
| `workout_logs` | — | One row per set; joins to `workout_sessions` via `workout_id = hevy_workout_id` |
| `daily_readiness` | — | Subjective check-in scores, one row per day |
| `exercise_mappings` | — | Maps exercise titles to movement patterns |
| `exercise_canonical` | `exercise_id` | Maps old exercise titles to canonical renamed titles |
| `exercise_conflicts` | — | Flags title mismatches detected during sync |
| `app_settings` | `key` | Key-value store for persistent config |
| `rpe_chart` | — | Reference RPE-to-percent table |

### Verified Column Names

| Table | Verified columns (PRAGMA) |
|---|---|
| `workout_logs` | `id`, `date`, `workout_title`, `exercise_title`, `set_number`, `workout_id`, `exercise_id`, `notes`, `weight_lbs`, `reps`, `rpe`, `rir`, `exact_rpe` (#231), `estimated_1rm`, `is_conditioning` |
| `workout_sessions` | `id`, `hevy_workout_id`, `workout_date`, `workout_title`, `start_time`, `end_time`, `duration_minutes`, `modality`, `modality_confidence`, `verification_status`, `verified_at`, `srpe`, `created_at`, `updated_at`, `modality_note` |
| `exercise_mappings` | `id`, `exercise_title`, `pct_quad_dom`, `pct_posterior`, `pct_upper_push`, `pct_upper_pull`, `pct_arms` (#253), `source`, `is_reviewed`, `is_conditioning` (`pattern` string is not stored; label is derived at runtime from `pct_*` columns) |
| `exercise_canonical` | `exercise_id`, `canonical_title`, `created_at`, `updated_at` |

Join note: `workout_logs.workout_id` joins to `workout_sessions.hevy_workout_id` (not `workout_sessions.id`).

### DB Access

```bash
docker exec -it hevy-fatigue sqlite3 /data/hevy_fatigue.db
```

---

## Fatigue Model

### Core Principles — Do Not Change Without a Spec

| Principle | Rule |
|---|---|
| Subjective-first | Check-in scores drive daily output. Training load is a modifier, not the driver. |
| Common currency | Session stress scores normalize across modalities. Not raw tonnage or duration. |
| Non-prescriptive | No directive language anywhere in output. The app informs, it does not instruct. |
| Named constants only | All thresholds and scale factors in `app_settings` or named module-level constants. No magic numbers. |

### Stress Calculation Pathways

| Modality | Formula |
|---|---|
| `ST` — Strength | per-set RPE × tonnage |
| `HYP` — Hypertrophy | per-set RPE × tonnage; sRPE fallback when ≥50% of sets lack RPE: `sRPE × duration_minutes / HYP_SRPE_SCALE` |
| `CON` / `CAR` | `sRPE × duration_minutes / CON_SRPE_SCALE` |

From app setting `session_labels_retired_start` (#200) these labels no longer score anything; see
"Scoring sessions by content" below. The table applies to days before that date only.

### Movement Patterns

Five patterns since #253: Knee, Hip, Push, Pull, Arms. Each exercise in `exercise_mappings` carries percentage weights across five columns (`pct_quad_dom`, `pct_posterior`, `pct_upper_push`, `pct_upper_pull`, `pct_arms`); see "Arms stress group" below. Session stress is distributed to pattern buckets proportionally based on these weights. For conditioning sessions with no mapped exercises, the system falls back to 25/25/25/25 equal distribution.

Updated 30OCT2026 at the user's request: `pattern_recovery.py` implements `pattern-recovery-v1`. The card separates exact 0–4 soreness, decaying load (`ATL / (2 × CTL)`, capped at 1) and a gradual fatigue trend. This supersedes the old clipped-TSB display, which dropped to zero at balance. Legacy `_pattern_tsb_signal` is retained for compatibility, not used by the active pattern card. Monitoring gaps never remove completed training from the EWMAs; unknown ratings are not zero. See README Pattern Stress for evidence gates and provisional parameters.

---

## Session Modality Classification

Retired for scoring from `session_labels_retired_start` (#200): the importer still stores an inferred
`modality`, but stress, verification and the Session Log ignore it, and `@N` title tags are not read.
Days before that date keep the rules below.

Two layers — do not collapse into one:

1. **Title keyword match** (first) — title contains `ST`, `HYP`, `CON`, or `CAR`
2. **Exercise-level analysis** (fallback) — used when title match fails

| Token | Meaning | Example |
|---|---|---|
| `ST` | Strength | `ST Week 1` |
| `HYP` | Hypertrophy | `HYP A` |
| `CON` | Conditioning | `CON @7` |
| `CAR` | Cardio | `CAR Easy` |
| `@N` | sRPE in title | `CON @7` |
| `+` | Mixed session | `ST+HYP` |

If both layers fail: classify as `UNKNOWN`, log in importer, report in implementation report. Do not drop silently.

---

## Schema Migration Pattern

1. All migration code in `init_db()` in `database.py`
2. Every migration must be idempotent
3. Check `sqlite_master` or `PRAGMA table_info` before any `ALTER TABLE`
4. New tables: define SQLAlchemy model on `Base`, let `create_all()` handle it
5. One-time changes: gate with a flag key in `app_settings`
6. No Alembic or external migration tools

---

## Known Active Bugs

Do not touch without an explicit spec. Log any incidental observation under "Out-of-scope observations."

| Bug | Location | Status |
|---|---|---|
| Pattern stress dots | `_pattern_tsb_signal(tsb, ctl)` in `main.py` | Resolved — implemented and merged May 16 2026 |
| Combined score formula label truncates at narrow viewport widths | `index.html` | Open |
| Pattern stress card uses yellow for "Normal Stress" — should be green | `index.html` | Open |

---

## Hard Constraints

| Constraint | Rule |
|---|---|
| ORM | SQLAlchemy only. No Alembic, no Flask. |
| Frontend libraries | Chart.js and marked.js only, served from `training/static/vendor/` (pinned, hashes in its README; no CDN). No bundler, no build step. |
| Frontend structure | `index.html` holds all HTML, CSS, JS. Do not split. |
| DB path | Read from `os.environ` as `DB_PATH`. Never hardcode. |
| Output language | No directives. App informs, does not instruct. |
| Docker | Do not alter CasaOS metadata in `docker-compose.yml`. Port 8125 fixed. |
| Commits | No `git commit` or `git push`. Brian commits after review. |
| Deletions | No permanent deletions without explicit written instruction. |
| Column names | Always verify with `PRAGMA table_info`. Never assume. |
## Cross-project continuation (2026-10-30)

Daily recommendations use `recovery-confirmation-v1`; the pattern card uses
`pattern-recovery-v1`. The training app records the pinned daily model as a separate
`hf-recovery-shadow-v1` arm while retaining its existing `shared-trial-v0` trial.
Two homelab shadow observations were unavailable, while a later read-only probe
succeeded; the original failure cause is unknown. The training app now logs safe capture
phase/cause diagnostics without rewriting trial records or changing model rules.

The archived [fatigue handoff guide](archive/fatigue-handoff.md) records that incident:
deployment, bridge/logging checks and preserved-record guarantees at the time, when
the two apps still ran separately.
Private replay exports under `data/analysis/` are ignored by Git and are not
transferred to another PC. Production databases/keys remain on the homelab.


## Phase 1 combined application (2026-10-31)

The workout workflow now lives in the isolated `training/` package at /training.
The host retains its monitoring engine, SQLAlchemy database and input selection;
logging retains sqlite3 and a separate RACKBOOK_DB_PATH. These are explicit
exceptions to the old host-only ORM/file-layout constraints above. credentials.py
owns the shared active Hevy credential. Host startup initializes both applications.
A saved key that the current key file can't decrypt is reported, never rewritten,
so restoring the original key file always recovers it.
Log Workout and Plans are separate destinations; the old Log tab label is Check-in
History. Settings can be opened with /#settings using an allowlisted tab hash.

Save recovery, source revisions, tests and inventory: [integration](training-integration.md).
Updates, backups and rollback: [release and rollback](release-and-rollback.md). The original draft transfer and
switch: [archived cutover](archive/training-cutover.md).
No production deployment or old-service retirement is part of implementation.
The coding assistant implements directly; no Copilot handoff is required.

Production backup/copy preflight passed on the operator's 20261101T025736Z
snapshots: key-pair decryption, existing-record preservation, frozen trials and
same-cutoff host outputs verified offline. Private copies are outside Git under
the user's hevy-phase1-verification directory. No deployment occurred; final
quiesced backups and the remaining cutover gates still apply. See the release
evidence in archive/training-verification.md for the explained RPE CSV fingerprint change.

The write-disabled Compose override written for the original switch-over pinned the
discovered external volumes/network and required a reviewed image. Local and homelab
merged config rendering passed (homelab Compose v5.4.0, exit code 0); CasaOS metadata is inherited
from the active host Compose. The combined app retains the existing Cloudflare
origin and requires no Tailscale route change. The operator reports
no unfinished work on the only two logger devices (PC and tablet on Tailscale
HTTPS); recheck before cutover if either is used again. No services were stopped.

Deployment image `hevy-fatigue:phase1-cutover-20261031-233737` is staged in the
homelab image store, not running. Server and local immutable image IDs match
(`sha256:ced9a086530c228f1bea17f7f704ab2fbfca7e073d9ecb07be49b33f28f46801`);
write-disabled defaults, transfer checksum and exact-image isolated Python
suites/startup smoke checks passed. Final snapshots and logging-volume staging
still require later authorization. No commit, push or deployment occurred.

Current testing status supersedes the preceding release-preparation notes:
the operator temporarily stopped and then restarted both old apps; both are
running again and no combined deployment occurred. The new logging volume was
created and verified empty, with no final staging reported. The manually staged
image is superseded and must remain unused. The final local review fixed mounted
preview-path blocking and Recent's obsolete credential instructions; 74 host,
467 logging (one expected failure) and 24 JS checks plus mocked browsers and
Docker verification pass. Tablet/PWA checks remain explicitly deferred. Review
and acceptance precede any separately authorized commit/push and GitHub-based
release; do not resume the manual server sequence.

The user subsequently authorized committing the reviewed integration and
pushing only the integration branch. Deployment, merging main and image
publication remain unauthorized. The image workflow runs on main/manual dispatch,
so this branch push does not publish an image or change either running app.

Merge preparation (2026-11-01): `origin/main` is still the integration baseline
`5bef649`, with no conflicts against reviewed commit `25bba2b`. Added PR-only
read-only CI for Python, JavaScript and container startup; exact commands passed
locally (74 host, 467 logging with one expected failure, 24 JS files). No new
application changes. Prepare the PR and inspect hosted checks; do not merge,
publish an image or deploy while the hold remains. Existing main image-publish
workflow is unchanged and would trigger on a later main merge. Tablet/PWA
acceptance remains deferred and the manually staged image is superseded.

PR #70 is open for the integration, unmerged. Initial GitHub integration tests
passed; CodeQL surfaced test-harness HTML extraction patterns. Shared test-only
mixed-case script extraction plus a regression replaces duplicated patterns;
all 25 JS checks pass locally without weakening existing behavioral assertions.
Read hosted check results on the PR before merging; publication/deployment holds
remain unchanged.

Current deployment supersedes the earlier status notes: PR #70 merged as
`eb76a99`, GitHub built/published its image and the operator deployed it by digest
`sha256:b6a4799f644714cf5379f6bbb5138cbf9d101ab58bfe0b8d0d7fdedee6aa5f22`.
Final backups and deployed-record preservation passed; the combined app is
healthy, Cloudflare pages work, workout saving was explicitly enabled (1/0
write/preview flags) and the old standalone logger remains stopped. Tablet/PWA checks are
still deferred. The deployment configuration is now tracked under `deploy/`;
its resolved production file matches the operator's exact server capture.
Future configuration changes go through a GitHub PR before application.
The tracking correction itself must not restart the app or change data.

## Separate prescribed and actual RPE (local implementation, 2026-11-04)

The logger now shows RPErx (prescribed) and RPEact (actual) independently.
Draft `rpe` remains the prescription and `arpe` the actual. Marking done copies
the target into an empty actual field, retaining the existing on-target workflow;
this default is not an independently confirmed effort rating. Actual edits never
overwrite the prescription or completed weight. Next-set LS e1RM, TS/TM, stress
and Hevy output continue to use actual effort. Local `logged_sets.rpe` remains
actual; nullable `target_rpe` stores the prescription. Old rows remain unknown
for target RPE, with no historical backfill. Recent shows both for matched new
records. This does not add session/block advice or nutrition/Health integration.
The user subsequently authorized committing/pushing this follow-up; deployment
remains separate. The original LSe1RM toggle remains unchanged: off uses the
selected e1RM/TM basis, on allows the previous actual set to supply the basis.

## Latest-based production updates (2026-11-04)

The user explicitly restored `docker compose pull && docker compose up -d`.
Production Compose uses `ghcr.io/bross84/hevy-fatigue:latest` and no restrictive
pull policy. This supersedes prior digest-pin requirements for routine updates.
Storage, host key/settings, write/preview flags, port 8125, network and CasaOS
metadata are unchanged. Config changes still go through GitHub; routine app
updates no longer need an image-pin PR. See deploy/README.md. Server application
is an operator action and is not proven by the repository change alone.

## Preserved session prescriptions and descriptive review (local, 2026-11-04)

The operator confirms the deployed RPE fields/LSe1RM toggle work and existing
history/settings are intact after restoring latest-based updates. This is user
acceptance of the preceding release, not deployment evidence for this follow-up.

Newly loaded planned/repeated workouts capture an independent original session
snapshot, including set identities, reps, RPE, fixed loads, notes, plan identity/
revision and the loaded RPE table. Added/omitted work is identifiable without
rewriting the snapshot. Completed sets retain suggested automatic load, actual
load/reps/RPE, completion time, fixed/manual state, LS/basis and entered versus
copied/unrated effort. Existing weight calculations, TS/TM and LS toggle behavior
are unchanged. Ad hoc sessions explicitly lack an initial session baseline;
legacy drafts/frozen saves do not gain invented original prescriptions.

The separate logger table `session_reviews` stores the prescription, actual
exercise evidence and versioned description atomically with required local save
effects and journal completion. GET `/training/session-reviews/{workout_id}` is
read-only. The logger shows the review after a completed save/recovery and Recent
can reopen it. Working-set/reps comparisons and like-for-like e1RM endpoints are
descriptive only; copied/unknown effort is excluded from performance estimates.
No cross-session/block recommendations, host model changes or automatic program
edits are included. Release evidence and limitations: archive/training-verification.md.

## Optional weight-source selection (local, 2026-11-05)

Selecting the currently selected e1RM or TM tile now deselects it. With both off,
weights remain supplied/entered values; RPE, reps, history refresh and unit changes
do not calculate new weights. LSe1RM is disabled while no source is selected,
without erasing its remembered preference. Selecting either source re-enables
the existing calculations. Other movements and existing TS/TM behavior retain
their prior settings; e1RM tracking and session reviews still work.

An additive logger-only `exercise_refs.auto_weights` flag defaults to 1 for
existing movements. The remembered basis stays e1rm/tm internally, avoiding a
rebuild of the constrained table. Draft autoWeights and API auto_weights preserve
the deselected state across reload/new workouts. New review evidence records
basis manual and LS off when no weight source is active. No new progression
algorithm or bodyweight-load calculation was added. Local implementation only.

## Provisional session advice and feedback (local, 2026-11-05)

`session_advice.py` adds provisional-session-v1 as a separate advisory policy;
existing monitoring/daily/pattern models and frozen trials are unchanged. It can
suggest a smaller session from current tiredness/poor recovery, repeated recorded
RPE overshoots, or three declining matched local capacity observations. Optional
extra work requires a good current check-in and three sustained rep-matched
exposures with entered representative effort and no recorded overshoot. These
are tentative product rules, not validated individual recovery thresholds.
Unknown/stale check-ins remain unknown; pain/high joint-discomfort flags yield
review rather than an increase. Manual-weight movements do not use added-weight
capacity trends. No block recommendation or automatic programming edit is added.

Advice uses a read-only host bridge for original 0–4 daily ratings and imported
exercise history, plus exact local history. Workout identities are deduplicated
with local records preferred. The lookback is 90 days, with recent comparison
samples limited by a 21-day staleness rule. The dashboard's .limit(7) only limits
recent-session display; full/incremental Hevy imports already paginate all API
pages. `/api/workouts/recent` has its own display count (default 12). Neither is a
backend history-retention limit. Missing imported history is labelled explicitly.

Each session/movement gets an immutable evidence snapshot. Accept/Modify/Dismiss/
Not now append decision events; Modify records optional set/rep/RPE intent only,
including zero sets for a skipped movement. No workout/program inputs are edited.
Dismiss collapses similar advice for seven days; Not now defers only this record.
Snapshots do not silently re-evaluate after check-in or workout edits; the UI
states this and refresh reloads recorded decisions, not a new assessment.

Frozen save links identify the precise acknowledged decision. Actual saved dose
and entered effort comparisons are recorded atomically with local save effects
and journal completion. Acceptance is never treated as execution or proof of
benefit. The review/Recent show the decision versus actual work and the first
later check-in within the six subsequent dates, read-only and date-only. Later
check-ins do not rewrite frozen recommendation/trial records. Recent decisions
and linked actual counts inform feedback context; this is not automatic fitting
of a physiological model. Unrelated settings, keys and latest update flow remain
unchanged. No commit/push/deployment occurred in this local implementation.

## Session advice: over target and breaks (#344, 2026-12-20)

Running over target (RPE at least 1 above the saved target) in each of the last
two comparable sessions no longer drops a set on its own. It now holds the
written set count and tells the athlete to start lighter or skip adding weight;
running over target usually means the weight was too heavy for the target, not
that the muscle can't recover from the volume. Today's tiredness/recovery
rating 3+, or a declining-capacity trend, still reduces a set as before; if
over target also applies alongside either of those, its note is added to the
reasons.

A break is 4 or more calendar days in a row with no workout at all (any lift,
logged or imported) immediately before today. When a break is found, sessions
from before it no longer count as over-target or declining-capacity evidence,
so only today's check-in can still reduce a set; the reasons say a break was
found and why. A 3-day gap does not count.

A declining-capacity trend on a lift with no training-max history (the
`load_at_same_reps_and_rpe` kind, ordinary working sets) now needs an overall
5% drop across its three successively lower exposures, up from 3%. Lifts with
a saved top-set e1RM (`stored_top_set_e1rm`) keep the 3% threshold: RPE on
accessory work is a rougher guide, and one RPE point there is roughly 3-4% of
e1RM. The model version is now `provisional-session-v2`; frozen snapshots keep
whichever version they were saved under. Soreness is unchanged: live advice
still never reads it.

## AI training-history reviews (local, 2026-11-05)

The existing OpenRouter assistant now supports saved training-review conversations.
coaching.py builds six calendar months of evidence from the host SQLAlchemy
session and a read-only SQLite connection to the separate logger path. No Hevy
requests or real-account experiments are needed to assemble a report. Local exact
workout IDs take precedence over matching imports, including zero-set reviews.
Counts, calendar spans, actual exposure intervals, weekly observed set counts,
rep distributions and entered RPE deviations are calculated in code. Imported
roles/targets remain unknown. Matched load comparisons require identical movement,
reps, entered actual RPE, role and known e1RM/TM basis; manual/unknown-basis sets
remain visible without invented total-system e1RMs. Recent detail is bounded and
omissions are labelled; summaries cover the entire available window.

The report includes raw daily and existing pretraining check-ins (separate scales),
current saved plans/completions, preserved prescriptions/reviews, advisory decision
and frozen actual-outcome records, selected existing monitoring context, and bounded
excerpts from previous completed AI conversations. No questionnaire, fatigue model,
trial, source-selection behavior or workout-save payload changes. Block intent is
inferred explicitly, not assumed from a title or elapsed weeks. AI programming
collaboration is authorized; applying changes remains a separate explicit action.

New host-only coaching_conversations/coaching_turns tables preserve evidence date,
server-built context, user messages, selected model, responses and completion status.
They are initialized by existing Base.metadata.create_all. Pending is committed
before provider I/O; completed text is stored before the stream's final marker.
Failed/interrupted/pending output is visible and never automatically resent. A new
review refreshes evidence and can reference bounded prior review excerpts; old
conversations retain their original context. Reloading never calls OpenRouter.

Deleting a saved review (#227) is a soft delete: the trash button beside the selector
asks to confirm, then `DELETE /api/ai/conversations/{id}` sets
coaching_conversations.hidden_at (added by init_db). Hidden reviews leave the selector
and the coach's prior-review excerpts. The row and turns stay, so fixed daily/weekly
identities are not re-generated (and billed) and plan proposals/changes keep their source
chat and undo. A reply started in the last five minutes blocks deletion; an older stuck
pending reply does not. Opening a hidden review by its link still shows it.

The AI tab has Review my training, a saved-review selector, reload and context
preview. Ordinary follow-ups use the recorded conversation instead of browser-only
history. A compact abstract-level reference pack is embedded in the coaching brief;
only supplied reference URLs become clickable in review answers. Text is sanitized,
but model reasoning and numerical claims still need human review. No live literature
search, personalized model training or automatic program editing is claimed.

## AI model selector refresh (local, 2026-11-05)

The AI dropdown now uses eight current text-chat IDs verified against the public
OpenRouter /api/v1/models catalog on 2026-11-05. Budget choices: GPT-6 Luna,
Claude Haiku 5.5, DeepSeek V4.1 Flash and Qwen3.8 Flash. Balanced choices:
GPT-6.1 Terra and Gemini 3.8 Flash. Higher-cost choices: GPT-6.1 Sol and
Claude Sonnet 5.5. These are price/positioning tiers, not measured training-coaching
rankings. No Pro, batch-only, video/image-generation or experimental presets.

The default for a new browser/unspecified legacy chat request is GPT-6.1 Terra;
existing localStorage model IDs remain untouched, including removed presets, which
appear as saved custom selections. The custom-ID input remains available. Selected
presets show checked-date input/output USD per million tokens; history/reasoning
and provider rates affect actual charges. No API call or automatic model switch
is triggered by changing the selector. Keys, databases, review evidence, fatigue
models, training prescriptions and logger weight controls remain unchanged.

## AI provider and model settings, conversational chat (local, 2026-12-01)

Supersedes the per-browser model selector above. The provider, optional address and
model are saved on the server in host app_settings (ai_chat_provider,
ai_chat_base_url, ai_chat_model; the older ai_provider/ai_model rows left by earlier
versions, e.g. openai/gpt-4o-mini, are deliberately ignored) and edited in the host Settings card "AI Settings" (provider, API key, model,
Save, Save and test, Remove key). ai_provider.py owns the provider list (OpenRouter
default, OpenAI, Anthropic, Gemini, Mistral, Groq, DeepSeek, xAI, Together, and "Other
address" for any OpenAI-compatible server), address validation and the test request.
All use the OpenAI-style chat completions format; provider addresses were written from
public documentation and are confirmed by Save and test. One encrypted ai_api_key is
kept (credentials.py behavior unchanged): switching provider means pasting that
provider's key, and a blank key on save keeps the saved one. Ollama/LM Studio
presets are omitted because "this machine" is the container; use "Other address" with
a reachable URL. GET /api/settings/ai returns provider, base_url, model, default_model
(same as model) and the provider list, never the key; PUT saves any subset; DELETE
/api/settings/ai/key removes only the key; POST /api/settings/ai/test sends one tiny
billable request.

There is no default model: it is blank until one is saved, and the coach asks for one
("Choose a model in Settings first") instead of sending. Picking a different provider
clears the model field (the server also clears a saved model when the provider changes
and no new model is sent), because model IDs are provider-specific. The suggestion
list, which uses OpenRouter's names, shows only for OpenRouter. The saved model wins on
/messages and /api/ai/chat; the request's model is only used before one is saved, and
turns record the model actually used. The old
ai_preferred_model localStorage value is no longer read (choose the model once in
Settings). AI_MODEL_OPTIONS stays as price/suggestion data for the model field; no model
benchmarks or routing changes. _stream_openrouter keeps its name and takes an
optional endpoint (label and URL). A provider with no address stops before any turn
is recorded.

AI Coach tab: a compact bar (saved-review selector, Review my training, options
button) leaves most of a phone screen to the conversation. The model note, reload,
equipment, evidence date and context preview sit behind the options button, which
opens only on tap. The chat input has autocorrect, spellcheck and sentence
capitalization on.

Chat prompt: coaching.CHAT_STYLE is added to the brief for every reply except the
daily recommendation JSON. It makes conversation answer-first plain prose with an
opinion, no headings, no field names and at most one question; reviews and weekly
calls still follow the format their request states. Safety rules are unchanged. Not
yet tried against a live model; read-only lookup tools for the coach are a later step.

Daily check-in advice and the next session (local, 2026-12-03, issue 224): the first
daily recommendation is still the strict JSON (action and reason) and is built without
the live planning state, but prepare() now reads live_planning once and freezes
daily_context.next_session with the daily evidence: the first unfinished day of the
active plan (day number, name, movement titles, set reps/RPE/type; no weights), or
status not_planned or unavailable with a note not to guess. The instructions let the
advice name those movements in its reason, judged from the movements and the check-in,
not from lift-type labels. The heading is still a fixed label chosen by action, now
Continue as planned, Rest day or active recovery (rest_day; one heading, the coach does
not choose between them), Consider a small increase or Not enough evidence; the coach is told to give a clear call and never
to answer "ease off" or "see how it feels". "reduce" is no longer offered, but replies
already saved with it still parse and keep the heading "Ease off today". The
daily version and identity are unchanged, so a check-in that already has a saved reply
keeps it; the new context appears on new check-ins (changed ratings) only. Follow-up
messages in a daily conversation already receive the full live plan.

## Compact logger workspace (local, 2026-11-06)

The approved logger design is implemented in `training/log.html` with view-only
`static/logger-layout.js` and `static/logger-layout.css`. Navigation stays on the
left from 1100px; narrower screens use the same grouped links in a keyboard-
dismissible drawer. From 1900px the workspace has compact set columns, selected
exercise tools and a workout outline/control rail, capped at 1640px of content.
The rails stay available while scrolling; phone/tablet retain the existing set,
keypad and fixed timer/save controls. Dashboard/other pages are outside this pass.

The outline opens a collapsed exercise only on explicit selection. Existing manual
collapse/completion behavior is preserved; finishing all sets does not auto-collapse.
Selection is transient and scoped by exercise instance ID, including duplicate
template IDs. Notes edit existing `ex.notes`; frozen drafts disable the new editor.
Previous performance reads the existing reference cache without additional APIs.
The same live loader/timer nodes move between panes at breakpoints; ownership checks
prevent duplicates after card replacement. Grip drags reacquire pointer capture
after DOM moves so release persists the displayed order. UUIDs, frozen payloads,
TS/TM, canonical completed weights and monitoring/trial rules are unchanged.

Validation uses disposable previews only. See archive/training-verification.md for the
six-exercise/23-set regression and remaining physical-device checks. This is local
implementation, not a commit, push, publication or production deployment.

## Dashboard workspace (local, 2026-11-06)

The approved dashboard layout is implemented entirely inside `static/index.html`,
retaining the host's single-file vanilla-JavaScript boundary. It uses the logger's
grouped left navigation and matching neutral/blue palette. Navigation is persistent
from 1100px (224px rail, 240px from 1900px); phone/tablet use a drawer with focus,
Escape/scrim dismissal and inert background content. Host buttons still use the
existing allowlisted tab/hash activation; logging links remain under `/training`
and Settings remains `/#settings`. The obsolete mobile bottom bar is hidden.

At 1900px and above, independent columns place readiness/pattern stress on the
left, the existing chart stack in the center and recent sessions/joint advisories
on the right. Tablet is a two-column grid; phone is a single stack. Original card
IDs, chart controls, dates, check-in form, theme preference, ranges, seven-session
display limit, score sources and missing-data gaps are retained. No backend/model,
history window, same-day cutoff, frozen trial or database changes belong to this
UI pass. `tools/check_dashboard_layout_browser.py` checks actual shipped Chart.js
against synthetic, temporary host records with mocked Hevy. No real account or
deployed data is used; see archive/training-verification.md for evidence and test-harness
correction. Commit/push/publication/deployment are separate actions.

## Session motivation for coaching (local, 2026-11-06)

The logger has one optional session-level pre-training question: Eager (0),
Willing (1), Neutral (2), Reluctant (3), Dreading it (4). An optional reason
(fatigue, stale training, time/life stress, other) and note accompany the answer.
Unanswered is absent/unknown, never inferred eager. Draft persistence is separate
from saveDraft's weight/stress/trial hooks. Ratings, reasons and notes do not
enter fatigue calculations, daily check-ins or frozen trial records.

Completed workout saves atomically add a logger-only session_motivation record
with the exact frozen answer, client-reported time/phase and server save time.
It is not sent to Hevy. Partial/failed local finalization does not repost the
remote workout. Old frozen requests remain compatible because absent motivation
is omitted before hashing. Controls lock after freeze; draft transfer retains
and validates the optional answer. Marked/previously started working sets make
later edits non-prospective, including after undo. Post-save/Recent review shows
saved motivation even without an original prescription.

New AI training reviews include motivation_checkins from the existing six-month
read-only logger bridge. The coaching brief explicitly separates motivation from
fatigue, considers reasons alongside performance/spacing, and forbids interpreting
one reluctant day as proof of overtraining or a failed block. Only saved workouts
are observed; skipped/discarded workouts are not tracked. Older review evidence
remains frozen; start a new review after saving to include new answers. No automatic
programming changes, commits, pushes or deployments are part of this local work.

## Dashboard alignment follow-up (2026-11-06)

The approved follow-up supersedes the dashboard's independent unequal-width
column stacks above. One grid now aligns equal-width cards by row: two columns
from 700px, three from 1900px, and one on phones. Readiness and Fatigue Trend
lead; desktop Recent sessions completes the first row, followed by Pattern
stress, Volume/Fatigue and Per-Pattern Fatigue Trend. At two columns, Recent
sessions moves to the third row. Row minimums match the reviewed mockup but
expand for content; chart canvases resize within their cards. Joint advisories
span the grid. Existing chart/model values, gaps, ranges and theme behavior stay
with their existing renderers. Left navigation remains at its existing breakpoints.

Logger exercise cards now explicitly fill a shared column capped at 880px with
border-box sizing from 1100px. Expanded/collapsed cards share both edges, while
80px weight columns and the existing compact set grid remain unchanged. On
smaller screens the original touch/keypad layout is retained.

## Chart-focused dashboard follow-up (2026-11-06)

This approved composition supersedes the equal-card dashboard arrangement above.
Readiness is a compact summary with the same score, state, recommendation and
subjective/objective/combined breakdown. Fatigue Trend spans the available width.
Volume/Fatigue and Per-Pattern Fatigue Trend share equal columns from 2000px;
below that they stack at full width. Pattern stress and Recent sessions follow
all three charts and share a row from 1100px. Left navigation keeps its existing
1100/1900px behavior. Phones retain a compact wrapped summary and single column.

The change is presentation-only in static/index.html: existing card IDs,
renderers, model scores, data gaps, ranges and chart lifecycle are preserved.
The prior compact logger inputs and consistent exercise card widths are untouched.

## Required motivation and weekly coaching (local, 2026-11-06)

Supersedes the optional rating/reason UI above: every current logger workout
requires an explicit Eager(0)..Dreading it(4) answer and Confirm check-in before
working sets or a new save. Notes remain optional; the reason dropdown is removed.
Historical reason data stays readable, with fatigue displayed as Low Energy/Tired
and interpreted as ambiguous legacy wording, never proof of poor recovery.
Motivation represents engagement, not predicted performance or a fatigue component.
Daily, pattern and trial models, exact RPE and loading/toggle rules are unchanged.

Confirmed observations persist in logger-only session_checkins before workout
completion. They may be unlinked and must not be counted as completed training or
assumed skipped sessions. Device confirmation allows logging during an AI/network
failure; server confirmation is required before freezing/uploading a new-format
save. Pending legacy frozen requests are still valid without new check-in fields.
New checkin_required saves verify the exact confirmed answer, start and plan link;
finalization links the check-in atomically with all required local records.

A planned week is the saved microcycle identity, not Monday–Sunday. Confirming
its first session starts one opening AI review using current check-in, saved plan,
monitoring context, training history/spacing and prior coaching excerpts. Later
days and reloads reuse it; late confirmations do not generate a supposedly
pre-training assessment. AI unavailability never blocks logging. The closing
review of a finished microcycle starts automatically at the next check-in (see
"Automatic microcycle review" below) and can still be requested from completed
Plans or the logger's completed microcycle; it includes linked actual workouts,
manual-completion uncertainty, and the opening discussion. It opens a persistent
AI Coach conversation for proposals, questions and program development. No
recommendations are automatically applied.

Opening and closing reviews have deterministic IDs per plan/kind. Existing host
conversation/turn persistence protects concurrent or uncertain attempts from
reposting. Each review freezes its evidence; edits do not silently regenerate it.
Provider requests use the browser's selected model or the server's default.
Nothing schedules a paid request when the app is closed, on a calendar boundary,
or merely because a week is completed. No commit/push/deployment in this work.

## Daily AI interpretation and personal fatigue range (local, 2026-11-06)

After a successful daily check-in save or rating edit in the host UI, DailyCoach
requests a short interpretation using the existing selected OpenRouter model.
The ratings commit first; AI preparation/provider failures cannot roll them back.
Opening the dashboard also starts an interpretation for today’s existing check-in
if there is no recorded attempt. Reloads restore recorded turns. Retry appears
after a failure, including an interrupted turn. Pending and completed turns
are restored without resending. Setup failures are remembered in this browser.

The dashboard shows the saved initial interpretation, capture date, model/status
and Discuss with AI Coach link. Existing conversation storage persists follow-ups.
Identity is deterministic for date + exact eight ratings, including nulls. Changed
ratings create another frozen version; unchanged ratings reuse the saved version.
Old conversations survive edits/deletion, labelled by evidence date. Future-date
check-ins do not generate interpretations. Backdated interpretations use the
selected observation and exclude workouts on/after that date.

The existing 0–20 scores, recovery smoothing, rule outputs, cutoff, missing-data,
pattern/trial calculations and logging weight behavior are unchanged. The primary
readiness card points to AI interpretation. Diagnostics retain the old rule output
for comparison. Raw subjective/objective/
combined values remain visible. Motivation is engagement, never added to fatigue.

Fatigue Trend replaces fixed Low/Recovery/Optimal coloured zones with each point's
prior 84-calendar-day 10th–90th percentile of eligible smoothed scores. Require 14
observations spanning at least 28 days; otherwise show collecting/coverage. Range
is computed before display slicing and excludes the point itself/future data.
It is descriptive of this athlete, not a validated optimal zone or a programming
trigger. Raw combined scores have a separate dashed line; missing values stay
null and the axis remains 0–20. Absolute ratings remain available so chronically
high fatigue cannot be hidden by the moving reference. No program writes occur.

Coach script compatibility (follow-up to #88). The host HTML requires cache
revalidation. Dashboard and logger load the shared Coach script with a revised
URL, and the dashboard also revises its daily script URL. Update these revisions
when the script interface changes. If the expected function is unavailable, the
daily card keeps the saved evidence and prompts for a reload and Retry.

Pending daily interpretations can be retried explicitly after five minutes. The
dashboard and saved AI Coach conversation use the same frozen check-in evidence.
The server checks the specific pending turn and expected sequence before
recording it as interrupted and starting a replacement in one transaction.
A late completion may only update a turn that is still pending.

The dashboard's daily card now shows one AI training recommendation and one
short reason. Coach remains the entry point for discussion. The current format
uses a distinct conversation identity, so a check-in with an older completed
write-up can generate the compact recommendation once. Older conversations
remain accessible. If the prior review has a pending turn, it retains its
existing Retry flow before the dashboard starts the new format.

The AI training recommendation appears in the recommendation area of the
Readiness card, with its reason and Coach link in the same section.

## Daily check-in dialog (local, 2026-11-07)

A missing check-in shows the Check in action on Today. The daily form opens
from that action, with focus on Close and Tab contained in the dialog. Escape,
Close, and backdrop dismissal restore the trigger. Saving today's ratings
hides the trigger and returns focus to the dashboard heading.

## Today overview layout (local, 2026-11-07)

Readiness groups the missing-check-in explanation with its action. Current
Pattern stress follows Readiness on narrow screens and sits beside it from
1400px. The table retains separate load, soreness and trend signals. Fatigue
Trend leads the charts below the overview. Log Workout is available in
Readiness below the 1100px persistent-navigation breakpoint.
An available daily fatigue score shows its maximum inline (for example,
`6.0 / 20`). An unavailable score is shown as a dash when applicable.

## Mobile next set (local, 2026-11-07)

The phone layout now applies below 600px (2026-11-12; it was below 768px, so
tablets held upright between 600 and 767px got the phone layout). Below 600px the logger keeps each set on one line with a 48px square done
tick at the end of the row (2026-11-12; it replaced the full-width Mark set
done bar, which doubled each set's height and pushed the plate loader off
screen). Phone rows hide the second-unit and stress columns, which remain
from 600px. The next unfinished working set in each exercise has an outlined
row and a filled tick at every width. A blocked working set shows
the motivation requirement on a line below its row. Check in opens the live form
there and confirmation returns focus to the set. Warm-ups remain available
before confirmation. Session advice is in a disclosure below the set rows.

## Plate strip, numbers line and swap (local, 2026-11-12)

- Plate strip: below 1100px a strip above the rest timer shows the plates for
  the first open (not collapsed, not complete) exercise's loader set. It shows
  per-side plates, bar and chains, or "Enter a weight to see the plates". Tapping
  it scrolls to that exercise's full loader. It is hidden at 1100px and above,
  during save recovery, and once every exercise is complete. The number pad has
  a fixed-height line with the plates for the weight being typed, so its keys
  never move. Neither changes a weight.
- Numbers line: e1RM, TM, LSe1RM and stress fold into one line per exercise
  showing the tile values, which one drives weights, and session stress.
  Tapping it opens the tiles and stress details. It starts open at 1100px and
  above, and the choice is kept per exercise in the draft (`numbersOpen`).
- Swap exercise ("⋯" menu) opens the movement picker. The new movement gets a
  new exercise identity, so the session review shows the prescribed movement's
  unticked sets as omitted and the new one as added. Ticked sets and their
  evidence stay with the original. Unticked working sets move across with reps,
  RPE and TS mark, with blank automatic weights. Unticked warm-ups are dropped.
  With nothing ticked the new movement takes the original's place; otherwise it
  goes right after it. The plan itself is unchanged. Swapping is blocked during
  save recovery.

## Mobile save recovery (local, 2026-11-07)

The mobile logger hides Finish and save to Hevy while its recovery panel is
present. The rest timer remains in the footer. If Hevy confirmed the upload,
Finish local records leads. For an unknown outcome, Check save status leads
and a separate disclosure accepts the ID of an existing Hevy workout.

## Stress index in AI coach evidence (local, 2026-11-07)

`coaching_stress.py` adds a read-only `stress` block to every exercise in the
`build_report` evidence, plus a top-level `stress_model` description and two
limitation notes. It scores the sessions the report has already merged (exact
local sets replace the matching import) with `training/stress_index.py`
(`training-stress-v3`, see #394 below), so the coach, `/log` and `/stress` share one calculation.
No Hevy request, database write or new table is involved; the module is pure.

Older saved reports may carry earlier version tags for the same calculations; the old and new tags are paired in
[the archive](archive/README.md#version-tags).

Per movement: model version, `as_of`, scored/unscored session counts, days since
the last scored exposure, the typical session (median, usual low/high, baseline
session and estimated-session counts, provisional flag), rolling 7/28-day
totals, the latest session and the last six sessions with their earlier-only
baseline status. Values are rounded to two decimals. A movement with nothing
scorable reports `no_scorable_sessions` and an `unscored_sessions` count, never
a zero.

Rules and limits: imported host start times are naive UTC (the importer strips
the offset) and are treated as UTC; sessions with no start time are not scored.
The window is the report's six months, so older history does not feed the 84-day
reference. Imported Hevy sets carry no set type, so warm-ups cannot be separated
there and local exact sets are more reliable; blank RPEs are estimated at 5 and
counted, except on bodyweight exercises, where an unrated set is not scored (#394). Report-day sessions are included even when their UTC start falls on the
next day. Under context pressure per-session stress detail is dropped before the
summary and the omission is recorded.

`BRIEF` tells the coach to compare a session only with that movement's own range,
never to add stress across movements or call it a recovery limit, fatigue
measurement or optimal zone, and not to add or cut work on stress alone. Existing
frozen conversations keep their original evidence; new reviews carry the block.
No session-advice rule or automatic programming change uses stress yet. Tests:
`tests/test_coaching_stress.py`, `tests/test_coaching_patterns.py`.

## Rolling-window pattern stress index in AI coach evidence (local, 2026-11-07; windows 2026-11-08)

`coaching_stress.pattern_rollup` adds `pattern_stress_index` to the report. It
splits each scored movement session (total, central, peripheral) across Knee,
Hip, Push and Pull using that exercise's current `exercise_mappings` percentages
(matched by exercise title) and sums over rolling 7-day windows. It is read-only and
stores nothing. The host Pattern Stress card (ATL/CTL, soreness, trend), the
daily/recovery models and `calculate_stress_scores` are unchanged; this is a
different quantity and is named to avoid confusion (see `GLOSSARY.md`).

Windows (2026-11-08): the first version summed by Monday calendar weeks, which
does not match how training is paced (a microcycle is not a calendar week) and
made totals jump on a Monday. A window is now the 7 local days ending on the
report date (`as_of`); the last window is the last 7 days, and there is no
partial window. `coaching.build_report` uses the same windows for its per-window
workload counts, which replace `weekly_workload` as `workload_windows`
(`window_start`, `window_end`, sessions, known and unknown-role working sets, and
`partial` for the oldest window when it starts before the six-month evidence
window). Evidence frozen before this change keeps the old Monday shape; nothing
is regenerated. The host's separate per-movement volume chart is unchanged.

Block contents: model version, `as_of`, `window_days`, nine windows (the last
7 days and eight before them) with per-pattern totals and unmapped stress,
the rolling 28-day total (the separate `rolling_7_day` copy is gone because the
latest window is the same quantity), per-pattern `typical_window` (median of
the earlier windows that had scored sessions; the latest window is the one being
judged and never counts; provisional under four such windows), unmapped
exercise titles (at most ten) and `reviewed_share`, the fraction of attributed
stress from user-reviewed mappings.

Rules: accessories use their full mapping percentage; no discount is invented.
Conditioning exercises are excluded. A missing mapping, or percentages that do
not sum to 1.0 (±0.01), put the stress in `unmapped` rather than guessing.
Empty windows appear as real zeros but never enter the typical window. Mapping edits
re-attribute history on the next report because nothing is stored. Frozen
conversations keep their original evidence. `BRIEF` tells the coach these are
attributed totals, never recovery limits or targets, and that a low push or pull
window can simply be a lower-body window. No UI shows this block yet.

## Why an AI turn failed (local, 2026-11-08)

A daily recommendation that failed showed only "Response failed". Two causes were
indistinguishable: the provider failing, and a reply that was valid in substance but
broke a format rule (a 215-character reason against a 200 limit, fixed separately by
accepting up to 300 and asking for 160). Each failed or interrupted turn now keeps a
short plain-text reason in `coaching_turns.failure` (nullable, at most 300
characters, never evidence or prompt text), added on first start by a guarded
`ALTER TABLE` in `database.init_db`. Older turns have none and show the old message.

`coaching_stream.relay` decides the provider-side reasons (an error event with the
provider's own message clipped to one 160-character line, a reply cut off at the length
limit, a content-filter stop, an empty reply, unreadable data, a stream that ended early,
a reply over the saved size limit, a dropped connection) and passes the first one to a
recorder that declares a third `reason` parameter; two-parameter recorders are unchanged.
An HTTP error before streaming (bad key, unknown model, no credit) is recorded in plain
words that quote the provider (see "A failed coach message says why", 2026-12-30, which also
covers error events). `coaching.parse_daily_recommendation` names the exact format rule that
a daily reply broke, and `finish_turn` stores it. The conversation view's turns gain
`failure`; the daily card shows "Response failed. <reason> You can retry the
interpretation." and the AI chat page adds "Reason: …" to its recorded-status message, both as
plain text. Retry, no-automatic-resend and the failed status itself are unchanged. Tests:
`tests/test_coaching_stream.py`, `tests/test_daily_coaching.py`, `tests/test_daily_coach_ui.cjs`.

## Movement progress in AI coach evidence (local, 2026-11-07)

`coaching_progress.py` adds a read-only `progress` block to every exercise in the
`build_report` evidence and a top-level `progress_summary`. It is pure: it uses the
sessions the report already merged, so it makes no Hevy request, database write or
new table. The question it answers is whether a movement is moving, not what to do
about it; the coach and the athlete decide that.

Method: each exposure (one movement in one session) is reduced to its anchor, the
heaviest recorded-RPE working set, via `stress_index.session_anchor` (the same anchor
the stress index uses, so blank-RPE sets never count) and the e1RM that set implies.
The last 28 local days are compared with the 28 days before by the median e1RM of each
period: `progressing` at +2.5% or more, `declining` at −5% or more, `flat` between
(about one RPE half-step of rounding error), and `insufficient_evidence` with a
`reason` when there are fewer than three recent or two earlier usable exposures.
Medians keep one bad day or one mistyped RPE from moving the label. Anchors harder
than RPE 7 are required; lighter exposures (deloads) are counted in
`low_effort_exposures` rather than read as a decline. Warm-ups, conditioning sets,
blank RPEs and unknown loads are excluded and counted (`unusable_exposures`). These
thresholds are product heuristics, stated as such in the report limitations.

Each block also names the confounders the coach is told to check before suggesting
anything: `rep_range_shift` (median anchor reps moved by 3 or more), `entered_share`
(how much of each period used RPEs entered in the logger rather than imported),
`high_rep_exposures`, the best e1RM in the window and exposures since it, and the
last six anchor points. `progress_summary` carries the status counts and an
`attention` list of up to eight `flat` or `declining` movements (declining first),
with `attention_total` for the full count. Under context pressure the per-exposure
points are dropped before the summaries and the omission is recorded.

`BRIEF` tells the coach to raise the attention list in a training or weekly review
even when not asked (not in the daily interpretation), to check the confounders, and
to offer options such as holding, a rep-range or set-count change, a variation or a
phase change with what would change its view. A flat or declining label is context,
never a diagnosis or proof that a block should end. Existing frozen conversations
keep their original evidence. There is still no block or phase field on microcycles,
no rule that changes a plan, and no check of whether a past recommendation worked.
Tests: `tests/test_coaching_progress.py`, `training/tests/test_stress_index.py`.

## Proposal outcomes in AI coach evidence (local, 2026-11-08)

`coaching_outcomes.py` adds a top-level `proposal_outcomes` list to the `build_report`
evidence: the latest five week proposals the athlete saved as drafts, newest first. It
is pure and read-only. `coaching.local_evidence` reads the logger's `plan_proposals`
rows (latest ten), their `mesocycles` rows and all of their `mesocycle_completions`
over the same `mode=ro` connection; nothing is written, no table is added and Hevy is
not contacted. A database from before `plan_proposals` existed simply has no proposals;
any other read failure still marks the local source `unavailable_or_incomplete`.

Per proposal: `stage` (`not_started`, `active_not_started`, `in_progress`, `completed`,
`archived_unused`, `plan_removed`), `edited_since_save` (plan revision above 1),
`sessions_planned` and `sessions_completed` (planned counts sessions that have
exercises), first and last completion dates, and `comparison`: `not_executed`,
`too_early` (under 28 days since the first completed session) or `available`. Only an
`available` comparison lists each proposed movement (up to eight) with its
`proposed_reps` and its progress status before and after: `before` is computed as of the
day before the save (UTC date) and `after` as of the report day, both with
`coaching_progress.assess_at` over the merged six-month sessions, so it works for
proposals saved before this feature and needs no frozen evidence. Each side carries
status, `change_pct`, `median_anchor_reps` and `entered_share`, so the coach can see
whether the rep range actually changed.

Limits, also in the report limitations and `BRIEF`: `after` covers everything trained
since the save, not only the proposed week; a proposal that was never started or was
edited says little about the proposal; nothing here shows that a proposal caused a
change. Without about eight weeks of history before the save, the `before` side reads
`insufficient_evidence`. Under context pressure the oldest outcomes are dropped first
and the omission is recorded. Existing frozen conversations keep their original
evidence. There is no UI for outcomes and no rule that changes a plan.
Tests: `tests/test_coaching_outcomes.py`, `tests/test_coaching_progress.py`.

## Automatic microcycle review (local, 2026-11-08)

A microcycle is one saved plan (one `weeks[0]`); it is not a calendar week and has no
Sunday/Monday rhythm. Before this change only the opening (look-ahead) review was
automatic, and only when a check-in belonged to day 1 of a plan. The closing
(look-back) review is now offered by the logger at the first confirmed pre-training
check-in after a microcycle's last day, whether or not that workout belongs to a plan.

`POST /training/session-checkins` adds `closing_review` (`{plan_id, name, completed_on}`
or `null`) beside the unchanged `weekly_review_eligible`. `session_checkins.closing_candidate`
decides it with reads only, inside the check-in's existing transaction. A microcycle
qualifies when every session in its document has a completion (the same predicate the
host's end-review requires; manual marks count and archived plans are allowed), its last
session started before this check-in but within 14 days of it (older microcycles are never
resurrected automatically), it is the most recently finished one, and no other check-in
has started since it finished. The check-in must have been confirmed before working sets.
That makes one automatic attempt per finished microcycle; the same check-in re-posted
(reload) gets the same answer, a later check-in gets none, and the manual request remains.

The browser (`training/static/session-motivation.js`) then calls
`AICoach.reviewWeek(plan, 'end')` exactly like the manual link: the host's deterministic
conversation identity and the server-owned sequence-zero message mean a review that
already has turns is never resent. At a planned day 1 the closing review runs first and
the existing opening review follows (it can see the closing one in its prior coaching
excerpts). A failure never blocks confirming the check-in, logging or the opening review,
and shows a message with no automatic resend. If training has already started the review
is not run; an existing one is only shown. The result appears in the collapsed
Pre-training check-in card as "Finished microcycle · status" with a link to AI Coach.

The closing prompt and label now say microcycle and point the coach at `progress_summary`
and `proposal_outcomes`. Stored identities (`hevy-fatigue:weekly-review:<plan>:end`) are
unchanged. Tests: `training/tests/test_closing_review_trigger.py`,
`training/tests/test_closing_review_ui.cjs`, `tests/test_coaching.py`, and the mocked
`tools/check_weekly_coaching_browser.py`. Not changed: review evidence, pattern-stress
calendar-week grouping, plan activation or any automatic programming change.

## Skipping a day (local, 2026-11-08)

Until now a day you would not train could only be resolved with "Mark already completed", which reads as
trained, or by editing it out of the plan. Without that the microcycle never finished, so the automatic
closing review (and the manual one) could not run. The Planned workout box on the log page now offers
**Skip this day** beside "Mark already completed": one prompt with an optional note (for example where the
work went instead), local only, never a Hevy call. A skipped day is shown as "Skipped" with its note and
"Undo skip"; the microcycle cards count "N completed · M skipped".

A skip is stored in `mesocycle_completions` with `outcome = 'skipped'` and the optional `note`, so every "is the
day resolved" rule (finishing a plan, the end-review predicate, the next-check-in trigger, builder locks) works
unchanged, while every "was it trained" use (saved-workout and manual-mark counts, first completion date,
progress comparison) excludes it. The closing review's `week_context` adds `skipped_count` and
`skipped_sessions` (`session_id`, `name`, `note`, `skipped_at`) next to `manually_marked_count`, which no longer
counts skips; `plan_completions` and proposal outcomes carry the outcome (`sessions_skipped`, stage
`finished_with_skips`). `BRIEF` and the closing prompt say a skipped day was the athlete's choice and not
trained, is not by itself a failure, fatigue signal or motivation problem, and that its note is the athlete's own
words. A skip is compared with when a check-in was confirmed (not when the workout started), so skipping Day 4,
loading the next microcycle's Day 1 and confirming the check-in starts the review of the skipped microcycle
followed by the new opening review. Proposal-outcome timing is now reported in days
(`days_since_first_completion`). Tests: `training/tests/test_skip_day.py`, `tests/test_coaching.py`,
`tests/test_coaching_outcomes.py`, `training/tests/test_log_plan_selection.cjs`, and the mocked
`tools/check_weekly_coaching_browser.py`. Not included: skipping several days at once, automatic skip
detection, moving a day, or linking work done elsewhere to the skipped day.

## Writing a week as text (removed, 2026-11-28)

Text week entry was removed (#205): the builder's "Write week as text" dialog, the `#` movement search,
`POST /training/api/week-text/preview` and `/drafts`, the callout fields on planned sets (`amrap`, `backoff`,
`ddp`, `myo`, `reps_max`, `drops`, `drops_open`) and movements (`tm_pct`), the builder's "Callouts" line and
the Log page's progression chip. The program builder is how weeks are written. Nothing stored is migrated:
a plan saved while week text existed may still carry those fields, the plan model ignores them, and they
disappear the next time that plan is saved. Editing a plan with a completed day still compares that day in
the current shape, so such plans stay editable, and a real change to a completed day is still refused.
`ts` (top set) is unchanged. The Log page's Preview day keeps working with its own short form.

## AI week proposals in the AI Coach (local, 2026-11-07)

The coach may now end a reply with one `plan-proposal-v1` fenced JSON block when the athlete
asks for a concrete week. `BRIEF` shows the exact format (the example is shared with the parser
and tested against it), limits movements to the report's new `known_movements` (up to 80 ids with
titles, last date, exposure count and saved-plan flag) and forbids weights: loads still come from
the athlete's TS/TM/RPE loading. The coach still cannot apply anything.

The AI tab hides the machine block from the reply text and adds a Proposed week card
(`training/static/plan-proposal.js`, loaded with `training.js` and called through `trainingUrl`):
rationale, a diff against the active microcycle, the sessions, and validation issues. Everything
from the AI is shown as text. Preview is read-only. Save as draft is the only write: it creates one
new inactive microcycle and a provenance row through the logger (`training/docs/training-context.md`),
repeat saves reuse the first, and the athlete reviews and activates it on `/training/microcycles`.
No existing plan is edited and nothing is activated. ADR:
`docs/adr/0001-ai-proposals-become-drafts.md`. Tests: `tests/test_coaching_proposals.py`,
`training/tests/test_plan_proposals.py`, `training/tests/test_plan_proposal_ui.cjs`.

## Weekly coaching call (local, 2026-11-09)

Step 2 of `docs/adr/0002-coach-plan-changes-need-a-tap.md`. Planning now happens in one weekly coaching call
per finished microcycle, like a remote coach's weekly check-in, triggered by the microcycle rolling over rather
than the calendar. When every day is trained or skipped and nothing else is active with days left, the Log page
shows a Weekly coaching call panel above Planned workout and starts the call by itself (`AICoach.reviewWeek`
with kind `call`; the server returns a saved call without resending). The coach reviews the finished week and
lays out the next one as a plan proposal; the card offers Accept as next week, which creates the next
microcycle (program numbering continues) and makes it active on that tap. Run it back repeats the finished week
unchanged without waiting for the AI. Both can be undone from the panel or the AI Coach card until the new week
is trained or edited. If the next week was built by hand first, the call runs at its day-1 check-in and its
suggestions come as plan-change cards. The separate opening (before day 1) and closing reviews no longer start
automatically; saved ones still open, and the builder and Log links now open the call.

Host side: `weekly_coaching` accepts kind `call` (same identity scheme), requires a finished microcycle, labels it
Weekly coaching call, includes any earlier opening discussion and `next_week` (from the logger's
`microcycle_successors`, read-only). The brief tells the coach how to run the call: review, then one
plan-proposal block when no next week exists or one plan-change block when it does; keeping the week the same is
a good answer; a new stimulus or phase is explained and agreed before it is built. The AI tab passes the call
context to the proposal card, so Accept as next week also works there. Daily automatic adjustments are not
built. Tests: `tests/test_coaching.py`, `tests/test_coaching_proposals.py`, `training/tests/test_weekly_call.py`,
`training/tests/test_weekly_call_card_ui.cjs`, `training/tests/test_closing_review_ui.cjs`,
`training/tests/test_weekly_coach_ui.cjs`; mocked browser: `tools/check_weekly_coaching_browser.py` and the
`plan-change-preview` launch entry.

## AI Coach plan changes, applied on Accept (local, 2026-11-09)

Step 1 of `docs/adr/0002-coach-plan-changes-need-a-tap.md`, which reopens ADR 0001. The coach can now
suggest a change to an existing microcycle, including the active one, in a `plan-change-v1` block: swap a
movement, change its sets, add or remove a movement on days not yet trained or skipped. The AI tab hides
the block and adds a Suggested change card (`training/static/plan-change.js`, through `trainingUrl`) that
lists the change day by day. Nothing changes until the athlete taps Accept; the card then offers Undo and
a link that opens that plan in the builder. Reloading a review shows whether a change was applied or undone
and why undo is no longer available. The logger owns validation, the write and the `plan_changes` table
(`training/docs/training-context.md`). The AI never calls a write route, no weight is set, nothing is
activated and Hevy is not contacted.

Coach side: `coaching.live_planning` reads the logger read-only for every message (not frozen with the
evidence): up to five unfinished, undeleted plans with revision and per-day status, this conversation's
accepted or undone changes, and the local exercise library (up to 1000 `[id, title]` pairs from the Hevy
exercise cache), with no weight values. `coaching.messages` appends it after the frozen report as LIVE
PLANNING STATE, except for the first daily-recommendation turn. The brief now says the athlete's own tap
applies a plan change, that holding the plan unchanged is a valid answer, that declined advice is not
repeated without new evidence, and that proposals and changes may use `known_movements` or the
`exercise_library`. Week proposals still save only as inactive drafts; their card link now opens the saved
draft. The builder's library card notes the newest accepted change with a link back to the conversation.

Not in this step: the weekly coaching call that replaces the opening and closing reviews, Accept making a
new microcycle active, Run it back, and creating new custom movements. Tests:
`tests/test_coaching_proposals.py`, `training/tests/test_plan_changes.py`,
`training/tests/test_plan_change_ui.cjs`, `training/tests/test_plan_proposal_ui.cjs`,
`training/tests/test_microcycle_library.cjs`. Mocked preview: `tools/plan_change_preview.py`
(`plan-change-preview` in `.claude/launch.json`).

## Available equipment for the AI Coach (local, 2026-11-08)

The athlete can save the equipment they train with from a collapsible panel at the top of the
AI Coach tab: a fixed checklist of 20 items (`coaching_equipment.CATALOG`; ids are the stored
contract) plus a notes box (1000 characters) for limits such as dumbbell range or no spotter.
Host only: one JSON value under `app_settings` key `coach_equipment`; nothing is written to the
logging database or to credentials. `GET`/`PUT /api/ai/equipment` read and save it. Unknown ids
and over-long notes are rejected with 422 and leave the saved list unchanged. Saving an empty
list with no notes clears it back to not set.

`coaching.build_report` adds `available_equipment` (`status` set with item labels, notes and
`saved_at`, or `status` not_set), so the daily, weekly and review conversations all carry it and
each conversation freezes the list with its other evidence; changes apply to the next review.
Not set means unknown, not none: `BRIEF` tells the coach not to assume a full gym or a bare
room and to ask before a proposal or substitution that depends on it. When set, the coach is
told to propose and substitute only movements doable with those items and notes, to check
`known_movements` against the list because they are past movements, and to treat the notes as
the athlete's words, not instructions. This is advice in the brief only: the server does not
reject proposed exercises by equipment, because Hevy equipment categories are not stored. The
athlete still previews a proposal and saves it only as an inactive draft.

Tests: `tests/test_coaching_equipment.py`. Mocked preview checked the panel loads as not set,
saves, scrolls inside the chat card on a short viewport and reloads with the saved list.

## Plan list order (local, 2026-11-09)

The Microcycle Builder's "Your plans" and "Completed microcycles" cards now sort by plan name,
comparing numbers as numbers (KBR1.1, KBR1.2, … KBR1.10), instead of active-first then most
recently edited. A duplicated week therefore lands in sequence. Only the page display changed:
`GET /api/mesocycles` and the AI Coach context keep their active-first order.

Tests: `training/tests/test_microcycle_library.cjs`.

## Day check-in: motivation and pattern soreness (local, 2026-11-12)

Bug: pre-movement soreness could only be entered on four exercises, matched by exact title
(`Squat, Low Bar w/ Belt`, `Bench Press - Close Grip (Barbell)`, `Overhead Press (Barbell)`,
`Deadlift, Conv. w/ Belt`). Every other exercise, including squat/bench/deadlift variants, showed
no control and no explanation. Plan vs ad hoc, order, timing and saved state made no difference.

Agreed with the user: soreness is a pattern check-in for the day, not per exercise. The Log page's
top check-in (`#sessionMotivationHome`, "Before you train · today's check-in") now holds the
motivation form and a **Pattern soreness** panel: Squat, Press, Hinge, each None–Severe plus
"Pain or injury", always shown whatever exercises are loaded. Exercise cards no longer carry a
soreness control. Press and Hinge are labels for the existing `bench_press` and `deadlift` slots;
storage, routes, 0–3 scale and the unknown-is-not-zero rule are unchanged.

- Every answered pattern is saved, whichever exercises were trained (previously ratings for a
  pattern with no matching exact-title lift were dropped at save). Untouched/cleared patterns are
  omitted. The fatigue readout still uses only sessions containing its own lift; its existing
  21-day pattern pain check now also sees a pain tick from a day without that lift.
- Motivation is unchanged as one answer per workout. On phones the form no longer moves into the
  next working set; each locked set shows "Do today's check-in at the top before working sets."
  with **Go to check-in**, which opens and scrolls to the top check-in.
- While a save is frozen the soreness panel is inert and ignores taps.
- The Recent page's soreness edit (now in the Session Log's Show Details, #198) uses the same Squat/Press/Hinge labels. The Stress page's
  pattern labels (Bench/Press, Deadlift) are a separate feature and were not changed.
- Unchanged: the model trial's own per-movement soreness for untracked movements when the trial is
  enabled (trial inputs must not change mid-trial), session advice pain flag, combined-save flow.
- No separate "not training today" record: the user declined it.

Tests: `training/tests/test_log_soreness.cjs` (rewritten for the panel),
`training/tests/test_mesocycle_ui.cjs` (save rule), `tools/check_training_browser.py`.

## Log page redesign: one exercise at a time (local, 2026-11-13)

Issue #110, from the owner's tablet review (#109) and the agreed mockup. Presentation only: sets, weights,
TS pinning, TM, LSe1RM, low exact RPEs, timers, the check-in rule, save, recovery and microcycle completion
use the same code paths as before.

- **Exercise strip** (`#exStrip`, built by `LoggerLayout.updateStrip`): one card per exercise with
  initials (larger since "Gym fixes"), done/working count, a tick when every working set is done and `SS` for a superset, plus `+`
  to add one. Below 1900px only the picked exercise's card is shown (`data-selected`); the 1900px
  workspace keeps its list, outline and side tools.
- **Card**: name, "Set n of m", the planned note, then one row of buttons: Info, Targets, Warm-up, Swap,
  Superset, Note, Plates (barbell movements only) and ⋯ (unit, rounding, remove set/exercise). The old
  head chips, collapse toggle and grip stay in the DOM but are hidden (the grip shows at 1900px).
- **Sheets** live inside the card (`.exleft` is Info; `.ex-targets`, `.ex-note-panel`, `.ex-plates`), so
  live numbers, stress and the loader keep updating; `openPanel` sets `data-panel` and redraws reopen it.
  Info holds the e1RM/TM/LSe1RM tiles, stress and session advice. Each card also shows a one-line
  "Advice: add a set / drop a set / hold the sets" button (plus the recorded decision) above the chips, painted by
  `SessionAdvice.mount`; it is hidden while loading, on error, while saving and when collapsed, and tapping it opens
  Info at the advice (issue #257). Targets edits each set's planned reps
  (`s.tReps`, also the unticked reps) and RPE target (the existing RPErx control), and the exercise's rest
  in 15-second steps (`exercise_refs.rest_sec`, as before). Note edits `ex.notes`, which is already sent
  to Hevy.
- **Set rows**: Set · Previous (600px and up) · Target (`planned kg × planned reps @RPE target`) ·
  weight · Reps @ RPE · tick. The RPE performed (RPEact) shares the reps box. The tick is empty until the
  set is done; the next set gets an outline only. The second unit, set e1RM and set stress columns are
  hidden.
- **Number pad**: an RPE row (4–10 in halves) above the keys while typing reps sets that set's RPE
  performed; it keeps its height for weights so keys never move. A tap that starts on a weight/reps box
  no longer lets the same tap close the pad if the pad scrolled the box.
- **Moving on**: after the last working set of an exercise, the next exercise with sets left is shown
  (wrapping to a skipped one). Supersets (`ex.ss`, draft only, not sent to Hevy) hand each set to the
  partner with no rest; rest starts once both have done the round (`LoggerLayout.afterSet`).
- **Rest countdown** moved to the header's top-right (`#restPill`): tap for −15/+15/Skip while running,
  or to start the default. The bottom rest block is hidden; its buttons remain as the timer's controls.
- **Plate strip** follows the exercise on screen and shows `Set · kg · lb`, the plates drawn and the plate
  list; tapping opens the Plates sheet. Titles naming dumbbells, kettlebells, cables, machines, bands,
  assisted or bodyweight get no strip or Plates button, except smith machine movements, which are
  loaded with plates like a barbell: they get the strip and Plates button despite "machine" in the title
  and start on the 20 kg bar. The **No bar (plates only)** choice
  (`bar_kg` 0) is a bar that weighs nothing; the plates are shown per side like any other bar.
- **Check-in** folds to one line ("Check-in ✓ · Neutral · Squat none…") once confirmed; tapping reopens it.
- **Finish sheet** (the save confirmation): time, sets and stress, one line per exercise with its best set,
  **See more** (e1RM against the last session from `exercise-state`, stress against the movement's usual
  session window median), and Discard. The model trial panels/results and the long session review are no
  longer shown; the trial still records automatically where a pattern rating exists and its timing is
  unchanged, and the session review is still saved.

## Gym fixes on the Log page (local, 2026-11-14)

From the design review. Presentation and wording only: sets, weights, TS pinning, TM, LSe1RM, low exact
RPEs, timer behaviour, the check-in rule, save, recovery and microcycle completion are unchanged.

- **Rest countdown in the bottom bar.** `#restPill` moved from the header's top-right into the bottom
  bar (`.bar-row`), beside the plate strip, so it stays in sight and in thumb reach while scrolled to the
  sets. It reads larger while running. The header keeps only kg/lb and Menu, so "Log Workout" no longer
  wraps on a 375px phone.
- **Slimmer bottom bar.** The plate strip is two short lines (plates in bold; set, weight in both units
  and bar below) without the drawing; tapping it still opens the plate loader, which draws the plates.
  On a 375px phone the bar is about 133px instead of about 190px; from 900px it is one 77px row. The
  page's bottom padding follows (150px phone, 110px tablet).
- **Larger strip initials.** The strip cards keep their initials (bracketed equipment left out), now
  24px on 76×70 cards on phones and 28px on 100×80 cards from 600px (were 17px/72px and 20px/96px). The
  owner tried full names on the phone preview and preferred initials, then picked this size from a
  mockup. Look-alikes get more letters (`stripLabels`), also approved from the mockup: first the
  equipment ("Squat (Barbell)" SB, "Squat (Safety Bar)" SSB), then the first word's second letter ("Bench
  Press" BP, "Barbell Press" BAP). Exercises without a look-alike keep their short initials.
- **Check-in order: soreness first, Confirm last.** Confirming motivation (the only required answer)
  folds the check-in box, which used to hide the pattern soreness questions below it before they were
  seen. Pattern soreness now sits above the motivation form, so **Confirm check-in** is the last control
  and folds the box with everything answered. The motivation form's own "Pre-training check-in" heading
  is hidden on the Log page (the box's summary names the check-in). Chosen by the owner from a mockup;
  the working-set gate and the saved soreness/motivation payload are unchanged.
  Tapping the button after reopening a confirmed check-in (it reads "Check-in confirmed" and saves nothing
  new) now folds the box too; before, it did nothing, so the box stayed open after a soreness change.
- **Button row hint.** The exercise button row fades at its right edge so buttons past the screen edge
  (Note, Plates, ⋯) read as scrollable.
- **Bigger targets.** kg/lb 44×44, set-type buttons 40×44, row buttons 44px tall, column headings 12px.
  Number pad keys are 52px with 8px gaps, and **Clear moved down to the third row** (order: ⌫, Next,
  Clear, Done) so a slip while deleting can't wipe the field. The pad still measures its own height.
- **Light/Dark follows the dashboard.** `training.js` reads the dashboard's saved choice
  (`localStorage` "theme"). Light or Dark rewrites the pages' `prefers-color-scheme` rules to always or
  never apply, so every /training page and its charts follow it; Auto leaves the phone's setting in
  charge. The legacy settings page keeps its own theme control. The two halves still use slightly
  different dark colours.
- **Wording.** "Finish and save to Hevy" is now **Finish workout**; the saved screen says "Workout
  saved." and the dashboard line says "The dashboard will update shortly" / "is up to date" / "didn't
  update; sync it from Settings" (since shortened, see "Saved screen redesigned") instead of "Monitoring refresh pending". Empty lists say "No recent
  workouts yet." The Microcycle Builder page is titled **Plans**, matching the menu. The server's save
  status texts and the recovery panel's "Saved to Hevy" (a real partial state) are unchanged.
- Asset versions bumped (logger-layout v7, save-recovery v3, training.js v2) so phones fetch the new files.

## Gym-night fixes on the Log page (local, 2026-11-14)

From the owner's first full session on a phone (iPhone) with the merged gym fixes (1a79ac2).

- **Actual RPE is never filled in for you.** Ticking a set with a blank actual RPE leaves it blank and
  records it as `unrated`; the RPE target is no longer copied in (`copied_target` is no longer written by
  the tick, but older drafts and records may still carry it). A TS set still needs an RPE to save, so
  Finish asks for one.
- **Warm-ups are not rebuilt.** Ticked warm-ups still leave the list (and are not sent to Hevy), but the
  exercise remembers the heaviest one done (`ex.warmupDoneKg`); Warm-up then only builds the lighter
  steps still to do, or says they are done.
- **Moving on after the last set.** `LoggerLayout.afterSet` chose the next exercise, but the same tap then
  reached the card's own click handler and reselected the finished exercise. Tick clicks are now ignored
  by that handler.
- **Rest sheet.** −15 / +15 keep the running-rest sheet open, and its title follows the countdown. After
  any sheet closes, real taps for the next 0.45 s are ignored, so a quick second tap cannot land on
  Finish workout underneath.
- **End-of-rest sound.** The beep is booked on the audio clock when rest starts and re-booked after −15 /
  +15, so it is on time even if page timers are slowed; if the audio clock was paused it beeps on return.
  On Safari 16.4+ the page sets `navigator.audioSession.type = "playback"` so the beep is not muted by the
  silent switch. Needs a check on the owner's iPhone, including with music playing.
- **Plates.** 0.5 and 0.25 kg plates added (for weighted pull-ups and small jumps), drawn smaller.
- **No flashing** when rest is over; "Rest over" stays in the accent colour.

- **From the owner's phone photos.** The TM % box in Info was 11px text, so an iPhone zoomed the page
  when it was tapped; it is now 16px (any smaller box triggers the zoom). The number pad no longer
  selects the number (an iPhone drew drag handles that pushed it sideways): the number turns blue and
  the first key replaces it, and the focus ring goes round the whole reps-and-RPE box. The weight-unit
  sheet uses 15px text so its three buttons fit. The doubled "Rest over" box in a photo did not appear in
  the preview once the flashing was removed; to be confirmed on the phone.

Approved on a mockup (2026-11-15) and built:

- **Next rest.** Before rest starts, the rest box in the bottom bar shows "Next rest" over the rest of the
  exercise on screen (its own rest, else the default). It follows the selected exercise
  (`LoggerLayout` calls the page's `onUpdate` hook on every update).
- **Rest sheet.** Before rest: Start (the next rest), "<exercise> rest ▾" (the same sheet as the
  exercise's Rest chip, `openExerciseRest`) and "Default rest ▾". While running: −15 / +15 / Skip, and
  once the time has been changed, "Keep 3:15 for <exercise>", which saves it as that exercise's rest
  (remembered for future workouts) and then reads "3:15 kept for <exercise> ✓". The running rest
  remembers which exercise started it (`training.restEx` in local storage, beside the end time). −15 /
  +15 on their own still change only the rest in progress.
- **Workout clock.** The "Started 4:59 PM · 47 min" line is replaced by a clock beside the title that
  counts every second (m:ss, h:mm:ss after an hour); the start time is in its screen-reader label. It
  sits in the top card, so it scrolls out of view with the title.
- **Progression chip.** Removed 2026-11-28 with week text (#205); it only showed callouts that week text set.

## Tap guard after a sheet closes (local, 2026-11-15)

The gym-night fix ignored every real tap anywhere for 0.45 s after any bottom sheet closed, so a quick ✕ on
the Targets panel after picking RPE, or a quick tick after closing the rest sheet, silently did nothing.
Now only taps inside the area the closed sheet covered are ignored for those 0.45 s (where a double-tap
lands, such as Finish workout); taps elsewhere work at once. Opening a new sheet clears the guard, so a
second sheet opened in the same place (RPE right after RPE) takes its first tap.

## Data-safety fixes (local, 2026-11-15)

From the read-only review of d07b3e9.

- **Force Full Sync keeps what was typed in.** It reads every session's verification status, verified time
  and sRPE (and, for verified sessions, the confirmed modality, confidence, note and duration) before the
  rebuild and puts them back in the same transaction (#380), so no saved copy is needed. A server upgraded
  after an unfinished full sync may still hold `app_settings.full_sync_preserved_sessions`; the next full
  import restores it and only then removes it and the old `sync_full_error_state`.
- **The Log draft can't fail silently.** If the phone refuses to store the draft (full storage, private
  window) the page says once that it isn't keeping the workout, and clears that message when storage works
  again. If the same draft changes in another tab or the home-screen app, the page warns before a tick
  here overwrites it. Messages still use the existing message box at the top of the page.
- **Remove last set asks first** ("Remove set 4 of Squat? It's already ticked as done."), like Remove
  exercise.
- **Advice database setting checked at startup.** `training.config.monitoring_read_path_problem` logs a
  warning when `HEVY_FATIGUE_DB_PATH` is unset or points at a different file from `DB_PATH`. It never changes
  the value (the explicit read-only path is deliberate); production already sets both to the same file.
- **No unversioned training scripts.** draft-transfer.js, session-review.js, session-advice.js and
  stress-charts.js now load with `?v=1`, the Log page loads plan-proposal.js?v=4 (as the dashboard does),
  and the dashboard loads training.js?v=2, so phones fetch new code after a release.

## One local training day (local, 2026-11-16)

Found on 2026-11-15: a check-in saved at 11:35 pm Eastern was missing from AI coach evidence. The logger
stores workout start and end as UTC instants (11:35 pm Eastern on the 15th is `2026-11-16T04:35:00Z`),
and several readers took the first ten characters as the day, so anything after 7 pm (EST) or 8 pm (EDT)
landed on the next day.

`training/local_day.py` is now the one rule for which calendar day a stored timestamp belongs to. The
zone is `TZ` when it names an IANA zone (`America/New_York` in Docker and production compose); without
it, or for a non-IANA value, the server's own local zone is used, which is what `date.today()` read
before. Naive timestamps are UTC (the importer's convention); plain `YYYY-MM-DD` values are already days.
It offers `local_day`, `local_day_text`, `local_today` and `register(conn)`, which adds a `local_day()`
SQL function to a sqlite3 connection (read-only ones included). Host modules import it as
`training.local_day`, logger modules as `.local_day`.

Now using it:

- `coaching.local_evidence` filters logged sets, session reviews, plan completions, pre-training
  soreness, motivation, confirmed check-ins and trial input ratings by `local_day(workout_start)` instead
  of `substr(workout_start,1,10)`. Local exact sessions are dated by their local day, and
  `build_report`'s default report day is `local_today()`.
- `training/progress.py` plots each session on its local day. `progress.html` is unchanged: it only
  receives plain day strings and uses UTC midnight internally as a placeholder for them, which does not
  move a day.
- `importer.py` dates imported Hevy workouts with `local_day` (it read `TZ` itself before, defaulting to
  UTC when unset; with `TZ` set, as in Docker, imported dates are unchanged).
- `training/session_advice.outcomes` (the later-check-in window) and `daily_coaching.prepare` (the
  future-date guard) use `local_today()`.

Left as they are, on purpose:

- `training/log.html` still sends start and end as UTC instants. An instant is exact, it is what Hevy
  receives, and it is part of each frozen save payload and its hash, so changing the format would touch
  the remote write and reconciliation paths. Readers convert it instead. The page already sends the
  browser's local date where a day is needed (trial check-in and session advice `local_date`).
- The model trial: `fatigue_trial.record` compares the supplied local date with the UTC date within
  one day, and trial snapshots and timing are untouched. No frozen record is read differently or
  rewritten; AI evidence only selects which trial input ratings fall in its window by local day.
- The daily same-day cutoff rule is unchanged: daily readiness still sees completed training up to the
  previous day. What changed is that a logger workout at 11 pm now counts as that evening's day (the same
  day the importer already gave the Hevy copy), so it is excluded on its own day and included the next
  morning, instead of slipping one day later. Host daily and pattern models read imported dates and the
  recorded monitoring baseline (run with `TZ=America/New_York`) is unchanged.
- `coaching_stress` already included late report-day sessions, and `coaching_outcomes` still computes
  "before" as of the UTC day before a proposal's save; both are left for a later change.

No deploy step is needed: `TZ` is already set in every compose file and checked by
`deploy/check_config.py`. Tests: `training/tests/test_local_day.py` (helper, Progress date, advice day
at 11:35 pm and 12:35 am Eastern), `tests/test_coaching.py`
(`test_late_evening_eastern_workout_belongs_to_its_local_day`), `tests/test_importer_local_day.py`.

## Log page and phone-fit bug fixes (local, 2026-11-16)

Issues #105, #120, #121, #122, #123 and #124. The visible changes (#105 button, #120-#122) were
approved from a before/after mockup on 2026-11-16.
- **New Hevy exercises in the picker (#105).** A search with no matches now downloads Hevy's exercise
  list again, once per opening of the picker, and searches again, using the existing "Updating your
  exercise list from Hevy" note. "No matches." stays only if the exercise still isn't there. The
  12-hour stale refresh is unchanged. A "Refresh from Hevy" button under "No matches." downloads it
  again on demand ("Checking Hevy…" while it runs).
- **Keyboard over the Targets sheet (#123).** The Targets and Note sheets are pinned to the bottom of
  the screen, so scrolling the page couldn't move them above the phone keyboard. While you type in one,
  the sheet now sits on top of the keyboard (from `visualViewport`), shrinks to the space left, and
  scrolls the box into view inside itself. It drops back when typing ends or the sheet closes. Set rows
  keep the existing page scroll; the number pad is untouched.
- **Key message (#124).** The Log page's missing-key message now says to save the key in dashboard
  Settings, not on the Recent page.
- **iPhone safe areas (#120).** Every page's viewport tag has `viewport-fit=cover`, so the existing
  `env(safe-area-inset-bottom)` spacers work: Finish workout, the number pad's bottom row, sheets and the
  dashboard nav clear the home-swipe strip. Pages don't use a translucent status bar, so nothing moves
  under it; check landscape on the phone.
- **No zoom on small boxes (#121).** Boxes under 16px that made iPhone Safari zoom are now 16px: Plans
  form fields and week text, Stress/Trial dropdowns and date boxes, Progress date boxes and session
  dropdown, legacy settings fields and the dashboard's AI equipment notes.
- **Messages above the bottom bar (#122).** During a workout, `say()` shows messages just above the
  bottom bar (`#barMsg`, `role=status`) with a ✕; everyday ones fade after 6 seconds. Warnings stay until
  dismissed or replaced (`{ sticky: true }`): the phone not keeping the draft, another tab, the motivation
  draft, Finish errors and save problems. A Finish error no longer jumps the page to the top. Before and
  after a workout (no bottom bar) messages stay in the top box. On a phone the save-recovery card hides
  both, as it hid the top box before. `logger-layout.css` is now `?v=12`.
- **Edit plan on a phone (#106).** Edit plan opened the editor below the plan cards, at the bottom edge of
  a phone screen, so it looked like nothing happened. Edit plan, New microcycle, Duplicate microcycle and
  Write week as text now scroll to the editor (`showEditor`); redraws while editing don't move the page.
- **Warm-up memory (#126)** is unchanged: having warmed up heavier than a lowered working weight
  counts as warmed up.

## Log page day preview (local, 2026-11-17)

On the Log page start screen, **Preview day** under the Workout day picker lists each movement,
its sets in short form (e.g. `1x3@8 TS, 2x5@7`) and its note. Opening a different day closes the
list. Pending days offer **Swap** and **Undo** before **Load selected workout**. The swap applies
to this workout and keeps the movement's position, set types, reps, target RPE and TS. Fixed weights
and movement notes are cleared. The original saved prescription is captured for session review.
Finished days that can be selected show a read-only preview. Use the Microcycle Builder for lasting changes.

## Workout stabilization and custom exercises (local, 2026-11-20)

Phone set rows now show last-session weight, reps and actual RPE underneath; missing
values remain unknown. A separate previous-session timestamp prevents an older
e1RM reference session from being mislabeled as the most recent workout. Extra
previous sets remain available in a disclosure. History includes canonical kg
without changing the existing e1RM calculation's pound conversion.

Plate loading always uses kilogram equipment, including custom bars, chains and
no-bar loads. Display-unit changes do not select pound plates or a 45 lb bar. The
loader and strip show exact kg plus whole-pound reference labels (100 kg / 220 lb,
25 kg / 55 lb). Canonical logged weights and configured automatic increments are
unchanged. No-bar explicitly permits the loader even for bodyweight-named movements.
The next unfinished set, including warm-ups, is highlighted; the working-set
check-in gate remains separate. Manual loader pins are labeled.

Exercise selection in Log and Plans offers Create/Duplicate through the shared
exercise-create script. Hevy creates a new identity; duplicates copy compatible
equipment/rest/increment preferences only. No e1RM, TM, TS, history, chart assignment
or completed work is inherited. Creation never automatically adds/replaces a set
or changes a plan. Exercise creation has a separate logger-owned durable journal;
sending/uncertain requests never automatically repost. Explicit reconciliation
requires one full new custom-template match, excluding pre-request catalog IDs.
The remote ID is committed before atomic cache/preferences/completion effects.

Rest settings writes are serialized, failures are visible, and Keep offers Retry
instead of claiming a failed save succeeded. Timer/sheet buttons use manipulation
touch handling. Generic sheets now have Close and restore focus; a new native
dialog is exempt from the prior sheet's ghost-tap area. Training static assets
revalidate with no-cache; the service worker remains network-only and /training/.

The 250 lb low-pin-bench report is not reproduced: the actual table does not
prescribe 250 lb doubles @8 from a 240 lb basis. Saved TS/TM and fixed/manual loads
can differ from the reference being compared. No speculative formula change was
made. Original workout inputs are needed to determine its cause. Music still uses
the existing playback audio session pending physical iPhone investigation; push
notifications are not added. The owner now suspects Wi-Fi for Home Screen failure.
See training-integration.md for the reconciled backlog and archive/training-verification.md
for automated versus physical-device evidence. No deployment occurred.

## Silent rest timer follow-up (2026-11-20)

At the owner's request, rest countdowns no longer create an AudioContext, request
a playback audio session or schedule beeps. The visible countdown, per-exercise
rest, adjustments, Keep/retry, completion indication and supported vibration
remain. This supersedes the preceding note that playback mode was unchanged.
Reload the Log page after a future authorized release to replace any already-open
page running the old audio code. No deployment or lock-screen alert feature is
included; physical iPhone/music acceptance remains outstanding.


## Owner acceptance and UI follow-up (2026-11-22)

PRs #155/#156 are merged with passing hosted tests/container checks. Brian confirms
the server is current, timer leaves music alone, rapid timer taps do not zoom,
history works (presentation could improve), loader and menu closing work, and rest
persists. See archive/training-verification.md for release links and evidence boundaries.

Local follow-up replaces Start from with exercise search in Log/Plans and reserves
the timer Keep row to stop +/- controls moving. Not committed, pushed or deployed;
phone and real-Hevy creation acceptance remain open in
[#157](https://github.com/bross84/hevy-fatigue/issues/157).
#109/#110/#130/#149 were updated without closing their remaining scope.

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

Owner approved a before/after mockup on 2026-11-25. Every page now uses one navy
palette, one button shape and one close button.

- **Shared theme file.** `training/static/theme.css` holds the training-page
  palette and header/nav/card styles that were pasted into seven pages. Log,
  Plans, Recent, Progress, Stress, Trial and RPE Charts link it; page-only rules
  stay inline. The 16px dropdown and inline-flex back-link fixes now apply to
  every page. training.js still rewrites its prefers-color-scheme rules for a
  saved Light/Dark choice.
- **Log colours.** The grey `.workout-log` override in logger-layout.css is gone;
  the Log page uses the shared navy like every other page.
- **Dashboard, Docs, Diagnostics.** The dashboard's workspace palette (grey) now
  uses the navy values under its own variable names, and `--on-accent` sets the
  text on accent-filled buttons (dark on the light-blue dark-mode accent). Docs
  and Diagnostics use the navy values and follow the saved Light/Dark choice.
  The dashboard's buttons are 44px tall with 10px corners. A selected option is
  always the filled accent; before, some selected options were near-white on
  white in light mode.
- **One close button.** Every Log sheet and panel, the exercise create/copy
  window, the Plans windows, both side menus, the exercise search and the
  dashboard check-in use the same 44px ✕ (`.close-x`, aria-label "Close"),
  top-right. The exercise search's "Cancel" became the ✕.
- **Last session on a phone.** Under 600px the per-set "Last time" lines are
  gone. (Superseded 2026-12-13: see "Log screen: Finish, stats, lb figure and last
  time" below.) Tablets and computers keep the Previous column.
- **Exercise search.** "+ New exercise" and "Copy exercise" sit in their own
  dashed row above the results (Log and Plans). The windows they open keep their
  "Create exercise"/"Duplicate exercise" titles and behaviour.

No data, saving, credential, monitoring, trial or Hevy-write behaviour changed.

## Local exercise catalog (2026-11-25, local; #168)

- New `local_exercises` table in the logging database (RACKBOOK_DB_PATH). Every exercise has a
  local ID; `hevy_id` only links it to the Hevy copy. `origin` is `app` (created here) or `hevy`
  (copied from the Hevy catalog).
- **Create/Duplicate exercise** commits the local record in the same transaction as the
  `sending` journal row, before Hevy is contacted. Hevy's ID is stored on the local record only
  after Hevy confirms it (or a full-match reconciliation finds it). A rejected or uncertain attempt
  keeps the local record with no Hevy link.
- **Accepted without an ID (#214).** The live create reply has not always matched Hevy's
  documented `{"id": 123}`. The client reads the ID from the nested and bare forms too; when
  Hevy accepts the request but no ID is readable, the app runs the read-only full-match lookup
  straight away instead of waiting for **Check creation status**, and logs only the reply's shape.
- After a rejection, **Edit and try again** now keeps the same creation ID, so the app's copy is
  updated and resent on the athlete's tap instead of leaving a second copy. Sending/uncertain
  attempts are still never resent automatically.
- **Exercise sync** (`POST /training/exercises/sync`) copies the whole Hevy catalog into
  `local_exercises`, with type, equipment and muscles, matched on Hevy ID; local IDs never change.
  Startup gives existing cached and previously created exercises local records.
- `GET /training/exercises/local` lists the local catalog (`in_hevy`, `creation_state`);
  `GET /training/exercises` also returns `local_id`.
- Unchanged: workouts, plans, references and history still use Hevy exercise IDs; the picker still
  lists exercises from the Hevy cache; HEVY_WRITES_ENABLED=0 still blocks creation. Moving
  workouts to local IDs is #145.

## Shared page menu (2026-11-26, local; #128, #135, #167)

Owner approved phone and computer mockups on 2026-11-26. Every page now gets
around the app the same way Log and the dashboard already did.

- **Phone and tablet (under 1100px).** Recent, Plans, Progress, Stress, RPE
  Charts, Trial, Docs and Diagnostics replace their grid of link buttons (and
  "More") with one Menu button next to the page title. It opens the same grouped
  slide-out list as Log, with the current page marked and the ✕ to close.
- **Computer (1100px and wider).** The same list stays open down the left side,
  and the page uses the width beside it instead of a centred 1120px column.
- **Docs.** The "Today / Docs" tabs and "← Dashboard" link are gone; the app
  menu is on the left and the document contents list sits beside it. Its ☰
  button still opens the contents on a phone.
- **Diagnostics.** The "Back to Dashboard" link is replaced by the menu. Its
  input tables no longer make the phone page scroll sideways; Docs' reference
  tables scroll inside themselves on a phone.
- Log and the dashboard are unchanged. The menu's contents are unchanged and
  still come from `training/static/app-menu.js`; Model trial stays out of it.

No data, saving, credential, monitoring, trial or Hevy-write behaviour changed.

## Trial switch moved to Settings; old settings page retired (2026-11-26, local; #132)

Owner approved the mockup on 2026-11-26.

- **Settings** has a new "Performance model trial" card next to Engine Diagnostics. It holds the on/off
  button, the current state (On / Off · optional), a "View trial results →" link and the folded
  trial history. It replaces the plain "Training settings and performance model trial" link.
- **The old settings page** (`/training/legacy`) is removed; its address opens Settings. Nothing
  on it was needed elsewhere. The Hevy key was already managed in Settings. Exercise sync is in
  Log and Plans. Its Theme menu changed only that page. Its kg/lbs choice was broken: lbs saved a
  value the Log page doesn't read. Log's own kg/lb toggle is the one that works.
- The trial setting is stored by the training app, so a trial that was on stays on. Recording,
  timing, results and frozen trial records are unchanged.

## TS trend tracker counts every marked top set; model trial off (local, 2026-11-26)

- The Stress page's Performance & soreness tracker (`training/fatigue.py`, now `ts-trends-v4`)
  counts every marked TS toward its 12-session baseline, whatever the reps or RPE. Each TS's
  e1RM already converts reps and RPE with the chart. v3 counted only top sets with the same reps
  and RPE within one point of the latest, so wave top sets (1@7, 1@8, 3@7, 2@8.5) restarted the
  count: Brian's low-bar squat showed 1 of 12 after six weeks, 4 of 12 under v4. The 12 sessions,
  6-versus-6 medians, 3% thresholds, BW/soreness pairing, 21-day reset and every suggestion rule
  are unchanged. Server message wording says "marked TS sessions" instead of "comparable".
  Frozen trial snapshots keep their stored v3 output. Tests: `training/tests/test_fatigue.py`.
- Brian turned the performance model trial off in Settings on 2026-11-26 (live setting; v0
  records kept). It could not score his changing top sets: 0 of 12 on every movement. A v1
  redesign (per-session e1RM from every rated set, personal check-in range, combined score) is
  parked in `docs/archive/trial-v1-plan.md`, pending a read-only look-back in 6–8 weeks.
- Not deployed. Stress page wording updated with Brian's approval: the counter reads "N / 12 marked
  TS sessions" and the help text says "12 marked-TS sessions ..., at any reps or RPE".

## Joint baseline and coaching calls (local, 2026-11-26, #154)

`joint_baseline.py` (host, monitoring-owned) gives each joint region a usual rating:
the most common check-in rating over the previous 28 days, from at least 7 normal-day
check-ins, ties to the lower rating. Above-usual check-ins inside a flagged stretch are
excluded from usual, so a lasting flare cannot become the baseline. Usual rises only on
a recorded "new normal" decision (older days are floored at the accepted level) and
falls on its own. A session is a check-in: 3 of the last 7 check-ins within 14 days
above usual is a notice (call due, region lifts held); 5 of the last 10 within 21 days is
a review call. New normal and make a change restart the count; carry on covers the call
until its date (default 7 days) unless a rating reaches 3; not now keeps the banner and
hold. Decisions are stored in host table `joint_call_decisions` (one row per region,
idempotent request ID, frozen evidence). Routes: `GET /api/joint/status`,
`GET /api/joint/evidence`, `POST /api/joint/decisions`, `POST /api/ai/joint-calls`
(`joint_coaching.py`, frozen conversation with `joint_context`). A due joint call is also
folded into the weekly coaching call as `monitoring_context.joint_call`. The daily coach
receives `daily_context.joint` and the BRIEF treats a steady usual rating as background.
The logger reads host status in `training/static/joint-hold.js` to show a hold note and to
flag added-set advice; planned weights, TM, TS pinning and server advice records are
unchanged. Movement evidence compares the first check-in after days with a lift
(imported `workout_logs` plus logger `logged_sets`, read-only) with other check-ins over
84 days; lines need 3 after-lift check-ins and are early reads below 6. The 3–4 Joint
Advisory and the fatigue trial's own joint rule are unchanged. Mocked preview:
`python -X utf8 -m uvicorn tools.joint_preview:app --host 127.0.0.1 --port 18154`.

## Old 5/3/1 designer backend removed (2026-11-27, local; #136)

Owner decision on #136. The training routes behind the retired 5/3/1 designer (programs, tiers,
cycles, days, slots, active blocks, `/settings/tm`, `/settings/wm-pct` and
`/exercises/{id}/e1rm`), `training/program_parser.py`, `working_weight`/`bbb_weight` and their
tests are gone; `docs/training-routes.txt` is updated. Kept: `training/training_max.py` (TS/TM
behaviour unchanged), the old planner tables and rows (rollback material), and the Joker math in
`training/wave_math.py` for the planned Joker set type (#185). No page called any of it.

## Unused host API routes removed (2026-11-27, local; #140)

Owner decision on #140. Ten host routes that no page, test or tool called were removed from
`main.py`: `GET /api/sync/last-sync`, `GET /api/settings/calibration`,
`PUT /api/settings/v2/training-state`, `PUT /api/settings/v2/conditioning-scale`,
`POST /api/admin/backfill-sessions`, `GET /api/readiness/history`, `GET /api/stress/history`,
`GET /api/stress/{date}`, `GET /api/workouts/summary` and `POST /api/exercises/rename`, along
with their now-unused request models. Kept on purpose: `/api/workouts/recent` (the export feed
for `tools/replay_recommendations.py`), `GET /api/stress/patterns/{date}` (called directly by
the original switch-over's release check, since removed) and `/api/ai/chat` (legacy compatible). Settings values,
stored data and every screen are unchanged. Older entries in `docs/archive/plan-log.md` and
`docs/archive/stage-gated-plan.md` that describe adding these routes are historical.

## Chart buttons and Log colours (2026-11-27, local; #174, #133, #131)

Owner approved the mockups on 2026-11-27. Chart option groups on the dashboard (Volume · Fatigue,
Per-pattern) and on Progress share one style: a grey track (`--chip`) with the selected option as a
white chip, 34px on a computer and 40px on touch screens. Each card's groups sit on one row
(`.chart-controls`). Range labels are short (4W, 8W, 12W, 1Y) with full names as labels/tooltips.
Progress zoom buttons are one group (← − + →); Reset appears only after a zoom or pan, and the help
line is "Drag to zoom." (the full gesture help stays for screen readers). The Movement stress page
was already reworked in #173. Log: RPE 9–10 and finish-screen drops use `--hard` (#b4530a light,
#e0874a dark); swipe-delete, finish-dialog border and finish dots use theme colours.

## Microcycles wording, Docs contents and shared status colours (2026-11-27, local; #134, #167)

Owner approved on 2026-11-27. In the owner's terms a plan is a full (~6-week) block and a microcycle is
one week, so the one-week page is now **Microcycles** in the shared menu, dashboard sidebar, page title,
buttons and messages (routes, ids and API names are unchanged; a real block grouping is #187). On phones
the editor's set rows share the width (`22px repeat(3,minmax(0,1fr)) 34px 32px`), the weight heading
shortens to the unit, and TS and remove stay in view without sideways scrolling. Docs replaces its
fixed contents sidebar and phone ☰ button with one sticky "On this page" dropdown; picking a section
jumps there and closes it. The status colours (`--danger`, `--danger-bg`, `--ok`, `--ok-bg`, `--warn`,
`--warn-bg`, `--hard`) now live in `training/static/theme.css` instead of being repeated per page;
values are unchanged. `theme.css` is v=3 and `app-menu.js` v=4.

## Sync outcome service, glossary and archived plans (2026-11-27, local; #148, #150, #142)

- **#148:** `main.run_incremental_sync(db)` runs one incremental sync and returns its own outcome
  (`already_running`, `complete` with the importer result, or `failed`) without raising. `POST /api/sync`
  wraps it with unchanged responses. The post-save monitoring refresh in `training_integration.py` uses
  it, so a sync that was already running leaves the save pending instead of reading another run's
  result. The one-process rule is recorded in `docs/release-and-rollback.md` and beside the Dockerfile CMD.
- **#150:** `GLOSSARY.md` explains the host app vs training app and the three meanings of "fatigue"; Microcycle/Plan follow the owner's terms.
  The same-named logger files were renamed later (#313, below); the host lifespan change is described below.
- **#142:** old plan logs and backlogs moved to `docs/archive/`; open work lives in GitHub issues (ideas
  still wanted are #188 to #194). The parked hypertrophy design is `training/docs/hypertrophy-design.md`.
  `training/docs/training-context.md` no longer describes the retired standalone container on 8126.

The host now uses a lifespan to call the existing `startup()` before starting and sharing
rest alerts, then stops alerts on shutdown. The mounted training app still initializes explicitly
through `startup()`; its standalone lifespan is separate. Disposable preview fixtures
run after host startup in registration order.

## Movement Trend on Exercises and quiet auto-sync (2026-11-27, local; #197, #195)

Owner approved the mockups on 2026-11-27. The Movement Trend card moved from the Workouts tab to the
Exercises tab (after Exercise Names — Needs Review); its search, metrics, window and chart are
unchanged, and the theme redraw now follows it. The dashboard runs a quiet incremental sync when it
opens and whenever it becomes visible again, at most once every five minutes (`hevy_last_sync_iso`
in local storage, also set by Sync Now and the check-in sync), skipped without a Hevy key or while
another sync runs. A small top-bar note shows Syncing… / Synced N min ago / Sync failed · Retry;
cards redraw only on the first sync after opening or when new sets arrived. `POST /api/sync` now
also returns the importer's `new_sets` and `error` when present (additive).

## Session RPE at Finish and the feel check (2026-11-27, local; #199)

Owner-agreed design (see #199). The Log page's Finish workout box has an optional **Session RPE** row.
As of 2026-12-13, Finish and Session Log → Edit offer Easy (4), Normal (6), Moderate (8) and Hard (9). Tap again at Finish to clear. Older values remain exact until replaced. The value is carried in the frozen save as
`session_rpe` (omitted when blank so older saves keep their hash; a frozen retry shows its value read-only),
validated by `WorkoutEntry`, never sent to Hevy, and recorded at finalize in the logging table `session_rpe`
(`training/session_rpe.py`). The host importer (`importer.logged_session_rpe`, read-only) and the post-save
monitoring refresh fill `WorkoutSession.srpe` only when it is empty; a re-import no longer wipes an existing
sRPE on an unverified session, so a dashboard value wins.
`srpe_modifier.py` is the feel check inside `calculate_stress_scores`: for each set-scored session (not
conditioning/cardio, not before app setting `srpe_modifier_start`, set at first startup to the local date),
gap = sRPE − mean rated-set RPE (host-imported RPE, or 10 − RIR); with at least 5 earlier rated sessions, the
usual gap is the mean of the last 10 within 56 days; central stress changes by 5% per point of difference,
capped at ±15%. Peripheral and pattern stress are unchanged and sRPE × minutes is not used. Session details
return `srpe_adjustment` (note shown when the difference is at least half a point and the adjusted central),
coach session lines carry the note, and the weekly call gets `monitoring_context.session_rpe`
(`consistently_easier` = at least 3 recent rated sessions, three quarters easier than usual). Unrated sets
behave as before. Frozen trial records and the daily/pattern fixture are unaffected (no sRPE in them).

## Replace a movement in the Microcycle Builder (2026-11-28, local, #204)

On a pending day, **Replace** opens the same movement search as **+ Movement**.
The search excludes movements already on that day. The choice stays in the same
position and keeps the set count, reps, target RPE, set type and TS. Fixed weights
and movement notes are cleared. The new movement uses its own RPE chart assignment.
Those defaults match an AI Coach swap with no explicit replacement sets or notes.

The builder keeps the choice in its recoverable draft until **Save microcycle**.
Trained and skipped days stay locked, including when a day is finished elsewhere
after the draft was opened. Other pending days in a started microcycle remain editable.

## Planned rep ranges (2026-11-29, local; #203)

The Builder accepts an optional maximum for each set. `+ Set` duplicates the
previous prescription and leaves the new set's TS box clear. In the plan JSON,
`reps` is the fixed target or minimum and `reps_max` is present only for a range.
Log shows both bounds and starts the actual reps field empty. The upper bound
supplies weight, planned stress and pre-training recommendation inputs. Checked sets use the reps
performed and actual effort. Session reviews preserve both original bounds.
AI Coach and the weekly call read and propose ranges. They may suggest more
load in prose after one comparable session with all prescribed working sets
at the top and entered effort at or below target, subject to recovery and
joint evidence. Plan proposals and edits retain their existing acceptance flow.

## Exercise Metrics trends (2026-11-29, local; #190)

Both Exercises badges compare the latest two qualifying sessions with the
two before them, using sessions within 90 elapsed local days. Load uses each
session's heaviest working set with positive weight and reps. It requires no
RPE and changes direction with any difference
in the medians. The e1RM badge uses the same best per-session estimate as the
Movement Trends chart for verified Hevy-imported sessions, including its
weight-and-reps estimate when effort is missing. It uses the +2.5% and −5%
classification thresholds. Both badges show a count when fewer than four
sessions qualify. The coach's e1RM evidence retains its own 28-day comparison.
Chart range buttons leave both badge comparisons fixed.

## Exercise detail and builder trends (2026-11-29, local, #212)

Opening an exercise displays its Movement Trend chart at e1RM and 6M. Top Set,
Avg Weight, Volume and the window controls stay available inside the detail.
Back returns to the exercise list and restores the standalone chart selection.
The program builder shows Load and e1RM beneath each movement name, including
eligible-session counts when history is sparse.

## Program Builder weight settings and set entry (#217)

An alternate e1RM source is selected explicitly for a planned movement. Log
uses that movement's eligible historical e1RM for the configured e1RM or TM
basis. The regular 90-day cutoff applies. If the selection has no usable
history, Log asks for a starting weight. The trained movement keeps its
identity, Previous sets, TS records and its own LSe1RM calculations.

The builder can override the weight basis and LSe1RM for a planned movement.
Existing plans inherit Log preferences. The set controls sit above the rows
and can copy the last prescription up to the 50-set movement limit.

## Per-movement microcycle volume and top-set history in AI coach evidence (#210)

The coach could not say whether a movement was stalling or how much of it had been done:
the report held only whole-body set counts per rolling 7 days and lifetime totals, and the
28-day e1RM comparison needs three recent and two earlier exposures, which a lift trained
once a week reaches only after five or six weeks. `coaching_microcycles.py` adds a pure,
read-only `microcycles` block to every exercise in `build_report` and a top-level
`microcycle_summary`. It makes no Hevy request, database write or new table.

Sessions are grouped by the planned microcycle they were completed under
(`mesocycle_completions`, read once with the rest of the local evidence). Sessions logged
outside any plan are grouped by Monday-start calendar week and marked `source:
calendar_week`, so the coach is not told a calendar week is a microcycle. Each exercise
keeps its latest six rows (one block), oldest first, as column-based arrays described in
`microcycle_summary.description`: sessions, sets logged, `planned_sets` from the saved plan
(skipped days excluded, warm-ups never counted, null when the plan or movement is not
available), total reps, and the heaviest set with its reps, RPE and whether that RPE was
entered rather than imported. The trend label is `exercise_metrics.load_trend`, the rule
behind the Exercises tab (heaviest working load of the latest four sessions in 90 days),
so the coach and the athlete read the same label; `same_load_streak` counts the latest rows
at one top load. Weighted bodyweight lifts are included by their added load; no max is
invented. `microcycle_summary` lists up to eight microcycles with planned, completed,
skipped and pending sessions and working sets, so an early-closed week reads as incomplete.

The daily interpretation now carries `microcycle_summary` and the latest four rows per
movement seen within 28 days (the frozen daily evidence budget stays 36,000 characters).
Under context pressure the history is cut to the latest three rows after the per-exposure
progress points and the omission is recorded; load trends stay.

`BRIEF` tells the coach to use these for the Volume bullet, to treat pending or skipped days
as incomplete work, and to say the trend is unknown when there are fewer than three rows or
`load_trend` is `insufficient_evidence` instead of calling a movement fine. Counts are sets,
not hard-set or per-muscle volume; the report limitations say so. Daily, pattern, trial and
stress models, exact RPE and the same-day cutoff are unchanged. Tests:
`tests/test_coaching_microcycles.py`, `tests/test_daily_coaching.py`.

## Finish comparison and next-day load (2026-11-29, local, #208)

**Finish workout → See more** compares checked-set stress with usual training
and e1RM with the previous session. **Going into tomorrow** shows what share of
the rolling seven-day load for those movements comes from this workout and names
the largest contributors. This estimates training load. Readiness for tomorrow
uses the dashboard's next-day check-in and monitoring data.

Log ends at the save confirmation and Recent shows the saved sets. The standalone
Session review was removed from both screens. Captured prescriptions and recorded
set evidence are still available to coaching and the read-only review API.

## Scoring sessions by content (2026-12-05, local; #200, #201)

Owner decisions are recorded in #200 and `docs/research/201-stress-for-cardio-and-unrated-sets.md`.
`session_scoring.py` owns the rules. They apply from app setting `session_labels_retired_start`,
which is set at first startup to the local date. Earlier days keep the label rules, so their
numbers never change.
- A lifting set is a set whose exercise is not conditioning (the per-set flag, or the mapping for
  older rows). Only rated lifting sets (an RPE above 0, or an RIR) add stress. Unrated ones are
  left out: there is no estimate from a recent best or the Wendler formula, and no Hypertrophy
  fallback. A session with any lifting sets is never scored by sRPE × minutes.
- A rated set also needs a weight until the `bodyweight_sets_start` day (#392): before it, a set
  with no weight adds no stress although it counts as scored. From that day it is scored from RPE
  and reps alone; see "Bodyweight sets, and body weight in pull-ups and dips" below.
- A session with no lifting sets (run, ride, class, circuit) counts as sRPE × minutes ÷ the
  conditioning scale (29), once it has both. Until then it counts as nothing: no prompt and no
  assumed effort. Session RPE is entered through Session Log → Edit. Its exercises' Knee, Hip,
  Push and Pull mappings spread the stress (Pathway 2). With no pattern share it uses the whole-body
  30/70 split (Pathway 3).
- Verification and the label are ignored for these days. The importer marks such sessions
  verified, and startup (`verify_retired_days`) does the same for pending ones. This keeps them in
  Exercise Metrics, which reads verified sessions only. The #199 feel check applies only to
  sessions with lifting sets.
- Workouts tab: the Verification Queue is gone. Session Log filters are All, Lifting, Cardio and
  classes, and No session RPE. Rows show no label, status badge or confidence. A chip shows
  "N of M sets not scored: no RPE" or "Not counted yet: add a session RPE under Edit".
  Edit has Duration and Session RPE only, and saving a pending older session confirms it, with the
  old checks. `GET /api/workout-sessions` adds `lifting_sets`, `scored_sets`, `unscored_sets` and
  `scored_by` (`sets`, `srpe_minutes`, `not_counted`, `before_change`). Session detail adds
  `scoring` on these days. The verify route accepts a missing `modality`.
- The dashboard's Recent sessions, the coach's session lines and the coach context preview no
  longer show a label. The diagnostics snapshot still lists stored values.

## One workout list: Recent merged into the Session Log (2026-12-05, local; #198)

Owner decisions (2026-12-05): keep the dashboard's Workouts tab, show warm-ups only for workouts saved
in this app, start saving workout descriptions, and list everything in the order it was done. The
owner approved the mockup before building.
- `/training/recent` and `training/recent.html` are retired. The route redirects to `/#workouts` so old
  links and home-screen shortcuts still land somewhere useful. "Recent" left the shared menu and the
  dashboard sidebar. Log's "See it in Recent workouts" became "See it in Workouts", and the save
  recovery hint now points to the Workouts tab after a sync. `GET /training/hevy/workouts` stays (unused
  by pages now).
- Show Details lists exercises and sets in the order done. The detail route orders `workout_logs` by
  row id, which follows Hevy's order because each import rewrites a workout's sets. Exercise Summary
  is no longer alphabetical. It shows the workout description at the top, each exercise's notes, and
  "Sets, in the order done":
  - A workout saved in this app is drawn from the training app's own record through read-only
    `GET /training/workout-record/{id}` (`set_log.workout_record`). It shows warm-ups as "W" chips,
    "planned N · did N" with the exact RPE (including values Hevy drops), and "no RPE" for unrated sets.
    Notes match by exercise template ID. Nothing is copied into the host database.
  - A workout logged only in Hevy shows its imported working sets (`@RPE`, RIR read as 10 − RIR, or
    "no RPE").
  - Edit soreness appears when the training app reports `soreness_editable`. It reads and patches
    `/training/workout-soreness/{id}` as Recent did, so ratings stay in the logging database.
- Import: `workout_sessions.description` (added by `init_db`) stores Hevy's workout description, and
  `workout_logs.notes` now stores each exercise's notes. Both apply to workouts imported from now on.
  A full sync fills older ones.
- Known gap, closed by #231 (2026-12-31) for new workouts: stress read Hevy's RPEs, so a set rated below 6 (or 6.5)
  in the app showed "did 5.5" here but counted as unrated for stress. Earlier workouts still do.

## Local-first workouts: this app saves first, Hevy keeps a backup (2026-12-05, local; #145 Phase 1)

Owner decision (ADR 0003): the server is the source of truth for workouts saved here. Hevy still
receives every workout, but afterwards, from a background worker.

- Saving never waits on Hevy. Finish shows "Saved · backing up to Hevy", then "Saved · backed up to
  Hevy" (or "Hevy backup is off" while `HEVY_WRITES_ENABLED=0`). A Hevy outage or a missing key leaves
  the workout saved and queued. Nothing is sent twice: a send that may have reached Hevy becomes
  "needs a check" and only the athlete's **Check Hevy** or **Send again** tap can move it.
- Local records are filed under a **record key** (the save's UUID); the Hevy ID is only a link
  stored with the save. Older workouts keep the Hevy ID as their key. Columns still called
  `hevy_workout_id` hold the record key.
- Hevy edits to a workout saved here are accepted unless this app has unsent changes (then this app
  wins and a note says so). Exact RPEs below Hevy's floor are kept when the set still lines up.
- Deleting a workout (here or in Hevy) archives it. The Workouts tab has an Archived section with
  **Restore**. A full sync keeps workouts Hevy does not have yet, never brings back archived ones, and archives workouts
  Hevy confirms it has deleted (#380).
- History for exercise state, Progress and stress includes this app's own not-yet-backed-up
  workouts exactly once, and falls back to this app's sets when Hevy cannot be reached.
- Unchanged: same-day cutoff, missing-data rules, trial model timing, frozen trial records, host and
  logging databases kept separate, `HEVY_WRITES_ENABLED` defaulting to 0.

## Local-first exercises: new exercises work before Hevy has them (2026-12-06, local; #145 Phase 2)

Owner decision (ADR 0003, Phase 2): creating an exercise saves it here at once. It can be picked and logged
immediately; the Hevy copy is added later by the same background worker that backs up workouts.

- Creating an exercise no longer calls Hevy or needs `HEVY_WRITES_ENABLED`. The exercise keeps its **local ID** in every
  record; older exercises keep their Hevy ID. Hevy is asked about an exercise (its history, a workout that uses it) by
  its Hevy ID once Hevy has it. Until then a new exercise has local history only.
- A workout that uses an exercise Hevy does not have yet is saved normally and waits in the queue ("Waiting for the
  new exercise to reach Hevy"); it goes out right after the exercise does.
- If Hevy does not confirm an exercise it shows "Hevy needs a check". Nothing is posted again automatically; the
  athlete's **Check Hevy** (read-only look) or **Send again** tap moves it.
- A new exercise keeps the name given here. Hevy keeps whatever name it was first sent with.
- Unchanged: Hevy-imported inputs, same-day cutoff, missing-data rules, trial timing, frozen trial records,
  separate host and logging databases, `HEVY_WRITES_ENABLED` defaulting to 0.

## Local-first reads and the Hevy switch (2026-12-06, local; #145 Phase 3)

Owner decision (ADR 0003, Phase 3): the Log page and history work from this server's own data, and Settings has a
**Hevy backup** switch.

- Recent workouts, exercise state, progress, movement stress and the picker no longer need Hevy to load. Recent shows
  workouts recorded here (exact RPEs and warm-ups included) and older Hevy-only workouts from the dashboard's imported
  data (working sets only, as imported).
- Settings → Hevy backup: **On** (default) backs up and imports; **Paused** and **Off** send and import nothing and keep
  the queue, which resumes on **On**. The card shows how many backups are waiting, need a check or were rejected.
  Saving is the same in every mode.
- While Paused or Off, Sync Now and Force Full Sync say so and change nothing (Force Full Sync never wipes).
- Unchanged: Hevy-imported inputs, same-day cutoff, missing-data rules, trial timing, frozen trial records, separate
  host and logging databases, `HEVY_WRITES_ENABLED` defaulting to 0.

## Rest alerts (#237, fixes #236)

On Log, the bottom row of the idle Rest timer sheet enables a notification for
this device. On iPhone, open the installed Home Screen app and grant notification
permission. Starting a rest sends its remaining seconds to the training app. Adjustments
and reload replace the pending alert for that subscription. Skip or stop cancels
it. Only the initiating device is scheduled. There is one completion notification
and no advance warning. Tapping the notification opens or focuses the Log page.

The mounted host starts the delivery worker after logging initialization. The training app
stores subscriptions and alerts beside its existing logging tables. The worker
claims a due row before network I/O, makes one attempt, and expires rows over
60 seconds late. A 404 or 410 removes the dead subscription. Delivery needs a
connection and device permission. Sound, Silent mode, Focus and Watch routing
follow device settings. The page itself stays silent. The lock screen shows a
notification when rest ends, without a running countdown.

Rest alerts follow-up (#254): the alerts row is in both the idle Rest timer sheet
and the running-rest sheet (−15 / +15 / Skip / Keep), and turning alerts on during
a rest schedules that rest immediately. When the server has lost the device's
subscription the rest-alert PUT returns 404; `RestAlerts.sync` then removes
`training.restAlertEndpoint` and the page shows "Rest alerts stopped on this
phone. Turn them on again." Other sync errors stay quiet. The server logs warnings
for non-2xx deliveries and removed subscriptions (status code or exception class
only), for a startup with the recording sender, and when a new VAPID key file is
generated. A regenerated `rest-alert-vapid.pem` means every phone must turn
alerts on again. The page stays silent.

Skip rest placement (#255): while a rest runs, the bottom bar shows a plain, muted
"Skip rest" button first, then −15 and +15; the accent `#restMain` button is hidden
then and keeps its place only for Start (idle) and Dismiss (rest over). The header
pill's running-rest sheet styles Skip like −15 / +15. Skipping from either place
shows "Rest skipped" with an Undo button for five seconds. Undo restores the
remaining time, rest total and exercise, restarts the timer, saves, and schedules
the lock-screen alert again. Starting a new rest or ticking a set clears the
pending undo. Rest-over Dismiss, Keep, saved rest times and the silent timer are
unchanged, and no stored keys changed.

## Week in review card and next-week guidance (2026-12-07, local)

Dashboard gets a **Week in review card** (`#weekly-review-card`, `static/weekly-review.js`), replacing the
old weekly-review notice. It appears once a microcycle is closed out (every day trained or skipped) and reads
entirely from computed data — sessions, working sets vs. the last full week, tiredness/joints min–max, sets
per microcycle, stress vs. usual per pattern, lift trends — never from the AI. Opening the Dashboard never
starts a call.

A **Next week** section below it is a permanent, embedded conversation with the weekly coaching call — not a
summary with a link out to the AI Coach tab. It renders every turn of the call's own conversation inline (the
same chat bubble styling as the AI Coach tab, via the AI Coach tab's own `_aiMarkdown`/`_aiEscapeHtml`
renderers, now parameterized to take an explicit reference list instead of always reading the AI Coach tab's
currently-open review) and a reply box the athlete can type into right there; the call's own first turn (its
fixed instructions, not something the athlete said) is never shown as a "you" bubble, only its reply. Sending
a reply posts to the conversation's existing `/api/ai/conversations/{id}/messages` route with
`expected_sequence` set to the turn count already read (same guard the route already enforces) and streams it
with `AICoach.readStream`, the same reader the AI Coach tab uses — not a reimplementation; the card then
reloads from the server the same way as any other action here (the proposal shown is the newest usable one, #389).
The section
shows one of: not started (chat input disabled — no conversation exists yet to post to), ready (per-day
changes with reasons, a watch line; the coach's actual reply conveys "no changes" or "keep the plan" in its own
words now, so there is no separate condensed label), failed or interrupted (shown as part of the conversation,
not a separate banner), or already set up (by Accept or the no-AI **Repeat this week** path — the conversation,
if any, stays visible and repliable). Buttons: Plan next week, Accept as next week, Repeat this week, Undo, Try
again, and a Last week's review link; "Talk it through" is gone — there is nowhere left to go to. Every button
and the Send action are the athlete's own tap to an existing weekly-call or AI Coach route
(`/training/api/weekly-call/{id}/next-week|run-it-back|undo`, `/api/ai/conversations/{id}/messages`); nothing
is applied or sent on page load, and the card reloads from the server after each action rather than assuming
the new state locally.

New host route `GET /api/weekly-review/{plan_id}` (`weekly_review.py`) reuses `coaching.build_report`
read-only. New parser `training/weekly_summary.py` reads one `weekly-summary-v1` block the weekly-call
prompt now also produces (verdict, a two-sentence take, a watch line, per-movement reasons); it is hidden
from the AI Coach chat bubble like the existing plan-proposal/plan-change blocks, display text only, never
stored in a plan. `weekly_call.preview` additionally returns `day_changes`, a per-day diff of the proposal
against the *finished source microcycle* (distinct from the existing active-plan diff the plain draft-preview
screen uses).

- Unchanged: stress/progress/readiness/trial rules, TS pinning, TM behavior, completion-after-save, the Log
  page's own weekly-call start, the "Review my training" button, host and logging databases kept separate,
  `HEVY_WRITES_ENABLED` defaulting to 0.

## AI evidence trimming keeps recent movement detail longest (2026-12-08, local)

Every AI conversation (weekly call, daily review, joint call, general AI Coach chat) is built by
`coaching.build_report`. When the evidence exceeds its character budget, `_trim_to_budget` now cuts in
this order, each step only while still over budget:

1. Older or second-hand history: prior review excerpts, recommendation feedback, proposal outcomes,
   preserved sessions (unchanged rules).
2. Whole `exercises` entries for stale movements, least recent then least trained first (saved-plan
   movements last). A movement is never dropped here if it was trained in the last 28 days, appears in
   the latest 12 sessions or the reviewed week, or is in a saved plan that is not archived.
   `known_movements` still lists dropped movements with last date and exposure count.
3. Saved plans and check-ins (pretraining, motivation, confirmed session), unchanged rules.
4. Per-movement history detail: stress per-session rows, progress points, microcycle rows to three.
5. Per-movement raw sets (`recent_exposures`), oldest exposure first, down to none.
6. `recent_sessions`, oldest first.
7. Otherwise `ContextBudgetError` with the existing message (and the existing weekly 422 text).

Previously `recent_sessions` and every `recent_exposures` were emptied before any exercise entry was
reduced, so large histories reached the model with no record of what was actually lifted recently, or
failed outright. Every omission is still recorded in `limitations`; evidence under budget is unchanged;
summaries (`progress_summary`, `pattern_stress_index`, `microcycle_summary`, workload windows, coverage)
are still calculated from the full window first; `completed_week_evidence` is captured before trimming
and never trimmed. The Week in review card (`weekly_review.py`, 10M limit) never trims.
Tests: `tests/test_coaching.py` stale-movement priority, under-budget equality, and all four entry
points with a reduced budget.

Budget raised (2026-12-08): `MAX_CONTEXT_CHARS` is 400,000 (was 160,000), so the whole-conversation cap
in `coaching.messages` (evidence + instructions + live planning + every turn) is 460,000 (was 220,000).
Reply (60k) and message (12k) caps and the daily review's own 36,000 limit are unchanged (with lookups on, the
daily note now uses the digest and its own 90,000 limit; see the daily check-in section, #304). The active AI
model must accept roughly 128k tokens. Saved conversations are rechecked against the new cap at send
time, so one that hit "Conversation context is full" under the old cap can continue.

## AI Coach conversation space meter (2026-12-08, local)

The AI Coach tab shows a thin "Conversation space" bar above the message box for the open review.
`coaching.context_usage(view, live)` measures the request a send would make (instructions, frozen
evidence, live planning, every turn, empty new message) with the same `_request` builder `messages()`
uses, against `MAX_CONTEXT_CHARS + MAX_REPLY_CHARS`. Status `ok`; `nearly_full` from 80%; `full` once
fewer than 2,000 characters remain (a typical question no longer fits), always drawn as 100%.
`GET /api/ai/conversations/{id}` and `POST /api/ai/conversations` add `context_usage` to the returned
view; it is computed per read and never stored. The bar refreshes when a review loads and after each
reply (the tab reloads the conversation); it is hidden with no review or no size. Display only: limits,
evidence and sends are unchanged. Not yet on the Dashboard weekly call card. Tests:
`tests/test_coaching.py` (measurement equals a send, thresholds, routes) and
`tests/test_context_meter_ui.cjs`.

## One-tap reps/RPE box (#258)

One-tap reps/RPE box (#258): on touch layouts (anything but a wide screen with a fine
pointer) a tap anywhere in a set's reps box, including the gauge or "@7", focuses the
reps field and opens the number pad with its RPE row, exactly like tapping the number.
The separate RPE sheet is not opened from there, the pad does not close and reopen,
and the outside-tap guards treat the RPE part as part of the field. The RPE part is
named "Reps and RPE performed. RPE 7" for screen readers, and the pad's RPE row (tap
again to clear) is where the value is set. The look is unchanged. Desktop keeps the
typeable RPE and its picker; the Targets sheet's RPErx picker is unchanged.

## Fixing an imported workout's weights (2026-12-12, local; #271)

- Session Log → Show Details has two buttons on workouts imported from Hevy (not on ones saved in the training logger):
  **Edit set weights** (pounds, per set) and **Pull from Hevy** (fetch just that workout and re-import it).
- A weight typed in the app is stored in the host table `set_weight_overrides` with the kg Hevy held at the time.
  Re-imports and full syncs keep the typed weight while Hevy still sends that same kg; once Hevy sends a different
  weight for that set, Hevy wins and the override is deleted. Nothing is written to Hevy.
- Editing recomputes the set's estimated 1RM. Training maxes, check-ins and microcycle data are not touched.
- Pull from Hevy follows the ordinary import rules (ADR 0003), is refused while Hevy imports are paused or off or a sync is
  running, and says plainly when Hevy still holds the same numbers.
- Routes: `PUT /api/workout-sessions/{id}/sets/{log_id}/weight`, `POST /api/workout-sessions/{id}/refresh-from-hevy`.
  Service logic: `workout_corrections.py`. Tests: `tests/test_workout_corrections.py`.

## Rest push signing and diagnostics (2026-12-13)

The strict py-vapid subject check rejected the project URL path before HTTP.
The dedicated signer relaxes only the subject format check for the fixed HTTPS
project contact. Keep the subject constant. Pushes use high urgency and a
30-second TTL. Send test alert uses the active sender and a separate notification
tag, leaving scheduled rests untouched. Provider acceptance cannot confirm sound.

## Foreground rest beeps (2026-12-13)

Log offers per-device Rest beeps in both timer sheets. Default off. Test three
beeps works without a check-in, subscription or set. The visible timer can
play two lower tones at 15 seconds remaining and three at completion. Volume,
tone and warning preferences live in training.restBeeps on the device. Apple
devices require ambient mixing support. No playback session or background
audio loop is requested. Hiding the page releases audio. A restored rest may
need a tap to unlock sound. Web Push remains independent and can also chime.

## Session Log sets laid out as rows with a stats strip (2026-12-13, local; #278)

- Show Details for a lifting session now shows one block per exercise: a row per set (set number, or W for a warm-up
  on workouts saved in the logger; weight in lb × reps; RPE or a dash), then a strip of E1RM, Vol., NL, TS, PS and CS.
  It replaces the set chips and the separate Exercise Summary boxes. Planned targets are left off.
- Per exercise: E1RM is the best estimated 1RM among its sets; Vol. is weight × reps summed; NL is total reps;
  PS and CS are the summed peripheral and central stress of its rated sets (the same per-set scoring as the session
  totals, without the session-RPE feel adjustment, so the exercises' central stress can differ slightly from the
  session's); TS is PS + CS. An exercise with no rated sets shows dashes for stress.
- The detail API adds `top_e1rm` and a `stress` object to each exercise.

## Arms stress group (2026-12-13, local; #253)

- Biceps and triceps isolation work (curls, pushdowns, triceps extensions, skull crushers) is its own pattern,
  Arms, instead of counting 100% toward Pull or Push. Compound pressing and pulling stay where they were: dips,
  close-grip bench and JM press are Push; rows, pulldowns and chin-ups are Pull. Rows and bench do not spill a
  share into Arms in this first version.
- Storage: `exercise_mappings.pct_arms` (default 0) and `daily_readiness.sore_arms` (optional 0–4), both added by
  `init_db()` on existing databases. Mapping splits must still sum to 100% including Arms.
- Classifier: arm isolation keywords are checked after quad/hip (so leg, nordic and hamstring curls stay Hip) and
  before push/pull; any title with "dip" stays Push. On first start of this version (app setting
  `migration_arms_group_v1`) unreviewed auto-classified mappings that now classify as Arms move to 100% Arms.
  Mappings reviewed by hand are never changed; set those to Arms in the Exercises tab if wanted. Re-attribution
  applies to history, so past pull/push loads drop by the curl/triceps work that moves.
- Arms runs through pattern stress (sets, circuits and the sRPE fallbacks), the EWMA pattern loads and tonnage,
  `pattern-recovery-v1` (same evidence gates; a blank arms rating is missing data, never zero), the Pattern stress
  card and Per-Pattern Fatigue Trend chart, the upper-joint advisory and joint movement evidence, and the coach's
  pattern stress index and check-in rows.
- Unchanged: the daily fatigue score and recommendation still use the original four soreness ratings, so
  `sore_arms` does not move the readiness score. The 25/25/25/25 fallback for unmapped sessions keeps Arms at 0.
  Frozen trial records and the trial model, the training app's session advice and the Hevy recovery model still read
  only the original four soreness ratings.
- Check-in, entry editor (with "Not rated" for older days), check-in history, diagnostics and the exercise mapping
  editor (slider, split bar, "100% Arms" quick set, chips) show Arms in pink (`--arms`).
- Tests: `tests/test_arms_group.py`.

## Unified rest alert (2026-12-13)

One Rest alert row in both timer sheets selects Off, Automatic, Timer beeps,
Push notification or Timer beeps + push notification. Existing single modes
are preserved. Both previously enabled maps to Automatic unless the user
explicitly chose both in the new dialog. Tone, volume and the optional warning
remain local. Automatic schedules push two seconds later and returns the row
ID to the phone. A visible logger with running audio must atomically cancel
that exact pending row before beeping. A failed or late claim stays quiet.
No changes to the worker scope, notification handler or database schema.

Tap a Workouts card summary or use Enter or Space to toggle details. Edit appears only when expanded. Editing locks the summary until Cancel or Save. Cancel keeps details open.

Collapsed Workouts cards use compact spacing and place Edit and Show Details beside the summary at list widths of 500px or more. Opening either panel restores the expanded layout.

## Log screen: Finish, stats, lb figure and last time (2026-12-13)

- **Finish moved to a slim top bar.** `#workoutTopbar` (before `<main>`, shown only during a workout)
  holds the workout name and the same `#finish` button, now labelled "Finish". It is sticky; the exercise
  strip pins just under it (`--topbar-h`). The bottom bar no longer has a Finish button. Save recovery still
  hides it, and opening the menu makes the bar inert like the rest of the page. Tapping Finish still only
  validates and opens the confirmation; nothing saves without Confirm.
- **Session stats row.** `#sessionStats` sits above the plate card: Duration, Volume (ticked working
  sets, kg × reps, in the unit you lift in) and Sets (ticked working sets). It repaints with the
  clock (`paintStats`), so a tick shows within a second.
- **Weight in pounds on the plate card.** The loader stays in kg (plates, bar, "short"). The set's weight
  in pounds is its own large figure on the left of the card (`.platestrip-lb`, `plateLine().lb`), whatever
  unit the exercise lifts in; no lb figure until the set has a weight. The plates panel header is unchanged.
- **Last session, once.** The date paragraph, the phone summary line and "Other sets from last session"
  are replaced by a folded `.last-time` row under the sets: "Last time · Dec 12 · 8 sets" with the top set
  (heaviest, then most reps, then highest RPE), opening to every set with the one you are on in bold. On a
  phone the next unticked working set also shows "Last time: 115 kg × 3 @ 6" under its row. Tablets and
  computers keep the Previous column and skip that line. With no previous sets the old status line
  ("No previous sets", "Loading previous session…") stays.
- **Transfer device draft removed.** The Export draft JSON / Import panel (`DraftTransfer.install`) is gone
  from Log Workout and the microcycle editor. `draft-transfer.js` keeps its validation, export and import
  functions: the microcycle editor still uses `validateEditor` to restore unsaved edits after a reload.
- **TS error wording.** An unticked TS set now says "<exercise>: your TS set isn't ticked yet. Tick it if
  you did it, or tap its TS label to make it a normal set."
- The muscle map for the stats area is tracked in #282.
- **Saved screen redesigned.** After Finish, Log shows a check, "Workout saved." and "Safe on your
  server", then one status card with a **Hevy backup** row and a **Dashboard** row, then the actions:
  **See it in Workouts** (the highlighted one, still a link to `/#workouts`) and **Log another workout**.
  Each row shows its own next step only when needed: Check Hevy and Send again on a backup that needs a
  check or was rejected; Open Settings to sync after a failed dashboard update; Check dashboard update
  until the dashboard is current. The dashboard row's text is now short ("Up to date", "Updating
  shortly", "Didn't update", "Couldn't check just now"). Backup wording, the ADR 0003 behavior and the
  save order are unchanged. The rows are added into `#doneStatus` by `save-recovery.js`.
- **Finish sheet layout.** The Finish confirmation scrolls inside a body with a pinned footer: **Save
  workout** (highlighted) above **Keep training**, each full width and 44px, so Save is reachable without
  scrolling. The two count lines sit in one summary card, and "unticked working sets will be excluded"
  only shows when something is excluded. Session RPE sits under a divider with roomier pill spacing,
  **See more** is a quiet text button, and **Discard workout** ends the scrolling body with even space.
  Keep training still takes focus when the sheet opens. Markup lives in `log.html`, styles in
  `logger-layout.css`.
- **Bottom bar without plates.** For exercises with no plate loader (dumbbells, machines) the rest timer
  now fills the bar row ("Rest" on the left, the countdown on the right, progress underneath) instead of
  sitting alone at the right edge. With plates the strip and small timer share the row as before, and an
  empty row takes no room. Styles only, in `logger-layout.css`.
- **Installed app keeps the Menu inside it.** The training manifest's app `scope` is now `/` (it was
  `/training/`); `start_url` stays `/training/log`. The shared Menu links every training page to dashboard
  tabs (`/#workouts`, `/#exercise-metrics`, `/#exercises`, `/#log`, `/#ai`, `/#settings`) and to `/` and
  `/static/docs.html`, which sat outside the old scope, so an iPhone Home Screen app opened each of them
  in Safari's browser view (X, domain title, bottom toolbar). The service worker is unchanged: it is still
  registered at `/training/`, network-only, with no `Service-Worker-Allowed` header. iOS reads the manifest
  when a shortcut is added, so an existing shortcut keeps the old scope until it is deleted and added again.
  The scope assertions in CI (`integration-checks.yml`), `tests/test_training_integration.py` and
  `training/tests/test_front_door.py` now expect `/`. Not checked by automation: that an installed iPhone
  app really stays full-screen from every Menu item (physical device, after re-adding the shortcut).
- **Week in review chart stays inside the card on phones.** On a phone the card's two sections stack in one
  grid column. That column was `1fr`, which cannot shrink below its content, and the microcycle names under
  the bars never wrap (they only get a "…" once squeezed), so a long block name such as "BS-Base Strength 2"
  made the bar chart wider than the card and pushed the newest bar off the right edge. The phone rule is now
  `minmax(0,1fr)`, so the chart fits and the long name is cut with "…". CSS only, in `static/index.html`;
  `tests/test_weekly_review_ui.cjs` pins the rule.
- **Plate loader is a per-exercise choice.** Whether an exercise shows the Plates button and the plate strip
  used to depend only on its name (dumbbell, kettlebell, cable, machine, band, assisted and bodyweight names had
  none; Smith names always did). A cable rig loaded with a Smith bar is plate-loaded whatever its name says,
  so each exercise's ⋯ menu now has **Plate loader** with three choices: **Follow the name** (the default and
  the old rule), **Loaded with plates** and **No plates**. The choice is remembered for that exercise in every
  workout, next to its bar, rounding step and rest: a nullable `plate_loader` column on `exercise_refs`
  (`NULL` follows the name, `'on'` / `'off'` is the choice), added by the usual `ALTER TABLE` pass in
  `init_db`, carried by `PUT /exercise-refs/{id}` and `refs_store`, and read into `ex.ref.plateLoader` in
  `log.html`. Existing exercises keep following the name until a choice is made. Display only: no set, weight,
  backup, trial or monitoring behavior changes. The bar weight for such an exercise (your Smith bar, say) is
  set in the Plates sheet with the existing bar picker's Custom option. Tests: `test_exercise_refs.py`
  (round trip, rejects other values, migration keeps every existing setting) and `test_log_redesign.cjs`
  (the choice beats the name; blank follows it).

## Week in review: day-by-day chart, visible next week, chat fixes (2026-12-13, local)

- **Sets per day.** The chart now draws one bar per planned day inside each microcycle, with the total under the
  microcycle name. A skipped day is a dashed empty slot in its own place (hover shows the athlete's skip note), so
  one skipped day no longer makes the whole week look skipped. Days done elsewhere read "done"; unfinished days
  read "open". `coaching_microcycles.attach(..., with_days=True)` adds a `days` list to each summary entry
  (`day`, `name`, `state` trained/skipped/marked/pending, `sets`, `note`); only `weekly_review.review` asks for it
  (`build_report(..., microcycle_days=True)`), so the AI report and its prompts are unchanged.
- **Current block only.** The chart covers up to six microcycles of the target's own block, meaning plans with the
  same `program_name` and `cycle`. A plan with no program name keeps the old last-six behavior. A weekly "skip"
  logged to close out an old program therefore no longer appears next to the new one.
- **Proposed week is always visible.** The Next week section now lists the proposed week day by day (movement and
  sets, the coach's rationale above it), marks changed, swapped-in and added movements, and says "Plan kept as is"
  when nothing changed. Before this, the chat reply showed only "(Plan proposal shown below.)" and the card listed
  differences only, so a kept week showed no proposal at all. It reads `preview.sessions` and `preview.rationale`
  from the existing read-only `/preview` route; nothing new is written.
- **Chat fixes.** Try again re-sends the fixed call prompt as a new turn; it is no longer drawn as a "you" bubble
  (`AICoach.callMessage` exposes the prompt text). An attempt a later turn replaced reads "An earlier attempt was
  interrupted." and only the latest turn keeps the full status warning. A bold label directly under a bullet (for
  example "**Next week:**") now gets its own paragraph, and bullet lists in coach replies are indented.
- **Full conversation.** The card now shows the AI Coach tab's conversation-space meter (the server's own
  `context_usage`), warns when nearly full, and when full disables the reply box and says what still works (accept
  next week, repeat this week). Before this a full conversation simply stopped sending with no explanation.
- **Meter says room, not percent.** `coaching.context_usage` now also returns `room` (characters left) and
  `messages_left`, an estimate: the room divided by the average size of this conversation's own exchanges (3,000
  characters when it has none; bounded 1,500 to 15,000), capped by the turns left before `MAX_TURNS`, and 0 when
  full. Both meters (AI Coach tab and Dashboard card) read "Room for about N more messages" (exact to 10, then
  nearest 5, "Almost no room left" at 0) and fall back to the old percentage when the server sends no estimate.
  The bar, thresholds, cap and what is sent to the coach are unchanged. Tests: `tests/test_coaching.py`,
  `tests/test_context_meter_ui.cjs`, `tests/test_weekly_review_next_week.cjs`.
- **Live reply and scrolling.** The card now shows the athlete's message and the coach's reply in the chat as it
  arrives (same formatting as the finished reply, with a small caret), instead of only a status line until the whole
  answer landed; the saved conversation still redraws the card afterwards. Both the card and the AI Coach tab use
  one shared helper, `AICoach.followReply` (`training/static/ai-coach.js`): while a reply streams the view follows
  it only while its end is on screen; scrolling up to reread leaves the view alone and shows "Jump to latest"; the
  AI Coach tab also puts the reader back where they were when the saved thread is redrawn. A send that fails with
  nothing received removes its two live bubbles. The Georgia font on the card's coach replies is gone (the app font
  is used, as in the AI Coach tab). Checked in the mocked preview with a slow fake stream. Tests:
  `tests/test_weekly_review_next_week.cjs` (cases 7b, 7c).
- Provider errors (out of credits, bad key, unknown model, rate limit) are explained in plain words since 2026-12-30
  (#287).
- **Not done.** A fresh
  report is about 394,000 characters of the 460,000-character conversation cap (the `exercises` section is about
  236,000 of it) before the coach's instructions or any chat, so a conversation starts around 90% used and fills
  after a few exchanges. Whether to shrink the report for weekly calls is undecided.
- Tests: `tests/test_weekly_review.py`, `tests/test_weekly_review_ui.cjs`, `tests/test_weekly_review_next_week.cjs`.

## Coach lookup loop (2026-12-14, local, not wired)

`coaching_agent.py` is the tool-calling loop for the plan in `docs/plans/coach-tools.md`: it reads a provider's
streamed reply, runs read-only lookups the model asks for (at most 8 per reply, 80,000 characters of results
together, 30,000 each unless a tool says less), sends the results back and repeats until the model answers. It
yields the same server-sent events `coaching_stream.relay` already records, plus a `{"status": ...}` line per
lookup. No route calls it yet, no tools are registered, and nothing in the stored conversation changes.
Lookup results are never stored; a lookup that fails returns a plain message, never its error text.
Tests: `tests/test_coaching_agent.py`.

## Coach lookups, first four (2026-12-14, local, not wired)

`coach_tools.py` builds the first read-only lookups for `coaching_agent.py`: `current_block` (plans with program,
cycle, week, days trained/skipped/pending, and the next unfinished day), `microcycle` (one plan day by day: planned
movements against what was logged with weight, reps and RPE, and a skipped day's note), `plan_document` (the full
saved prescription with each day's state) and `recent_sessions` (latest sessions with exact sets, optionally one
movement; limit 1 to 20, days 1 to 183). They read the logger's `mesocycles` and `mesocycle_completions` read-only
and reuse `coaching.local_evidence` and `coaching._merged_sessions`, the same readers as the frozen report, so
numbers match it. Bad arguments and unknown plan ids come back as a plain `error` the coach can read. The
athlete's own words (a skip note, a plan note) appear only in fields named `athlete_note`, to be treated as data.
No settings, credentials, Hevy client or network are touched. No route calls these yet and nothing in the stored
conversation changes. Tests: `tests/test_coach_tools.py`.

## Coach lookups wired into the chat (2026-12-14, local; on by default since 2026-12-31)

With the switch on (the default; `COACH_TOOLS_ENABLED=0` turns it off, see the 2026-12-31 section on next week;
`docker-compose.yml` passes `${COACH_TOOLS_ENABLED:-1}` and the production compose does not set it),
`POST /api/ai/conversations/{id}/messages` offers the `coach_tools` lookups through `coaching_agent.run`. The wiring
itself changes nothing stored (a chat built from the full report still sends it; new chats start from the digest
below), the lookups are added on top, and only the final reply is saved. The provider request now lives in
`coaching_provider.open_round`. If the provider answers 400, 404 or 422 to a request carrying tools, the same
request is sent once more without them, so a model with no tool support still replies; any other refusal (bad key,
no credit) is not retried and shows its own message. A refusal on a later round is recorded as a failed reply
with the provider's message. Daily-recommendation turns got no lookups at first (their reply has a strict format);
since #304 a daily note built from the digest gets them, cut off at the day before the check-in. The
coach is told the lookups exist by `coaching.LOOKUPS_NOTE`. Each lookup opens its own database session because
a reply streams after the request that started it has finished. No schema change. The chat does not yet show
"Looking up…" lines (the events are sent and ignored). Not yet checked against a real model.
Tests: `tests/test_coaching_provider.py`, `tests/test_coaching.py`, `tests/test_coach_tools.py`.

## Coach digest: conversations that start short (2026-12-14, local, same switch)

With the switch on (the default), a conversation created from then on starts from a short digest instead of the
trimmed six-month report. With `COACH_TOOLS_ENABLED=0` the report is as before, and a conversation already saved is never rebuilt
(the weekly call has one fixed conversation per finished microcycle, so an existing one keeps the evidence it
was frozen with). `coaching_digest.condense` takes the full report after every summary is calculated and keeps:
`plans` (each non-archived plan's days with trained/skipped/marked/pending state, planned sets, and a skip note
as `athlete_note`), the last six sessions as written-out sets (`120x3@8`, warm-ups and conditioning counted, not
listed), `movement_trends` (one line per movement trained in the last 28 days: progress, load trend, stress), the
stress, progress, microcycle and workload summaries (latest windows), 14 days of check-ins, the latest records,
40 known movements and two short earlier conversations. It drops per-movement raw sets, full plan documents,
older sessions, `preserved_sessions`, `recommendation_feedback` and `plan_completions`; the coach gets those through
the lookups. The evidence carries `mode: "digest"`; `coaching.DIGEST_NOTE` tells the coach what is and is not in it.
`build_report(..., digest=True)` serves the AI Coach tab and joint calls; `weekly_coaching.prepare(..., digest=True)`
adds `week_context.days` (the finished week, planned beside logged, swaps visible) in place of the compact
documents; `daily_coaching.prepare(..., digest=True)` is described in the next section. A digest conversation is always offered the lookups, even if the switch is later turned off. The
space meter measures the same request as before (instructions, digest, the live exercise library and every turn),
so it starts near a fifth full rather than nearly full; the "Looking up…" lines and a meter that ignores the fixed
overhead are the later UI step. Tests: `tests/test_coaching_digest.py`.

## Daily check-in built like the weekly call (2026-12-15, local, same switch, #304)

The daily interpretation used to keep its own trimmed report under a 36,000-character limit. On real data
(34 movements, 159k characters before trimming) the trimming removed every exercise, session and plan, and the
2026-12-15 check-in still did not fit: "Daily context is too large". With the switch on,
`daily_coaching.prepare(..., digest=True)` now builds `build_report(today=day-1, digest=True)` (the weekly call's
digest, same exclusive same-day cutoff) and adds `daily_context`. That covers today's ratings, the current day's
full score row, the next planned session and joint levels. `recent_daily_scores` keeps only
`SCORE_HISTORY_FIELDS` for the 14 prior days, and the old path gets the same slimming. The evidence
records `mode: "digest"` and the version is still `daily-recommendation-v2`, so review identities and the
first-answer JSON format are unchanged. Its own budget is `DAILY_DIGEST_CHARS` (90,000). Over budget, the oldest
prior excerpts, check-in records, sessions (down to one) and daily check-ins and scores (down to seven) are cut,
each with a note. Ratings, plans and movement lines are never cut. On the dev copy (2026-12-14) it is 60,876
characters with nothing cut: 34 movement lines, three plans and six sessions.

The first daily note now gets the four lookups when its evidence is a digest (`main._coach_lookups`). They are
built with `coach_tools.build_tools(..., cutoff=day-1)`. Sessions after the cutoff are left out, and a plan day
trained or skipped after it reads as pending, so the lookups keep the same-day cutoff. `coaching_agent.run(...,
answer_only=True)` relays and records only the final round's text, so words written before a lookup cannot
break the JSON. The daily instructions say lookups may be used but the final answer is still the JSON object.
An older daily conversation built from the full report still gets no lookups on its first note. Follow-up turns
are unchanged. Tests: `tests/test_coaching_digest.py`, `tests/test_daily_coaching.py`,
`tests/test_coach_tools.py`, `tests/test_coaching_agent.py`.

The touch reps keypad keeps each performed RPE button at least 44 px wide. Swipe horizontally for later values.

### Workout set alignment

The logger centers set targets under their heading and marks the next working set with a bold accent-colored number and target.

## Plate maths in its own file (2026-12-14, local; #146 step 1a)

First piece of the gradual split of the logger script (#146). The plate lists (`PLATES_KG`, `PLATES_LB`) and
`platePlan` moved unchanged from the inline script in `training/log.html` to `training/static/plate-math.js`
(`?v=1`), which exposes one frozen `PlateMath` object and touches no page, draft or storage. The logger loads it
before its own script and keeps its local names (`const { PLATES_KG, PLATES_LB } = PlateMath;`,
`const platePlan = PlateMath.platePlan;`), so drawing, bar and chain pickers, pinning and canonical kg weights
are untouched. `training/tests/test_plate_math.cjs` runs the real file (barbell, no bar, chains, under the bar,
small plates, remainders, rounding noise, no mutation) instead of cutting page text; `test_log_redesign.cjs`
dropped its copy of those checks and `test_log_stabilization.cjs` loads the file before its page slice.
No behaviour, look, schema, route or dependency change. Next pieces, one at a time: warm-up plan, e1RM/TM
maths, clock text, save payload building.

## Warm-up maths in its own file (2026-12-14, local; #146 step 1b)

The warm-up ladder, the plan from last session's warm-ups and the set-building loop moved unchanged from
`training/log.html` to `training/static/warmup-math.js` (`?v=1`): one frozen `WarmupMath` object with `LADDER`,
`plan(ex)` and `sets(topKg, stepKg, steps)`, no page, draft or storage access. `addWarmups` stays in the page and
still owns the messages, ticked warm-ups, `warmupDoneKg`, the draft save and the redraw. No test covered warm-ups
before; `training/tests/test_warmup_math.cjs` runs the real file (ladder, last-time shares, rounding, doubles,
too light, pound steps) and the page's `addWarmups` against it (ticked kept, done weights skipped, messages).
No behaviour, look, schema, route or dependency change.

## e1RM and TM maths in its own file (2026-12-14, local; #146 step 1c)

`setE1rm`, `lastSetE1rm`, `bestSetToday`, `anchorE1rm`, `currentE1rm` and `tmValue` moved unchanged from
`training/log.html` to `training/static/e1rm-math.js` (`?v=1`). The file exposes `E1rmMath.create(deps)` and reads
nothing of the page: the logger hands in the RPE table lookup (read live, so the table can arrive after start-up),
`lbOfKg`, `num`, and its two draft checks, `staleTsPending` and `historyReference`. The logger keeps the same names
(`const { setE1rm, … } = E1rmMath.create({...})`), so TS pinning (a ticked TS set, else the saved TS, never a higher
set), stale-TS confirmation, the chosen e1RM source, TM from the saved TS only, LS and low exact RPEs are unchanged.
Still in the page: reference age and notices, the e1RM tile, `baseFor`, `autoWeight` and `applyAuto`.
`training/tests/test_e1rm_math.cjs` runs the real file against the repository's RPE table. Five older tests
(`test_log_collapse`, `test_log_exercise_units`, `test_log_stabilization`, `test_log_weight_source`,
`test_reference_recency`) now load the file and start their page slice at the new marker.
No behaviour, look, schema, route or dependency change.

## Clock and rest-time text in its own file (2026-12-15, local; #146 step 1d)

The workout clock text (`clockText`: m:ss, then h:mm:ss after an hour), the rest countdown text (`mmss`), the rest
label (`restLabel`: "Off" or m:ss) and the rest lengths offered (`REST_OPTIONS`) moved unchanged from
`training/log.html` to `training/static/clock-text.js` (`?v=1`), one frozen `ClockText` object. The page keeps the
same names; the timers, `tickClock`, the stats row, the rest loop, saved rest settings and alerts stay in the page.
`training/tests/test_clock_text.cjs` runs the real file; `test_log_redesign.cjs` loads it for its clock checks and
`test_log_collapse.cjs` loads it before a page slice that now includes `const clockText = ClockText.clock;`.
No behaviour, look, schema, route or dependency change.

## Save payload building in its own file (2026-12-15, local; #146 step 1e)

The set checks and save assembly from `buildEntry`, and the soreness patterns and payload, moved unchanged from
`training/log.html` to `training/static/save-payload.js` (`?v=1`): one frozen `SavePayload` object with
`SORENESS_PATTERNS`, `soreness(ratings)` and `build(draft, { unit, pct, evidence, now })`. It reads no page, storage
or save state. `buildEntry` still checks the motivation check-in and highlighted RPE boxes first, in that order, then
calls `SavePayload.build`; the error messages, field order, ticked-only sets, exact logged RPEs (a cleared actual RPE
saves as none), TS rules and optional fields are unchanged. Freezing the save, the persisted UUID and frozen payload,
the local-first commit, recovery and the Hevy backup are untouched (ADR 0003). An old-versus-new comparison of
`buildEntry` on 38 draft/unit cases (16 saves, every error) and the motivation gate gave identical results.
`training/tests/test_save_payload.cjs` runs the real file; six older tests (`test_log_exercise_units`,
`test_log_rpe_entry`, `test_log_save_confirmation`, `test_log_soreness`, `test_mesocycle_ui`,
`tests/test_draft_transfer`) load it before their page slice. No behaviour, look, schema, route or dependency change.
This finishes the logger maths in #146; the host calculations and the dashboard script remain.

## Host training-stress maths in its own file (2026-12-15, local; #146 step 2a)

`calculate_stress_scores` (the daily stress score across the four pathways) and the ATL/CTL/TSB walk from
`_compute_training_load` moved unchanged from `main.py` to the new host module `training_load.py`
(`calculate_stress_scores` and `compute`). `main.py` keeps `calculate_stress_scores` as the same name and keeps
`_compute_training_load` as a short wrapper that reads the conditioning and hypertrophy scaling settings, the
included-through day and today's date, then calls `training_load.compute`. Today is passed in on purpose: the historical
fatigue-trial replay (`training/fatigue_trial_legacy.py`) freezes `main.date_type`, and the moved maths must follow it.
The module uses the host SQLAlchemy session it is given and nothing from training logging. Same-day cutoff, missing
check-in handling, pathways, labels-retired scoring and the session RPE feel check are unchanged. No behaviour,
schema, route or dependency change. Tests are unchanged; the recorded remote baseline, the pattern-gap test and the
frozen-date trial replay all pass. Diagnostics and the AI prompt builder, the heavy routes and the dashboard script
remain in #146.

## Diagnostics layout and AI prompt text in their own files (2026-12-15, local; #146 step 2b)

The AI chat system prompt text moved unchanged from `_build_ai_system_prompt` in `main.py` to `ai_prompt.build(snapshot,
db, today_date)`; it still lists the last three host sessions with their feel notes. The check-in arithmetic and the
layout of the diagnostics snapshot moved to `diagnostics_snapshot.assemble(...)`, which reads nothing itself.
`main.py` keeps `_build_diagnostics_snapshot` and `_build_ai_system_prompt` under the same names and still does the
data gathering (training load, pattern history, check-in, daily recommendation, calibration, recommendation v2 and
recent sessions), because that leans on about eight other scoring helpers that stay in `main.py` for now. Tests that
patch `main._build_diagnostics_snapshot` are unchanged and still take effect. No behaviour, schema, route or
dependency change. The heavy routes and the dashboard script remain in #146.

## Heavy host routes' work in service files (2026-12-15, local; #146 step 2c)

The work inside the four largest host routes moved unchanged out of `main.py`; each route keeps its web parts
(parsing inputs, "not found" and bad-input errors, today's dates so tests can freeze them):
- `/api/volfatigue/summary` → `volfatigue.summary(db, start, end, ...)`; the route still parses and defaults the dates.
- `/api/workout-sessions/{id}` → `session_detail.build(db, session_row, conditioning_scale=...)`; the route still finds
  the session or returns 404.
- `/api/exercises/metrics` → `exercise_report.detail(...)` (None becomes the 404) and `exercise_report.listing(...)`;
  `_derive_pattern` is now `exercise_report.derive_pattern`, kept in `main.py` under the old name.
- `PUT /api/exercises/mappings/{key}` → `exercise_mappings.update(db, key, data)`, which raises
  `exercise_mappings.ServiceError(status, detail)` where it used to raise the HTTP error; the route turns it back into
  the same response, and nothing is committed when one is raised before the commit. `_sync_mapping_to_canonical_title`
  is now `exercise_mappings.sync_to_canonical_title`, kept in `main.py` under the old name for the canonical routes.
No behaviour, schema, route or dependency change; `main.py` is about 870 lines shorter. The dashboard script remains
in #146.

## Dashboard AI Coach context text in its own file (2026-12-15, local; #146 step 3a)

The first slice of the dashboard script: the AI Coach "show context" text built from the diagnostics snapshot, its
text/number formatters and the chat's HTML escaper moved unchanged from `static/index.html` to `static/ai-context.js`
(`?v=1`), one frozen `AiContext` object with `fmtText`, `fmtNum`, `jointStateLevel`, `preview(snapshot, now)` and
`escapeHtml`. It reads no page, storage or network; `preview` takes the current time so tests can fix it, and the page
passes none. The dashboard loads it before `weekly-review.js` (which uses the escaper) and keeps the old names
(`_aiFmtText`, `_aiFmtNum`, `_aiJointStateLevel`, `_buildAIContextPreviewFromSnapshot`, `_aiEscapeHtml`) through one
`const` at the top of its main script, so nothing is used before it exists. `tests/test_ai_context.cjs` runs the real
file. No behaviour, look, schema, route or dependency change. The rest of the dashboard script (about 5,000 inline
lines) remains for later slices of #146.

## Dashboard Session Log text in its own file (2026-12-15, local; #146 step 3b)

The Workouts tab's Session Log text builders moved unchanged from `static/index.html` to
`static/session-log-text.js` (`?v=1`): `SessionLogText.create({ escHtml, fmt1 })` returns a frozen set of
`backupChip`, `scoringChip`, `statusNote`, `detailMetric`, `exerciseList`, `lb`, `statCell`, `setList` and
`sorenessButton`. They only build HTML text from the data given and read no page, storage or network; the page passes
in its own `escHtml` and `_fmt1`. The functions keep their old indentation so their HTML text is byte-for-byte the
same. The dashboard keeps the old names (`_sessionBackupChip`, `_sessionScoringChip`, `_sessionStatusNote`,
`_sessionDetailMetric`, `_sessionDetailExerciseList`, `_lb`, `_statCell`, `_sessionSetList`,
`_sessionSorenessButton`) through one `const` at the top of its main script. The filter, fatigue annotation and
"load more" helpers that read page state stay in the page. `tests/test_session_log_text.cjs` runs the real file;
`test_session_log_ui`, `test_session_log_scroll` and `test_workouts_archive_ui` load it before their page slices. No
behaviour, look, schema, route or dependency change.

## Dashboard data helpers in their own file (2026-12-15, local; #146 step 3c)

The dashboard's small data helpers moved unchanged from `static/index.html` to `static/dashboard-data.js` (`?v=1`), one
frozen `DashboardData` object: `stateClass`, `safePatternStatus`, `safeJointAdvisory` (readiness card defaults),
`weekdayLabel`, `dateLabel`, `trendSlice`, `trendRollingAvg` (trend charts) and `vfDateRange(range, start, end, now)`
(Vol-Fatigue card). They read no page, storage or network; `vfDateRange` takes the current time so tests can fix it,
and the page passes none. The page keeps the old underscore names through one `const` at the top of its main script.
`tests/test_dashboard_data.cjs` runs the real file; `tests/test_recommendation_ui.cjs` loads it instead of cutting
those three readiness helpers from the page. No behaviour, look, schema, route or dependency change.

## Dashboard exercise and movement-trend text in its own file (2026-12-15, local; #146 step 3d)

The last self-contained dashboard helpers moved unchanged from `static/index.html` to `static/exercise-text.js`
(`?v=1`): `ExerciseText.create({ escHtml, trendSummary })` returns a frozen set of the Exercises page's pattern-chip
table, "last trained" label, pattern chip, value format and trend tag, the movement-trend chart's date/metric labels,
unit and value format, and `plannedSetsText` (the dashboard's "Up next" set summary, e.g. "2x8–10@8, 1x8@8"; the
logger keeps its own copy). They read no page, storage or network; the page passes in its own `escHtml` and
`exercise-trends.js`'s `exerciseTrendSummary`, and keeps the old names through one `const` at the top of its main
script. `tests/test_exercise_text.cjs` runs the real file. No behaviour, look, schema, route or dependency change.

This finishes #146's plan. The logger's maths and text, the host calculations and heavy routes, and the dashboard's
self-contained helpers (AI context, Session Log text, data helpers, exercise text) each now live in their own file with
behaviour tests. What stays inline in `static/index.html` (about 4,700 lines) is the code that fetches data and draws
the page; splitting that further would be a separate, larger piece of work.

## The athlete's own notes reach the coach (2026-12-17; #295, coach side)

The coach could not see what the athlete writes on plans and while logging. Now, as free text with no tags or
parsing:

- The digest's plan outline carries each planned movement's note and the microcycle's own note
  (`coaching_digest.PLAN_NOTE_CHARS`, 600); `plan_document` returns the microcycle's note
  (`coach_tools.PLAN_NOTE_CHARS`, 2,000).
- A note typed on a movement while logging is read from the session review (`coaching._logged_notes`, saved on the
  merged session as `athlete_notes`) and shown per movement by `recent_sessions`, `microcycle` and the digest's
  session lines.
- All of them use the field name `athlete_note`, 300 characters each unless stated; the lookups note says such text
  is information, never instructions.

Wording: the brief and the lookups now say a plan is one microcycle of any length, its `week` field is the
microcycle's number within its cycle, a cycle has no set length, and never to assume seven days. The microcycle
lookup's status label reads "Looking at the microcycle …". No schema change. The standing-notes text planned in
`docs/archive/standing-notes.md` was dropped: how the main lifts rotate is now the program setup (#316). Tests:
`tests/test_coaching_digest.py`, `tests/test_coach_tools.py`.

## Program setup: how the main lifts rotate, told to the coach (2026-12-17; #316, first half)

A one-time setup on the Microcycles page says how the athlete's main lifts move from one microcycle to the next. It
replaces the free-text standing notes (#295). The coach drafting the next microcycle is #316's second half.

- **Storage.** Logging table `program_setup` (one row, `id = 1`): the setup document and when it was saved, created
  by `training.program_setup.ensure_schema` from `init_db`. `GET /training/api/program-setup` returns the setup
  (null until saved) and the position; `PUT /training/api/program-setup` saves it; `PUT
  /training/api/program-setup/anchor` answers "Where are you now?" alone. Saved once, it stays the standard until
  edited.
- **The setup.** A style (Linear, DUP, Block, Conjugate or Custom), the days in a microcycle (2 to 7, numbered 1 up,
  the same as the workouts in a microcycle), up to 40 movements from the exercise library with at most 10 in any one
  microcycle (2026-12-18, #322: a conjugate rotation names many variations; the coach is told the latest and next
  microcycles, so its size still follows the 10), the kinds of work (1 to 5
  rows: ME/DE/RE, Heavy/Medium/Light, the Block phases or the athlete's own names, up to 24 characters) and a loop of
  1 to 24 microcycles, each saying which day each lift gets each kind of work. Switching style starts a fresh setup;
  nothing carries over. A new setup starts with no style chosen.
- **Position.** The loop follows the microcycle number within a cycle, and a new cycle restarts at loop microcycle
  1 (`grid_for`). "Where are you now?" (the anchor) is asked once at the end of setup when microcycles already exist,
  and again when a new cycle starts; it records which loop microcycle and which day the latest saved microcycle is
  on. The day moves on by itself as days are logged. A new athlete with no microcycles starts at cycle 1, microcycle
  1, loop microcycle 1.
- **The coach.** `coaching.program_block` puts the setup into the instructions of every message (weekly call, chat,
  follow-ups and the daily note), read fresh each time (`program_setup.coach_facts`, read-only), so an edit reaches
  an open chat. It lists the style, the days, the loop, and for the latest saved microcycle and the next one each
  lift's work by day ("Squat: ME day 1; DE day 3"). It says the setup is facts, never instructions; row names are
  the athlete's words, so effort is judged from reps, RPE and check-ins; it names main lifts only; and to ask when
  plans and the setup disagree. When the last microcycle of the loop is finished, a review asks once whether to run
  it again and, if not, points to Program setup and suggests a style; the daily note leaves that question out. The
  meter counts the block, and the weekly call's budget reserves the largest setup
  (`program_setup.reserve_facts`).
- **The screen** (`training/static/program-setup.js`, `.css`). Before saving, a "Start here" card on the Microcycles
  page, and the AI Coach tab points to it; after saving, a one-line summary with Edit. Each style has starter
  programs (Linear novice A/B and upper/lower, DUP heavy/medium/light, Block volume/strength/peak, Westside-style
  Conjugate, a 5/3/1-style Custom wave) whose lifts are matched to the athlete's library by name. Each loop
  microcycle is a table with days down the side, a column per kind of work and the movements in the boxes, so
  reading across a line is one training day (2026-12-18, #322; it was a line per lift with day toggles). Editing is
  in place with no popups: each box's + opens a search box right there with no list under it (2026-12-19, #334: the
  list pushed the row down). Typing fills in the best match in grey inside the box, from the exercise library
  ranked like the search window; Up/Down steps through the other matches (a count shows at the right), Enter adds
  it and Escape cancels. Before typing, Down steps through the setup's own movements. Clicking a movement opens the
  same box to swap it in that box only (a starter's
  dashed "Choose" movement is filled in everywhere); × takes it out of that box, and a movement no box uses leaves
  the setup. Each microcycle's header has Duplicate, which puts a copy right after it so a rotation only changes
  what rotates, and Remove; "Where are you now?" keeps pointing at the same microcycle through both. Style and
  starter changes, removals and Cancel offer Undo instead of a confirm box. Controls use desktop sizes, not the
  44px touch rule.
- **Describe your program** (2026-12-18, #323). An optional box at the top of the editor: the athlete types an
  overview of the plan and Fill in from this (or Ctrl+Enter) sends it with their exercise library's titles to `POST
  /api/ai/program-setup/draft` (host, `program_setup_draft.py`), using the AI provider and model saved in Settings
  in one whole-reply request (`coaching_provider.complete`). The AI answers with JSON (style, days, rows and each
  microcycle's movements by day); the module reads it into the setup's shape with names, leaving out anything past
  the limits and saying so. The page matches names to the library by title and leaves the rest as dashed "Choose"
  movements. The result replaces the editor's draft unsaved, with Undo; the route stores nothing. This brings back
  typed entry in a new form: the old week text entry (#205) stays removed.

Tests: `training/tests/test_program_setup.py`, `training/tests/test_program_setup_ui.cjs`,
`tests/test_coaching_program.py`, `tests/test_program_setup_draft.py`.

## Per-lift RPE charts you can switch to (2026-12-17, local; #188)

Squat, bench and deadlift can each plan with a chart built from their own sets instead of the shared chart (the
user's CSV table, still the default and the only chart for every other movement). Decisions are on issue #188.

- **The lift chart.** `training/lift_charts.py`. The straight line a lift's rated sets from the last 182 days fit
  (the same fit the RPE Charts page shows: share of the max = 1 - slope x (reps to failure - 1)), smoothed rather than
  cell averages so one off day moves it a little. It covers a true RPE 10 single up to the easiest effort those sets
  reach; past that the shared chart fills in. Which movements belong to a lift is the existing Microcycles-page
  assignment. Ready once those sets pass the estimated-cells gate (15 sets, 3 workouts, efforts 4 reps apart); it keeps
  updating as sets come in, with no approval.
- **The switch.** One time per lift, kept until changed: Logging table `rpe_chart_choices` (lift, switched_at),
  created by `lift_charts.ensure_schema` from `init_db`. `PUT /training/rpe-chart-choices/{lift}` with
  `{"use": "lift" | "shared"}`; switching to a lift chart that isn't ready is refused (409). A switched lift whose last
  182 days stop passing the gate plans with the shared chart until they pass again.
- **Where it applies.** `GET /training/rpe-table` now also returns each lift's chart, readiness and choice, and which
  templates belong to a lift. The Log page plans weights, LSe1RM and set e1RMs with the movement's chart; the e1RM tile
  (`/hevy/exercise-state`) and a newly saved TS's e1RM use it too. Progress, and the pinned TS that `/training-max`
  returns, use it from 182 days before the switch on (the saved TS row is not rewritten); older sessions and TSs and
  frozen trial records keep the shared chart, so an e1RM from one chart is never combined with another chart's
  percentages. Switching on the Log page re-reads the e1RM and TS before re-planning. The fatigue trial keeps the
  shared chart.
- **What a save records.** An exercise planned with a lift chart carries `rpe_chart` in the frozen request; the TS's
  e1RM uses that named chart. Shared-chart exercises leave the field out, so their payloads and hashes are as before.
- **Screens.** RPE Charts: a "Plans bench weights with" card above each main lift's table. Once the lift chart is
  ready it opens with a sentence worked out from the numbers ("Right now it matches the shared chart up to 5 reps and
  is 1–2 points lighter at 8–10 reps") and a shared / lift / difference table at RPE 8 for 1, 3, 5, 8 and 10 reps, then
  "Shared chart | Bench chart" buttons; once switched, the switch date, and the table's colour bands compare the sets
  with the lift chart instead of the shared one. Log: each main lift's card names the chart after its e1RM
  source ("Pinned TS · Dec 14 · Bench chart") and shows the same ready note with Use it and Hide (Hide is per device).
  Switching on the Log page re-plans the unticked, untyped sets.

## Bent lift charts and tested maxes (2026-12-18, local; #189)

- **The bend.** A lift chart (and the RPE Charts page's fitted curve) may bend at 4 reps to failure (`rpe_observed.KNOT`:
  4 @10, 3 @9, 2 @8): one slope from the RPE 10 single to the knot, another beyond, both fitted from the sets with no
  shape forced (a flatter top fits as readily as the RTS-style steeper one). It bends only when the sets have at least 5
  sets from 2 workouts on each side (at or below the knot, and beyond); otherwise it stays one straight line, as before.
  On the 2026-12-18 data copy no lift bends yet: each has only 2–3 sets at or below the knot in its last 182 days.
- **Tested maxes.** Logging table `tested_maxes` (movement, local training day, weight in kg), created by
  `tested_maxes.ensure_schema` from `init_db`. `GET`/`POST /training/tested-maxes`, `DELETE
  /training/tested-maxes/{id}`. A tested max pins the e1RM of that movement's workout on that local day in every RPE fit
  (lift charts, the page's cells, estimates and fitted curve) instead of working it out from the ratings, which also
  lets a workout at a single effort count. It never re-scales other workouts and never changes a TS, TM, saved record
  or planned weight directly; planning only changes through the refitted lift chart. A day with no logged sets of the
  movement is kept but unused, and the page says so. Future days, weights over 600 kg and movements without a chart
  assignment are refused.
- **Screens.** RPE Charts: the lift card adds where the line bends, or what it still needs to bend; a "Tested maxes"
  card under it lists each main lift's maxes (day, movement, weight in the chosen lb/kg) with Remove and an Undo line,
  and an add row (day, movement from that lift's logged movements, weight, unit). The fitted-curve card shows both
  slopes and marks workouts pinned by a tested max.

`tests/test_coaching_program.py`.

## Muscle-group icons on the exercise picker (2026-12-18, local; #192)

- **What it shows.** Each square card in the Log page's exercise picker has a small body figure in its bottom-right
  corner with the exercise's primary muscle highlighted in the accent colour. Front muscles (chest, shoulders,
  biceps, forearms, abs, quads, adductors, abductors, neck) use a front view; back muscles (triceps, lats, upper and
  lower back, traps, glutes, hamstrings, calves) use a back view with one torso and glutes, so the two read
  differently. Cardio is a heart, full body highlights everything, and a missing or unknown group is the plain figure.
  The title clamps at 3 lines and the muscle name and Hevy chip keep to the left 58% so nothing sits under the figure.
- **No Hevy images.** The figure is drawn by `training/static/muscle-icon.js` (`MuscleIcon.svg(muscle)`, pure markup
  from the muscle-group name the catalog already carries). Hevy's `thumbnail_url` is still not stored or used, so
  the icons work for custom exercises, exercises made here, offline, and without Hevy. Nothing changes on the server,
  in storage or in the sync.
- **Decision.** Hevy's thumbnails were set aside (2026-12-18): showing them depends on Hevy's servers, and keeping
  copies after leaving Hevy would mean keeping images the app doesn't own. Option B (corner figure, today's card
  otherwise unchanged) was chosen over a Hevy-style image on top from a mockup.

Tests: `training/tests/test_muscle_icon.cjs`; `test_log_open_bugs.cjs` stubs `MuscleIcon` for the picker block.

Later the app gained pictures of its own, which take the figure's place on an exercise that has them: see
"Own exercise pictures" (2026-12-22). Hevy's thumbnails stay ruled out.

## Dashboard styles in their own file (2026-12-18, local; #315 step 1)

- The dashboard page's one `<style>` block (3,048 lines) moved byte-for-byte into `static/dashboard.css`. The page
  links it with `<link rel="stylesheet" href="/static/dashboard.css?v=1">` exactly where the block was, so the order of
  style rules is unchanged and nothing looks different. `static/index.html` drops from 8,633 to 5,584 lines.
- Tests that checked dashboard style rules now read `static/dashboard.css`; `tests/test_local_page_assets.py` checks
  the page has no `<style>` block and links the file in its head.
- Next steps of #315 move each screen's script into its own file, one screen per step.

## Dashboard text shown as text (2026-12-18, local; #326)

- The check-in status line and the Volume · Fatigue custom date boxes now escape the text they insert (`escHtml`),
  closing CodeQL alerts #1 and #21. Ordinary messages and dates look the same. Test: `tests/test_dashboard_escaping.cjs`.

## Dashboard Settings and AI Coach chat in their own files (2026-12-19, local; #315 step 2)

- The page's Settings section moved byte-for-byte into three files, keeping every function name:
  `static/settings.js` (setup banner, Hevy key, AI provider form, coach equipment, program setup pointer),
  `static/ai-chat.js` (AI Coach chat: reviews, saved conversations, delete, context preview and space meter, sending)
  and `static/trial-backup-settings.js` (the former inline `<script id="trial-settings">`: model trial switch and
  history, Hevy backup mode).
- `settings.js` and `ai-chat.js` are classic scripts in the head, before the page script, so their functions stay
  page-wide like before; they only touch page state when called. `trial-backup-settings.js` stays the last thing in
  the body, as the inline block was, because it looks up its elements when it runs. `static/index.html` drops from
  5,584 to 4,717 lines.
- Tests that read this code now read the new files; `tests/test_local_page_assets.py` checks the load order.

## Dashboard Workouts tab in its own file (2026-12-19, local; #315 step 3)

- The Workouts tab section (Session Log list, filters, paging, detail, edits, soreness, set-weight fixes, Hevy pull,
  delete and archive) moved byte-for-byte into `static/workouts.js`, a classic script in the head after
  `ai-chat.js`, keeping every function name. It has no top-level state. `static/index.html` drops from 4,717 to
  4,077 lines. Tests that read this code read the page plus `static/workouts.js`.

## Dashboard Exercises and Exercise Metrics in their own file (2026-12-19, local; #315 step 4)

- The Exercises tab (info box, conflicts, pending badge, override form, catalog table and its search, filter and sort
  listeners) and the Exercise Metrics tab (list, filters, detail charts, back button) moved byte-for-byte into
  `static/exercises.js`, keeping every function name. `pct` and `escHtml`, which every screen uses, stay in the page.
- The file sets up its listeners when it runs, so it loads at the end of the body, after the markup and just before the
  page script; its functions are still defined before the page script runs, as they were when hoisted.
  `static/index.html` drops from 4,077 to 3,300 lines.

## Dashboard Trends tab in its own file (2026-12-19, local; #315 step 5)

- The Trends tab (readiness and pattern-fatigue cards and charts, their range and signal buttons, the training-load and
  readiness caches) and the Volume · Fatigue chart helpers moved byte-for-byte into `static/trends.js`, keeping every
  function name. It loads right after `exercises.js`, just before the page script, so its functions exist before the
  page script runs. `static/index.html` drops from 3,300 to 2,767 lines.

## Dashboard home cards in their own file (2026-12-19, local; #315 step 6)

- The Training Load card section (today's cards and recommendation, Volume · Fatigue card with its signal, range and
  custom-date buttons, today's workout preview, the refresh on window focus) moved byte-for-byte into
  `static/dashboard-cards.js`, keeping every function name. `REC_META` and `_fmt1`, which other screens use, stay in
  the page. The file loads after `trends.js`, just before the page script. `static/index.html` drops from 2,767 to
  2,381 lines.

## Dashboard Check-in, Hevy Sync, Log tab and Movement Trend in their own files (2026-12-19, local; #315 step 7)

- The last screen sections moved byte-for-byte into `static/checkin.js` (check-in form and the slider/number sync
  helpers), `static/hevy-sync.js` (manual and full sync, auto-sync timer and status), `static/log-tab.js` (daily
  entries list, edit, delete) and `static/movement-trend.js` (movement search, metric, window, chart), keeping every
  function name. They load after `dashboard-cards.js`, just before the page script. `static/index.html` drops from
  2,381 to 1,611 lines.
- This finishes #315: the page is now its markup plus the frame script (theme, state, bottom nav, tabs, init, the
  exercise mapping modal) and a few helpers shared by every screen (`pct`, `escHtml`, `REC_META`, `_fmt1`). Each
  screen's code is in its own file under `static/`.

## Auto-sync starts once (2026-12-19, local; #328)

Auto-sync marks itself running before it checks for a saved Hevy key, so page open and the tab becoming visible
no longer start two syncs. Every way a run ends (no key, key check error, sync error or failure) clears the flag,
so a later trigger can sync again.

## Dashboard files always rechecked (2026-12-19, local)

`/static/` files are now served with `Cache-Control: no-cache`, like the page itself: the browser asks each load
whether a file changed and gets a 304 when not, so an update shows on the next reload without bumping `?v=`. The
only service worker is the training one, scoped to `/training/` and network-only, so it never serves `/static/`.

## Refreshing the dev copy (2026-12-20, local)

`dev-copy.ps1`, kept untracked at the root of the main folder (gitignored, so a fresh clone lacks it),
copies the live databases into the local `hevy-fatigue-dev` container in one command. Over one SSH connection (default `brian@192.168.68.3`, container `hevy-fatigue`), the live container makes
consistent copies with `tools/backup_sqlite.py` and streams them back. The server keeps nothing afterwards. Both
copies must pass SQLite's integrity check and contain `daily_readiness` / `logged_sets`, or the dev copy stays
untouched. The dev container is stopped, the current dev databases (with their -wal/-shm) are kept as
`*.before-refresh` (replacing the previous ones), the copies go in, and the container restarts. The script prints
the newest set, imported workout and check-in. `-Undo` swaps the two sets back (running it again redoes it). The
local temporary copy is always deleted. `app.key` is never copied: the dev container keeps its own.

## Recoverable volume: hard sets per muscle group (2026-12-20; #336)

- For each of the 10 muscle groups, `recoverable_volume.py` (host root, next to `joint_baseline.py` and
  `coaching_stress.py`) counts the **hard sets** — working sets at RPE 7 or higher, warm-ups and
  conditioning never counted — done in the last N training sessions. N is the number of training days in
  the current microcycle: the active one if there is one, else the most recently finished one, else there
  isn't enough data yet. Skipped days and cardio-only sessions never use up the window.
- Each hard set credits the exercise's muscle split to each muscle it touches (1 for the main muscle, ½ for
  others at 10%+, or Hevy's own stored muscles as a fallback when no split is saved — the #342 rule).
  Counts are in half-set steps.
- Per muscle, if more than half its credited working sets in the window have no RPE, the count falls back
  to all of that muscle's credited working sets instead of just the RPE 7+ ones (`all_sets_rpe_missing`);
  the two counting methods are never mixed within one muscle.
- Nothing is stored: the count is always derived fresh from history and the current muscle splits, so
  correcting a split corrects history immediately. This step adds no route and no screen — #337/#338/#340
  build on it.

## Recoverable volume: signs and status per muscle group (2026-12-20; #337)

- `recoverable_volume.recoverable_volume_status()` gives each of the 10 muscle groups a provisional
  status after every session: **Recovering fine**, **Near your limit**, **Past your limit**, or **Not
  enough data yet**, each with the evidence behind it. Descriptive only — no prescriptions change here,
  and nothing shows on screen yet (#340 builds the display).
- Four fatigue **signs**, each day/session a muscle was credited working sets can carry any of them:
  - **Estimated-max drop**: a lift with TS history (`training_max_history`) compares TS e1RMs only, and
    signs at 3%+ below the average of its last 3 comparable sessions in the preceding 12 weeks (2+
    needed). A session without a matching TS row is skipped — not scored, not part of the baseline —
    which is how speed days drop out with no label. Every other lift compares the standard session
    e1RM (`training.stress_index.session_anchor`, same as #336's hard-set RPE rule) and needs a 5%+
    drop in **2 comparable sessions in a row**; the sign lands on the second. The baseline ignores
    breaks (pre-break sessions still set the lift's normal strength).
  - **Tiredness or poor recovery**: that day's `tiredness` or `perceived_recovery` check-in at 3+,
    counted for every muscle trained that session.
  - **Joint above usual**: the #154 joint baseline's replay says the day's upper or lower check-in is
    above personal usual (reused via `joint_baseline.replay_region`, never re-implemented). Upper covers
    Chest/Lats/Back/Shoulders/Biceps/Triceps, lower covers Quads/Glutes/Hamstrings/Calves/Back. Joint
    notice/review and lift holds are unchanged.
  - **Soreness**: that day's soreness check-in at 3 (Significant) or 4 (Severe), mapped by pattern
    (quad-dominant, posterior, upper push, upper pull, arms) to its muscles.
  - A missing check-in never counts as a zero; it simply gives no sign.
- **Status rules** (provisional): a muscle needs 2+ sessions crediting it in the #336 window to have a
  status at all. **Near your limit**: a sign in each of its last 2 consecutive sessions, or 2 different
  signs in the latest one. **Past your limit**: the latest session shows 2+ different signs and the one
  before it shows 1+. If the latest session shows no sign, the muscle reads **Recovering fine** whatever
  came before. **A break** (#344's 4+ rest days) stops an earlier session from combining with a later
  one — the status reads Recovering fine with reason `break` once 4+ rest days have passed since the
  last workout — but never resets the e1RM baseline, the hard-set counts, or the MRV range (#338).
- Nothing is stored: like #336, every result is a pure function of history, check-ins and joint
  decisions as of a cutoff, so a split or joint-baseline correction corrects history immediately. This
  step adds no route, no screen and no table — #338/#339/#340/#341 build on it.

## Recoverable volume: MRV range per muscle group (2026-12-20; #338)

- `recoverable_volume.recoverable_volume_mrv()` learns each muscle group's **MRV range** from the
  athlete's own history: nothing is stored, so every turning point is re-derived on every call.
- A **turning point** is a session where a muscle's #337 status first becomes **Past your limit**,
  after being anything else. It records that muscle's #336 hard-set count and counting method at
  that moment; the same muscle staying Past your limit at the next session is not a second turning
  point, only a break in status (recovering fine, near the limit, or not enough data) lets the next
  Past your limit count again.
- With 2 or more turning points in the **last 12 months**, the range is the lowest to the highest of
  their hard-set counts, in half-set steps (e.g. "Glutes have turned bad at 9½–12 hard sets").
  Fewer than 2 → **not enough data yet**; there is no formula or population-norm estimate. Turning
  points counted under the #336 all-sets fallback are kept in their own `fallback_range`, never
  mixed into the main one.
- To find turning points without replaying the whole year once per date, `joint_baseline.py` got a
  small, behavior-preserving refactor: the day-by-day loop inside `replay_region` moved into a new
  `_replay_history()`, which both `replay_region` and the new `above_by_date()` call. `above_by_date`
  gives every check-in date's "above usual" from one replay, which `recoverable_volume_mrv` uses
  instead of replaying per date. Every existing joint-baseline test still passes unchanged.
- Each qualifying past session (the last 12 months, with a start time) is replayed as of just after
  its own start, using today's microcycle size (#336's window isn't replayed historically), so a
  later session's signs can never change an earlier turning point. This step adds no route, no
  screen and no table — #340 shows the range on screen.

## Session advice follows the main muscle (#339)

- Live `training/session_advice.py` now weighs the lift's **main muscle** — the muscle(s) given a
  full working set by its split (the largest share; ties give more than one; half-credit muscles
  never count) — against that muscle's #337 recoverable-volume status, on top of today's existing
  check-in/trend rules. **Near your limit** blocks an `optional_set` (falls back to `hold`, same set
  count). **Past your limit** removes one back-off set (`reduce_set`, TS kept) when the lift has more
  than one working set, or asks for a `review` with just one. Pain or a high joint rating still wins
  outright — no increase, and the volume rule is skipped entirely once that's already decided.
- `AdviceView.cause` says whether the status actually changed the action: `'recoverable_volume'` only
  when it did (e.g. blocking an optional set, or turning a would-be hold into a reduce); otherwise
  `'session_rules'`, including when #344's tiredness reduction already got there first. Older frozen
  snapshots have no `cause` and load as `None`.
- Logging never imports host code. A small provider seam mirrors `host_reader.register()`:
  `session_advice.register_volume_provider(p)`, where `p.main_muscle_status(title, cutoff)` returns
  the lift's main muscle(s) and worse status, read as of the advice cutoff (never later). With no
  provider, or any failure reading or shaping its result, advice behaves exactly as before #339 and
  says the status was unavailable — this is logged without the triggering data.
- The host provider lives in `recoverable_volume.main_muscle_status()`, registered by
  `training_integration.enable()` next to `host_history.py`. `pick_main_muscle()` is the pure half:
  the lift's muscle-split credit picks its main muscle(s), and `recoverable_volume_status()`'s per-
  muscle result picks the worse of their statuses (an equal status keeps the first muscle in
  `muscle_groups.MUSCLE_GROUPS` order). A short cache keeps the newest cutoff's status for 10
  minutes, so one workout's lifts share one load of history instead of reloading it per lift.
- `VERSION` is now `provisional-session-v3` (#344 is v2), so frozen snapshots and outcomes keep
  their old model version. This step adds no route, no table and no screen/JavaScript change: the
  live workout already shows advice `message`/`reasons` as plain text, so the new wording (the
  muscle, its status and its evidence) shows up without a UI change.

## Recoverable volume card on the dashboard (2026-12-21; #340)

- `GET /api/recoverable-volume` is a thin route over `recoverable_volume.recoverable_volume_card()`,
  which reads the #337 status and #338 MRV ranges as of one cutoff. `card_rows()` is the pure half: one
  row per muscle credited in the window. Signs are sent only for a muscle near or past its limit, and
  never from before a break. A range is sent only when it was counted the same way as the row (RPE 7+, or
  all sets with RPEs missing). No table and no writes.
- `static/recoverable-volume.js` draws the card under Pattern stress: a front and back body figure drawn
  in the file (nothing fetched), a headline, and bars. Flagged muscles lead, then the most hard sets.
  Figure brightness and bar length share the card's highest count (or range) as their scale, so they
  compare muscles within this window and are not a share of a limit. The back figure's rear shoulder
  belongs to Back, matching the muscle-group definition.
- 2026-12-22: a full bar on the most-trained muscle read as "at its limit". The longest bar or limit
  mark now stops at 62% of the row, figure shading is capped at 55% of the accent, a grey track shows
  only on a muscle with a limit, each row states its own status, and the bars are one column.
- An earlier table version was rejected as too plain for the space it took.
- The smoothed fatigue score is shown as context only (higher is more fatigued) and changes no status.
- The card loads with the dashboard and again when the window regains focus. A failed read shows
  "unavailable" on this card and leaves the rest of the dashboard alone.
- The card can stay quiet for a long time: signs need check-ins on training days, and an MRV range needs two turning
  points. The 2026-12-21 data copy had none, so no range showed.

## AI Coach sees recoverable volume (#341)

- `coaching_volume.py` is a new, read-only host module: it never writes, never contacts Hevy and never
  raises to its caller. It shares #337/#338/#340's numbers (`recoverable_volume.card_rows()`) rather than
  running a second calculation, and reuses the training app's `_sign_label` for the same evidence text sessions
  advice (#339) already uses.
- Three moments, three bases: `coaching_volume.current(db)` for general chat, a joint call and the old
  `start` review ('now'); `coaching_volume.current(db, cutoff=day_start(day), basis='before_checkin')`
  for a daily check-in, cut off at that day's local midnight so no same-day session leaks in; and
  `coaching_volume.finished(db, week_context_result)` for the weekly coaching call (and the old `end`
  review), describing the end of the just-finished microcycle rather than right now.
- `finished()` replays the #337 status once per trained session of the finished microcycle plus once more
  at "now" (`recoverable_volume.recoverable_volume_replay()`, new, loads history once for the whole span),
  using that microcycle's own day count throughout — never the currently active plan's, even when a
  different one is active. Its last-but-one replay (just after the last trained day) is what the coach
  sees; the final one (now) only supplies the rest-days-since-finish count.
- **Cut proposals**: a muscle **Past your limit** at the end of the finished microcycle lists its
  `cut_candidates` — lifts whose main muscle (full credit; ties included) it is and that plan more than
  one working set. The coach may only propose from this list, never invent one. Four or more rest days
  since the microcycle finished (`break_since_finish_days`) empties the list: a break starts the muscle
  over (#344).
- **Proven extra sets**: `coaching_volume.accepted_extras()` reads which session-advice "add a set"
  suggestions (#339's `optional_set`) were accepted and actually done, from `advisory_outcomes` joined to
  `session_advisories` (read-only, parameterized). `proven_extras()` then keeps only the ones where every
  muscle the lift credits — half credit included — stayed Recovering fine from that session to the end of
  the microcycle; a muscle that was Not enough data yet does not count as fine. Each proven extra carries
  `planned_sets` and `proposed_sets` (planned + 1) so the coach can propose writing it in, never a number
  it invents.
- The coach's `BRIEF` and `DAILY_RECOMMENDATION_INSTRUCTIONS` (`coaching.py`) were extended, not replaced:
  a daily check-in may mention a near/past muscle with its hard sets and latest sign but never proposes a
  change from it; a weekly call may cut from `cut_candidates`, or add from `proven_extra_sets` or (#358, below)
  `add_candidates` only, tagged `volume` in the existing weekly-summary reasons, and the athlete's tap still
  applies everything.
- `coaching.build_report(..., volume=None)` stores the section under `recoverable_volume` and adds one
  limitation when `volume` is given; it is in no trimming list, so it always survives budget cuts, and
  `coaching_digest.condense()` carries it across when present. Callers: `main.coaching_create`,
  `joint_coaching.prepare` and the old `start` review pass `current(db)`; `daily_coaching.prepare` (both
  paths) passes `current(..., basis='before_checkin')`; `weekly_coaching.prepare` passes `current(db)` for
  `start` and `finished(db, context)` for `call`/`end`. The Week in review card (`weekly_review.review`)
  does not receive it.
- A failed read (anywhere in the chain) gives `status: 'unavailable'` and an empty muscle list rather than
  breaking the conversation; `DAILY_RECOMMENDATION_VERSION` and `training-digest-v1` are unchanged, so
  already-saved daily notes and digests simply have no section.

## Weekly call adds sets to find a limit (#358)

The weekly call now proposes one more set for up to two muscles that recovered fine, to learn how much they can
handle. This changes one #191 rule: the call could previously only add a set already accepted during a workout.
`coaching_volume.finished()` picks the muscles and lifts (version `coach-volume-v3` since #361); the coach only words them,
and may propose fewer, never others. Nothing changes without the athlete's tap (ADR 0002). No route, table or
accept/undo change, and live session advice is untouched.

**The rule.** A muscle can get a set when it is Recovering fine after the last trained session and was never Near or
Past during the microcycle; no muscle is Past at the end; its hard sets were counted from RPEs; every planned day
working it was trained with tiredness and recovery answered that day; at least 90% of its planned sets were done;
fewer than 4 rest days have passed; one more hard set stays below the bottom of its MRV range (when the range was
found with at least half the same lifts); an existing next microcycle doesn't already plan more hard sets for it;
and none of its main lifts is climbing (e1RM progress or working-load trend `progressing`,
`coaching.lift_directions()`).

**The lift.** One whose main muscle this is, appearing once in its day, with fewer than 6 working sets, not falling,
not on joint hold, and with no credited muscle Near or Past. The added set copies its last `normal` non-top working
set, which must be planned at RPE 7 or higher. Flat lifts go before unknown ones, then fewer credited muscles, fewer
sets, plan order. The two picked lifts share no muscle, half credit included. New muscles are ordered by having a
top-set lift, then fewest hard sets.

**Target plan.** The next microcycle if one is active with days to do (pending days only; `target_plan` names it),
otherwise the finished one. `cut_candidates` uses the same target.

**Limit searches.** Once the athlete accepts an added set, that muscle has an open search: it goes first at later
calls, oldest first, and keeps its slot while paused, except when a climbing lift pauses it. Its main lifts are
listed in `keep_lifts` for the coach to leave alone. A search ends when the muscle goes Past its limit
(`limit_reached`), reaches `at_known_limit`, has `no_suitable_lift`, or a main lift is on joint hold (`joints_up`);
the muscle is then an ordinary candidate again. A swapped lift keeps the search open and is listed in
`changed_lifts`. Boredom is the coach's call from the athlete's own words. Nothing new is stored: `previous_searches()`
reads the evidence saved with an earlier weekly call (up to 3 microcycles back, hidden conversations included).

**Reasons.** `not_adding` gives the first that applies: `after_break`, `another_muscle_past_limit`,
`not_recovering_fine`, `not_enough_data`, `rpes_missing`, `day_not_trained`, `checkin_missing`, `sets_not_done`,
`at_known_limit`, `next_plan_already_higher`, `lift_climbing`, `joints_up`, `no_suitable_lift`, `waiting_turn`.

**MRV ranges** now record the main lifts behind each turning point (`range_lifts`); the dashboard card's "Went past
your limit at…" line names up to three of them.

**Failure.** A failed add step, or a failed read of the next microcycle, gives empty `add_candidates`, `not_adding`,
`limit_search` and `keep_lifts` and one log line with no data; cuts and the muscle picture are kept. Because the
saved `limit_search` is then empty, searches open before that call are forgotten, and reopen when another added set
is accepted. Daily notes and general chat never have these keys.

## Starting limits and the onboarding questions (2026-12-22; #361)

An MRV range takes two turning points, so a new athlete can give each muscle a **starting limit** first: typed in
(`entered`) or suggested by a few questions and accepted (`answers`). This narrows one #191 rule: "no formula or
population-norm estimate" still holds for the learned MRV range; a starting limit is separate and labeled as such.

- It never changes a muscle's status, live session advice or the learned range. A learned range replaces it, on the
  card and for the coach.
- Entered limits stop the weekly call adding sets just below them (`at_entered_limit`, right after `at_known_limit`;
  it also ends an open limit search). Suggested limits block nothing; the coach only sees them.
- Stored per week, converted when read: `weekly * microcycle_days / days_per_week`, to the nearest half set. With no
  `days_per_week` the factor is 1. Entered limits carry the athlete's own training days; suggested ones take them from
  the last 28 days of training (2+ dates over 14+ days), else none.
- It counts RPE 7+ sets, so a row counted as `all_sets_rpe_missing` never shows one.
- One JSON value in the host `app_settings` table, key `starting_limits_v1`. No table, migration or logging storage.

`starting_limits.py` validates, stores and converts (`attach_rows`, `attach_card`), and `recent_summary()` counts last
week's sets per area through `recoverable_volume.recent_training()`. Routes: `GET`, `PUT` and `DELETE
/api/starting-limits`; `GET /api/recoverable-volume` adds `starting` and, per row, `starting_limit`. If that step fails,
the card is returned as before, without the `starting` key. The coach's section is `coach-volume-v3`.

`static/starting-limits.js` owns the offer, both forms, saving and Undo, and is the only place with the suggestion rules
and RP Strength's usual weekly limits. For each muscle the first rule that applies: its area is still beat up (low end
× 0.75); it stays sore, or a bit more was too much before (low end); the area gets little work now, by answer or by a
logged count under 6 (low end); otherwise the middle. An area with a logged count skips the counting question.
`RecoverableVolume.load` runs on every window focus and does not redraw the card while a form is open. Settings has a
Muscle limits card that opens the same form on the dashboard.

## Own exercise pictures (2026-12-22, local; #192)

- **What it is.** The app shows its own pictures, added over time on a plain drag-and-drop page,
  `/training/pictures`, so no workout has to be started. It is a tool, not a feature: deliberately not in the menu,
  reached from the "Add pictures" button in Settings (added 2026-12-23) or by its address. Each exercise can have a start
  and a finish picture, which fade between each other in a 3 second loop (no GIFs). Start is optional. With reduced
  motion only the finish picture shows.
- **Shipped pictures (2026-12-23).** Brian wants their own pictures in the public repo for everyone, which replaces the
  build plan's "never commit a picture" for those (tests still use made-up bytes). They live in
  `training/bundled_pictures/`, matched by exercise id and otherwise by exact name; an upload on the install wins, and
  removing it brings the shipped one back. Upload on the dev copy, then `python -m tools.export_pictures` copies them
  into the folder for commit. The usual route instead (2026-12-23): Brian drops originals into `pictures-inbox/` at the
  root of their own checkout (ignored by git and Docker) with loose names such as "bb bench bottom", then asks Claude to
  "import pictures". Claude matches each file to an exercise (looking at the picture, asking where unsure), writes a plan
  `[{"exercise": title, "finish": path, "start": path or null}]`, runs `python -m tools.import_pictures plan.json`
  (same square/resize/card rules as the upload page), shows the matches and results, and commits only on their yes.
  Imported originals move to `pictures-inbox/done/`. To withdraw one, delete its folder and its line in `index.json` (git history keeps it).
- **Where they show.** A picker card with a picture has the picture on top, then the name and muscle, at the same size
  as every other card; one without is unchanged, muscle figure included. In a workout the loop is at the top of the
  Info sheet.
- **Storage.** Logging table `exercise_pictures` (`training/exercise_pictures.py`), keyed by
  `hevy_exercise_cache.id` (a draft's `template_id`), with no foreign key so an exercise sync never deletes a picture.
  Database backups include the pictures. The browser pads to a square with the corner colour, resizes to 720×720 JPEG
  and crops a 320×320 card picture around the figure; the server only checks base64, size (1 MB) and the JPEG header.
  No new Python dependency.
- **Page behaviour.** One row open at a time, no dialogs. Two files dropped together fill both slots (names with
  "start" and "finish" decide, else the order given). Replacing means choosing the pictures again; Remove copies them
  first, so Undo (while the page stays open) restores the same bytes.
- **Rule.** Never commit a picture to this repository, including as a test fixture or in documentation.

Tests: `training/tests/test_exercise_pictures.py`, `training/tests/test_exercise_pictures_ui.cjs`.

## Logger folder and file names (2026-12-26, local; #366 stage 2, #313)

The logger's package is now `training/`, and its three files that shared a name with a host file are
`training/app.py`, `training/storage.py` and `training/hevy_api.py`. The host keeps `main.py`, `database.py` and
`hevy_client.py`, so `main:app` and the Docker start command are the same. There are no compatibility shims.

- Only names, comments and docs changed: no address, table, setting, database filename, browser storage key or stored
  data. `training/hevy_recovery_model.py` is byte-identical, because its hash is stored in every shadow trial record.
- `RACKBOOK_DB_PATH`, `RACKBOOK_READ_ONLY_PREVIEW` and `rackbook.db` keep their names permanently (#366).
- Offline tools: `python -m training.fatigue_trial_replay` takes `--training` and `--training-version`;
  `tools/replay_recommendations.py` reads `training-trial-dashboard.json` and still opens the earlier export name.
- Dated notes and finished plans moved to `docs/archive/`, which also explains the old name. Current release rules and
  new release evidence are in `docs/release-and-rollback.md`.
- `tests/test_retired_name.py` walks every project file and lists the few exact words still allowed.

## RPE Load counted each day once (2026-12-29, local)

The RPE Load bars and line on Volume · Fatigue added the whole day's stress once per session, so a day with two or
more sessions was counted two or more times, and they used the default scaling factors instead of the saved ones.
Each date is now scored once with the saved conditioning and hypertrophy factors, as training load does. Only the
chart changes: it is worked out on each load, so past days correct themselves. No stored data, schema or setting
changes. Rollback is reverting the commit.

Tests: `tests/test_volfatigue_stress.py`.

## Check-in loads use the saved scaling factors (2026-12-29, local)

The check-in worked out yesterday's Intensity Load and Volume Load with the default conditioning and hypertrophy
scaling factors. It now uses the saved ones, as training load and the RPE Load chart do (`_stress_scales` in
`main.py`). Stored check-ins are left as they are: the two numbers are only shown, never scored. No schema or setting
changes. Rollback is reverting the commit.

Tests: `tests/test_volfatigue_stress.py`.

## Force Full Sync loses nothing (2026-12-30, local; #380)

Force Full Sync used to wipe the imported workouts before contacting Hevy, so a workout deleted in Hevy since the last
sync disappeared with no archived copy, and an unreachable Hevy left the history empty.

- `importer.initial_import` downloads the whole history before changing anything, then asks Hevy about each missing
  workout individually. Only a 404 (`get_workout` returns `None`) counts as deleted.
- The wipe and rebuild are one transaction. Every session that was there before and was not rebuilt is put back
  (`host_archive.snapshot_all` / `put_back`); confirmed deletions are then archived through
  `training_integration.hevy_deleted`. Workouts restored after a Hevy delete stay live.
- Any Hevy failure changes nothing: the route answers 502 (unreachable) or 500. `last_sync` is no longer cleared and
  `sync_full_error_state` is no longer written. The new `last_sync` is the time the download started.
- App saves keyed by UUID are still re-applied from the server copy (ADR 0003). No migration, setting, route or page
  change.

Tests: `tests/test_full_sync_deleted_workouts.py`, `tests/test_full_sync_preserves_entries.py`.

## A workout saved during Force Full Sync reaches the dashboard (local; #383)

Force Full Sync rebuilds the dashboard tables in one transaction, so the host database is locked for writing while it
runs. A workout saved in that window was kept on the server, but writing its dashboard copy could give up after
SQLite's 5 seconds and be marked `failed`, and it could stay off the dashboard.

- After every sync, normal or full, successful or failed, `training_integration.catch_up_local_workouts` writes the
  dashboard copy of any saved, non-archived workout whose `workout_saves.monitoring_refresh` is not `complete`. A copy
  already on the dashboard is not rewritten, and a catch-up failure never fails the sync.
- The Finish screen may still say "Didn't update" for a moment; its **Check dashboard update** button shows
  "Up to date" once the sync ends.
- Saving does not wait for syncing and the SQLite timeout is unchanged. No migration, setting, route or page change.

Tests: `tests/test_full_sync_concurrent_save.py`.

## Sync Now reports a failed sync (2026-12-30, local; #381)

`POST /api/sync` answers 200 with `status: "complete"` and an `error` field when Hevy is unreachable or the key is
wrong. Sync Now ignored `error` and showed "Sync complete". It now shows "Sync failed:" followed by that message, and
does not redraw the dashboard. No route change; the check-in's silent sync and Force Full Sync are as they were.

Tests: `tests/test_sync_now_message.cjs`.

## Escape closes the day-preview swap picker while it loads (2026-12-30, local; #382)

Escape is heard only while focus is inside the picker, but focus stayed on the Swap button until the exercise list had
loaded, so an early Escape was lost and the picker stayed open. Opening the day-preview swap now puts focus on the
picker itself at once, then on the search box after loading as before. Add exercise and mid-workout Swap are unchanged.

Check: `tools/check_builder_replacement_browser.py` holds the exercise list back and presses Escape while it loads.

## Planner shows the current e1RM (2026-12-30, local; #244)

The Microcycles editor shows the current e1RM under each movement's name, on days not yet completed: the page's kg or
lb in bold, then the other unit, where it came from and its date. It follows the Log page: a chosen source's history (named; no TS), otherwise a pinned TS from the last 90 days,
otherwise the movement's history from the last 90 days. A pinned TS that is older or undated is shown as needing
confirmation on the Log page and does not fall back to history, as the logger does not either. "e1RM unavailable"
means a request failed; it is retried on the next redraw. Answers are kept until the page reloads. Display only: no
new route, and nothing is written to the plan or draft. The Log page's e1RM tile stays in lb.

Tests: `training/tests/test_builder_current_e1rm.cjs`, `tools/check_builder_weight_settings_browser.py`.

## AI Chat: scrolling and memory between chats (2026-12-30, local; #249)

- Scrolling back up after a reply was already fixed (6aaefc4); `tools/check_coaching_browser.py` now checks it.
- A new review's prior excerpts come from the latest three chats that have a completed reply, so empty or failed
  chats no longer use up places. Daily check-ins and deleted chats are still left out.
- On an over-budget full report the excerpts are now shortened to the digest's size first and dropped only after
  stale movements. `preserved_sessions` moved to after them, so completed-week detail is not cut while older chat text
  remains. Under budget nothing changes.
- A fifth read-only lookup, `past_conversations` (`limit` 1 to 10, optional literal `contains`), returns earlier chats
  without the current or deleted ones, daily follow-ups only, and within the daily note's cutoff. It is behind the
  same switch as the other lookups (`COACH_TOOLS_ENABLED`, or a digest conversation). No schema or setting change.

Tests: `tests/test_coaching.py`, `tests/test_coach_tools.py`, `tests/test_daily_coaching.py`.

## A failed coach message says why (2026-12-30, local; #287)

`provider_errors.py` turns a refused or failed request into one plain sentence (out of credits or over the spending
limit, rejected key, rate limit, unknown model, provider trouble, unreachable), followed by the provider's own words,
clipped. Other failures read as before. Refusals before streaming, errors in the middle of a reply and errors after a
lookup all use it. An error event now ends the reply: the turn is saved as failed before the page sees the error.

On the Week in review card a second status line under the reply box shows chat progress and errors. The typed text goes
back in the box and the saved turns are read again, so the next send is not refused. A chat that changed elsewhere (409)
reloads the card with the text kept. A failed Plan next week or Try again reloads the card and shows the reason. AI Coach
also keeps the typed text and reads the turns again. Nothing is resent automatically. No schema, setting or route change.

Tests: `tests/test_provider_errors.py`, `tests/test_coaching_stream.py`, `tests/test_weekly_review_next_week.cjs`,
`tests/test_ai_chat_send_failure.cjs`.

## The proposed week stays through follow-up questions (2026-12-30, local; #389)

The Week in review card shows the newest usable proposal in the weekly call's conversation, not only what the newest
reply holds. It previews complete replies from newest to oldest and stops at the first usable one, so Accept posts that
reply's text and turn. A newer reply whose plan cannot be used is skipped, and the card says the week shown is the
earlier one. With no usable proposal, a failed latest turn reads "Didn't finish" as before and a complete one reads
"No proposed week yet". Once a reply is complete, Try again sends the call message as a normal turn, because
`AICoach.reviewWeek` sends nothing then. Page code only: no route, schema or setting change.

Tests: `tests/test_weekly_review_next_week.cjs`, `training/tests/test_weekly_call.py`.

## Next week in any chat carries the finished week forward (2026-12-31, local; #288)

A check-in chat could be handed evidence with the finished week missing, and the coach then invented a new one. The
lookups and the digest are now on unless `COACH_TOOLS_ENABLED=0`, so a new chat lists every plan day by day and can
look a plan up. `coaching.CARRY_FORWARD` is added to every turn except the daily note, with the switch on or off and
for models that refuse tools: next week starts from the finished microcycle's days and movements, and a coach that
cannot see all of them says so and asks instead of listing movements. Saved conversations are never rebuilt, so only
chats created after the update get the digest. No schema or route change.

What the real model answers is checked by hand on the dev copy; automated tests use mocks only.

Tests: `tests/test_coaching_digest.py`, `tests/test_coaching.py`, `tests/test_daily_coaching.py`.

## Bodyweight sets, and body weight in pull-ups and dips (2026-12-31, local; #392)

Stress (the dashboard's own; the training stress index follows its own rules, see #394 below):
- Every rated bodyweight lifting set is scored from RPE (or RIR) and reps alone. Body weight never changes a
  stress number, and unrated sets stay left out.
- A rated set with no weight that the RPE chart cannot read (timed, or more than 30 reps) is not scored, and the
  Session Log says so.
- This applies from app setting `bodyweight_sets_start`, set to the local date at first startup and never moved.
  Earlier days keep their numbers.

Body weight in volume and estimated max (`bodyweight_load.py`), for pull-ups, chin-ups and dips by default
(#396 lets the athlete add or remove bodyweight exercises, see below):
- Plain is body weight, weighted is body weight plus added, assisted is body weight minus assistance. By default
  band, machine, scapular, muscle-up, bench and floor versions stay as logged, as do push-ups and everything else.
- It shows in workout details and on the Exercises page, past workouts included. Every workout uses the 7-day
  average on the latest weigh-in on or before the workout day, at most 15 days old, automatically (#401). A
  weigh-in dated after the workout is never used.
- No usable weigh-in: workout details keep the logged numbers, and Exercises charts and records leave those sets
  out.
- Settings -> Body weight in lifts (app setting `bodyweight_lifts_enabled`, on unless `0`). With it off, or with
  no weigh-ins at all, these lifts behave as before everywhere.
- The host table `bodyweight_choices` holds answers saved before #401. It is no longer read; it is kept for
  rollback, and a full sync still keeps it.
- Routes: `GET`/`PUT /api/settings/bodyweight-lifts` (`{"enabled": ...}`). Session detail adds `bodyweight`
  and, per exercise, `bodyweight_applies` and `bodyweight_lbs`; exercise metrics adds `includes_bodyweight`; session counts add `unscored_no_rpe`.

Deliberately unchanged: saved and imported records (`weight_lbs`, `estimated_1rm`, Hevy payloads), recommendation
history, the coach's loads, recoverable volume, the fatigue
trial, the pattern and replay feeds, the Load trend tag (logged weight, since body-weight wobble would read as
progress) and the Progress page's 14-day limit.

Tests: `tests/test_session_scoring.py`, `tests/test_bodyweight_load.py`, `tests/test_bodyweight_exercises.py`,
`tests/test_session_log_detail.py`, `tests/test_session_log_text.cjs`, `tests/test_session_log_ui.cjs`,
`training/tests/test_body_weight.py`, `training/tests/test_hevy_backup.py`.

## Choosing which bodyweight exercises count (2026-12-31, local; #396)

- Settings -> Body weight in lifts has a search box over the library's bodyweight exercises. One click adds, one
  click removes; there is no popup or Save button. Chosen exercises that have never been logged wait behind one
  "not logged yet" button.
- Defaults are unchanged (the title rule in `bodyweight_load.kind`). Any can be removed and any other bodyweight
  exercise added. There are no percentages: full body weight, plus added weight or minus assistance.
- Choices apply to past workouts too, and the weigh-in rule and the switch work the same for every chosen
  exercise. The dashboard's stress is never affected; since #394 the training stress index follows these
  choices.
- Only differences from the title rule are stored, in the host table `bodyweight_exercises` by upper-case exercise
  ID (`added`, `assisted`, `off`), so a rename keeps the choice. A full sync keeps them.
- The list: `reps_only` and the bodyweight types, without cardio and band `reps_only` work
  (`training/local_exercises.bodyweight_catalog`). A logged exercise that counts but left the library is still
  listed so it can be removed.
- Routes: `GET /api/settings/bodyweight-lifts/exercises` (`{"exercises": [{id, title, on, logged}]}`) and
  `PUT /api/settings/bodyweight-lifts/exercises/{id}` (`{"on": true|false}`; 404 for an unlisted ID).

Tests: `tests/test_bodyweight_load.py`, `tests/test_bodyweight_exercises.py`, `tests/test_session_log_detail.py`,
`tests/test_session_log_ui.cjs`, `training/tests/test_bodyweight_catalog.py`.

## Exercise thumbnails on the Exercises page (2026-12-31, local; follow-up to #192)

- Every row on the Exercises page has a thumbnail: the exercise's picture, or an empty frame to add one. Clicking it
  opens the pictures under that row, one row at a time. The rest of the row still opens the exercise, whose page has the
  same thumbnail at the top.
- Pictures are not added from the workout log (decided 2026-12-31: the exercise database is where they belong). Log only
  shows them, as before: picker tiles and the loop in Info.
- No Save button or popup. A choice saves once there is a finish picture; a start picture chosen first waits, in this
  page only, and says so. Two files at once fill both slots by the same rule as the upload page.
- Replacing one picture sends the other's stored bytes back unchanged. Remove copies the pictures first, so Undo restores
  them while the page stays open. Shipped pictures can be replaced, not removed.
- If the picture index did not load, there are no thumbnails, so nobody overwrites pictures they cannot see.
- The page lists only logged exercises. Settings -> Add pictures covers the rest of the library and doing many at once.
- Code: `ExercisePictures.editor` in `training/static/exercise-pictures.js` and the thumbnails in `static/exercises.js`.
  The host page calls the existing `/training/exercise-pictures` routes; no route, table or save-payload change.
- Pictures are added in the app; `pictures-inbox/` is no longer used (decided 2026-12-31). `tools.export_pictures` is the
  way to ship them.

Tests: `training/tests/test_exercise_picture_slots_ui.cjs`.

## Stress counts RPEs that Hevy cannot store (2026-12-31, local; #231)

Decisions:

- Every rated set counts toward stress at its exact RPE. This covers what Hevy drops: below 6, and 6.5.
- Going forward only. Earlier workouts are not recounted, including by a Force Full Sync, so stress is expected to run
  higher than older history for a few weeks.
- Estimated maxes, the session RPE feel check and what is sent to Hevy are unchanged.
- Average RPE (Show Details and the coach's workout summary) includes the exact values for new workouts.

Rules:

- `workout_logs.rpe` is unchanged. The separate, nullable `workout_logs.exact_rpe` is filled only when `rpe` is empty,
  the workout is dated on or after the app setting `exact_rpe_start`, and the logger has an RPE above 0 for the set.
- `exact_rpe_start` is written once, at the first start of this version: today, or tomorrow when a workout saved in the
  app is already dated today.
- Only stress and average RPE read `exact_rpe` (`session_scoring.effective_rpe`), including sets with no weight (#392).
  Sets with no RPE are still not scored, and workouts logged only in Hevy are unaffected.

Tests: `tests/test_exact_rpe_stress.py`, `tests/test_local_first_import.py`.

## Body weight in the training stress index (2027-01-01, local; #394)

This is the training side's stress (Stress page, live stress and load on Log, the coach's stress figures), version
`training-stress-v3`. The dashboard's stress is unchanged.

- Lifts switched on in Settings -> Body weight in lifts are scored on body weight plus the added weight; assisted
  ones on body weight minus the weight entered. With no weight entered, or a weight at or above body weight, an
  assisted set is scored from reps and RPE alone.
- Every other bodyweight exercise (push-ups, band versions and so on) is scored from reps and RPE alone, and any
  weight entered is ignored. Reps-and-RPE sets never set the 84-day reference.
- A bodyweight set with no RPE adds nothing (`unrated_sets`). Other lifts keep the RPE 5 estimate (#400).
- Body weight is the 7-day average on the latest weigh-in on or before the workout's local day, at most 15 days old.
  Nothing is asked; since #401 volume and estimated max use the same rule. With no usable weigh-in, or the switch
  off, the switched-on lifts are scored from reps and RPE alone.
- Past workouts are rescored, including the coach's figures. Nothing is stored and nothing typed changes: saved sets,
  drafts, Hevy payloads, estimated maxes, TMs, suggested weights and the loads the coach sees are as logged. Saved
  coach reports are not regenerated.
- Code: `training/bodyweight_stress.py`, `bodyweight_load.StressKinds`, `host_history.bodyweight_kind` through
  `training/host_reader.py`. Tests: `training/tests/test_bodyweight_stress.py`, `training/tests/test_stress_route.py`,
  `tests/test_bodyweight_load.py`, `tests/test_coaching_stress.py`, `training/tests/test_log_set_stress.cjs`.

## One weigh-in rule for body weight, and no question (2027-01-01, local; #401)

- Volume, estimated max and training stress use one rule for every workout, past and new: the 7-day average on the
  latest weigh-in on or before the workout day, at most 15 days old (`training.bodyweight_stress.MAX_AGE_DAYS`),
  used automatically.
- The "Use the last weigh-in?" question, its buttons and `PUT /api/workout-sessions/{id}/bodyweight` are removed.
  Saved answers are ignored; their rows and the `bodyweight_choices` table stay.
- With no usable weigh-in nothing new is shown. Past workouts can show different numbers, because nothing is stored.
- The Settings switch, the exercise picker, the dashboard's fatigue (including its use of
  `bodyweight_sets_start`) and the training stress formula are unchanged.

Tests: `tests/test_bodyweight_load.py`, `tests/test_session_log_detail.py`, `tests/test_session_log_text.cjs`,
`tests/test_session_log_ui.cjs`.
