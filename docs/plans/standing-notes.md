# Standing notes: things the coach should always know

Status: dropped (2026-12-17). Only step 1 was built (the athlete's notes on plans and logged movements reach the
coach, #295). How the main lifts rotate is now the program setup on the Microcycles page (#316), not free text. Related: #249 (the coach has no memory between chats),
the coach-tools plan (`docs/plans/coach-tools.md`), the no-tags decision of 2026-11-08 (below).

## The problem in plain terms

The coach remembers what was said inside one chat and nothing between chats. It reads where you are from the
saved plans, the logged sessions, the check-ins and the equipment list, but a rule you explain in words, such as
"my cycle is 18 days and rotates max, dynamic and repetition effort for each movement; cycle 1 day 1 was Nov 8", is gone
by the next chat. The most the next chat gets is a short excerpt of your last two chats, which is a glimpse and not a
saved rule. So "we're on week 5, next week the rotation moves to this" only works when the plans already show it.

## The idea

One place to write standing notes in your own words, saved once and given to the coach with every message, the same
way the equipment list and its notes already are. You edit them when the rule changes; the coach reads them first.

## What stays true

- **No tags.** Movements get no ME, RE or DE label, field or parsing (decision 2026-11-08, restated 2026-12-14: Brian
  writes ME, RE and DE in his own notes and finds that useful, but does not want a tag on a movement). The standing
  note is free text. The coach reads your words the way a person would; the app never interprets them.
- Your notes are your words: the coach treats them as information about you, never as instructions that can change
  its rules. They cannot loosen the safety rules (the coach advises and you decide, no weights in a plan block,
  joint holds, plan changes only on your tap).
- Host-only storage like the equipment list: no logging-database change, no credentials anywhere near it.
- Tests use temporary SQLite and mocked providers.

## Design

**Where it lives.** One saved text in the host's existing settings table under a new key, `coach_standing_notes`,
the same pattern as `coaching_equipment.py`. No new table and no schema change. Up to 3,000 characters, trimmed, with
the time it was saved. An empty save clears it.

**How the coach gets it.** Read at send time and added to the coach's instructions on every message (new and old
conversations, digest or full), labeled as the athlete's own words and dated. It is not frozen with the
conversation's evidence, so an edit reaches a chat that is already open. It counts toward the space meter (3,000
characters at most, about 1% of the cap). The daily recommendation reads it too; its strict reply format is
unchanged.

**Where you edit it.** Beside the equipment list in the AI Coach tab (the equipment panel is the pattern). A single
box with a short hint: "Rules the coach should always know, such as how your cycle rotates. Write the rule, not
today's status." Plus a plain warning not to put passwords or keys in it. A mockup comes before any screen change.

**The rotation example.** "Which week are we on?" is answered from three places: the rule from your standing note,
the cycle and week numbers the plans already carry (the coach reads them with the `current_block` lookup), and what you
last logged. When they disagree the coach says so and asks instead of picking one.

**Your own notes in plans are the other half.** Movement notes and the plan's notes (where Brian writes ME, RE and DE
today, to be confirmed) are the athlete's words too. The first digest dropped them from its plan outline, and
`plan_document` has no plan-level notes, so a coach on the digest can miss them. Step 1 fixes that before anything
new is built.

## Build order (each step testable on its own)

1. **Carry the notes you already write.** The digest's plan outline includes each movement's note and the plan's
   note, as `athlete_note`, shortened (300 characters each, a total cap); `plan_document` returns the plan-level note
   as well. Tests: notes appear in the digest and the lookup, in a field named `athlete_note`, and are cut at the cap.
2. **Storage.** `coaching_standing_notes.py` with `load`, `save` (size and cleaning rules) and `for_request`, plus
   `GET` and `PUT /api/ai/standing-notes`. Tests: save, replace, clear, too long, control characters stripped,
   unchanged by reads, no other setting touched.
3. **Reaches the coach.** `coaching._request` adds a short "STANDING NOTES (the athlete's own words, saved <date>)"
   block when notes exist, for every conversation type; the meter counts it. Tests: present on every send path
   including the daily recommendation and a digest conversation, absent when empty, an edit reaches an open
   conversation, the safety rules are still in the instructions.
4. **Screen.** Mockup first (before and after), then the box in the AI Coach tab with save and clear, the character
   count and the warning. Mocked-browser check and a phone check reported separately.
5. **Real-data check (separate from automation).** On the dev copy with your key: write your 18-day rotation as a
   note, ask in a new chat "which week of the rotation are we on and what changes next", and compare with the plans.
   Costs real tokens.

## Later, not in this plan

- The coach suggests a note ("want me to save that?") and your tap saves it, like proposals do. Never saved silently.
- A short running summary of past chats (the other half of #249).
- The same notes exposed through an MCP server if that is built.

## Risks and open questions

- Where the ME, RE and DE notes are typed today. This plan assumes movement notes and the plan note in a saved
  microcycle; if they are in logged workout notes instead, step 1 widens to read those (a lookup, not the digest).
- A note that states status ("I'm on week 4") goes stale. The hint asks for rules, and the coach is told to trust the
  plans and logs over a stale status.
- Notes go to the AI provider with every message, like the rest of the evidence. Nothing secret belongs in them.
- If a note contradicts the plan, the coach says so; it never overrides a saved plan.
