/* The Week in review card's Next week section: the permanent inline coaching chat (ADR 0002's weekly
   coaching call, now embedded on the Dashboard instead of linking out to AI Coach) plus its action
   buttons (Plan next week, Accept, Repeat this week, Try again). Exercises the real renderer
   (static/weekly-review.js) against a stubbed AICoach and fetch, never a stub of its own output.
   Nothing here is applied, and no message is sent, without a click (ADR 0001/0002). */
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict'), path = require('node:path');

function element(tag) {
  return {
    tag, children: [], style: {}, attrs: {}, textContent: null, innerHTML: null, className: '', hidden: false,
    disabled: false, href: null, placeholder: null, value: '', rows: null, type: null,
    listeners: {},
    append(...nodes) { for (const n of nodes) n.parent = this; this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); },
    setAttribute(name, value) { this.attrs[name] = value; },
    addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); },
    scrollIntoView() {},
  };
}
function flatten(node, out) {
  out = out || [];
  out.push(node);
  for (const child of node.children || []) flatten(child, out);
  return out;
}
// A chat bubble's text is set via innerHTML (same as the AI Coach tab's own _appendAIMessage), not
// textContent, so the text search must read either.
function allText(node) { return flatten(node).map(n => n.textContent || n.innerHTML || '').join(' '); }
function findAll(node, pred) { return flatten(node).filter(pred); }
function button(root, label) {
  const found = findAll(root, n => n.tag === 'button' && n.textContent === label);
  assert.equal(found.length, 1, 'expected exactly one button labeled "' + label + '", found ' + found.length);
  return found[0];
}
function chatInput(root) {
  const found = findAll(root, n => n.tag === 'textarea' && n.className === 'wr-chat-input');
  assert.equal(found.length, 1, 'expected exactly one chat input');
  return found[0];
}
function sendButton(root) {
  const found = findAll(root, n => n.tag === 'button' && n.textContent === 'Send');
  assert.equal(found.length, 1, 'expected exactly one Send button');
  return found[0];
}
function noChatInput(root) {
  assert.equal(findAll(root, n => n.tag === 'textarea' && n.className === 'wr-chat-input').length, 0, 'expected no chat input when there is no conversation to reply to');
  assert.equal(findAll(root, n => n.tag === 'button' && n.textContent === 'Send').length, 0, 'expected no Send button when there is no conversation to reply to');
}
// Lets a card reload that was started but not awaited finish.
const settle = () => new Promise(resolve => setImmediate(resolve));
async function click(node) { for (const handler of (node.listeners.click || [])) await handler({preventDefault() {}}); }

const REVIEW = {
  microcycle: {plan_id: 'finished', name: 'KBR1.2', first_date: '2026-11-18', last_date: '2026-11-22',
    planned_sessions: 3, completed_sessions: 3, skipped_sessions: 0, pending_sessions: 0, working_sets: 61, sets_delta: 12},
  microcycles: [{name: 'KBR1.2', working_sets: 61, skipped_sessions: 0, current: true}],
  checkins: {days_with_checkins: 5, tiredness: {min: 0, max: 1, word: 'Low'}, joints: {min: 0, max: 1, word: 'Low', no_flags: true}},
  stress: {push: {latest: 1, median: 1, label: 'Normal', high_streak: 0, provisional: false},
    pull: {latest: 1, median: 1, label: 'Normal', high_streak: 0, provisional: false},
    knee: {latest: 1, median: 1, label: 'Normal', high_streak: 0, provisional: false},
    hip: {latest: 1, median: 1, label: 'Normal', high_streak: 0, provisional: false}},
  trends: {counts: {progressing: 1, flat: 0, declining: 0, insufficient_evidence: 0}, top_progressing: {title: 'Overhead Press', change_pct: 7.9}},
  gaps: [],
};
const DAY_CHANGES = {days: [{day: 2, name: 'Push day', added_day: false, removed_day: false,
  changes: [{op: 'changed', exercise_template_id: 'incline-db', title: 'Incline DB Press', was: '1x3 @8', now: '1x2 @8'}]}],
  unchanged_movements: 6, unchanged_sets: 14};
