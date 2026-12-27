// Program setup grid rules (#316): local only, no browser, network or Hevy writes.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'program-setup.js'), 'utf8');
const context = vm.createContext({});
vm.runInContext(source, context);
const P = context.ProgramSetup;
const plain = value => JSON.parse(JSON.stringify(value));

// Every style starts fresh: its own rows, no lifts, nothing ticked.
for (const [key, style] of Object.entries(P.STYLES)) {
  const setup = P.fresh(key);
  assert.deepEqual(plain(setup.rows), plain(style.rows), key);
  assert.equal(setup.lifts.length, 0);
  assert.equal(setup.loop.length, style.loop);
  assert.equal(P.hasWork(setup), false, key + ' starts empty');
}
assert.equal(P.fresh('block').loop.length, 6);

const squat = {exercise_template_id: 'sq', title: 'Squat (Barbell)'}, bench = {exercise_template_id: 'bp', title: 'Bench Press'};
const setup = P.fresh('conjugate');
setup.lifts.push(squat, bench);
assert.equal(P.hasWork(setup), true, 'chosen lifts would be lost by a switch');
P.setDays(setup, 1, 'ME', 'sq', [3, 1]);
P.setDays(setup, 1, 'DE', 'bp', [2]);
P.setDays(setup, 2, 'RE', 'sq', [4]);
assert.deepEqual(plain(setup.loop[0].ME), {sq: [1, 3]});
P.setDays(setup, 2, 'RE', 'sq', []);
assert.deepEqual(plain(setup.loop[1].RE), {}, 'Not done clears the box');

// Up next reads by day, naming the row when there is more than one.
assert.deepEqual(plain(P.lineupByDay(setup, 1)), {1: ['Squat (Barbell) ME'], 2: ['Bench Press DE'], 3: ['Squat (Barbell) ME'], 4: []});
const linear = P.fresh('linear');
linear.lifts.push(squat);
P.setDays(linear, 1, 'Lifts', 'sq', [1, 3]);
assert.deepEqual(plain(P.lineupByDay(linear, 1)), {1: ['Squat (Barbell)'], 2: [], 3: ['Squat (Barbell)']});

// The loop follows the microcycle number; the anchor's cycle counts from the anchor, a new cycle from 1.
const six = {loop: new Array(6).fill({}), anchor: {cycle: 1, micro: 6, grid: 2}};
assert.deepEqual([6, 7, 10, 11, 5].map(m => P.gridFor(six, 1, m)), [2, 3, 6, 1, 1]);
assert.deepEqual([1, 2, 7].map(m => P.gridFor(six, 2, m)), [1, 2, 1]);
assert.equal(P.gridFor({loop: [{}, {}, {}], anchor: null}, 1, 7), 1);
// Before answering, the suggestion keeps the saved answer's count, or follows the microcycle number.
assert.equal(P.suggestedGrid({loop: new Array(6).fill({})}, six, {cycle: 1, micro: 8}), 4);
assert.equal(P.suggestedGrid({loop: new Array(6).fill({})}, null, {cycle: 1, micro: 6}), 6);

// Fewer days drops the letters past the new last day.
P.setDays(setup, 1, 'RE', 'bp', [4]);
P.setDayCount(setup, 3);
assert.deepEqual(plain(setup.loop[0].RE), {}, 'day 4 is gone with a 3-day microcycle');
assert.deepEqual(plain(setup.loop[0].ME), {sq: [1, 3]});

// Block: tapping a phase moves every ticked lift of that microcycle into it, days kept.
const block = P.fresh('block');
block.lifts.push(squat, bench);
P.setDays(block, 4, 'Volume', 'sq', [1]);
P.setDays(block, 4, 'Peak', 'bp', [2]);
P.moveAllInto(block, 4, 'Strength');
assert.deepEqual(plain(block.loop[3]), {Volume: {}, Strength: {sq: [1], bp: [2]}, Peak: {}});

// Custom rows rename everywhere; names stay different and short.
const custom = P.fresh('custom');
custom.lifts.push(squat);
P.setDays(custom, 1, 'Main work', 'sq', [1]);
assert.equal(P.renameRow(custom, 'Main work', '  Heavy   singles '), true);
assert.deepEqual(plain(custom.rows), ['Heavy singles']);
assert.deepEqual(plain(custom.loop[0]), {'Heavy singles': {sq: [1]}});
assert.equal(P.addRow(custom), true);
assert.equal(P.renameRow(custom, 'Row 2', 'heavy SINGLES'), false, 'names must differ');
assert.equal(P.renameRow(custom, 'Row 2', 'x'.repeat(25)), false, 'names are short');
while (P.addRow(custom));
assert.equal(custom.rows.length, 5);

