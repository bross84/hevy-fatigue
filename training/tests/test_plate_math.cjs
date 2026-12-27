// Plate maths runs from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/plate-math.js'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const PlateMath = vm.runInContext('PlateMath', ctx);
const plain = value => JSON.parse(JSON.stringify(value));
const plan = (kg, barKg, chainKg = 0) => PlateMath.platePlan(kg, {ref: {barKg, chainKg}});

// The page loads it and uses the shared copy instead of its own.
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
assert.match(html, /<script src="\/training\/static\/plate-math\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('plate-math.js') < html.indexOf('  const RPES ='), 'Plate maths loads before the logger script');
assert.doesNotMatch(html, /function platePlan\(/, 'The logger has no second copy of the plate plan');

assert.deepEqual(plain(PlateMath.PLATES_KG), [25, 20, 15, 10, 5, 2.5, 1.25, 0.5, 0.25]);
assert.deepEqual(plain(PlateMath.PLATES_LB), [45, 35, 25, 10, 5, 2.5]);
assert.throws(() => { 'use strict'; PlateMath.PLATES_KG.push(50); }, {name: 'TypeError'}, 'The plate list cannot be changed by the page');

// Barbell, per side, biggest plates first.
assert.deepEqual(plain(plan(57.5, 20)), {below: false, counts: [[15, 1], [2.5, 1], [1.25, 1]], short: 0, noBar: false});
assert.deepEqual(plain(plan(100, 20).counts), [[25, 1], [15, 1]]);
assert.deepEqual(plain(plan(220, 20).counts), [[25, 4]], 'Several of one plate are counted, not listed');
assert.deepEqual(plain(plan(20, 20)), {below: false, counts: [], short: 0, noBar: false}, 'An empty bar is bar only');
assert.deepEqual(plain(plan(15, 20)), {below: true, counts: [], short: 0, noBar: false}, 'Under the bar loads nothing');
// Bars and chains both come off before the plates.
assert.deepEqual(plain(plan(100, 30, 10).counts), [[25, 1], [5, 1]]);
// No bar: weighted pull-ups and strap movements, still per side.
assert.deepEqual(plain(plan(30, 0)), {below: false, counts: [[15, 1]], short: 0, noBar: true});
assert.deepEqual(plain(plan(1.75, 0).counts), [[0.5, 1], [0.25, 1]], 'Small plates load a weighted pull-up');
assert.ok(Math.abs(plan(1.75, 0).short - 0.25) < 1e-9, 'The unloadable remainder is the total weight, not per side');
assert.ok(Math.abs(plan(0.1, 0).short - 0.1) < 1e-9);
assert.deepEqual(plain(plan(21.5, 20).counts), [[0.5, 1], [0.25, 1]], 'A barbell can take 0.5 and 0.25 kg plates');
assert.ok(plan(100.1, 20).short > 0, 'A genuinely unloadable target reports a remainder');
// Rounding noise from typed decimals must not drop a plate.
assert.deepEqual(plain(plan(0.1 + 0.2 + 22.2, 20).counts), [[1.25, 1]]);
assert.equal(plan(22.5, 20).short, 0);
// The plan does not change what it was given.
const ex = {ref: {barKg: 20, chainKg: 0}};
PlateMath.platePlan(60, ex);
assert.deepEqual(ex, {ref: {barKg: 20, chainKg: 0}});
console.log('Plate maths checks passed.');
