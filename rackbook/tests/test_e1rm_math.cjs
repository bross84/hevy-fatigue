// e1RM and TM maths run from their own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/e1rm-math.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const LB = 2.20462262185;

// The page loads it before the logger and keeps no second copy.
assert.match(html, /<script src="\/training\/static\/e1rm-math\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('e1rm-math.js') < html.indexOf('  const RPES ='), 'e1RM maths loads before the logger script');
for (const name of ['setE1rm', 'lastSetE1rm', 'bestSetToday', 'anchorE1rm', 'currentE1rm', 'tmValue'])
  assert.doesNotMatch(html, new RegExp('function ' + name + '\\('), 'The logger has no second copy of ' + name);

// The repository's real RPE table, not a stand-in percentage.
const lines = fs.readFileSync(path.join(__dirname, '../data/rpe_chart_user.csv'), 'utf8').trim().split(/\r?\n/);
lines.shift();
const realTable = new Map(lines.map(line => { const [rpe, reps, pct] = line.split(','); return [Number(rpe) + '|' + Number(reps), Number(pct)]; }));
let table = new Map();   // the page's table arrives after start-up; the lookup must read the current one
let stale = new Set(), history = new Map();
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const E = vm.runInContext('E1rmMath', ctx).create({
  pct: (rpe, reps) => table.get(rpe + '|' + reps),
  lbOfKg: kg => kg * LB,
  num: v => { const n = parseFloat(String(v).replace(',', '.')); return n > 0 ? n : NaN; },
  staleTsPending: ex => stale.has(ex),
  historyReference: ex => history.get(ex) || null,
});
const close = (actual, expected, message) => assert.ok(actual != null && Math.abs(actual - expected) < 1e-6, `${message}: ${actual} vs ${expected}`);
const kgOf = lb => String(lb / LB);

// One set's e1RM.
const planned = {kg: kgOf(200), reps: '5', rpe: '8', done: false};
assert.equal(E.setE1rm(planned), null, 'No table yet: no e1RM');
table = realTable;
close(E.setE1rm(planned), 200 / realTable.get('8|5'), 'Planned RPE before the set is ticked');
close(E.setE1rm({...planned, done: true, arpe: '9'}), 200 / realTable.get('9|5'), 'Logged RPE once ticked');
close(E.setE1rm({...planned, done: true}), 200 / realTable.get('8|5'), 'Ticked without a logged RPE: the planned one');
close(E.setE1rm({kg: kgOf(135), reps: '3', rpe: '5.5', done: true, arpe: '4'}), 135 / realTable.get('4|3'), 'Low exact RPEs are looked up as given');
close(E.setE1rm({kg: kgOf(95), reps: '10', rpe: '2.5', done: true, arpe: '1.5'}), 95 / realTable.get('1.5|10'), 'Very low half-point RPEs too');
close(E.setE1rm({kg: '100,5', reps: '1', rpe: '10'}), 100.5 * LB, 'Comma decimals read as kg');
for (const bad of [{kg: '', reps: '5', rpe: '8'}, {kg: '0', reps: '5', rpe: '8'}, {kg: '100', reps: '0', rpe: '8'},
  {kg: '100', reps: '5', rpe: ''}, {kg: '100', reps: '5', rpe: '11'}, {kg: '100', reps: '31', rpe: '8'}])
  assert.equal(E.setE1rm(bad), null, 'No e1RM for ' + JSON.stringify(bad));

// Done sets only, warm-ups never count.
const set = (lb, reps, rpe, extra = {}) => ({kg: kgOf(lb), reps: String(reps), rpe: String(rpe), done: true, ...extra});
const e = (lb, reps, rpe) => lb / realTable.get(rpe + '|' + reps);
const day = {ref: {ts: null, tmPct: 0.9}, sets: [
  set(135, 5, 6, {type: 'warmup'}), set(200, 5, 8), set(210, 3, 8), set(300, 1, 10, {done: false}), set(205, 5, 9)]};
assert.equal(E.lastSetE1rm(day, 1), null, 'A warm-up is not the last set');
close(E.lastSetE1rm(day, 3), e(210, 3, 8), 'Nearest earlier done set');
close(E.lastSetE1rm(day, 4), e(210, 3, 8), 'An unticked set is skipped');
const best = E.bestSetToday(day);
close(best.e1, Math.max(e(200, 5, 8), e(210, 3, 8), e(205, 5, 9)), 'Highest done set');
const ranked = [[1, e(200, 5, 8)], [2, e(210, 3, 8)], [4, e(205, 5, 9)]].reduce((a, b) => (b[1] >= a[1] ? b : a));
assert.equal(best.set, ranked[0], 'Working-set number, warm-ups not counted');
const tie = {ref: {}, sets: [set(200, 5, 8), set(200, 5, 8)]};
assert.equal(E.bestSetToday(tie).set, 2, 'A tie goes to the later set');
assert.equal(E.bestSetToday({ref: {}, sets: [set(200, 5, 8, {done: false})]}), null);

// The TS holds the e1RM: a done TS set first, else the saved TS, never a higher set.
const savedTs = {found: true, e1rm_lb: 250};
const withTs = {ref: {ts: savedTs, tmPct: 0.9}, sets: [set(240, 1, 10)]};
assert.equal(E.anchorE1rm(withTs), 250, 'A heavier set today does not outrank the saved TS');
assert.deepEqual({...E.currentE1rm(withTs)}, {value: 250, best: null});
const markedTs = {ref: {ts: savedTs, tmPct: 0.9}, sets: [set(150, 5, 7, {ts: true}), set(240, 1, 10)]};
close(E.anchorE1rm(markedTs), e(150, 5, 7), 'A TS set ticked today replaces the saved TS, even lower');
assert.equal(E.anchorE1rm({ref: {ts: savedTs}, sets: [set(150, 5, 7, {ts: true, done: false})]}), 250, 'An unticked TS set waits');
assert.equal(E.anchorE1rm({ref: {ts: savedTs}, sets: [set(150, 5, 7, {ts: true, type: 'warmup'})]}), 250, 'A warm-up cannot be the TS');
assert.equal(E.anchorE1rm({ref: {ts: {found: false, e1rm_lb: 250}}, sets: []}), null);

// A stale TS waits for confirmation: no anchor, no best-set fallback, no TM.
stale = new Set([withTs]);
assert.equal(E.anchorE1rm(withTs), null);
assert.equal(E.currentE1rm(withTs), null, 'Unconfirmed stale TS: no e1RM at all');
assert.equal(E.tmValue(withTs), null, 'Unconfirmed stale TS: no TM');
stale = new Set();

// No TS: today's best set, then last session's history.
const noTs = {ref: {ts: null, tmPct: 0.9}, sets: [set(200, 5, 8)]};
history.set(noTs, {found: true, e1rm_lb: 260, workout_start_time: '2026-12-01'});
assert.equal(E.currentE1rm(noTs).best.set, 1, "Today's best set before history");
noTs.sets[0].done = false;
assert.deepEqual({...E.currentE1rm(noTs)}, {value: 260, best: null}, 'Until a set is done, last session');
close(E.tmValue(noTs), 260 * 0.9, 'No TS: TM from last session');
history.delete(noTs);
assert.equal(E.currentE1rm(noTs), null);
assert.equal(E.tmValue(noTs), null);

// TM is the saved TS x TM %, never today's sets.
close(E.tmValue(withTs), 250 * 0.9, 'TM from the saved TS');
close(E.tmValue(markedTs), 250 * 0.9, 'A TS set ticked today does not change the TM until it is saved');

// A chosen e1RM source uses only its history: no TS, no best set.
const sourced = {ref: {ts: savedTs, tmPct: 0.95}, weightSettings: {e1rm_source: {title: 'Squat'}}, sets: [set(240, 1, 10)]};
assert.equal(E.anchorE1rm(sourced), null);
assert.equal(E.currentE1rm(sourced), null, 'No source history yet: nothing');
history.set(sourced, {found: true, e1rm_lb: 300});
assert.deepEqual({...E.currentE1rm(sourced)}, {value: 300, best: null});
close(E.tmValue(sourced), 300 * 0.95, 'Source TM from the source history');
sourced.sets[0].ts = true;
close(E.anchorE1rm(sourced), e(240, 1, 10), 'A TS set ticked today still anchors');

// Nothing changes what it was given.
const before = JSON.stringify(markedTs);
E.setE1rm(markedTs.sets[0]); E.bestSetToday(markedTs); E.currentE1rm(markedTs); E.tmValue(markedTs);
assert.equal(JSON.stringify(markedTs), before);
console.log('e1RM and TM maths checks passed.');