// Removing a lift clears its boxes; removing a microcycle keeps the answer inside the loop.
P.removeLift(setup, 'sq');
assert.deepEqual(plain(setup.loop[0].ME), {});
const looped = P.fresh('conjugate');
looped.anchor = {cycle: 1, micro: 3, grid: 3};
assert.equal(P.removeMicro(looped), true);
assert.equal(looped.anchor.grid, 2);
while (P.removeMicro(looped));
assert.equal(looped.loop.length, 1);
while (P.addMicro(looped));
assert.equal(looped.loop.length, 24);

// Boxes: a day's movements for one kind of work. Adding reuses a movement already in the setup, and a movement
// no box uses any more leaves the setup.
{
  const c = P.fresh('conjugate');
  const ssb = {exercise_template_id: 'ssb', title: 'SSB Box Squat'}, dl = {exercise_template_id: 'dl', title: 'Deadlift'};
  assert.equal(P.addToCell(c, 1, 'ME', 1, ssb), '');
  assert.equal(P.addToCell(c, 1, 'DE', 3, squat), '');
  assert.equal(P.addToCell(c, 1, 'DE', 3, dl), '');
  assert.equal(P.addToCell(c, 1, 'ME', 3, ssb), '');
  assert.deepEqual(plain(c.loop[0].ME), {ssb: [1, 3]});
  assert.deepEqual(plain(P.cellLifts(c, 1, 'DE', 3).map(l => l.title)), ['Deadlift', 'Squat (Barbell)'].sort().reverse().sort((a, b) => c.lifts.findIndex(l => l.title === a) - c.lifts.findIndex(l => l.title === b)));
  assert.equal(c.lifts.length, 3);
  P.removeFromCell(c, 1, 'ME', 3, 'ssb');
  assert.deepEqual(plain(c.loop[0].ME), {ssb: [1]}, 'only that day comes out');
  P.removeFromCell(c, 1, 'ME', 1, 'ssb');
  assert.equal(c.lifts.some(l => l.exercise_template_id === 'ssb'), false, 'unused movements leave the setup');

  // Duplicate copies a microcycle right after it; swapping in the copy changes that box only.
  P.addToCell(c, 1, 'ME', 1, ssb);
  c.anchor = {cycle: 1, micro: 4, grid: 3};
  assert.equal(P.duplicateMicro(c, 1), true);
  assert.equal(c.loop.length, 4);
  assert.deepEqual(plain(c.loop[1]), plain(c.loop[0]));
  assert.equal(c.anchor.grid, 4, 'the answer keeps pointing at the same microcycle');
  c.loop[1].ME.ssb.push(9);
  assert.deepEqual(plain(c.loop[0].ME.ssb), [1], 'the copy is its own');
  c.loop[1].ME.ssb.pop();
  const deficit = {exercise_template_id: 'ddl', title: 'Deficit Deadlift'};
  assert.equal(P.swapInCell(c, 2, 'ME', 1, 'ssb', deficit), '');
  assert.deepEqual(plain(c.loop[0].ME), {ssb: [1]}, 'micro 1 keeps its movement');
  assert.deepEqual(plain(c.loop[1].ME), {ddl: [1]});
  assert.deepEqual(plain(c.loop[1].DE), plain(c.loop[0].DE), 'the rest of the copy is unchanged');

  // Remove takes out one microcycle; the answer stays on the same one, and its unused movements leave.
  assert.equal(P.removeMicroAt(c, 2), true);
  assert.equal(c.loop.length, 3);
  assert.equal(c.anchor.grid, 3);
  assert.equal(c.lifts.some(l => l.exercise_template_id === 'ddl'), false);
  while (P.duplicateMicro(c, 1));
  assert.equal(c.loop.length, 24);
  assert.equal(P.removeMicroAt(c, 30), false);

  // Limits: up to 40 movements in the setup, up to 10 in one microcycle; a refused change changes nothing.
  const many = P.fresh('linear');
  for (let i = 0; i < 10; i++) assert.equal(P.addToCell(many, 1, 'Lifts', 1, {exercise_template_id: 'm' + i, title: 'M' + i}), '');
  const before = JSON.stringify(many);
  assert.equal(P.addToCell(many, 1, 'Lifts', 2, {exercise_template_id: 'm10', title: 'M10'}), 'Up to 10 movements in one microcycle.');
  assert.equal(P.swapInCell(many, 1, 'Lifts', 1, 'm0', {exercise_template_id: 'm10', title: 'M10'}), '');
  assert.equal(P.addToCell(many, 1, 'Lifts', 2, {exercise_template_id: 'm11', title: 'M11'}), 'Up to 10 movements in one microcycle.');
  assert.notEqual(JSON.stringify(many), before);
  const full = P.fresh('linear');
  for (let i = 0; i < 40; i++) { if (i % 10 === 0 && i) P.addMicro(full); P.addToCell(full, Math.floor(i / 10) + 1, 'Lifts', 1, {exercise_template_id: 'f' + i, title: 'F' + i}); }
  assert.equal(full.lifts.length, 40);
  P.addMicro(full);
  const snap = JSON.stringify(full);
  assert.equal(P.addToCell(full, 5, 'Lifts', 1, {exercise_template_id: 'f40', title: 'F40'}), 'Up to 40 movements in a program setup.');
  assert.equal(JSON.stringify(full), snap);
}
// A starter's Choose movement is filled in everywhere from any one box.
{
  const made = P.fromStarter('conjugate', 'westside-4', []);
  assert.equal(P.swapInCell(made, 1, 'RE', 2, 'choose:pu', {exercise_template_id: 'h-pu', title: 'Pull Up'}), '');
  assert.deepEqual(plain(made.loop.map(m => m.RE)), [{'h-pu': [2, 4]}, {'h-pu': [2, 4]}]);
}

