// Clock and rest-time text run from their own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/clock-text.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const C = vm.runInContext('ClockText', ctx);

// The page loads it before the logger and keeps no second copy.
assert.match(html, /<script src="\/training\/static\/clock-text\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('clock-text.js') < html.indexOf('  const RPES ='), 'Clock text loads before the logger script');
assert.doesNotMatch(html, /function clockText\(|const mmss = \(|const restLabel = \(|const REST_OPTIONS = \[/, 'No second copy in the logger');
assert.match(html, /const clockText = ClockText\.clock;/);
assert.match(html, /const \{ mmss, restLabel \} = ClockText;/);
assert.match(html, /const \{ REST_OPTIONS \} = ClockText;/);

// Workout clock: m:ss, then h:mm:ss after an hour.
assert.equal(C.clock(0), '0:00');
assert.equal(C.clock(9), '0:09');
assert.equal(C.clock(59), '0:59');
assert.equal(C.clock(60), '1:00');
assert.equal(C.clock(47 * 60 + 12), '47:12');
assert.equal(C.clock(3599), '59:59');
assert.equal(C.clock(3600), '1:00:00', 'The hour rolls over with padded minutes');
assert.equal(C.clock(3600 + 5 * 60 + 9), '1:05:09');
assert.equal(C.clock(10 * 3600 + 59 * 60 + 59), '10:59:59');

// Rest countdown and lengths: minutes are not capped at an hour.
assert.equal(C.mmss(0), '0:00');
assert.equal(C.mmss(5), '0:05');
assert.equal(C.mmss(90), '1:30');
assert.equal(C.mmss(600), '10:00');
assert.equal(C.mmss(3725), '62:05');
assert.equal(C.restLabel(0), 'Off', 'A rest of 0 is Off');
assert.equal(C.restLabel(null), 'Off');
assert.equal(C.restLabel(180), '3:00');
assert.equal(C.restLabel(150), '2:30');

// The rest lengths offered, in order, and the page cannot change them.
assert.deepEqual(JSON.parse(JSON.stringify(C.REST_OPTIONS)), [0, 60, 90, 120, 150, 180, 240, 300]);
assert.deepEqual(JSON.parse(JSON.stringify(C.REST_OPTIONS.map(C.restLabel))), ['Off', '1:00', '1:30', '2:00', '2:30', '3:00', '4:00', '5:00']);
assert.throws(() => { 'use strict'; C.REST_OPTIONS.push(360); }, {name: 'TypeError'});
console.log('Clock and rest-time text checks passed.');
