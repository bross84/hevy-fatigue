const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'log.html'), 'utf8');

// Markup order and styling: Skip rest first, then -15 and +15; Start/Dismiss keep #restMain.
const bar = html.slice(html.indexOf('<div id="rest" class="rest">'), html.indexOf('<button id="finish"'));
const ids = [...bar.matchAll(/<(?:button|span) id="(\w+)"/g)].map(m => m[1]);
assert.deepEqual(ids, ['restPick', 'restTime', 'restSkip', 'restMinus', 'restPlus', 'restMain']);
assert.match(html, /\.rest\.active\.running \{ grid-template-columns: 0\.8fr 1fr 1fr; \}/);
assert.match(html, /\.rest\.active #restSkip \{[^}]*background: transparent; color: var\(--muted\); font-size: 13px;/);
assert.match(html, /\.rest button \{ min-height: 44px;/);
assert.match(html, /\.bar-msg \.msg-action \{[^}]*min-height: 44px;/);
assert.match(bar, /<button id="restSkip" type="button" hidden>Skip rest<\/button>/);
// The sheet's Skip item is styled like -15 / +15.
const skipItem = html.match(/\{ v: "skip", label: "Skip"[^}]*\}/)[0];
assert.doesNotMatch(skipItem, /primary/);
assert.match(html, /\$\("restSkip"\)\.addEventListener\("click", restSkip\)/);

let now = 1000;
const timers = [], messages = [], syncs = [];
const elements = {};
const element = id => elements[id] ??= {
  id, hidden: false, textContent: '', classes: new Set(), style: {}, firstElementChild: {style: {}},
  classList: {toggle(name, on) { on ? elements[id].classes.add(name) : elements[id].classes.delete(name); }},
  setAttribute() {}
};
const exercise = {id: 'bench', title: 'Bench Press'};
const context = vm.createContext({
  Date: {now: () => now}, navigator: {}, $: element, mmss: s => String(s), restLabel: s => String(s), restNext: () => 120,
  restSheet: null, restExercise: () => exercise, restAdjusted: () => 0, restFor: () => 0, refSaveStates: new Map(),
  restEnd: null, restTotal: 0, restDone: false, restTimer: null, restKept: false, restExId: null, restSecs: 180,
  setInterval: () => 7, clearInterval() {}, restSave() {},
  setTimeout(fn, ms) { timers.push({fn, ms, live: true}); return timers.length; },
  clearTimeout(id) { if (timers[id - 1]) timers[id - 1].live = false; },
  say(text, opts) { messages.push([text, opts]); context.shown = text || ''; },
  shownMessage: () => context.shown, shown: '',
  RestAlerts: {sync: (end, ex) => syncs.push([end, ex?.id ?? null])}
});
vm.runInContext(html.slice(html.indexOf('  function restRender()'), html.indexOf('  $("restPill").addEventListener')), context);
vm.runInContext(html.slice(html.indexOf('  function restNotify('), html.indexOf('  async function keepAwake')), context);
const visible = id => !element(id).hidden;
const label = id => element(id).textContent;
const lastAction = () => messages.filter(m => m[1]?.action).at(-1)[1].action;

// Idle: Start in #restMain, no Skip rest.
context.restRender();
assert.equal(label('restMain'), 'Start');
assert.ok(visible('restMain') && !visible('restSkip'));

// Running: Skip rest and +/-15 shown, #restMain hidden.
context.restStart(60, exercise);
assert.ok(visible('restSkip') && visible('restMinus') && visible('restPlus') && !visible('restMain'));
assert.ok(element('rest').classes.has('running') && element('rest').classes.has('active'));

// Skipping ends the rest and offers Undo for five seconds.
now = 21000;
context.restSkip();
assert.equal(context.restEnd, null);
assert.ok(!element('rest').classes.has('active') && visible('restMain') && !visible('restSkip'));
const [text, opts] = messages.at(-1);
assert.equal(text, 'Rest skipped');
assert.equal(opts.duration, 5000);
assert.equal(opts.action.label, 'Undo');
assert.equal(syncs.at(-1)[0], null);

// Undo within five seconds restores the remaining time, total and exercise, and reschedules the alert.
now = 24000;
lastAction().onClick();
assert.equal(context.restEnd, 24000 + 40000);
assert.equal(context.restTotal, 60);
assert.equal(context.restExId, 'bench');
assert.ok(visible('restSkip') && !visible('restMain'));
assert.deepEqual(syncs.at(-1), [64000, 'bench']);
assert.equal(context.shown, '');
lastAction().onClick();   // a second tap is harmless
assert.equal(context.restEnd, 64000);

// After five seconds the undo is gone.
now = 30000;
context.restSkip();
const expiry = timers.filter(t => t.live && t.ms === 5000).at(-1);
assert.ok(expiry);
now = 35500; expiry.fn();
const before = syncs.length;
lastAction().onClick();
assert.equal(context.restEnd, null);
assert.equal(syncs.length, before);

// Starting a new rest clears the pending undo.
context.restStart(90, exercise);
context.restSkip();
context.restStart(45, exercise);
assert.equal(context.shown, '');
const endNow = context.restEnd;
lastAction().onClick();
assert.equal(context.restEnd, endNow);

// Rest over shows Dismiss in #restMain and no Skip rest.
now = endNow; context.restLoop();
assert.equal(context.restDone, true);
assert.equal(label('restMain'), 'Dismiss');
assert.ok(visible('restMain') && !visible('restSkip'));
assert.ok(!element('rest').classes.has('running') && element('rest').classes.has('done'));
console.log('Skip rest placement, sheet styling and five-second undo pass.');
