/* Exercise the real Week in review renderer (static/weekly-review.js), not a stub of its output. */
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict'), path = require('node:path');

function element(tag) {
  return {
    tag, children: [], style: {}, attrs: {}, textContent: null, className: '', hidden: false, disabled: false, href: null,
    listeners: {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren() { this.children = []; },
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
function allText(node) { return flatten(node).map(n => n.textContent || '').join(' '); }
function classesOf(node, cls) { return flatten(node).filter(n => (n.className || '').split(' ').includes(cls)); }

const calls = [];
let responses = {};
const context = vm.createContext({
  document: { createElement: element },
  trainingUrl: p => '/training' + p,
  fetch: async (url, options) => {
    calls.push({url, method: (options && options.method) || 'GET'});
    const key = Object.keys(responses).find(k => url.includes(k));
    const body = key === undefined ? null : responses[key];
    return { ok: true, json: async () => body };
  },
  // Only the button click handlers (not a cold render) ever call AICoach; the Next week states this
  // file renders never reach that eagerly on a cold load. The full button-wiring and inline-chat
  // behavior (what AICoach.reviewWeek/readStream are called with, etc.) is covered by
  // tests/test_weekly_review_next_week.cjs.
  AICoach: {reviewWeek: async () => ({id: 'call-1', turns: []}), readStream: async () => true},
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/weekly-review.js'), 'utf8') + ';this.WeeklyReview=WeeklyReview', context);
const WeeklyReview = context.WeeklyReview;

const review = {
  microcycle: {plan_id: 'finished', name: 'KBR1.2', first_date: '2026-11-18', last_date: '2026-11-22',
    planned_sessions: 3, completed_sessions: 2, skipped_sessions: 1, pending_sessions: 0, working_sets: 61, sets_delta: 12},
  microcycles: [
    {name: 'KBR1.1', working_sets: 49, skipped_sessions: 0, current: false, days: [
      {day: 1, name: 'KBR1.1.1', state: 'trained', sets: 16, note: null},
      {day: 2, name: 'KBR1.1.2', state: 'trained', sets: 17, note: null},
      {day: 3, name: 'KBR1.1.3', state: 'trained', sets: 16, note: null}]},
    {name: 'KBR1.2', working_sets: 61, skipped_sessions: 1, current: true, days: [
      {day: 1, name: 'KBR1.2.1', state: 'trained', sets: 30, note: null},
      {day: 2, name: 'KBR1.2.2', state: 'skipped', sets: null, note: 'Travel'},
      {day: 3, name: 'KBR1.2.3', state: 'trained', sets: 31, note: null}]},
  ],
  checkins: {days_with_checkins: 5, tiredness: {min: 0, max: 1, word: 'Low'}, joints: {min: 0, max: 1, word: 'Low', no_flags: true}},
  stress: {
    push: {latest: 4, median: 2, label: 'High', high_streak: 2, provisional: false},
    pull: {latest: 1, median: 1.2, label: 'Normal', high_streak: 0, provisional: false},
    knee: {latest: 1, median: null, label: 'Normal', high_streak: 0, provisional: true},
    hip: {latest: 1, median: 1, label: 'Normal', high_streak: 0, provisional: false},
  },
  trends: {counts: {progressing: 1, flat: 2, declining: 0, insufficient_evidence: 41},
    top_progressing: {title: 'Overhead Press', change_pct: 7.9}},
  gaps: ['41 movements too new to judge'],
};

(async () => {
  // 1. Renders a sample payload: title, microcycle name/date range, tiles and trend text all present.
  let box = element('section');
  responses = {'/api/weekly-call': {source: {id: 'finished'}, call_id: 'call-1', next: null},
    '/api/weekly-review/': review, '/api/ai/conversations/': null};
  await WeeklyReview.load(box);
  assert.equal(box.hidden, false);
  let text = allText(box);
  assert.ok(text.includes('Week in review'));
  assert.ok(text.includes('KBR1.2'));
  assert.ok(text.includes('Overhead Press'));
  assert.ok(text.includes('+12 vs last full week'));

  // 2. One bar per day: a skipped day is an empty slot in its own place (with the athlete's note), the
  // other days keep their bars, and the whole week is never striped or described as skipped.
  assert.equal(classesOf(box, 'wr-micro-bar').length, 5, 'three trained days in KBR1.1 plus two in KBR1.2');
  const skippedSlots = classesOf(box, 'wr-micro-gap-skipped');
  assert.equal(skippedSlots.length, 1);
  assert.match(skippedSlots[0].attrs['aria-label'], /KBR1\.2 day 2 skipped: Travel/);
  assert.equal(classesOf(box, 'wr-micro-skipped').length, 0);
  assert.ok(!text.includes('Striped'));
  assert.ok(text.includes('61 sets'), 'the microcycle total stays under its name');
  const sessionSegs = flatten(box).filter(n => (n.className || '').startsWith('wr-seg '));
  assert.equal(sessionSegs.filter(n => n.className.includes('wr-seg-trained')).length, 2);
  assert.equal(sessionSegs.filter(n => n.className.includes('wr-seg-skipped')).length, 1);

  // 3. Provisional stress row: no usual level yet shows the fallback label, not a fabricated bar/tick.
  assert.ok(text.includes('Usual not set yet'));
  assert.equal(classesOf(box, 'wr-stress-bar-normal').length, 2, 'knee (provisional) must not render a bar');

  // 4. Dose, not "stress": the heading and per-pattern labels read as a dose comparison, not a
  // fatigue/readiness verdict, and the streak still carries through to the displayed label.
  assert.ok(text.includes('Dose vs your usual'));
  assert.ok(!text.includes('Stress vs your usual'));
  assert.ok(text.includes('Above usual · 2 wks'), 'push is High with a streak of 2');

  // 5. Readiness note: this fixture's week has no pending sessions, so Next week shows "Week
  // complete" rather than a disabled reply box with no explanation.
  assert.ok(text.includes('Week complete'));

  // 6. Same week with a session still open: the note names it instead, so a later failed "Plan next
  // week" tap has a visible reason rather than looking like nothing happened.
  box = element('section');
  responses = {'/api/weekly-call': {source: {id: 'finished'}, call_id: 'call-1', next: null},
    '/api/weekly-review/': {...review, microcycle: {...review.microcycle, pending_sessions: 2}}, '/api/ai/conversations/': null};
  await WeeklyReview.load(box);
  assert.ok(allText(box).includes('2 sessions still open'));

  // 7. Hidden when no microcycle: neither the due call nor the latest-finished lookup has one.
  box = element('section');
  responses = {'/api/weekly-call': null};
  await WeeklyReview.load(box);
  assert.equal(box.hidden, true);
  assert.equal(box.children.length, 0);

  // 8. No AI call starts on load: the card reads the call's saved conversation (GET) to show Next
  // week, but never posts to start, resend or write anything. ADR 0001/0002: the AI never writes.
  assert.ok(calls.length > 0);
  assert.ok(calls.every(c => c.method === 'GET'), JSON.stringify(calls));

  // 9. Phone layout: the one-column grid must be able to shrink below its content. A bare "1fr" means
  // minmax(auto, 1fr), so the nowrap microcycle labels (which only ellipsize once the column is narrower
  // than they are) set a minimum width, and a long block name pushed the bar chart past the card edge.
  const css = fs.readFileSync(path.join(__dirname, '../static/dashboard.css'), 'utf8');
  const phone = css.match(/@media \(max-width: 700px\) \{[^}]*\.wr-grid \{([^}]*)\}/);
  assert.ok(phone, 'phone rule for .wr-grid not found');
  assert.match(phone[1], /grid-template-columns:\s*minmax\(0,\s*1fr\)/);

  console.log('Weekly review UI: sample payload, one bar per day with a skipped day as its own slot, provisional stress row, dose relabel, readiness note, hidden with no microcycle, no AI call on load, shrinkable phone grid passed.');
})().catch(e => { console.error(e); process.exitCode = 1; });
