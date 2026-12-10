// Run with: node rackbook/tests/test_log_repcell_tap.cjs (no packages or Hevy connection).
// On touch, a tap anywhere in the reps + RPE box opens the number pad on the reps input.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '..', 'log.html'), 'utf8');

const start = html.indexOf('  function bindRepCellTap(');
const end = html.indexOf('  const numberpad =', start);
assert.ok(start > 0 && end > start, 'bindRepCellTap not found');

let coarse = true, opened = [];
const context = vm.createContext({
  window: { matchMedia: () => ({ matches: coarse }) },
  padInput: null,
  openNumberPad(input) { opened.push(input); context.padInput = input; },
});
vm.runInContext(html.slice(start, end), context);

const cell = { handler: null, addEventListener(name, fn, capture) { this.handler = fn; this.capture = capture; } };
const reps = { focused: 0, inputMode: 'numeric', focus() { this.focused++; } };
const gauge = {};
context.bindRepCellTap(cell, reps);
assert.equal(cell.capture, true, 'must run before the RPE button handler');

function tap(target, pointerType) {
  const e = { target, pointerType, prevented: false, stopped: false,
    preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; } };
  cell.handler(e);
  return e;
}

// Touch tap on the gauge / "@7": intercepted, reps focused, pad opened, RPE sheet suppressed.
let e = tap(gauge, 'touch');
assert.equal(e.prevented && e.stopped, true);
assert.equal(reps.focused, 1);
assert.equal(reps.inputMode, 'none');
assert.deepEqual(opened, [reps]);

// Pad already on this input: no second open.
tap(gauge, 'touch');
assert.equal(opened.length, 1);

// Tap on the reps input itself keeps its own behavior.
context.padInput = null;
e = tap(reps, 'touch');
assert.equal(e.stopped, false);
assert.equal(opened.length, 1);

// Mouse and fine-pointer layouts keep the RPE input and picker.
e = tap(gauge, 'mouse');
assert.equal(e.stopped, false);
coarse = false;
e = tap(gauge, '');
assert.equal(e.stopped, false);
assert.equal(opened.length, 1);

console.log('Rep cell tap checks passed.');
