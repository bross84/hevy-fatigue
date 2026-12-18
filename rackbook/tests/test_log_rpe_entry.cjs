const inlineScriptMatches = require('./helpers/html-scripts.cjs');
// Run with: node tests/test_log_rpe_entry.cjs (no packages or Hevy connection).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '..', 'log.html'), 'utf8');
for (const match of inlineScriptMatches(html)) {
  new vm.Script(match[1]);
}

function element(tag, cls, text) {
  return {
    tag, className: cls, textContent: text, value: '', attrs: {}, events: {}, children: [],
    classList: { toggle() {} },
    append(...children) { this.children.push(...children); },
    setAttribute(k, v) { this.attrs[k] = v; },
    removeAttribute(k) { delete this.attrs[k]; },
    setCustomValidity(message) { this.error = message; },
    checkValidity() { return !this.error; },
    reportValidity() { return this.checkValidity(); },
    focus() { this.focused = true; },
    blur() { this.blurred = true; this.events.blur(); },
    addEventListener(name, callback) { this.events[name] = callback; },
  };
}

let picked, pickedCurrent;
const context = vm.createContext({chartOf:()=>null,liftOf:()=>null,trainingUrl:path=>path.startsWith("/training/")?path:"/training"+path,
  unit: 'kg', sorenessPatterns: null,
  el: element,
  RPES: [4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10],
  pickRpe(current, callback) { pickedCurrent = current; picked = callback; },
});
const start = html.indexOf('  function rpeControl(');
const end = html.indexOf('  // A bottom sheet', start);
vm.runInContext(html.slice(start, end), context);
const changes = [];
const control = context.rpeControl('7', v => changes.push(v));
const [input, picker] = control.children;
function type(value) { input.value = value; input.events.input(); }
function key(key) { input.events.keydown({ key, preventDefault() {} }); }

assert.equal(input.value, '7');
assert.equal(picker.children[0].textContent, '7');
assert.equal(picker.attrs['aria-label'], 'RPE 7. Change RPE');
assert.equal(picker.children[1].attrs['aria-hidden'], 'true');
assert.match(picker.children[1].innerHTML, /<svg/);
type('8'); type('8.'); type('8.5');
assert.equal(input.value, '8.5');
assert.equal(changes.at(-1), '8.5');
key('Enter'); assert.equal(input.blurred, true);
type('9,5'); input.events.blur();
assert.equal(input.value, '9.5');
assert.equal(changes.at(-1), '9.5');

for (const value of ['11', '3.5', '7.2', '7abc', '1e1', '-', '.']) {
  const previous = changes.length;
  type(value);
  assert.equal(control.reportValidity(), false, value);
  assert.equal(input.attrs['aria-invalid'], 'true');
  assert.equal(changes.length, previous, 'Invalid RPE must not update the set');
}
key('Escape');
assert.equal(input.value, '9.5');
assert.equal(control.reportValidity(), true);
type(''); assert.equal(changes.at(-1), '');
type('4'); assert.equal(changes.at(-1), '4');
type('10'); assert.equal(changes.at(-1), '10');

type('11'); picker.events.click();
assert.equal(pickedCurrent, '10');
picked('6.5');
assert.equal(input.value, '6.5');
assert.equal(changes.at(-1), '6.5');
assert.equal(control.reportValidity(), true);
assert.equal(picker.focused, true);
picker.events.click(); picked('');
assert.equal(input.value, '');
assert.equal(changes.at(-1), '');
assert.equal(picker.children[0].textContent, '');
assert.equal(picker.attrs['aria-label'], 'Choose RPE');