// Save is held until something is set, and mid-program until the athlete says where they are.
const ready = P.fresh('linear');
assert.equal(P.problem(ready, null), 'Add at least one movement.');
ready.lifts.push(squat);
assert.equal(P.problem(ready, null), 'Add a movement to at least one day.');
P.setDays(ready, 1, 'Lifts', 'sq', [1]);
assert.equal(P.problem(ready, null), '');
assert.equal(P.problem(ready, {cycle: 1, micro: 6}), 'Answer where you are now.');
assert.deepEqual(Object.keys(P.body(ready)), ['style', 'day_count', 'lifts', 'rows', 'loop', 'anchor']);

// The saved card collapses to one line.
const saved = Object.assign(P.fresh('conjugate'), {lifts: [squat, bench]});
saved.loop.push({ME: {}, DE: {}, RE: {}}, {ME: {}, DE: {}, RE: {}}, {ME: {}, DE: {}, RE: {}});
assert.equal(P.summary(saved, {next: {cycle: 1, micro: 7, grid: 1}}),
  'Conjugate · 6-microcycle loop · 4 days · 2 movements · next: micro 7 follows loop microcycle 1');
assert.equal(P.summary(Object.assign(P.fresh('linear'), {lifts: [squat]}), {next: {cycle: 1, micro: 2, grid: 1}}),
  'Linear · 1 microcycle, repeated · 3 days · 1 movement');

// Starters: every style has at least one, each fits the limits, and lifts match the library by name.
const library = [{id: 'h-sq', title: 'Squat (Barbell)'}, {id: 'h-bp', title: 'Bench Press (Barbell)'},
  {id: 'h-dl', title: 'Deadlift (Barbell)'}, {id: 'h-ohp', title: 'Overhead Press (Barbell)'}, {id: 'h-pu', title: 'Pull Up'}];