const SUMMARY = {version: 'weekly-summary-v1', verdict: 'adjust', take: 'A steady week.', watch: 'Push stress.',
  reasons: [{day: 2, exercise_template_id: 'incline-db', tag: 'stress', why: 'Push has been above normal.'}]};

// Builds a fresh vm context around the real module, with a fetch mock whose routing mirrors the
// actual server paths (never ambiguous substring matches) and a stub AICoach that records every call.
// _aiMarkdown/_aiEscapeHtml stand in for the AI Coach tab's own renderers (normally global by the time
// weekly-review.js runs in the real page); kept as simple, inspectable passthroughs here.
function makeContext(state) {
  const calls = [], aiCalls = [], sentMessages = [], follows = [];
  const fetchImpl = async (url, options) => {
    const body = options && options.body ? JSON.parse(options.body) : undefined;
    calls.push({url, method: (options && options.method) || 'GET', body});
    const reply = (responseBody, ok = true, status) => ({ok, status: status || (ok ? 200 : 400), json: async () => responseBody, body: {}});
    if (url.endsWith('/messages')) {
      sentMessages.push(body);
      if (state.messageReply) { const r = state.messageReply(body); return reply(r.body, r.ok, r.status); }
      if (state.onMessage) return reply(state.onMessage(body));
      return reply({});
    }
    if (url.endsWith('/run-it-back')) return reply(state.onRunItBack ? state.onRunItBack() : {already_applied: false});
    if (url.endsWith('/next-week')) return reply(state.onAccept ? state.onAccept() : {already_applied: false});
    if (url.endsWith('/preview')) return reply(state.onPreview ? state.onPreview(body) : state.preview);
    if (url.endsWith('/api/weekly-call')) return reply(state.due);
    if (url.endsWith('/api/settings/ai')) return reply(state.settings || {configured: true, model: 'gpt-test'});
    if (url.includes('/api/ai/conversations/')) return state.conversation ? reply(state.conversation) : reply({detail: 'not found'}, false, 404);
    if (url.includes('/api/weekly-review/')) return reply(state.review || REVIEW);
    throw new Error('Unhandled fetch in test: ' + url);
  };
  const context = vm.createContext({
    document: {createElement: element},
    trainingUrl: p => '/training' + p,
    fetch: fetchImpl,
    crypto: {randomUUID: () => 'turn-uuid'},
    _aiEscapeHtml: s => String(s == null ? '' : s),
    _aiMarkdown: (content) => String(content == null ? '' : content),
    AICoach: {
      callMessage: '(the fixed call prompt)',
      reviewWeek: async (...args) => { aiCalls.push(args); return state.onReviewWeek ? state.onReviewWeek(...args) : {id: 'call-1', turns: []}; },
      readStream: async (_response, options) => {
        for (const delta of (state.deltas || [])) { options.onDelta(delta); if (state.afterDelta) state.afterDelta(); }
        return state.streamDone === undefined ? true : state.streamDone;
      },
      // The shared scroll helper: records how it was used; the real one is exercised in the browser check.
      followReply: options => {
        const follow = {options, updates: 0, stopped: false, update() { this.updates += 1; }, stop() { this.stopped = true; }, isPinned: () => true};
        follows.push(follow);
        return follow;
      },
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/weekly-review.js'), 'utf8') + ';this.WeeklyReview=WeeklyReview', context);
  return {WeeklyReview: context.WeeklyReview, calls, aiCalls, sentMessages, follows};
}

(async () => {
  // 1. Not started: no conversation yet. Plan next week and Repeat this week both present; the chat
  // placeholder shows but there is no input to type into (no conversation exists yet to post a
  // message to); no write route hit on load.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: null};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('No conversation for this week yet.'));
    assert.ok(allText(box).includes('Week complete'), 'this fixture has no pending sessions');
    button(box, 'Plan next week'); button(box, 'Repeat this week');
    noChatInput(box);
    assert.ok(calls.every(c => c.method === 'GET'), 'no write route on page load: ' + JSON.stringify(calls));
  }

  // 1b. Not started, with a session still open: the readiness note names it instead of "Week
  // complete", so a Plan next week tap that then fails (week_context refuses an unfinished week)
  // has a visible, plain-language reason rather than looking like nothing happened.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: null,
      review: {...REVIEW, microcycle: {...REVIEW.microcycle, pending_sessions: 1}}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('1 session still open'));
    assert.ok(!allText(box).includes('Week complete'));
  }

  // 2. Not started -> Plan next week: calls AICoach.reviewWeek (the shared call-start code, not a
  // reimplementation) with this plan's id, then reloads the card from the server.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: null,
      onReviewWeek: async () => ({id: 'call-1', turns: [{id: 't1', status: 'complete', response: '(mocked)'}]})};
    const {WeeklyReview, calls, aiCalls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const loadsBeforeClick = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    await click(button(box, 'Plan next week'));
    assert.equal(aiCalls.length, 1);
    assert.equal(aiCalls[0][0], 'finished'); assert.equal(aiCalls[0][1], 'call');
    const loadsAfterClick = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    assert.ok(loadsAfterClick > loadsBeforeClick, 'card must reload from the server after the call, not assume locally');
  }

  // 3. Failed: the first turn's canned call-start message is never shown as something the athlete
  // said; its failure shows as part of the conversation itself. Try again passes the turn count it
  // already read, so a failed/interrupted turn can be resent (unlike a fresh conversation, where
  // sending always starts at turn 0).
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'failed', response: null, failure: 'The model provider timed out.'}]},
      onReviewWeek: async () => ({id: 'call-1', turns: [{id: 't1', status: 'failed'}]})};
    const {WeeklyReview, aiCalls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('The model provider timed out.'));
    assert.ok(!allText(box).includes('(the canned call prompt)'), 'the call-starting turn\'s own message must not render as something the athlete said');
    button(box, 'Try again'); button(box, 'Repeat this week');
    await click(button(box, 'Try again'));
    assert.equal(aiCalls.length, 1);
    assert.equal(aiCalls[0][5], 1, 'expected the existing turn count (1) passed as expectedSequence for retry');
  }

  // 4. Ready: Accept posts only after a click, with the exact reply text/ids the preview itself read,
  // never before. Repeat this week is also offered; there is no more link out to the AI Coach tab.
  {
    let acceptCalls = 0;
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      onAccept: () => { acceptCalls++; return {already_applied: false}; }};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.equal(acceptCalls, 0, 'Accept must not be called just by loading the card');
    // /preview is a read: it checks a reply, like plan_proposals.preview and weekly_call.preview, and
    // writes nothing (ADR 0001/0002) — the same distinction tools/check_review_copy_browser.py draws.
    assert.ok(calls.every(c => c.method === 'GET' || c.url.endsWith('/preview')), 'no write route on page load: ' + JSON.stringify(calls));
    assert.ok(allText(box).includes('Incline DB Press'));
    assert.ok(allText(box).includes('(mocked reply)'), 'the coach\'s reply must show inline, not only behind a link');
    assert.equal(findAll(box, n => n.tag === 'a' && n.textContent === 'Talk it through').length, 0, 'Talk it through is gone: the conversation is inline now');
    await click(button(box, 'Accept as next week'));
    assert.equal(acceptCalls, 1);
    const posted = calls.find(c => c.url.endsWith('/next-week'));
    assert.deepEqual(posted.body, {text: '(mocked reply)', conversation_id: 'call-1', turn_id: 't1'});
  }

  // 5. Ready, no changes: Repeat this week remains offered even once the coach has replied (available
  // before and after the call, as the plan requires), and Accept still only posts on a click.
  {
    let runItBackCalls = 0;
    const noChanges = {days: [{day: 1, name: 'Day 1', added_day: false, removed_day: false, changes: []}], unchanged_movements: 8, unchanged_sets: 20};
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't2', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: noChanges, weekly_summary: {...SUMMARY, verdict: 'keep', reasons: []}},
      onRunItBack: () => { runItBackCalls++; return {already_applied: false}; }};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('Ready to accept'));
    await click(button(box, 'Repeat this week'));
    assert.equal(runItBackCalls, 1);
    assert.equal(calls.find(c => c.url.endsWith('/run-it-back')).method, 'POST');
  }

  // 6. Once next week is accepted or repeated, /api/weekly-call no longer has anything due (the
  // backend excludes a plan whose next week is set), so the whole card disappears rather than
  // lingering with an Undo option — reloading after Accept/Repeat this week must hide it.
  {
    const state = {due: null};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.equal(box.hidden, true);
    assert.equal(box.children.length, 0);
  }

  // 7. Sending a chat reply: typing in the box and clicking Send (or pressing Enter) posts the
  // athlete's own text to the conversation's existing /messages route with the turn count already
  // read as expected_sequence, streams the reply via AICoach.readStream (not a reimplementation), then
  // reloads the whole card from the server — never applying anything itself.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview, calls, sentMessages} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const input = chatInput(box);
    assert.equal(input.disabled, false);
    input.value = 'Can we hold hip steady instead?';
    const loadsBeforeSend = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    await click(sendButton(box));
    assert.equal(sentMessages.length, 1);
    assert.equal(sentMessages[0].message, 'Can we hold hip steady instead?');
    assert.equal(sentMessages[0].expected_sequence, 1, 'expected_sequence must equal the turn count already read, not a guess');
    assert.ok(calls.some(c => c.url.endsWith('/api/settings/ai')), 'must check AI is configured before sending, same as the AI Coach tab');
    const loadsAfterSend = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    assert.ok(loadsAfterSend > loadsBeforeSend, 'card must reload from the server after sending, not assume locally');
  }

  // 7b. The reply shows up in the chat while it is still arriving, formatted like a finished reply,
  // with the athlete's own message above it; the scroll helper follows it and is stopped afterwards.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      deltas: ['Hold hip ', 'steady this week.']};
    const seen = [];
    const {WeeklyReview, follows} = makeContext(state);
    const box = element('section');
    state.afterDelta = () => seen.push(allText(box));
    await WeeklyReview.load(box);
    chatInput(box).value = 'Can we hold hip steady instead?';
    await click(sendButton(box));
    assert.equal(seen.length, 2);
    assert.ok(seen[0].includes('Can we hold hip steady instead?'), 'the athlete\'s message shows at once');
    assert.ok(seen[0].includes('Hold hip ') && !seen[0].includes('steady this week.'), 'partial reply is visible mid-stream');
    assert.ok(seen[1].includes('Hold hip steady this week.'), 'reply grows as it arrives');
    assert.equal(follows.length, 1);
    assert.equal(follows[0].updates, 2, 'the scroll helper is told after every piece of the reply');
    assert.ok(follows[0].stopped, 'the scroll helper is stopped once the reply ends');
  }

  // 7c. A send that dies with part of a reply keeps what arrived (the saved turn is reloaded on request);
  // one that dies with nothing takes its two live bubbles back out.
  {
    const base = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      streamDone: false};
    for (const [deltas, kept] of [[['Half a repl'], true], [[], false]]) {
      const {WeeklyReview, follows} = makeContext({...base, deltas});
      const box = element('section');
      await WeeklyReview.load(box);
      chatInput(box).value = 'Question that may not land';
      await click(sendButton(box));
      const text = allText(box);
      assert.equal(text.includes('Question that may not land'), kept);
      assert.equal(text.includes('Half a repl'), kept);
      assert.ok(text.includes('The reply stopped before it finished. Your message is back in the box.'));
      assert.equal(chatInput(box).value, 'Question that may not land');
      assert.ok(follows[0].stopped);
    }
  }

  // 8. A send that fails leaves the card's existing state alone and reports the error; nothing is
  // reloaded or silently retried.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      streamDone: false};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const input = chatInput(box);
    input.value = 'Hello';
    const loadsBeforeSend = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    await click(sendButton(box));
    assert.ok(allText(box).includes('Your message is back in the box'));
    assert.equal(chatInput(box).value, 'Hello');
    const loadsAfterSend = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    assert.equal(loadsAfterSend, loadsBeforeSend, 'a failed send must not reload (nothing changed)');
  }

  // 8b. The server saves a failed turn, so the next send must carry the new turn count, or it is
  // refused and silently lost. Accept stays on the card meanwhile.
  {
    const first = {id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'};
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: {id: 'call-1', turns: [first]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    state.messageReply = body => {
      state.conversation = {id: 'call-1', turns: [first,
        {id: 't2', sequence: 2, message: body.message, status: 'failed', response: null, failure: 'Out of credits.'}]};
      return {ok: false, status: 502, body: {detail: 'Out of credits.'}};
    };
    const {WeeklyReview, sentMessages} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    chatInput(box).value = 'First try';
    await click(sendButton(box));
    assert.equal(chatInput(box).value, 'First try', 'the typed text goes back in the box');
    assert.ok(allText(box).includes('Out of credits. Your message is back in the box.'));
    await click(sendButton(box));
    assert.equal(sentMessages.length, 2);
    assert.equal(sentMessages[1].expected_sequence, 2, 'the second send must use the new turn count');
    button(box, 'Accept as next week');
  }

  // 8c. A chat that changed somewhere else is read again, and the unsent message is not lost.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      messageReply: () => ({ok: false, status: 409, body: {detail: 'Reload the conversation before sending.'}})};
    const {WeeklyReview, calls, sentMessages} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const loads = () => calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    const before = loads();
    chatInput(box).value = 'Not sent yet';
    await click(sendButton(box));
    await settle();
    assert.ok(loads() > before, 'the card is read again');
    assert.equal(chatInput(box).value, 'Not sent yet');
    assert.ok(allText(box).includes('Reload the conversation before sending. Your message was not sent. It is back in the box.'));
    assert.equal(sentMessages.length, 1, 'nothing is resent by itself');
  }

  // 8d. Plan next week fails: the card is read again and says why.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: null,
      onReviewWeek: async () => { throw new Error('Your account is out of credits.'); }};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const loads = () => calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    const before = loads();
    await click(button(box, 'Plan next week'));
    await settle();
    assert.ok(loads() > before, 'the card is read again');
    assert.ok(allText(box).includes('Your account is out of credits.'));
    assert.ok(!allText(box).includes('Nothing was changed'), 'the failed turn was saved');
    button(box, 'Plan next week');
  }

  // 8e. Try again after a typed message failed counts the turn that failure saved.
  {
    const first = {id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'failed', response: null, failure: 'Timed out.'};
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: {id: 'call-1', turns: [first]}};
    state.messageReply = body => {
      state.conversation = {id: 'call-1', turns: [first, {id: 't2', sequence: 2, message: body.message, status: 'failed', response: null}]};
      return {ok: false, status: 502, body: {detail: 'Still down.'}};
    };
    const {WeeklyReview, aiCalls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    chatInput(box).value = 'Are you there?';
    await click(sendButton(box));
    await click(button(box, 'Try again'));
    assert.equal(aiCalls[0][5], 2);
  }

  // 9. A retry re-sends the fixed call prompt as a new turn. That turn is still not something the
  // athlete said, and the attempt it replaced reads as history, not as the latest status.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [
        {id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'interrupted', response: null},
        {id: 't2', sequence: 2, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const text = allText(box);
    assert.ok(!text.includes('(the fixed call prompt)'), 'the retry\'s fixed prompt must not render as a "you" bubble');
    assert.ok(text.includes('An earlier attempt was interrupted.'));
    assert.ok(!text.includes('Recorded response status'), 'only the latest turn gets the full status warning');
    assert.ok(text.includes('(mocked reply)'));
  }

  // 9b. A reply the athlete really typed after the call still shows as theirs.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [
        {id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(first)'},
        {id: 't2', sequence: 2, message: 'Why that change?', status: 'complete', response: '(second)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('Why that change?'));
  }

  // 10. The proposed week itself is always visible, so Accept is never a blind tap: every day and
  // movement with its sets, changed movements marked with what they were, and a kept week says so.
  {
    const sessions = [
      {name: 'Push day', exercises: [{exercise_template_id: 'ohp', title: 'Overhead Press', summary: '3×5 @8'}]},
      {name: 'Pull day', exercises: [
        {exercise_template_id: 'row', title: 'Row', summary: '3×10 @9'},
        {exercise_template_id: 'incline-db', title: 'Incline DB Press', summary: '1×2 @8'}]}];
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, rationale: 'Keep the load steady.', sessions,
        day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const text = allText(box);
    for (const needle of ['Proposed week', 'Keep the load steady.', 'Day 1 · Push day', 'Day 2 · Pull day', 'Overhead Press', '3×5 @8', 'Row', '3×10 @9']) {
      assert.ok(text.includes(needle), 'missing from the proposed week: ' + needle);
    }
    const changed = findAll(box, n => (n.className || '').includes('wr-week-move-changed'));
    assert.equal(changed.length, 1, 'only the movement the proposal changes is marked');
    assert.ok(allText(changed[0]).includes('Incline DB Press'));
    assert.ok(allText(changed[0]).includes('was 1x3 @8'));
  }
  {
    const noChanges = {days: [{day: 1, name: 'Day 1', added_day: false, removed_day: false, changes: []}], unchanged_movements: 1, unchanged_sets: 3};
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, rationale: 'Same week again.', day_changes: noChanges,
        sessions: [{name: 'Day 1', exercises: [{exercise_template_id: 'row', title: 'Row', summary: '3×10 @9'}]}],
        weekly_summary: {...SUMMARY, verdict: 'keep', reasons: []}}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const text = allText(box);
    assert.ok(text.includes('Proposed week · no changes from this week'));
    assert.ok(text.includes('Row') && text.includes('3×10 @9'), 'a kept week still lists what next week contains');
    assert.ok(text.includes('Plan kept as is'));
    assert.equal(findAll(box, n => (n.className || '').includes('wr-week-move-changed')).length, 0);
  }

  // 10b. A full conversation says so and stops offering to send; a nearly full one warns; an ok one only
  // shows the meter. The reading is the server's own (the same context_usage the AI Coach tab uses).
  for (const [status, percent] of [['full', 100], ['nearly_full', 85], ['ok', 12]]) {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', context_usage: {used: 1, limit: 2, percent, status},
        turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const text = allText(box);
    assert.equal(findAll(box, n => (n.className || '').startsWith('ai-context-meter')).length, 1);
    assert.equal(chatInput(box).disabled, status === 'full', status + ': input disabled only when full');
    assert.equal(sendButton(box).disabled, status === 'full');
    assert.equal(text.includes('This conversation is full and stays saved'), status === 'full');
    assert.equal(text.includes('Nearly full.'), status === 'nearly_full');
    if (status === 'full') {
      assert.ok(text.includes('You can still accept next week or repeat this week.'));
      button(box, 'Accept as next week');
    }
  }

  // 10b2. With the server's estimate the card's meter says how much chat fits, and falls back to the
  // percentage when the estimate is missing.
  for (const [usage, expected] of [
    [{used: 1, limit: 2, percent: 20, status: 'ok', messages_left: 8}, 'Room for about 8 more messages'],
    [{used: 1, limit: 2, percent: 20, status: 'ok', messages_left: 23}, 'Room for about 25 more messages'],
    [{used: 1, limit: 2, percent: 90, status: 'nearly_full', messages_left: 0}, 'Almost no room left'],
    [{used: 1, limit: 2, percent: 20, status: 'ok'}, '20% used']]) {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', context_usage: usage,
        turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes(expected), 'expected "' + expected + '"');
  }

  // 10c. No reading from the server (older conversation, route error) shows no meter and leaves sending alone.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(mocked reply)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.equal(findAll(box, n => (n.className || '').startsWith('ai-context-meter')).length, 0);
    assert.equal(chatInput(box).disabled, false);
  }

  // 11. A bold label right under the last bullet gets its own paragraph instead of being absorbed
  // into that bullet; ordinary wrapped bullets and plain prose are left alone.
  {
    const reply = '**Trends:**\n- Volume rose.\n- Stress is up.\n**Next week:** Keep the plan.\n\nSecond paragraph\n- a bullet\nwrapped on the next line';
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: reply}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    const bubbles = findAll(box, n => (n.className || '') === 'wr-chat-bubble');
    assert.equal(bubbles.length, 1);
    assert.equal(bubbles[0].innerHTML,
      '**Trends:**\n- Volume rose.\n- Stress is up.\n\n**Next week:** Keep the plan.\n\nSecond paragraph\n- a bullet\nwrapped on the next line');
  }

  // 12. A follow-up does not take the proposed week away (#389). The newest usable proposal stays, and
  // Accept posts that reply's own text and turn.
  const callTurn = {id: 't1', sequence: 1, message: '(the fixed call prompt)', status: 'complete', response: '(proposal one)'};
  const usable = name => ({found: true, valid: true, call: {next_name: name}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY});
  const followUps = {
    'a reply with no plan': {id: 't2', sequence: 2, message: 'Why that change?', status: 'complete', response: '(an explanation)'},
    'a question that failed': {id: 't2', sequence: 2, message: 'Why that change?', status: 'failed', response: null, failure: 'Out of credits.'},
  };
  // Loads a card over `turns`; each reply's preview result is looked up by its text.
  async function loadCard(turns, previews) {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1'}, conversation: {id: 'call-1', turns},
      onPreview: body => previews[body.text] || {found: false, valid: false}};
    const made = makeContext(state);
    const box = element('section');
    await made.WeeklyReview.load(box);
    assert.ok(made.calls.every(c => c.method === 'GET' || c.url.endsWith('/preview')), 'loading sends nothing: ' + JSON.stringify(made.calls));
    assert.equal(made.aiCalls.length, 0);
    return {...made, box, previewed: () => made.calls.filter(c => c.url.endsWith('/preview')).map(c => c.body.turn_id)};
  }
  for (const [name, followUp] of Object.entries(followUps)) {
    const {box, calls} = await loadCard([callTurn, followUp], {'(proposal one)': usable('KBR1.5')});
    assert.ok(allText(box).includes('Ready to accept') && allText(box).includes('Proposed week'), name);
    assert.ok(allText(box).includes('Why that change?'), name + ': the chat still shows every message');
    if (followUp.status === 'failed') assert.ok(allText(box).includes('Out of credits.'), 'the failed reason stays in the chat');
    await click(button(box, 'Accept as next week'));
    assert.deepEqual(calls.find(c => c.url.endsWith('/next-week')).body,
      {text: '(proposal one)', conversation_id: 'call-1', turn_id: 't1'}, name);
  }

  const second = (response, extra) => ({id: 't2', sequence: 2, message: 'Change the pull day', status: 'complete', response, ...extra});

  // 13. The newer of two usable proposals wins, and the older reply is not even checked.
  {
    const {box, previewed} = await loadCard([callTurn, second('(proposal two)')],
      {'(proposal one)': usable('KBR1.5'), '(proposal two)': usable('KBR1.6')});
    assert.ok(allText(box).includes('Next week · KBR1.6'));
    assert.deepEqual(previewed(), ['t2']);
    assert.ok(!allText(box).includes('could not be used'));
  }

  // 14. A newer plan the app cannot use leaves the earlier one, and says so.
  {
    const {box} = await loadCard([callTurn, second('(broken plan)')],
      {'(proposal one)': usable('KBR1.5'), '(broken plan)': {found: true, valid: false}});
    assert.ok(allText(box).includes('Next week · KBR1.5'));
    assert.ok(allText(box).includes("The coach's latest plan could not be used, so this is the earlier one."));
    button(box, 'Accept as next week');
  }

  // 15. A finished reply with no plan anywhere: said plainly, and Try again asks for the week again as a
  // normal turn, because reviewWeek sends nothing once a reply is complete.
  {
    const {box, calls, aiCalls, sentMessages} = await loadCard([{...callTurn, response: '(an explanation)'}], {});
    assert.ok(allText(box).includes('No proposed week yet'));
    assert.ok(!allText(box).includes("Didn't finish"));
    await click(button(box, 'Try again'));
    await settle();
    assert.equal(sentMessages.length, 1);
    assert.equal(sentMessages[0].message, '(the fixed call prompt)');
    assert.equal(sentMessages[0].expected_sequence, 1);
    assert.equal(aiCalls.length, 0);
    assert.ok(calls.filter(c => c.url.endsWith('/api/weekly-call')).length > 1, 'the card is read again');
  }

  console.log('Weekly review Next week: every state renders the inline chat (never the canned call prompt as a "you" bubble), Accept/Run it back/Try again/Send post only on a click with correct bodies, reload after success, card disappears once accepted/repeated (nothing due), no chat input when no conversation exists, no write route on page load passed.');
})().catch(e => { console.error(e); process.exitCode = 1; });