// The save path must reject an invalid visible edit rather than save its older value.
const row = { done: true, type: 'normal', kg: '100', reps: '3', rpe: '8', arpe: '7.5' };
context.draft = { title: 'Test', startedAt: '2026-10-17T12:00:00Z', exercises: [
  { title: 'Bench', template_id: 'bench', notes: '', sets: [row] },
] };
context.document = { querySelector() { return input.attrs['aria-invalid'] ? input : null; } };
const buildStart = html.indexOf('  function buildEntry()');
const buildEnd = html.indexOf('  const saveDialog =', buildStart);
vm.runInContext(require('node:fs').readFileSync(require('node:path').join(__dirname,'../static/save-payload.js'),'utf8'),context);
vm.runInContext(html.slice(buildStart, buildEnd), context);
type('7.2');
assert.throws(() => context.buildEntry(), /Correct the highlighted RPE/);
type('7.5');
const entry = context.buildEntry();
assert.equal(entry.exercises[0].sets[0].rpe, 7.5);
assert.equal(entry.exercises[0].sets[0].target_rpe, 8);
assert.equal(entry.exercises[0].sets[0].weight_kg, 100);
// One-tap reps/RPE box (#258). On a touch layout the RPE button hands its tap to the reps field instead of
// opening the RPE sheet; on desktop (wide screen and fine pointer) it still opens the picker.
{
  const taps = [], changes = [];
  const rep = context.rpeControl('', v => changes.push(v), 'RPEact');
  const [, button] = rep.children;
  pickedCurrent = undefined;
  let touch = false;
  rep.tapField = () => { if (!touch) return false; taps.push('field'); return true; };
  rep.touchLabel = v => touch ? 'Reps and RPE performed. ' + (v ? 'RPE ' + v : 'RPE not set') : null;
  rep.relabel();
  assert.equal(button.attrs['aria-label'], 'Choose RPEact');
  button.events.click();
  assert.equal(pickedCurrent, '', 'Desktop keeps the RPE picker');
  pickedCurrent = undefined;
  touch = true; rep.relabel();
  assert.equal(button.attrs['aria-label'], 'Reps and RPE performed. RPE not set');
  button.events.click();
  assert.deepEqual(taps, ['field']);
  assert.equal(pickedCurrent, undefined, 'Touch taps must not open the RPE sheet');
  rep.choose('7');   // the number pad's RPE row
  assert.deepEqual(changes, ['7']);
  assert.equal(button.attrs['aria-label'], 'Reps and RPE performed. RPE 7');
  assert.equal(button.children[0].textContent, '7');
  rep.choose('');
  assert.equal(button.attrs['aria-label'], 'Reps and RPE performed. RPE not set');
  touch = false; rep.relabel();
  assert.equal(button.attrs['aria-label'], 'Choose RPEact');
}

// The set row's tapField focuses the reps field and opens the pad once; the pad's outside-tap guards count the
// RPE part as the field. Both follow the desktop media query.
{
  let desktop = false;
  const calls = [];
  const reps = { inputMode: 'numeric', focus(o) { calls.push(['focus', o.preventScroll]); this.focused = true; } };
  const pad = vm.createContext({
    matchMedia: query => { assert.match(query, /min-width: 601px.*hover: hover.*pointer: fine/); return { matches: desktop }; },
    document: { get activeElement() { return reps.focused ? reps : null; } },
    padInput: null, reps, openNumberPad(input) { calls.push(['open', input === reps]); pad.padInput = input; },
  });
  vm.runInContext(html.slice(html.indexOf('  // Touch layouts are anything but'), html.indexOf('  function prepareKeypadInput(')), pad);
  const body = html.slice(html.indexOf('actualRpe.tapField = () => {'), html.indexOf('actualRpe.touchLabel'));
  vm.runInContext('var actualRpe = {};' + body.trim(), pad);
  assert.equal(pad.actualRpe.tapField(), true);
  assert.equal(reps.inputMode, 'none');
  assert.deepEqual(calls, [['focus', true], ['open', true]]);
  calls.length = 0;
  assert.equal(pad.actualRpe.tapField(), true);   // already open: no second focus or open
  assert.deepEqual(calls, []);
  desktop = true;
  assert.equal(pad.actualRpe.tapField(), false);
  const inRepcell = { closest: sel => sel === '.repcell' ? {} : null };
  const onInput = { closest: sel => sel === 'input[data-keypad]' ? {} : null };
  const elsewhere = { closest: () => null };
  assert.equal(pad.isPadFieldTap(inRepcell), false, 'Desktop: the RPE part is its own control');
  assert.equal(pad.isPadFieldTap(onInput), true);
  desktop = false;
  assert.equal(pad.isPadFieldTap(inRepcell), true);
  assert.equal(pad.isPadFieldTap(onInput), true);
  assert.equal(pad.isPadFieldTap(elsewhere), false);
}
assert.match(html, /padOutsideTap = Boolean\(padInput && !numberpad\.contains\(e\.target\) && !isPadFieldTap\(e\.target\)\)/);
assert.match(html, /padFieldTap = isPadFieldTap\(e\.target\)/);
console.log('RPE typing, validation, keyboard, picker and script syntax checks passed.');