for (const [style, starters] of Object.entries(P.STARTERS)) {
  assert.ok(starters.length >= 1, style + ' has a starter');
  for (const starter of starters) {
    const made = P.fromStarter(style, starter.key, library);
    assert.equal(made.style, style);
    assert.equal(made.starter, starter.key);
    assert.ok(made.day_count >= 2 && made.day_count <= 7);
    assert.ok(made.rows.length <= 5 && made.loop.length <= 24 && made.lifts.length <= 10, starter.key);
    const ids = new Set(made.lifts.map(l => l.exercise_template_id)), allowed = Array.from({length: made.day_count}, (_, i) => i + 1);
    for (const micro of made.loop) {
      assert.deepEqual(Object.keys(micro), plain(made.rows), starter.key + ' rows');
      for (const cells of Object.values(micro)) for (const [id, days] of Object.entries(cells)) {
        assert.ok(ids.has(id), starter.key + ' grid names a column');
        assert.ok(days.length && days.every(d => Number.isInteger(d) && allowed.includes(d)), starter.key + ' days fit');
      }
    }
    assert.ok(made.loop.some(m => Object.values(m).some(c => Object.keys(c).length)), starter.key + ' has ticks');
  }
}
const novice = P.fromStarter('linear', 'novice-ab', library);
assert.deepEqual(plain(novice.lifts.map(l => l.title)), ['Squat (Barbell)', 'Bench Press (Barbell)', 'Deadlift (Barbell)', 'Overhead Press (Barbell)', 'Power Clean']);
assert.equal(novice.lifts[4].choose, true, 'not in the library: choose it');
assert.equal(novice.loop.length, 2);
assert.deepEqual(plain(novice.loop[0].Lifts['h-sq']), [1, 2, 3]);
assert.equal(P.problem(novice, null), 'Choose a movement for every dashed box.');
// Choosing the missing movement moves its boxes to it; a movement already in the grid is refused.
assert.equal(P.replaceLift(novice, 'choose:pc', {exercise_template_id: 'h-sq', title: 'Squat (Barbell)'}), false);
assert.equal(P.replaceLift(novice, 'choose:pc', {exercise_template_id: 'h-pc', title: 'Hang Power Clean'}), true);
assert.deepEqual(plain(novice.loop[1].Lifts['h-pc']), [1, 3]);
assert.equal('choose:pc' in novice.loop[1].Lifts, false);
assert.equal(P.problem(novice, null), '');
assert.deepEqual(plain(P.body(novice).lifts[4]), {exercise_template_id: 'h-pc', title: 'Hang Power Clean'}, 'no extra fields are saved');
assert.equal('starter' in P.body(novice), false);
assert.equal(P.fromStarter('linear', 'nope', library), null);
// Starters are programs people run: no lift twice on one day, and Westside's lower days each have one main lift.
for (const [style, list] of Object.entries(P.STARTERS)) for (const starter of list) {
  const made = P.fromStarter(style, starter.key, []);
  made.loop.forEach((micro, i) => {
    const seen = new Set();
    for (const cells of Object.values(micro)) for (const [id, days] of Object.entries(cells)) for (const day of days) {
      assert.ok(!seen.has(id + '@' + day), starter.key + ' micro ' + (i + 1) + ' has a lift twice on day ' + day);
      seen.add(id + '@' + day);
    }
  });
}
{
  const made = P.fromStarter('conjugate', 'westside-4', []);
  const lower = new Set(['choose:sq', 'choose:dl']);
  made.loop.forEach((micro, i) => {
    for (const day of [1, 3]) {
      const onDay = Object.values(micro).flatMap(cells => Object.entries(cells).filter(([id, days]) => lower.has(id) && days.includes(day)));
      assert.equal(onDay.length, 1, 'Westside micro ' + (i + 1) + ' day ' + day + ' has one of squat or deadlift');
    }
  });
}
const westside = P.fromStarter('conjugate', 'westside-4', []);
assert.ok(westside.lifts.every(l => l.choose), 'an unreadable library leaves every column to choose');

