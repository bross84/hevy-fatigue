# Archive

History only. Open work lives in GitHub issues (bross84/hevy-fatigue); current behaviour is described in `docs/hevy-context.md`, `docs/training-integration.md`, `docs/release-and-rollback.md` and `training/docs/training-context.md`.

Files here keep their original wording, including old names, paths and commands. Do not run commands from them without checking the current guides first.

## The old name

The workout logger was a separate app called **Rackbook**. It was imported in October 2026 (PR #70) from `https://github.com/bross84/rackbook` (local folder `531BBB-AR`, revision `2e317280b07051e104c37a1126b8eff9c98b1d37`, MIT, same owner) into a `rackbook/` folder, and its licence is kept in `training/LICENSE`. In December 2026 the name was retired (#366) and the folder became `training/`:

| In older notes | Now |
| --- | --- |
| `rackbook/` | `training/` |
| `rackbook/main.py` | `training/app.py` |
| `rackbook/database.py` | `training/storage.py` |
| `rackbook/hevy_client.py` | `training/hevy_api.py` |
| `rackbook/docs/rackbook-context.md` | `training/docs/training-context.md` |

Saved trial records keep the key `existing_rackbook` and the value `rackbook-pre-movement` permanently, because finished and future trials are read back by those exact words.

`RACKBOOK_DB_PATH`, `RACKBOOK_READ_ONLY_PREVIEW` and `rackbook.db` also keep their names on purpose: they name the live training history and the server's settings, and renaming them would put that history at risk for no visible benefit.

Two files from the original switch-over, `docker-compose.cutover-review.yml` and `tools/verify_production_copy.py`, were removed on 2026-12-26 (#366). They remain in git history.

## Version tags

Three version tags were renamed on 2026-12-26 (#366). Each old and new tag means the same calculation, so evidence under either can be compared directly. Reports saved before the rename keep the old tag and wording; nothing rewrites them.

| Old tag (saved reports) | New tag (new reports) | Calculation |
| --- | --- | --- |
| `rackbook-stress-v2` | `training-stress-v2` | `training/stress_index.py` |
| `rackbook-progress-v1` | `training-progress-v1` | `coaching_progress.py` |
| `rackbook-microcycles-v1` | `training-microcycles-v1` | `coaching_microcycles.py` |

## Files

Archived on 2026-11-27 (#142). Ideas still wanted were moved to issues #188 to #194; the parked hypertrophy design is `training/docs/hypertrophy-design.md`.

| File | Was |
| --- | --- |
| `plan-log.md` | Root `plan.md`: the host app's running build log |
| `stage-gated-plan.md` | `docs/stage-gated-plan.md`: the host app's stage-gated plan |
| `training-stage-gated-plan.md` | `rackbook/docs/stage-gated-plan.md`: the training app's plan |
| `backlog-root.md` | Root `backlog.md` |
| `backlog-host.md` | `docs/backlog.md` |
| `backlog-training.md` | `rackbook/docs/backlog.md` |

Archived on 2026-12-26 (#366).

| File | Was |
| --- | --- |
| `training-cutover.md` | `docs/training-cutover.md`: the original switch-over and every release note up to this date. Current rules are in `docs/release-and-rollback.md` |
| `training-verification.md` | `docs/training-verification.md`: release evidence up to this date |
| `baselines/2026-12-19-selectors.md` | `docs/baselines/`: dashboard selector list before the page was split into files |
| `baselines/2026-12-19-test-failures.md` | `docs/baselines/`: tests that already failed on that date |
| `baselines/2026-12-19-screens/` | `docs/baselines/`: screenshots of each dashboard screen from the same date |
| `trial-v1-plan.md` | `docs/trial-v1-plan.md`: parked plan for a new model trial |
| `145-local-first-workouts.md` | `docs/plans/`: plan for saving workouts here first (built) |
| `standing-notes.md` | `docs/plans/`: plan for standing coach notes (dropped for the program setup, #316) |
| `weekly-review-card.md` | `docs/plans/`: plan for the Week in review card (built) |
| `weekly-review-card-mockup.html` | `docs/plans/`: its approved mockup |
| `weekly-review-card-chat-mockup.html` | `docs/plans/`: mockup of the card inside the chat |
| `weekly-review-dose-relabel-mockup.html` | `docs/plans/`: mockup of the reworded stress labels |
| `fatigue-handoff.md` | `rackbook/docs/fatigue-handoff.md`: the October 2026 trial-capture incident and handoff between the two apps |
