// The workout save is built from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/save-payload.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const plain = v => JSON.parse(JSON.stringify(v));
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const P = vm.runInContext('SavePayload', ctx);

// The page loads it before the logger, keeps no second copy, and still checks the screen first.
assert.match(html, /<script src="\/training\/static\/save-payload\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('save-payload.js') < html.indexOf('  const RPES ='), 'Save building loads before the logger script');
assert.doesNotMatch(html, /function sessionSorenessPayload\(|const SORENESS_PATTERNS = \[|: the weight isn't a number/, 'No second copy in the logger');
const build = html.slice(html.indexOf('  function buildEntry()'), html.indexOf('  const { SORENESS_PATTERNS } = SavePayload'));
assert.ok(build.indexOf('SessionMotivation.ready') < build.indexOf('aria-invalid') && build.indexOf('aria-invalid') < build.indexOf('SavePayload.build('),
  'Motivation, then highlighted RPE boxes, then the build');
assert.doesNotMatch(source, /document|localStorage|fetch|window|SessionCapture|pctFor|frozenSave|client_workout_id/, 'The file reads no page, storage or save state');

// Soreness: answered patterns only, never zero by default.
assert.deepEqual(plain(P.SORENESS_PATTERNS), [['squat', 'Squat'], ['bench_press', 'Press'], ['deadlift', 'Hinge']]);
assert.throws(() => { 'use strict'; P.SORENESS_PATTERNS[0].push('x'); }, {name: 'TypeError'});
assert.equal(P.soreness(null), null);
assert.equal(P.soreness({}), null);
assert.equal(P.soreness({squat: {level: null, pain: false}}), null, 'Cleared is unknown, not zero');
assert.deepEqual(plain(P.soreness({squat: {level: 0, pain: false}, bench_press: {pain: true}, deadlift: {level: 2.5}, elbow: {level: 3}})),
  {squat: {level: 0, pain: false}, bench_press: {level: null, pain: true}});

// The build: ticked sets only, exact values, fields in a fixed order.
const NOW = new Date('2026-12-15T10:00:00.000Z');
const opts = (over = {}) => ({unit: 'kg', pct: (rpe, reps) => ({'7.5|3': 0.86, '9|3': 0.92})[rpe + '|' + reps] ?? null,
  evidence: (s, pct) => ({note: s.review, pct}), now: () => NOW, ...over});
const S = (o) => ({type: 'normal', kg: '100', reps: '3', rpe: '8', done: true, ...o});
const draft = (sets, extra = {}) => ({title: ' Day A ', startedAt: '2026-12-15T09:00:00.000Z', soreness: {squat: {level: 1, pain: false}},
  exercises: [{template_id: 'T1', title: 'Squat', notes: 'n', ref: {}, sets}], ...extra});
const entry = P.build(draft([
  S({type: 'warmup', kg: '60', rpe: ''}), S({arpe: '7.5'}), S({done: false, kg: '120'}), S({kg: '102,5', arpe: undefined, rpe: '9', review: 'easy'}),
  S({ts: true, arpe: '9', reps: '3'}), S({type: 'failure', kg: '', rpe: '', reps: '0'})]), opts());
assert.deepEqual(Object.keys(entry), ['soreness', 'title', 'weight_unit', 'start_time', 'end_time', 'exercises', 'checkin_required']);
assert.deepEqual(plain(entry), {
  soreness: {squat: {level: 1, pain: false}}, title: 'Day A', weight_unit: 'kg', start_time: '2026-12-15T09:00:00.000Z',
  end_time: '2026-12-15T10:00:00.000Z', checkin_required: true,
  exercises: [{exercise_template_id: 'T1', title: 'Squat', notes: 'n', sets: [
    {type: 'warmup', weight_kg: 60, reps: 3, rpe: null, target_rpe: null},
    {type: 'normal', weight_kg: 100, reps: 3, rpe: 7.5, target_rpe: 8},
    {type: 'normal', weight_kg: 102.5, reps: 3, rpe: 9, target_rpe: 9, review: {note: 'easy', pct: 0.92}},
    {type: 'normal', weight_kg: 100, reps: 3, rpe: 9, target_rpe: 8, ts: true},
    {type: 'failure', weight_kg: null, reps: 0, rpe: null, target_rpe: null}]}]});
assert.equal(entry.exercises[0].sets[1].rpe, 7.5, 'A logged RPE is kept exactly, never rounded');
const blank = P.build(draft([S({arpe: '', rpe: '9'})]), opts()).exercises[0].sets[0];
assert.equal(blank.rpe, null, 'A cleared actual RPE saves as no RPE, not the target');
assert.equal(blank.target_rpe, 9);
// Units, blank titles, review without an RPE, and an exercise with nothing ticked.
const two = P.build({...draft([S({review: 'r', rpe: '', arpe: undefined})], {title: '   '}),
  exercises: [{template_id: 'T1', title: 'Squat', notes: '', ref: {weightUnit: 'lb'}, sets: [S({review: 'r', rpe: '', arpe: undefined})]},
    {template_id: 'T2', title: 'Row', notes: '', ref: {}, sets: [S({done: false})]}]}, opts({unit: 'lb'}));
assert.equal(two.title, 'Workout');
assert.equal(two.weight_unit, 'lb');
assert.equal(two.exercises.length, 1, 'An exercise with nothing ticked is left out');
assert.equal(two.exercises[0].weight_unit, 'lb');
assert.deepEqual(plain(two.exercises[0].sets[0].review), {note: 'r', pct: null}, 'No RPE: evidence without a percentage');
// Optional fields appear only when set, after the fixed ones, in a fixed order.
const full = P.build(draft([S({})], {prescription: {id: 1}, advisory_links: [{a: 1}], motivation: 0, sessionRpe: 6, planned_session: {p: 1}}), opts());
assert.deepEqual(Object.keys(full).slice(6), ['prescription', 'advisory_links', 'motivation', 'session_rpe', 'checkin_required', 'planned_session']);
assert.equal(full.motivation, 0, 'Motivation 0 (Eager) is kept');
const none = P.build(draft([S({})], {prescription: null, advisory_links: [], motivation: null, sessionRpe: null, soreness: null}), opts());
assert.deepEqual(Object.keys(none), ['soreness', 'title', 'weight_unit', 'start_time', 'end_time', 'exercises', 'checkin_required']);
assert.equal(none.soreness, null);

// Errors, with the exact words the page shows.
const fails = (sets, message) => assert.throws(() => P.build(draft(sets), opts()), {message});
fails([S({done: false})], 'Tap ✓ on each set you did before saving.');
fails([S({ts: true, done: false})], "Squat: your TS set isn't ticked yet. Tick it if you did it, or tap its TS label to make it a normal set.");
for (const reps of ['', ' ', '2.5', '-1', 'x']) fails([S({reps})], 'Squat (row 1): enter the reps you did.');
for (const kg of ['abc', '-5']) fails([S({kg})], "Squat (row 1): the weight isn't a number.");
for (const bad of [{kg: ''}, {kg: '0'}, {reps: '0'}, {rpe: '', arpe: ''}]) fails([S({ts: true, ...bad})], 'Squat (row 1): the TS set needs a weight, reps and an RPE.');
fails([S({}), S({type: 'warmup', reps: ''})], 'Squat (row 2): enter the reps you did.');

// Nothing changes the draft it was given.
const d = draft([S({review: 'x'}), S({done: false})], {prescription: {id: 1}});
const before = JSON.stringify(d);
P.build(d, opts());
assert.equal(JSON.stringify(d), before);
console.log('Save payload checks passed.');