// The Microcycles page gives the setup its exercise library, ranked like the search window, with no popups:
// the setup never opens the search window, and its script has no confirm, prompt or alert boxes.
const page = fs.readFileSync(path.join(__dirname, '..', 'mesocycles.html'), 'utf8');
assert.match(page, /<section id="program-setup"/);
assert.match(page, /ProgramSetup\.mount\(\$\('program-setup'\),\{api,message,library:programMovements,find:\(lib,query\)=>sortedExerciseMatches\(lib\.catalog,lib\.recent,query\)/);
assert.doesNotMatch(page, /openProgramPicker|mode==='program'/);
assert.doesNotMatch(source, /\b(confirm|prompt|alert)\(|showModal|pickMovement/);
// Each microcycle reads a line per day, a column per kind of work, the movements in the boxes, each box with its
// own +; each microcycle has Duplicate and Remove in its header, and no lift-name column or day toggles remain.
assert.match(source, /colgroup\.append\(el\('col', 'ps-col-day'\)\)/);
assert.match(source, /for \(const day of dayNumbers\(d\.day_count\)\) \{\r?\n\s+const tr = el\('tr'\), name = el\('th', 'ps-day', 'Day ' \+ day\)/);
assert.match(source, /btn\('\+', \(\) => openSearch\(addKey/);
assert.match(source, /btn\('Duplicate', \(\) => edit\(\(\) => duplicateMicro\(d, grid\)\)/);
assert.doesNotMatch(source, /ps-col-lift|ps-add-row|ps-liftname|'ps-d'|− Last microcycle/);
// A new setup assumes no programming style: the athlete picks one first.
assert.match(source, /draft = \{style: null, lifts: \[\], loop: \[\]\}/);
assert.doesNotMatch(source, /fresh\('(linear|dup|block|conjugate|custom)'\)/);
assert.doesNotMatch(page, /one week of workouts/);
// Describe your program (#323): the AI's names are matched to the library by title, the rest left to choose.
{
  const result = {style: 'conjugate', day_count: 4, rows: ['ME', 'DE', 'RE'], trimmed: false, loop: [
    {ME: {'squat, safety bar, box': [1], 'Floor Press': [2]}, DE: {'Box Squat': [3]}, RE: {'Pull Up': [2, 4]}},
    {ME: {'Deficit Deadlift': [1]}, DE: {'Box Squat': [3]}, RE: {'pull up': [2], 'Pull Up': [4]}}]};
  const catalog = [{id: 'h-ssb', title: 'Squat, Safety Bar, Box'}, {id: 'h-pu', title: 'Pull Up'}, {id: 'h-fp', title: 'Floor Press'}];
  const made = P.fromDraft(result, catalog);
  assert.equal(made.style, 'conjugate');
  assert.deepEqual(plain(made.lifts.map(l => [l.exercise_template_id, l.title, !!l.choose])),
    [['h-ssb', 'Squat, Safety Bar, Box', false], ['h-fp', 'Floor Press', false], ['choose:box squat', 'Box Squat', true],
     ['h-pu', 'Pull Up', false], ['choose:deficit deadlift', 'Deficit Deadlift', true]]);
  assert.deepEqual(plain(made.loop[1].RE), {'h-pu': [2, 4]}, 'two spellings of one movement merge');
  assert.equal(P.problem(made, null), 'Choose a movement for every dashed box.');
  assert.equal(P.swapInCell(made, 2, 'ME', 1, 'choose:deficit deadlift', {exercise_template_id: 'h-ddl', title: 'Deadlift (Deficit)'}), '');
  assert.equal(P.swapInCell(made, 1, 'DE', 3, 'choose:box squat', {exercise_template_id: 'h-bs', title: 'Box Squat (Barbell)'}), '');
  assert.deepEqual(plain(made.loop.map(m => m.DE)), [{'h-bs': [3]}, {'h-bs': [3]}], 'choosing fills it in everywhere');
  assert.equal(P.problem(made, null), '');
  const empty = P.fromDraft({style: 'linear', day_count: 3, rows: ['Lifts'], loop: []}, []);
  assert.deepEqual(plain(empty.loop), [{Lifts: {}}]);
}
// The page sends the description to the host AI route, which saves nothing; Ctrl+Enter fills in too.
assert.match(page, /fetch\('\/api\/ai\/program-setup\/draft',\{method:'POST'/);
assert.match(page, /draft:programDraft\}\);/);
assert.match(source, /if \(deps\.draft\) box\.append\(renderDescribe\(\)\)/);
assert.match(source, /undoable\('describe', 'Filled in from your description\.', \(\) => \{ draft = Object\.assign\(fromDraft\(result, catalog\), \{starter: 'described'\}\)/);

// The movement search has no list (#334): the best match fills in grey after the typed text, the arrows step
// through the others, and nothing drops below the box.
assert.deepEqual(plain(P.typeahead('squ', 'Squat, Low Bar w/ Belt')), {typed: 'squ', rest: 'at, Low Bar w/ Belt'});
assert.deepEqual(plain(P.typeahead('low bar', 'Squat, Low Bar w/ Belt')), {typed: 'low bar', rest: ' → Squat, Low Bar w/ Belt'});
assert.deepEqual(plain(P.typeahead('low ', 'Squat, Low Bar w/ Belt')), {typed: 'low ', rest: '→ Squat, Low Bar w/ Belt'});
assert.deepEqual(plain(P.typeahead('', 'Bench Press')), {typed: '', rest: 'Bench Press'}, 'Down before typing shows a setup movement');
assert.deepEqual(plain(P.typeahead('zzz', undefined)), {typed: 'zzz', rest: ''});
assert.doesNotMatch(source, /ps-results?\b|ps-result-note/, 'no match list under the box');
assert.match(source, /if \(e\.key === 'ArrowDown'\) \{ e\.preventDefault\(\); step\(1\); \}/);
assert.match(source, /if \(e\.key === 'Enter'\) \{ e\.preventDefault\(\); if \(hits\[at\]\) pick\(hits\[at\]\); \}/);
const css = fs.readFileSync(path.join(__dirname, '..', 'static', 'program-setup.css'), 'utf8');
assert.doesNotMatch(css, /\.ps-results?\b/, 'no list styles left');
assert.match(css, /\.ps-search \{position:relative;[^}]*height:26px;[^}]*overflow:hidden\}/, 'the search box stays one line');

console.log('Program setup styles, starters, grid editing, loop position, Block phases, Custom rows, save checks, summary, page wiring, type-ahead search and no popups passed.');
