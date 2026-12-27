// Warm-up maths runs from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/warmup-math.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const W = vm.runInContext('WarmupMath', ctx);

// The page loads it before the logger and keeps no second copy.
assert.match(html, /<script src="\/training\/static\/warmup-math\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('warmup-math.js') < html.indexOf('  const RPES ='), 'Warm-up maths loads before the logger script');
assert.doesNotMatch(html, /WARMUP_LADDER|function warmupPlan\(/, 'The logger has no second copy of the warm-up plan');

// The standard ladder when there is nothing from last time.
assert.deepEqual(plain(W.LADDER), [[0.40, 8], [0.55, 5], [0.70, 3], [0.85, 1]]);
assert.throws(() => { 'use strict'; W.LADDER.push([0.95, 1]); }, {name: 'TypeError'});
assert.deepEqual(plain(W.plan({ref: {}})), plain(W.LADDER), 'A new movement gets the ladder');
assert.deepEqual(plain(W.plan({ref: {state: {previous: [{type: 'normal', weight_lb: 200, reps: 5}]}}})), plain(W.LADDER), 'No warm-ups last time: ladder');
// Last time's warm-ups, as a share of last time's first working weight, with the same reps.
const previous = [
  {type: 'warmup', weight_lb: 45, reps: 10}, {type: 'warmup', weight_lb: 0, reps: 5}, {type: 'warmup', weight_lb: 100, reps: 0},
  {type: 'warmup', weight_lb: 150, reps: 3}, {type: 'normal', weight_lb: 0, reps: 5}, {type: 'normal', weight_lb: 300, reps: 5}];
assert.deepEqual(plain(W.plan({ref: {state: {previous}}})), [[0.15, 10], [0.5, 3]], 'Empty or zero-weight sets are ignored');

// Rounded to the step, nothing at or above the working weight, no doubles.
assert.deepEqual(plain(W.sets(100, 2.5, W.LADDER)), [
  {type: 'warmup', kg: '40', reps: '8', rpe: '', done: false, manual: true},
  {type: 'warmup', kg: '55', reps: '5', rpe: '', done: false, manual: true},
  {type: 'warmup', kg: '70', reps: '3', rpe: '', done: false, manual: true},
  {type: 'warmup', kg: '85', reps: '1', rpe: '', done: false, manual: true}]);
assert.deepEqual(plain(W.sets(20, 5, W.LADDER)).map(s => s.kg), ['10', '15'], 'Light: rounding doubles and the working weight drop out');
assert.deepEqual(plain(W.sets(2, 2.5, W.LADDER)), [], 'Too light to warm up');
assert.deepEqual(plain(W.sets(100, 2.5, [[1.0, 1], [1.2, 1], [0, 5]])), [], 'Nothing at, above or at zero');
// A pound step lands on whole pounds once shown (kg is stored to six decimals).
const lb = 2.20462262185, lbSets = plain(W.sets(225 / lb, 5 / lb, W.LADDER)).map(s => Math.round(Number(s.kg) * lb));
assert.deepEqual(lbSets, [90, 125, 160, 190]);

// The page's Warm-up button, run against the real file: ticked warm-ups stay, the weights already warmed up
// are skipped, the rest are replaced, and working sets keep their place.
const said = [];
const page = vm.createContext({LB_PER_KG: lb, unit: 'kg',
  say: text => said.push(text), saveDraft() {}, renderWorkout() {}});
vm.runInContext(source, page);
vm.runInContext(html.slice(html.indexOf('  const num = (v) =>'), html.indexOf('  const stepOf =')), page);   // the page's own number and unit readers
vm.runInContext(html.slice(html.indexOf('  const warmupPlan = WarmupMath.plan;'), html.indexOf('  function setExerciseUnit(')), page);
const addWarmups = vm.runInContext('addWarmups', page);
const ex = {title: 'Squat', ref: {weightUnit: 'kg', stepKg: 2.5, stepLb: 5},
  sets: [{type: 'warmup', kg: '20', reps: '10', done: true}, {type: 'warmup', kg: '30', reps: '5', done: false}, {type: 'normal', kg: '100', reps: '5'}]};
addWarmups(ex);
assert.deepEqual(plain(ex.sets.map(s => [s.type, s.kg, s.done ?? null])), [
  ['warmup', '20', true], ['warmup', '40', false], ['warmup', '55', false], ['warmup', '70', false], ['warmup', '85', false], ['normal', '100', null]]);
ex.warmupDoneKg = 55;
addWarmups(ex);
assert.deepEqual(plain(ex.sets.filter(s => !s.done && s.type === 'warmup').map(s => s.kg)), ['70', '85'], 'Only what is left above the warmed-up weight');
ex.warmupDoneKg = 85;
addWarmups(ex);
assert.equal(said.at(-1), 'Warm-ups are done for Squat.');
addWarmups({title: 'Curl', ref: {stepKg: 2.5}, sets: [{type: 'normal', kg: '2', reps: '10'}]});
assert.equal(said.at(-1), 'The first working set is too light to warm up for.');
addWarmups({title: 'Row', ref: {stepKg: 2.5}, sets: [{type: 'normal', kg: '', reps: '10'}]});
assert.match(said.at(-1), /^Give the first working set a weight/);
console.log('Warm-up maths checks passed.');
