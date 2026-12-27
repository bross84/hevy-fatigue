# Plan: Week in review card with next-week guidance

Written 2026-12-07 for an implementing agent. Read all of it before editing anything. Read `CLAUDE.md`,
`docs/hevy-context.md`, `docs/training-integration.md`, `GLOSSARY.md`, `docs/adr/0001-*` and `docs/adr/0002-*`
first. Open `docs/plans/weekly-review-card-mockup.html` in a browser: it is the approved look.

## What Brian asked for

Brian is the athlete and the repository owner. He is not a developer. Report to him in plain training terms,
never in code terms.

The weekly check-in today is a wall of AI text (the "Review my training" chat). It is informative but hard to
take in, and it gives no real plan for next week. He wants a **Week in review card on the Dashboard** that reads
at a glance, plus **concrete guidance for next week** that he can accept with one tap. He approved the mockup.

### Decisions Brian made (do not reopen)

1. **The card lives on the Dashboard**, near the top. It replaces the existing small weekly-review notice box.
2. **The review part appears as soon as a microcycle is closed out** (every day trained or skipped). Its numbers
   are computed from data, never written by the AI, so they appear instantly and read the same every time.
3. **The coach runs only when Brian taps "Plan next week".** Opening the Dashboard never starts an AI call.
   (The Log page's own existing call start at rollover is not changed by this plan.)
4. **Next week comes from the weekly coaching call**, the only path that can write a whole week, days included.
   Chat plan changes (`rackbook/plan_changes.py`) can only edit movements on existing days, so the card never
   uses them.
5. **Accept makes the new microcycle active immediately** (already true today), and **the card then switches**
   to a short "KBR1.5 is set" summary (what changed, the watch line, Undo while allowed) with a
   "Last week's review" link that shows the full review again.
6. **No block bar** ("week 5 of 6") until plans know their block (#187). Leave it out entirely.
7. The "Review my training" chat button on the AI Coach tab stays exactly as it is.

## What the card shows

### Week in review (computed, no AI)

| Piece | What it shows | Source |
|---|---|---|
| Header | "Week in review", microcycle name, first–last training date | `microcycle_summary` entry |
| Verdict badge | Keep the plan / Adjust / New week. Only after the call has run; hidden before | call summary block (step 3) |
| Sessions tile | completed / planned, a segment bar (trained solid, skipped striped, pending empty) | `microcycle_summary` |
| Working sets tile | sets this microcycle, and the change against the latest earlier microcycle with no skipped sessions ("vs last full week"); omit the delta if none | `microcycle_summary` |
| Tiredness tile | min–max of daily `tiredness` (0–4) on dates first..last, with a word: 0–1 Low, 2 Moderate, 3–4 High; "No check-ins" if none | `daily_checkins` |
| Joints tile | min–max of `max(joint_upper, joint_lower)` (0–4) on the same dates, same words; add "no flags" when the joint call has nothing due | `daily_checkins`, existing joint status |
| Sets per microcycle | bars for the latest up to 6 microcycles from plans (source `plan`); one bar per planned day (a skipped day is a dashed slot), limited to the target plan's program block; this one is the darkest | `microcycle_summary` |
| Stress vs usual | one row per pattern (push, pull, knee, hip): a bar for the latest 7-day window and a **tick mark** at the usual level, plus a label (rules below) | `pattern_stress_index` |
| Lift trends | one stacked bar: progressing / flat ("Holding") / declining / too new to judge, with counts; name the progressing movement with the largest `change_pct` and its percent | `progress_summary.movements` and each exercise's `progress` |
| Coach's take | at most two sentences, serif. Only after the call has run | call summary block |
| Evidence gaps | at most one short muted line, e.g. "46 movements too new to judge" or "Usual stress range not set yet" | computed |

**Stress labels.** `pattern_stress_index.typical_window[p].median` is a single usual level, not a band, so
draw a tick at the median instead of the gray band in the mockup. For the latest window total `t` and median `m`:
High if `t > 1.25·m`, Low if `t < 0.75·m`, otherwise Normal. If `typical_window[p].provisional` is true or `m` is
null, show "Usual not set yet" and no label. "High · N wks" appears when the latest N (N ≥ 2) trained windows are
all High against the same median. These thresholds are **display-only heuristics**: put them as named constants
at the top of the new module with a comment saying so, and show them to Brian at STOP 1. They must not change any
stress model, score, trial or recommendation.

**Bar scale.** Each stress row scales to the largest of that row's latest value and 2× its median, so the tick
always sits inside the track.

### Next week (from the weekly coaching call, only on tap)

| State | What shows |
|---|---|
| Not started | One line "Your coach hasn't planned next week yet" and a **Plan next week** button. Also a **Run it back** button (repeats the week unchanged, no AI) |
| Coach writing | "Your coach is planning next week…" with the existing progress style. Leaving the page must not lose it; the conversation is saved server-side as today |
| Ready | One-sentence summary, the list of changes, one line "Everything else stays as KBR1.4 · N of M sets unchanged", the watch line if any, and **Accept as next week**, **Run it back**, **Talk it through** |
| Ready, no changes | "Same week again" and the same three buttons |
| Failed / interrupted | A short error, **Try again** (re-runs the call) and **Run it back** |
| Accepted | Card switches to "KBR1.5 is set": the change list (compact), watch line, **Undo** while `call.next.can_undo` is true (otherwise show `undo_problem` in plain words), and a **Last week's review** link that toggles the review section back on |
| Run it back used | Same as Accepted with "Same week again" |

Each change row: an icon (down / hold / up / swap / added day / removed day), "Day N · Movement", the change
("3 → 2 sets", "RPE 8 → 7", "Hold 4 × 5", "New: 3 × 8", "Removed", "Swapped for X"), and the coach's one-line
reason with a small tag (Stress, Trend, Check-in, Joints, Volume). A change without a reason still shows, with no
reason line. Unchanged movements are counted, not listed. Movement titles always come from local records.

**Talk it through** opens the call conversation in AI Coach (`AICoach.openUrl(call_id)`), the same place the
notice links today.

## How it fits what already exists

- **Host report:** `coaching.build_report(db, …)` already assembles `microcycle_summary`
  (`coaching_microcycles`), `pattern_stress_index` (`coaching_stress.pattern_rollup`), `progress_summary`
  (`coaching_progress`), `daily_checkins` and per-exercise `progress`. Reuse it; never re-derive stress or
  progress rules. It trims detail when over `context_limit`; pass a context limit large enough that nothing is
  trimmed for the card, and do not include anything the card does not draw in the response.
- **Microcycle id:** `coaching_microcycles.collect` groups carry `plan_id`, but `_microcycle_summary` does not
  output it. Add `plan_id` to each summary entry (additive; check existing tests and the AI report still pass).
- **Weekly call (logging app, `/training`):** `rackbook/weekly_call.py` and routes in `rackbook/main.py`:
  `GET /api/weekly-call` (the due finished microcycle or null), `GET /api/weekly-call/{plan_id}` (status, with
  `call_id` and `next` incl. `can_undo`, `undo_problem`), `POST …/preview`, `POST …/next-week` (Accept),
  `POST …/run-it-back`, `POST …/undo`. Reuse all of them. Always call them through `trainingUrl`.
- **Weekly call conversation (host):** `POST /api/ai/week-reviews` with `kind: 'call'` prepares the evidence
  (`main.py`, `weekly_coaching.prepare`); the conversation identity is `weekly_coaching.identity(plan_id,'call')`.
  The prompt text for the call lives in `coaching.py` (the `BRIEF` paragraph starting "A weekly coaching call").
- **Today's Dashboard notice:** `loadWeeklyReviewNotice()` and `#weekly-review-notice` in `static/index.html`.
  `static/joint-call.js` also links to the weekly call. Keep the joint-call notice working.
- **How the call starts today:** `AICoach.callUrl(source.id)` sends Brian to the AI Coach tab, which starts the
  call. Find the function that does that and **reuse it** so the call can start from the Dashboard card without
  duplicating the streaming code. If it cannot be reused without a large refactor, **STOP** and ask Brian.
- **Proposal rendering:** `rackbook/static/plan-proposal.js` renders proposal blocks in chat. Whatever new block
  step 3 adds must not appear as a raw code block in the AI Coach chat.

## Steps

### Step 1. Week in review data (host, read-only, no AI)

1. New module `weekly_review.py` (service logic, no route code). Function
   `review(db, plan_id, *, today=None) -> dict` that calls `build_report` once and returns only:
   `microcycle` (plan_id, name, first_date, last_date, planned/completed/skipped/pending sessions, working_sets,
   sets_delta or null), `microcycles` (latest ≤6 plan microcycles: name, working_sets, skipped_sessions, current
   flag), `checkins` (tiredness and joints min/max/word, days_with_checkins), `stress` (per pattern: latest,
   median, label or null, high_streak, provisional), `trends` (counts and the top progressing movement title and
   change_pct, or null), `gaps` (list of short strings). Raise `ValueError` when the plan id has no microcycle
   in the summary.
2. New explicit route `GET /api/weekly-review/{plan_id}` in `main.py` with a response model or explicit dict,
   422 on `ValueError`. Logic stays in the service.
3. The card decides which plan id to request: the one from `/training/api/weekly-call` when due; otherwise the
   latest finished microcycle. Add the smallest read-only helper needed for "latest finished microcycle" on the
   logging side (e.g. extend `GET /api/weekly-call` with an optional `?latest=1` that ignores the 14-day window
   and the next-week check), with tests. If there is none at all, the card is hidden.
4. Measure the route on the dev container data. If it takes over about 2 seconds, report it at STOP 1 rather
   than adding caching on your own.
5. Tests (`tests/test_weekly_review.py`, temporary SQLite, mocked logging data): complete week; a skipped
   session (striped flag, delta uses last full week); no earlier full week (delta null); no check-ins; stress with
   fewer than 4 earlier windows (provisional); High streak of 3; every movement too new to judge; unknown plan
   id → 422.

**STOP 1.** Show Brian, in plain words, what the card would say for a mocked week, and the stress label rule.
Wait for his answer.

### Step 2. Week in review card (Dashboard UI)

1. Replace `#weekly-review-notice` with a `#weekly-review-card` in the Dashboard grid near the top. Vanilla JS,
   plain HTML/CSS bars (no new chart library), existing CSS variables and the existing pattern colors
   (`--push`, `--pull`, `--quad` for knee, `--posterior` for hip) or the status colors already in the page.
2. Match the mockup's order and spacing. Use `textContent` for every server or AI string (no `innerHTML` with
   data).
3. Light and dark themes; phone width (check against `rackbook/tests/test_phone_fit.cjs` style); keyboard focus
   on all buttons; each bar has an accessible text equivalent.
4. Refresh on Dashboard focus, as the old notice did, with the same stale-request guard.
5. Node UI test `tests/test_weekly_review_ui.cjs`: renders a sample payload; striped skipped bar; provisional
   stress row shows "Usual not set yet"; hidden when no microcycle; no AI request fires on load.

### Step 3. Next-week guidance in the weekly call

1. Prompt (`coaching.py`, the weekly-call paragraph): in a call, besides the plan-proposal block, also end
   with exactly one fenced block `weekly-summary-v1` containing JSON:
   `{"version":"weekly-summary-v1","verdict":"keep|adjust|new","take":"≤240 chars, two sentences max",
   "watch":"≤160 chars or empty","reasons":[{"day":1,"exercise_template_id":"…","tag":"stress|trend|checkin|joints|volume","why":"≤120 chars"}]}`.
   Reasons only for movements that change. Keep every existing rule: sets/reps/RPE only, never weights, no ME/RE
   labels, joint changes only on a trend (3–5 sessions or a single 3), keeping the week the same is a good answer.
2. Parser (new small module, e.g. `rackbook/weekly_summary.py`, pure): finds at most one block, validates with
   Pydantic (`extra='forbid'`, the length limits above, at most 30 reasons), returns `None` on anything invalid.
   It is display text only: never stored in a plan, never shown in the Log page, never used to accept anything.
   Unknown `exercise_template_id`s are dropped.
3. Per-day changes: extend `weekly_call.preview` (additive field, e.g. `day_changes`) to compare the proposal's
   sessions with the **finished source microcycle's** sessions **by day position**: per day, added / removed /
   changed movements (sets text was → now), plus added days and removed days, and counts of unchanged movements
   and sets. Do not change the existing `_diff` output that other screens use.
4. Chat rendering: hide the `weekly-summary-v1` block from the AI Coach chat bubble (or render its take and watch
   as plain text). It must never show as raw JSON.
5. Tests: `rackbook/tests/test_weekly_summary.py` (valid; missing block → None; two blocks → None; oversized
   field → None; unknown id dropped; wrong verdict → None), `day_changes` tests (same week; one set change; a
   swapped movement; an added day; a removed day), a prompt test in `tests/test_coaching.py` that the call
   paragraph mentions the block, and a UI test that the block is not shown raw in chat.

**STOP 2.** Render a mocked call reply in the card in every Next week state and show Brian screenshots before
wiring Accept, Run it back and Undo.

### Step 4. Next-week section and buttons

1. Card reads the call conversation (`/api/ai/conversations/{call_id}`), takes the latest complete turn,
   POSTs its text to `/training/api/weekly-call/{plan_id}/preview` for `day_changes`, and parses the summary
   block with the same rules client-side or via a small read-only host route (pick one; do not parse in two
   places with different rules).
2. Buttons: Plan next week (reuses the AI Coach call start), Accept as next week (`…/next-week`), Run it back
   (`…/run-it-back`), Undo (`…/undo`), Try again, Talk it through, Last week's review (toggle). Disable a button
   only while its own request is in flight; show the server's error message in plain words on failure.
3. Nothing is applied without a click. After Accept / Run it back / Undo, reload the card from the server, never
   from local assumptions.
4. Node UI test `tests/test_weekly_review_next_week.cjs`: every state in the table; Accept posts only after a
   click; Undo hidden when `can_undo` is false and `undo_problem` shown; Run it back available before and after
   the call; no request to any write route on page load.

### Step 5. Docs and verification

1. Update `docs/hevy-context.md`, `docs/training-integration.md`, `GLOSSARY.md` (add "Week in review"), and the
   release evidence and `docs/training-cutover.md` notes, as `CLAUDE.md` requires.
2. Run every check in `CLAUDE.md`:
   `python -X utf8 -m unittest discover -s tests`,
   `python -X utf8 -m unittest discover -s rackbook/tests -t .`,
   `node tests/test_recommendation_ui.cjs`, `node tests/test_draft_transfer.cjs`,
   `node tests/test_save_recovery_ui.cjs`, every `rackbook/tests/*.cjs`, and the new tests.
   Record failures that already existed before your change separately (run the suites once before editing to get
   the baseline). Never weaken an assertion.
3. Preview through the existing `hevy-fatigue-dev` container on 127.0.0.1:8135 (never a new container; replace
   the active preview there). Use `tools.preview_app` for a fully mocked check with no real Hevy account. Take
   screenshots of the card in light and dark, desktop and phone width, in each Next week state.
4. Report to Brian in plain words: what was built, what was checked by automation, and what still needs his own
   check on the phone with real data.

## Hard rules

- Work only in the `dev` worktree (`.claude/worktrees/dev`). Never touch `main`.
- **Never commit or push** unless Brian says so in chat. When he does: one conventional commit per step on `dev`
  (e.g. `feat(dashboard): week in review card data`), and run `git branch --show-current` right before each
  commit; it must print `dev`.
- Never use the real Hevy account or a real database in tests. Temporary SQLite, client mocked below the routes.
  `HEVY_WRITES_ENABLED` stays `0`.
- Keep the host (`DB_PATH`, SQLAlchemy) and logging (`RACKBOOK_DB_PATH`, sqlite3) databases apart. Host code
  reaches logging data only through the existing paths (`coaching.local_evidence`, `training_integration.py`,
  or the `/training` routes from the browser).
- No change to stress, progress, readiness or trial rules; TS pinning; TM behavior; completion-after-save; the
  Log page's call start; or the "Review my training" button.
- The AI never writes. Every write is a browser request on Brian's tap, to an existing weekly-call route.
- Package-relative imports, parameterized SQL, explicit request models, no new frameworks or libraries.
- Never print keys, encrypted values or key-file contents.
- Stop at each **STOP** and wait for Brian's explicit answer. If something in this plan turns out to be wrong
  against the code, stop and say so instead of improvising around it.
