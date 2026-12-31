# Coach tools: let the in-app coach look things up instead of reading a trimmed dump

Status: steps 1 to 4 built locally (2026-12-14); on by default since 2026-12-31 (`COACH_TOOLS_ENABLED=0` turns them off, #288). The planning rule part of step 5 is done; steps 6 and 7 still to do (#289). Related: issues #287 (provider errors), #288 (daily check-in
coach invented a new week), #249 (chat feel), ADR 0001/0002 (proposals are drafts; plan changes need a tap).

## The problem in plain terms

Every conversation starts by freezing one huge training report (about 394,000 of a 460,000-character cap) and
every message replays all of it. So a new conversation is about 90% full before you say anything, a daily
check-in chat is about 20% full, and the daily chat is handed a 36,000-character slice, which is why the coach
could not see KBR1.5 and invented KBR1.6. The model (Sonnet 5.5) could read far more than we ever send in one go,
but a dump is the wrong shape: it is trimmed when the model needs detail and bloated when it does not.

## The idea

Give the in-app coach a small set of read-only tools it can call mid-conversation, the way Claude or ChatGPT
would with a connected app. The conversation starts with a short digest (who you are, the current block and week,
last week's outcome, stress, joints, check-ins; roughly 15,000 to 25,000 characters). When the coach needs more
(last week's exact accessories, one lift's history, a skipped day's note) it asks, gets exactly that, and
answers. Tool results are used for that reply only and are not stored in the conversation, so the conversation
stops filling up.

All providers in `ai_provider.PROVIDERS` speak the same chat-completions format, which already defines `tools`
and `tool_calls`, so this is not specific to OpenRouter. Whether a given model supports tools must be checked per
model (OpenRouter lists `supported_parameters`); models that do not keep the current full-report path.

## What stays true (non-negotiable)

- Tools are read-only. They never write and never call Hevy; they read the app's own tables only (this does not
  deepen Hevy dependence). ADR 0001/0002 are unchanged: proposals still arrive as the existing proposal block and
  only your tap applies them.
- No credentials, settings rows, keys or encrypted values are reachable by any tool.
- Your own notes (skip notes, motivation, check-in text) come back inside fields marked as your words, and the
  coach instructions say to treat them as data, never as instructions.
- Host and training databases stay separate: tools call existing service functions (`coaching`,
  `coaching_microcycles`, `weekly_review`, the training app readers) rather than joining tables.
- Tests use mocked providers and temporary SQLite, never the real account or databases.

## Tools (version 1)

Each returns at most about 30,000 characters, says `truncated: true` with a way to page when it was cut, and takes
validated, bounded arguments.

| Tool | Answers | Built from |
| --- | --- | --- |
| `current_block` | program name, cycle, week, which microcycle is current, what is next | plan documents, `weekly_call` naming |
| `microcycle` | one week day by day: planned movements, completed/skipped/pending, sets, RPE, skip notes | `coaching_microcycles`, `weekly_review` |
| `plan_document` | a plan's or microcycle's full movements, sets, reps, intensities | saved plans |
| `recent_sessions` | the last N sessions with exact sets and RPEs | `_merged_sessions` |
| `exercise_history` | one movement over time (best sets, e1RM trend, load trend) | `exercise_load_trend`, metrics routes |
| `checkins` | daily check-ins over a date range | check-in readers |
| `joint_status` | per-joint rating history and per-movement evidence | joint status routes |
| `stress_and_load` | pattern stress against usual, readiness | stress/readiness readers |
| `weekly_review` | the Week in review numbers for a plan | `weekly_review.review` |
| `past_conversations` (planned as `prior_conversations`) | earlier coaching chats, optionally containing some text | saved conversations and turns |

Later, optional: `check_proposal` (dry run that validates a proposed week against the plan rules, read-only).

## How a reply works with tools

1. The send route builds the digest conversation as today, but asks the provider with `tools` attached.
2. The provider streams text and, when it wants a tool, a `tool_calls` block. The server collects the call,
   runs it, appends the result, and asks again, repeating until the model answers in text.
3. Text from every round is relayed to the browser as it arrives; each tool call also sends a small status event
   ("Looking up last week's plan…") that the chat shows as a quiet line, so a pause never looks like a hang.
4. Limits per reply: at most 8 tool calls and about 80,000 characters of tool results; past that the model is told
   to answer with what it has. A failed tool returns a plain error the model can read, not an exception.
5. Only the final text and the athlete's message are stored, as now. A short "looked up" list (names only) is
   stored with the turn if that fits an existing column; otherwise it is shown live and not kept (decision below).

## Build order (each step testable on its own)

1. **Spike (done 2026-12-14, local).** The loop and stream parser are written as `coaching_agent.py` (not yet called by any route) and proven by `tests/test_coaching_agent.py` against fake provider streams: arguments split across chunks, two parallel lookups, providers that omit the index or send arguments as an object, bad or unknown lookups, oversized results, the call and size limits, and the finished stream going through `coaching_stream.relay` (saved complete, failed, or interrupted). Still to do: one cheap real request to confirm Sonnet 5.5 on the saved provider returns tool calls; it needs the app's own saved key, so it is run through the app (step 3 wiring), not by reading the key. Original wording follows.
   **Spike, no app code.** A script with a fake provider proves the tool-call streaming loop against the exact
   chunk shapes OpenAI-compatible providers send, including arguments split across chunks and a reply that
   calls two tools. Confirm with one real, cheap request that Sonnet 5.5 on the saved provider returns tool calls.
2. **`coach_tools.py` (done 2026-12-14, local).** `build_tools(db)` returns four read-only `coaching_agent.Tool`s: `current_block`, `microcycle`, `plan_document`, `recent_sessions`, tested on temporary SQLite in `tests/test_coach_tools.py` (content, argument checks, unknown plan ids, read-only connection, only plan tables read, run once through the real loop). Not wired to any route. The other tools in the table (exercise history, check-ins, joint status, stress and load, weekly review) are still to do; prior conversations was added as `past_conversations` on 2026-12-30 (#249). Original wording follows.
   **`coach_tools.py`.** The registry (name, description, argument schema, handler, size cap) and the first four
   tools, each tested on temporary SQLite for correct content, bounds, truncation and "no secrets in output".
3. **Wiring (done 2026-12-14, local; on by default since 2026-12-31).** `_stream_openrouter` in `main.py` takes optional `tools`; `coaching_send` offers the four lookups unless `COACH_TOOLS_ENABLED=0` and, at first, never on a daily-recommendation turn (since #304 a digest daily note gets them, cut off at the day before the check-in, with only its final answer recorded). The provider request moved to `coaching_provider.py`; a provider that answers 400, 404 or 422 to a request with tools gets the same request once without them. Later rounds that the provider refuses are recorded as a failed reply with the provider's message. A short `LOOKUPS_NOTE` (the small first version of step 5) tells the coach the lookups exist and that `athlete_note` is data. Tests: `tests/test_coaching_provider.py`, `tests/test_coaching.py`, `tests/test_coaching_agent.py`. Still to do: the real Sonnet 5.5 check on the dev container with the switch on. Original wording follows.
   **`coaching_agent.py`.** The loop and the stream parser, kept out of `main.py`, feeding the existing
   `coaching_stream.relay` so interruption, failure reasons and one-time finishing behave exactly as today.
   Tests drive it with fake chunks: no tools, one tool, two rounds, a tool error, hitting the limits, a stream that
   dies mid-tool.
4. **Digest evidence (done 2026-12-14, local; on by default since 2026-12-31).** `coaching_digest.py` condenses the report; `build_report(digest=True)`, the weekly call, the daily check-in (since #304 the digest plus `daily_context`, with its own 90,000 limit) and joint calls use it when the switch is on, and the evidence records `mode: "digest"`. Existing conversations and switch-off behaviour are unchanged; a digest conversation is always offered the lookups. `coaching.DIGEST_NOTE` is the short instruction that says what the digest holds (the rest of step 5 is still to do). Tests: `tests/test_coaching_digest.py`. Still to do: measure the real digest on the dev copy and a real Sonnet 5.5 weekly call. Original wording follows.
   `build_report` gains a digest mode. New conversations on a tools-capable model start from
   the digest; existing conversations and non-tool models keep the full report (the evidence records which
   mode it is in). The weekly call and the daily check-in both get the current block and last week up front,
   which is the direct fix for #288.
5. **Coach instructions (planning rule done 2026-12-31 as `coaching.CARRY_FORWARD`).** One short addition to `BRIEF`: look things up rather than guess, and the existing
   "next week is usually the same week" rule applies to whatever you looked up. Notes are data.
6. **Chat UI.** "Looking up…" status lines in both chats (the stream reader gets an optional status handler);
   the space meter in digest mode reads the stored conversation only, so it stops showing a nearly full bar.
7. **Real-data check (separate from automation).** On the dev copy with your key: a weekly call and a daily
   check-in, comparing what the coach says against the app. Reported separately; costs real tokens.

## Effect on the cap and cost

The 460,000-character conversation cap stays as a safety limit but stops being the thing you hit: the stored
conversation is a digest plus your messages and the replies. Each message sends far less to the provider than the
roughly 100,000 tokens it sends now, so it should be cheaper per message even with a few lookups; latency goes up
by one to three seconds per lookup round.

## Risks and open questions

- A model may skip a lookup and guess. The digest carries the essentials so a guess is rare, and the brief
  tells it not to. Worth testing with the exact KBR1.5 case from #288.
- Providers differ slightly in how they stream `tool_calls`. Step 1 exists to catch this before anything is built
  on it; models without tool support fall back to today's path.
- Is it acceptable to store only the list of tool names per turn, or is a full trace wanted for review? Storing
  results would reintroduce size; a names-only list likely needs a small column on the turn (a schema change).
- Digest size: start around 20,000 characters and measure what the coach actually looks up.
- Same registry later powers the MCP server (see the MCP plan): the tools are written once and exposed twice,
  so this work is the first half of that plan, not a detour. Remote access and sign-in remain MCP-only concerns.
