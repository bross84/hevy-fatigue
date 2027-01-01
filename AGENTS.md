# Hevy-Fatigue repository guidance

AGENTS.md and CLAUDE.md contain the same instructions; keep them synchronized.
Start with docs/hevy-context.md and docs/training-integration.md. Release and
rollback instructions are in docs/release-and-rollback.md.

## Application boundaries

- One FastAPI host, vanilla-JavaScript pages, no bundler/framework or redesign.
- Host monitoring owns SQLAlchemy and DB_PATH. Training logging owns stdlib
  sqlite3 and RACKBOOK_DB_PATH, mounted at /training. Never merge their tables or
  assign the logging path to DB_PATH. Startup must explicitly initialize both.
- Preserve host daily/pattern models and Hevy-imported inputs. Exact local RPEs
  belong to logging, with one exception (#231): `workout_logs.exact_rpe` holds the ones
  Hevy cannot store, from the `exact_rpe_start` day on, for stress and average RPE only.
  Never use it for estimated maxes, the feel check or Hevy. Same-day cutoff,
  missing-data rules and trial model timing remain unchanged. Never regenerate frozen trial records.
- credentials.py owns active Hevy credentials, encryption and fallback behavior.
  Keep the host key with host encrypted settings. Do not copy credentials into
  logging storage or print keys/encrypted values/key-file contents.
- Keep package-relative imports and package-relative asset paths. No sys.path
  shims or temporary environment swapping to work around module collisions.
- Use the trainingUrl helper for training requests/dynamic navigation. Static
  training links/assets live under /training; host Settings is /#settings. The
  training worker scope must remain /training/ and network-only.
- Preserve TS pinning, TM behavior, low exact RPEs, canonical completed weights,
  keypad/tap stability, timers and microcycle completion only after save.

## Implementation and safety

Implement requested changes directly. Keep service logic separate from routes,
SQL parameterized and request models explicit. Preserve unrelated edits.
HEVY_WRITES_ENABLED defaults to 0; preview also blocks at the client layer.
Never use the real Hevy account or real databases in tests/experiments. Mock the
client below routes and use temporary SQLite. tools.preview_app provides an
entirely mocked disposable preview. Never deploy intermediate logging builds.
Use 127.0.0.1:8135 for the local Docker dev server. Replace the active local
preview on that port and shut down superseded previews.

Every combined UI save supplies a persisted UUID and frozen payload. The server
copy comes first: all required local records plus journal completion commit
atomically under the save's record key before any Hevy I/O (ADR 0003). Hevy is a
backup. Commit sending before each Hevy create, store the Hevy ID only as a link,
and never automatically repost a create that is sending or needs a check. The
Hevy lookup is read-only and requires a full match. Hevy updates are full PUT
replacements and may retry. Trial and monitoring refresh run after the required
local commit and are nonblocking.

Keep existing container identity, port 8125, network and CasaOS configuration.
Prepare/test locally; no incidental production cutover, service retirement or
source-project edits. Keep old database/key rollback material intact.

## Verification and delivery

- python -X utf8 -m unittest discover -s tests
- python -X utf8 -m unittest discover -s training/tests -t .
- node tests/test_recommendation_ui.cjs
- node tests/test_draft_transfer.cjs
- node tests/test_save_recovery_ui.cjs
- Run every training/tests/*.cjs, Docker build/startup, and mocked browser checks.
- Record baseline failures separately; do not weaken behavioral assertions.
- Report physical-device/deployed-data checks separately from automation.
- Update context, release evidence and rollback instructions with behavior changes.

Do not commit or push: the host context reserves commits for Brian's review.
Use conventional logical commits if that restriction is explicitly lifted.
Each computer or tool has its own staging branch, so no two ever push to the same branch:
Claude on the desktop (DESKTOP-HOME) uses `dev`, Claude on the laptop (BRIANR_FIMMTECH)
uses `laptop-dev`, and Codex uses `codex-dev`. Check `$env:COMPUTERNAME` to tell which
computer this is; on an unknown computer, ask Brian. Ask Brian before creating any other
branch. Each staging branch reaches `main` only through a pull request; after a merge into
`main`, pull `main` into the staging branch before starting new work there.
Where Claude works: a new Claude chat opens in the main folder, which sits on `main`.
Claude must not edit there. Before the first edit, switch to this computer's staging folder,
`.claude/worktrees/dev` on the desktop or `.claude/worktrees/laptop-dev` on the laptop,
confirm it is on the matching branch (`git branch --show-current`), and make every edit,
test run and preview from that folder (a branch cannot be opened in the main folder while
git has it open in its own folder). The laptop has no Docker: use tools.preview_app there
and report the Docker check as not run. Codex keeps to its own `codex-dev` folder.

Naming the chat (Claude only; Codex skips this): as soon as a chat's work is tied to a
GitHub issue, rename the chat with the session-title tool to the issue number and a short
plain description, for example "#327 Muscle figure on workout cards". When no issue applies,
use a short description alone. If the work moves to a different issue, or a new issue is
opened for it, rename the chat again. Keep any name Brian chose unless Brian asks for a change.

## Agent skills

### Issue tracker

Issues live in GitHub Issues for bross84/hevy-fatigue (via the `gh` CLI). See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
