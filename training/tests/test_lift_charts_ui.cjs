// Per-lift RPE charts on the log page (#188): which chart plans a movement, and what a save records.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const context = vm.createContext({ rpeTable: new Map([['8|5', 0.83], ['5|12', 0.6]]) });
vm.runInContext(html.slice(html.indexOf('  function pctFor('), html.indexOf('  // Weights are kept in kg')), context);

const bench = { lift: 'bench', ready: true, chosen: false, in_use: 'shared', map: new Map([['8|5', 0.86]]) };
vm.runInContext('liftCharts = ' + JSON.stringify({ lifts: {}, groups: { benchId: 'bench' } }) + ';', context);
context.bench = bench;
vm.runInContext('liftCharts.lifts.bench = bench;', context);

// Not switched: the shared chart, even though the lift's chart is ready.
assert.equal(context.chartOf('benchId'), null);
assert.equal(context.pctFor(8, 5, 'benchId'), 0.83);

// Switched: the lift's own line, with the shared chart past the efforts its sets reach.
bench.in_use = 'lift';
assert.equal(context.chartOf('benchId'), 'bench');
assert.equal(context.pctFor(8, 5, 'benchId'), 0.86);
assert.equal(context.pctFor(5, 12, 'benchId'), 0.6);

// Every other movement keeps the shared chart.
assert.equal(context.chartOf('curlId'), null);
assert.equal(context.pctFor(8, 5, 'curlId'), 0.83);
assert.equal(context.pctFor(8, 5, undefined), 0.83);

// A save names the lift chart that planned an exercise and leaves the field out for the shared chart.
const payload = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/save-payload.js'), 'utf8') + ';globalThis.SavePayload=SavePayload;', payload);
const set = () => ({ type: 'normal', kg: '100', reps: '5', rpe: '8', done: true });
const draft = { title: 'Test', startedAt: new Date().toISOString(), exercises: [
  { template_id: 'benchId', title: 'Bench', notes: '', sets: [set()] },
  { template_id: 'curlId', title: 'Curl', notes: '', sets: [set()] }] };
const seen = [];
const entry = payload.SavePayload.build(draft, { unit: 'kg', now: () => new Date(), evidence: () => null,
  pct: (rpe, reps, ex) => { seen.push(ex.template_id); return 0.8; },
  chartOf: (ex) => (ex.template_id === 'benchId' ? 'bench' : null) });
assert.equal(entry.exercises[0].rpe_chart, 'bench');
assert.equal('rpe_chart' in entry.exercises[1], false);
// Callers that don't pass chartOf keep the old payload exactly.
const legacy = payload.SavePayload.build(draft, { unit: 'kg', now: () => new Date(), evidence: () => null, pct: () => 0.8 });
assert.equal(legacy.exercises.some((ex) => 'rpe_chart' in ex), false);

// The e1RM maths hands the exercise to the lookup, so a set's e1RM uses its lift's chart.
const maths = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/e1rm-math.js'), 'utf8') + ';globalThis.E1rmMath=E1rmMath;', maths);
const asked = [];
const m = maths.E1rmMath.create({ pct: (rpe, reps, ex) => { asked.push(ex && ex.template_id); return ex && ex.template_id === 'benchId' ? 0.86 : 0.83; },
  lbOfKg: (kg) => kg * 2.20462, num: Number, staleTsPending: () => false, historyReference: () => null });
const benchEx = { template_id: 'benchId', ref: {}, sets: [{ type: 'normal', kg: '100', reps: '5', rpe: '8', done: true }] };
assert.ok(Math.abs(m.bestSetToday(benchEx).e1 - 220.462 / 0.86) < 1e-9);
assert.deepEqual([...new Set(asked)], ['benchId']);

// The RPE Charts page offers the switch only for main lifts and sends the choice to the right place.
const page = fs.readFileSync(path.join(__dirname, '../rpe_charts.html'), 'utf8');
assert.match(page, /"\/rpe-chart-choices\/" \+ lift/);
// The card says, before any switch, how far the lift's chart sits from the shared one (gaps in points at RPE 8).
const verdictSrc = page.slice(page.indexOf('  function verdict(gaps)'), page.indexOf('  function compareTable('));
const verdict = new Function(verdictSrc + '; return verdict;')();
const gaps = (diffs) => [1, 3, 5, 8, 10].map((reps, i) => ({ reps, diff: diffs[i] }));
assert.equal(verdict(gaps([0.7, 0.2, -0.5, -1.4, -2.0])), 'Right now it matches the shared chart up to 5 reps and is 1–2 points lighter at 8–10 reps.');
assert.equal(verdict(gaps([2.1, 2.9, 3.7, 4.8, 5.6])), 'Right now it is 2–6 points heavier than the shared chart, and the gap grows with reps.');
assert.equal(verdict(gaps([0.3, -0.4, 0.9, 0.1, null])), 'Right now it matches the shared chart, within 1 point at every rep count.');
assert.equal(verdict(gaps([1.5, -2.2, 0.1, 0.2, 0.3])), 'Right now it differs from the shared chart by up to 2 points, heavier at some rep counts and lighter at others.');
assert.equal(verdict(gaps([null, null, null, null, null])), '');
// Where the line bends (#189), or what it still needs.
const bendSrc = page.slice(page.indexOf('  function bendText('), page.indexOf('  function renderChoice('));
const bendText = new Function(bendSrc + '; return bendText;')();
assert.equal(bendText({ knot: 4, low: 0.04, high: 0.025 }, null), 'Bends at 4 reps to failure (4 @10, 3 @9, 2 @8): 4.0 points per rep up to there, 2.5 after.');
assert.equal(bendText(null, { knot: 4, min_sets: 5, min_workouts: 2, low_sets: 3, low_workouts: 3, high_sets: 75, high_workouts: 22 }),
  'One straight line for now. A bend at 4 reps to failure needs 5 sets from 2 workouts on each side (now 3 sets from 3 at or below it, 75 from 22 beyond).');
// Tested maxes: one card per main lift, sent to the tested-max routes, with undo instead of a confirm.
assert.match(page, /if \(liftInfo\[current\]\) view\.append\(renderTested\(current, data\)\)/);
assert.match(page, /api\("\/tested-maxes\/" \+ m\.id, \{ method: "DELETE" \}\)/);
assert.doesNotMatch(page, /confirm\(/);
// The grid compares your sets with the chart in use: the lift's own once switched.
assert.match(page, /info && info\.in_use === "lift" \? ownChart\(info\) : null/);
assert.match(page, /if \(liftInfo\[current\]\) view\.append\(renderChoice\(liftInfo\[current\]\)\)/);

console.log('lift chart UI checks passed');
