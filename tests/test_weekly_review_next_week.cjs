/* The Week in review card's Next week section: the permanent inline coaching chat (ADR 0002's weekly
   coaching call, now embedded on the Dashboard instead of linking out to AI Coach) plus its action
   buttons (Plan next week, Accept, Repeat this week, Undo, Try again). Exercises the real renderer
   (static/weekly-review.js) against a stubbed AICoach and fetch, never a stub of its own output.
   Nothing here is applied, and no message is sent, without a click (ADR 0001/0002). */
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict'), path = require('node:path');

function element(tag) {
  return {
    tag, children: [], style: {}, attrs: {}, textContent: null, innerHTML: null, className: '', hidden: false,
    disabled: false, href: null, placeholder: null, value: '', rows: null, type: null,
    listeners: {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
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
function noButton(root, label) {
  assert.equal(findAll(root, n => n.tag === 'button' && n.textContent === label).length, 0, 'expected no button labeled "' + label + '"');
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
  const calls = [], aiCalls = [], sentMessages = [];
  const fetchImpl = async (url, options) => {
    const body = options && options.body ? JSON.parse(options.body) : undefined;
    calls.push({url, method: (options && options.method) || 'GET', body});
    const reply = (responseBody, ok = true, status) => ({ok, status: status || (ok ? 200 : 400), json: async () => responseBody, body: {}});
    if (url.endsWith('/messages')) {
      sentMessages.push(body);
      if (state.onMessage) return reply(state.onMessage(body));
      return reply({});
    }
    if (url.endsWith('/run-it-back')) return reply(state.onRunItBack ? state.onRunItBack() : {already_applied: false});
    if (url.endsWith('/undo')) return reply(state.onUndo ? state.onUndo() : {});
    if (url.endsWith('/next-week')) return reply(state.onAccept ? state.onAccept() : {already_applied: false});
    if (url.endsWith('/preview')) return reply(state.preview);
    if (url.includes('/api/weekly-call?latest=1')) return reply(state.due);
    if (url.endsWith('/api/weekly-call')) return reply(state.due);
    if (url.endsWith('/api/settings/ai')) return reply(state.settings || {configured: true, model: 'gpt-test'});
    if (url.includes('/api/ai/conversations/')) return state.conversation ? reply(state.conversation) : reply({detail: 'not found'}, false, 404);
    if (url.includes('/api/weekly-review/')) return reply(REVIEW);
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
      reviewWeek: async (...args) => { aiCalls.push(args); return state.onReviewWeek ? state.onReviewWeek(...args) : {id: 'call-1', turns: []}; },
      readStream: async () => (state.streamDone === undefined ? true : state.streamDone),
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/weekly-review.js'), 'utf8') + ';this.WeeklyReview=WeeklyReview', context);
  return {WeeklyReview: context.WeeklyReview, calls, aiCalls, sentMessages};
}

(async () => {
  // 1. Not started: no conversation yet. Plan next week and Repeat this week both present; the chat
  // placeholder shows but there is no input to type into (no conversation exists yet to post a
  // message to); no write route hit on load.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null}, conversation: null};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('No conversation for this week yet.'));
    button(box, 'Plan next week'); button(box, 'Repeat this week');
    noChatInput(box);
    assert.ok(calls.every(c => c.method === 'GET'), 'no write route on page load: ' + JSON.stringify(calls));
  }

  // 2. Not started -> Plan next week: calls AICoach.reviewWeek (the shared call-start code, not a
  // reimplementation) with this plan's id, then reloads the card from the server.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null}, conversation: null,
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
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null},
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
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null},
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
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null},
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

  // 6. Accepted, can_undo true: Undo is visible and posts only on a click; the card reloads after. The
  // conversation that led here stays visible and its input stays usable (it "stays there full time").
  {
    let undoCalls = 0;
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1',
      next: {plan_id: 'kbr15', name: 'KBR1.5', origin: 'coach', can_undo: true, undo_problem: null}},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY},
      onUndo: () => { undoCalls++; return {}; }};
    const {WeeklyReview, calls} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('KBR1.5 is set'));
    assert.ok(allText(box).includes('(mocked)'), 'the earlier conversation stays visible once accepted');
    assert.equal(chatInput(box).disabled, false, 'the conversation stays usable once accepted');
    assert.equal(undoCalls, 0);
    const loadsBeforeClick = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    await click(button(box, 'Undo'));
    assert.equal(undoCalls, 1);
    assert.ok(calls.filter(c => c.url.endsWith('/api/weekly-call')).length > loadsBeforeClick, 'card must reload after Undo');
  }

  // 7. Accepted, can_undo false: Undo is hidden and the plain-word reason is shown instead.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1',
      next: {plan_id: 'kbr15', name: 'KBR1.5', origin: 'coach', can_undo: false,
        undo_problem: 'A day of the next week has been trained or skipped, so it cannot be undone here.'}},
      conversation: {id: 'call-1', turns: [{id: 't1', sequence: 1, message: '(the canned call prompt)', status: 'complete', response: '(mocked)'}]},
      preview: {valid: true, call: {next_name: 'KBR1.5'}, day_changes: DAY_CHANGES, weekly_summary: SUMMARY}};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    noButton(box, 'Undo');
    assert.ok(allText(box).includes('cannot be undone here'));
  }

  // 8. Run it back used (the repeat-without-AI path, no conversation ever started): same compact
  // summary, Undo still available, and no chat input at all rather than claiming a conversation
  // exists.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1',
      next: {plan_id: 'kbr15b', name: 'KBR1.5', origin: 'repeat', can_undo: true, undo_problem: null}}, conversation: null};
    const {WeeklyReview} = makeContext(state);
    const box = element('section');
    await WeeklyReview.load(box);
    assert.ok(allText(box).includes('KBR1.5 is set'));
    button(box, 'Undo');
    noChatInput(box);
  }

  // 9. Sending a chat reply: typing in the box and clicking Send (or pressing Enter) posts the
  // athlete's own text to the conversation's existing /messages route with the turn count already
  // read as expected_sequence, streams the reply via AICoach.readStream (not a reimplementation), then
  // reloads the whole card from the server — never applying anything itself.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null},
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

  // 10. A send that fails leaves the card's existing state alone and reports the error; nothing is
  // reloaded or silently retried.
  {
    const state = {due: {source: {id: 'finished'}, call_id: 'call-1', next: null},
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
    assert.ok(allText(box).includes('Nothing was changed'));
    const loadsAfterSend = calls.filter(c => c.url.endsWith('/api/weekly-call')).length;
    assert.equal(loadsAfterSend, loadsBeforeSend, 'a failed send must not reload (nothing changed)');
  }

  console.log('Weekly review Next week: every state renders the inline chat (never the canned call prompt as a "you" bubble), Accept/Run it back/Undo/Try again/Send post only on a click with correct bodies, reload after success, Undo hidden with undo_problem shown, no chat input when no conversation exists, no write route on page load passed.');
})().catch(e => { console.error(e); process.exitCode = 1; });
