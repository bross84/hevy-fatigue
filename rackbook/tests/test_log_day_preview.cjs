// Log page day preview shows the prescription, with workout-only swaps on pending days.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const log = fs.readFileSync(path.join(__dirname, '..', 'log.html'), 'utf8');

const start = log.indexOf('  function repTargetText(reps, max)');
const end = log.indexOf('  async function loadPlannedStart()');
assert.ok(start > 0 && end > start, 'day preview helper is present');
function el(tag, cls, text) {
  return { tag, className: cls, textContent: text, hidden: false, children: [], attrs: {}, events: {}, isConnected: true,
    append(...xs) { this.children.push(...xs); }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(n, fn) { this.events[n] = fn; }, focus() { this.focused = true; } };
}
let picker;
const ctx = vm.createContext({ el, openPicker: (target) => { picker = target; } });
vm.runInContext(log.slice(start, end), ctx);

const [toggle, list] = ctx.dayPreview({ name: 'Day 2 Lower', exercises: [
  { title: 'Squat (Barbell)', notes: '', sets: [
    { reps: 3, rpe: 8, ts: true }, { reps: 5, rpe: 7 }, { reps: 5, rpe: 7 }] },
  { title: 'Romanian Deadlift (Barbell)', notes: 'Pause at the knee', sets: [
    { reps: 8, rpe: 7 }, { reps: 8, rpe: 7 }, { reps: 8, rpe: 7 }] },
  { title: 'Leg Curl', notes: '', sets: [] }] });

assert.equal(toggle.tag, 'button');
assert.equal(toggle.textContent, 'Preview day');
assert.equal(toggle.attrs['aria-expanded'], 'false');
assert.equal(toggle.attrs['aria-controls'], list.id);
assert.equal(list.hidden, true, 'the list starts closed');
toggle.events.click();
assert.equal(list.hidden, false, 'Preview day opens it');
assert.equal(toggle.textContent, 'Hide preview');
assert.equal(toggle.attrs['aria-expanded'], 'true');
toggle.events.click();
assert.equal(list.hidden, true, 'Hide preview closes it');
assert.equal(toggle.textContent, 'Preview day');

assert.equal(list.tag, 'ul');
assert.equal(list.attrs['aria-label'], 'Day 2 Lower preview');
assert.equal(list.children.length, 3, 'one row per movement');
const [squat, rdl, curl] = list.children;
assert.equal(squat.children[0].textContent, 'Squat (Barbell)');
assert.equal(squat.children[1].textContent, '1x3@8 TS, 2x5@7', 'sets use the short form');
assert.equal(squat.children.length, 2, 'no note line without a note');
assert.equal(rdl.children[1].textContent, '3x8@7');
assert.equal(ctx.plannedSetsText([{reps:8,reps_max:10,rpe:8},{reps:8,reps_max:10,rpe:8},{reps:8,rpe:8}]), '2x8–10@8, 1x8@8');
assert.equal(rdl.children[2].textContent, 'Pause at the knee', 'movement notes show');
assert.equal(curl.children[1].textContent, 'No sets yet');
assert.ok(list.children.every((li) => li.children.every((c) => c.tag === 'div')), 'the list itself has nothing to tap or edit');

const pending = { name: 'Pending day', exercises: [
  { exercise_template_id: 'sq', title: 'Squat', notes: 'Use belt', sets: [{ reps: 3, rpe: 8, ts: true }] },
  { exercise_template_id: 'leg', title: 'Leg Curl', sets: [{ reps: 10, rpe: 8 }] },
] };
const swaps = new Map();
const [, pendingList] = ctx.dayPreview(pending, swaps);
const [row] = pendingList.children[0].children;
const [copy, swap] = row.children;
const [title, sets, note, change] = copy.children;
swap.events.click();
assert.deepEqual([...picker.excluded], ['sq', 'leg']);
picker.choose({ id: 'leg', title: 'Leg Curl' });
assert.equal(swaps.size, 0, 'A movement already on the planned day cannot be picked');
picker.choose({ id: 'rdl', title: 'Romanian Deadlift' });
assert.equal(title.textContent, 'Romanian Deadlift');
assert.equal(sets.textContent, '1x3@8 TS');
assert.equal(note.hidden, true);
assert.equal(change.hidden, false);
assert.equal(pending.exercises[0].title, 'Squat', 'The loaded plan object stays unchanged');
change.children[1].events.click();
assert.equal(swaps.size, 0);
assert.equal(title.textContent, 'Squat');
assert.equal(note.hidden, false);
assert.equal(change.hidden, true);
assert.equal(swap.focused, true);

assert.ok(log.includes('workoutDetails.append(...dayPreview(selected, swaps));'),
  'the preview shows under the Workout day picker, above Load selected workout');
assert.ok(log.includes('#plannedStart .day-preview + button {margin-top:8px}'), 'Load keeps its gap below the list');
console.log('Log day preview and workout-only swaps passed');
