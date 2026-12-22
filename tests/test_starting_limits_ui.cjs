/* Exercise the real starting-limits panel (static/starting-limits.js, #361): the rules, both forms, saving and Undo. */
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.own = ''; this.attrs = {}; this.className = ''; this.on = {}; }
  set textContent(v) { this.own = String(v); this.children = []; }
  get textContent() { return this.own + this.children.map(c => c.textContent).join(' '); }
  append(...nodes) { for (const n of nodes) n.parent = this; this.children.push(...nodes); }
  replaceChildren(...nodes) { for (const c of this.children) c.parent = null; this.own = ''; this.children = []; this.append(...nodes); }
  remove() { this.parent.children = this.parent.children.filter(c => c !== this); }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(k, f) { this.on[k] = f; }
  click() { this.on.click(); }
  focus() { focused = this; }
  scrollIntoView() { scrolled++; }
  get isConnected() { return !!this.live || !!this.parent?.isConnected; }
  match(s) { return s[0] === '.' ? this.className.split(' ').includes(s.slice(1)) : this.tag === s; }
  querySelectorAll(s) { return this.children.flatMap(c => [...(c.match(s) ? [c] : []), ...c.querySelectorAll(s)]); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
}
const MUSCLES = ['Quads', 'Glutes', 'Hamstrings', 'Chest', 'Lats', 'Back', 'Shoulders', 'Biceps', 'Triceps', 'Calves'];
const LOW = {Quads: 14, Glutes: 24, Hamstrings: 8, Chest: 16, Lats: 20, Back: 20, Shoulders: 24, Biceps: 20, Triceps: 16, Calves: 16};
const MID = {Quads: 16, Glutes: 27, Hamstrings: 11, Chest: 20, Lats: 23, Back: 23, Shoulders: 27, Biceps: 23, Triceps: 18, Calves: 20};
const source = fs.readFileSync(path.join(__dirname, '../static/starting-limits.js'), 'utf8') + ';this.StartingLimits=StartingLimits';
const wait = () => new Promise(r => setTimeout(r));
let focused, scrolled, calls, server, context;

/* A fresh page with a small server: `stored` is what is saved, `sets` the logged counts. */
function start(stored = null, sets = {lower: null, upper: null}) {
  focused = null; scrolled = 0; calls = [];
  server = {stored, sets, fail: null, stamp: 0};
  context = {document: {createElement: tag => new Node(tag)}, setTimeout, structuredClone, fetch: async (url, options = {}) => {
    assert.equal(url, '/api/starting-limits');
    const method = options.method || 'GET', body = options.body && JSON.parse(options.body);
    calls.push([method, body]);
    if (server.fail === 'offline') throw new TypeError('Failed to fetch');
    if (server.fail) return {ok: false, json: async () => ({detail: server.fail})};
    if (method === 'GET') return {ok: true, json: async () => ({saved: server.stored, recent: {days_per_week: null, sets: server.sets}})};
    server.stored = method === 'DELETE' ? null : {days_per_week: null, limits: {}, answers: null, ...body, saved_at: 't' + ++server.stamp};
    return {ok: true, json: async () => ({saved: server.stored})};
  }};
  vm.createContext(context);
  vm.runInContext(source, context);
  const page = new Node('div');
  page.live = true;
  page.changes = 0;
  page.refresh = (offer = true) => page.replaceChildren(context.StartingLimits.panel(server.stored, offer, () => { page.changes++; page.refresh(); }));
  page.refresh();
  // The last match, because the Back muscle comes before the Back button.
  page.find = name => page.querySelectorAll('button').findLast(b => b.textContent === name || b.attrs['aria-label'] === name || b.own === name);
  page.tap = async (...names) => { for (const name of names) { assert.ok(page.find(name), 'no button: ' + name + ' in ' + page.textContent); page.find(name).click(); await wait(); } };
  page.title = () => page.querySelector('h3')?.textContent;
  page.nums = () => Object.fromEntries(page.querySelectorAll('li').map(li => [li.querySelector('b').textContent, Number(li.querySelector('output').textContent)]));
  page.type = (label, value) => { const i = page.querySelectorAll('input').find(x => x.attrs['aria-label'] === label); i.value = value; i.on.input(); };
  return page;
}
const saves = () => calls.filter(c => c[0] !== 'GET');

(async () => {
  start();
  const {suggest, why, questions} = context.StartingLimits;
  const all = (answers, recent) => Object.fromEntries(MUSCLES.map(m => [m, suggest(m, answers, recent)]));
  const good = {feel: 'fresh', more: 'never', count: 'some'}, none = {sets: {lower: null, upper: null}};

  // ── The rules, in order ──
  assert.deepEqual(all({lower: good, upper: good}, none), MID);
  assert.deepEqual(all({lower: {...good, more: 'bit'}, upper: {...good, more: 'bit'}}, none), LOW);
  for (const count of ['few', 'unsure']) assert.deepEqual(all({lower: {...good, count}, upper: {...good, count}}, none), LOW);
  for (const count of ['some', 'lot', 'tons']) assert.equal(suggest('Quads', {lower: {...good, count}}, none), 16);
  assert.equal(suggest('Quads', {lower: good, slow: ['Quads']}, none), 14);
  assert.equal(suggest('Glutes', {lower: good, slow: ['Quads']}, none), 27);
  assert.equal(suggest('Quads', {lower: good}, {sets: {lower: 5}}), 14);
  assert.equal(suggest('Quads', {lower: good}, {sets: {lower: 6}}), 16);
  assert.equal(suggest('Quads', {lower: {...good, count: 'few'}}, {sets: {lower: 12}}), 16, 'a logged count beats an old answer');
  // Still beat up wins over everything: three quarters of the low end, rounded.
  const beat = {feel: 'beat', count: 'few'};
  assert.deepEqual(all({lower: beat, upper: beat, slow: MUSCLES}, none),
    {Quads: 11, Glutes: 18, Hamstrings: 6, Chest: 12, Lats: 15, Back: 15, Shoulders: 18, Biceps: 15, Triceps: 12, Calves: 12});
  // One area's answer never moves the other.
  assert.equal(suggest('Chest', {lower: beat, upper: good}, none), 20);
  assert.equal(suggest('Calves', {lower: beat, upper: good}, none), 12);

  assert.match(why('lower', {lower: {...beat, more: 'bit'}}, none), /^Lower body starts lower than usual/);
  assert.match(why('upper', {upper: {...good, count: 'few', more: 'bit'}}, none), /because a bit more was too much before\.$/);
  assert.equal(why('upper', {upper: {...good, count: 'few'}}, none), "Upper body starts at the low end, because you haven't done much of it yet.");
  assert.equal(why('lower', {lower: good}, {sets: {lower: 3}}), "Lower body starts at the low end, because you haven't done much of it yet.");
  assert.equal(why('lower', {lower: {...good, count: 'unsure'}}, none), 'Lower body starts at the low end until the app has counted your sets.');
  assert.match(why('lower', {lower: good}, none), /middle of the usual range/);

  // ── Which questions are asked, decided per area ──
  const fields = (answers, sets) => questions(answers, {sets}).map(q => (q.area || '') + ':' + q.field).join(' ');
  assert.equal(fields({}, {lower: null, upper: null}), 'lower:count lower:feel upper:count upper:feel :slow');
  assert.equal(fields({lower: good}, {lower: 14, upper: null}), 'lower:feel lower:more upper:count upper:feel :slow');
  assert.equal(fields({lower: beat, upper: good}, {lower: 14, upper: 22}), 'lower:feel upper:feel upper:more :slow');
  assert.ok(!JSON.stringify(questions({}, none)).includes('a upper'));
  assert.match(questions({}, {sets: {lower: 1, upper: 2}})[0].title, /about 1 lower body set to RPE 7/);

  // ── The questions, end to end, with one area logged ──
  let page = start(null, {lower: 14, upper: null});
  assert.equal(page.title(), 'Know how much each muscle can handle?');
  await page.tap('Ask me a few questions');
  assert.equal(page.title(), 'You took about 14 lower body sets to RPE 7 or higher last week. How did you respond?');
  assert.equal(focused, page.querySelector('h3'), 'focus moves to the question');
  assert.ok(page.find('Cancel') && !page.find('Back'));
  await page.tap('I bounce right back');
  assert.equal(page.title(), 'Have you ever done more lower body work than that and paid for it?');
  await page.tap('Not that I remember');
  assert.match(page.title(), /how many upper body sets/);
  await page.tap('A lot', 'Still beat up');
  assert.equal(page.title(), 'Which muscles stay sore or tired the longest?', 'beat up skips the third question');
  await page.tap('Quads', 'Chest', 'Chest');
  assert.deepEqual(['Quads', 'Chest'].map(m => page.find(m).attrs['aria-pressed']), ['true', 'false']);
  await page.tap('Next');
  assert.equal(page.title(), "Here's a starting limit for each muscle. Sound right?");
  assert.deepEqual([page.nums().Quads, page.nums().Glutes, page.nums().Chest], [14, 27, 12]);
  assert.match(page.textContent, /No higher than the low end for Quads, because of what stays sore\./);

  // Steps, and both ends.
  await page.tap('I can handle more', 'Quads, one more');
  assert.deepEqual([page.nums().Quads, page.nums().Glutes], [17, 29]);
  await page.tap("That's too much", 'Quads, one less');
  assert.deepEqual([page.nums().Quads, page.nums().Glutes], [14, 27]);
  for (let i = 0; i < 40; i++) await page.tap("That's too much");
  assert.ok(Object.values(page.nums()).every(n => n === 1));
  await page.tap('Quads, one less');
  assert.equal(page.nums().Quads, 1);
  for (let i = 0; i < 40; i++) await page.tap('I can handle more');
  await page.tap('Quads, one more');
  assert.ok(Object.values(page.nums()).every(n => n === 60));

  // Back keeps the adjusted numbers; the same answer again does too; a changed one suggests again.
  await page.tap('Back', 'Next');
  assert.equal(page.nums().Quads, 60);
  await page.tap('Back', 'Back', 'Still beat up', 'Next');
  assert.equal(page.nums().Quads, 60);
  await page.tap('Back', 'Back');
  assert.equal(page.find('Still beat up').attrs['aria-pressed'], 'true');
  await page.tap('A bit sore, but fine', 'Yes, with just a bit more', 'Next');
  assert.deepEqual([page.nums().Quads, page.nums().Chest], [14, 16]);
  await page.tap('Back', 'Quads', 'Next');
  assert.equal(page.nums().Quads, 16);

  // A failed save keeps the screen and its numbers; the next one works.
  await page.tap('Quads, one more');
  server.fail = 'offline';
  await page.tap('Sounds right');
  assert.equal(page.querySelector('.sm-error').textContent, "Couldn't save. Try again.");
  assert.equal(page.nums().Quads, 17);
  await page.tap('Sounds right');
  assert.equal(page.querySelectorAll('.sm-error').length, 1);
  server.fail = null;
  await page.tap('Sounds right');
  const body = saves().at(-1)[1];
  assert.equal(body.source, 'answers');
  assert.deepEqual(body.limits.Quads, {low: 17, high: 17});
  assert.equal(Object.keys(body.limits).length, 10);
  assert.deepEqual(body.answers, {lower: {count: null, feel: 'fresh', more: 'never'}, upper: {count: 'lot', feel: 'ok', more: 'bit'}, slow: []});
  assert.equal(page.changes, 1);
  assert.match(page.textContent, /^Saved\. Undo Edit$/);

  // Edit goes back to the last screen with the saved numbers.
  await page.tap('Edit');
  assert.equal(page.nums().Quads, 17);
  await page.tap('Back');
  assert.equal(page.title(), 'Which muscles stay sore or tired the longest?');
  for (let i = 0; i < 5; i++) await page.tap('Back');
  await page.tap('Cancel');
  assert.match(page.textContent, /^Saved\. Undo Edit$/);

  // Undo of a first save removes it, and brings the offer back.
  await page.tap('Undo');
  assert.deepEqual(saves().at(-1), ['DELETE', undefined]);
  assert.equal(page.title(), 'Know how much each muscle can handle?');

  // A failed read of the log asks both counting questions.
  page = start(null, {lower: 14, upper: 22});
  server.fail = 'offline';
  await page.tap('Ask me a few questions');
  assert.match(page.title(), /how many lower body sets/);
  await page.tap("I'm not sure", 'I bounce right back', 'Not that I remember');
  assert.match(page.title(), /how many upper body sets/);

  // ── Typed numbers ──
  page = start();
  await page.tap('I know my numbers', 'Save');
  assert.equal(page.querySelector('.sm-error').textContent, 'Fill in at least one muscle first.');
  assert.equal(saves().length, 0);
  page.type('Quads, lowest', '14');
  assert.equal(page.querySelector('.sm-error'), null);
  page.type('Quads, highest', '16');
  page.type('Chest, highest', '20.5');
  await page.tap('5');
  assert.equal(page.find('5').attrs['aria-pressed'], 'true');
  assert.equal(page.find('4').attrs['aria-pressed'], 'false');
  server.fail = 'Quads: use whole or half sets.';
  await page.tap('Save');
  assert.equal(page.querySelector('.sm-error').textContent, 'Quads: use whole or half sets.');
  assert.equal(page.querySelectorAll('input')[0].value, '14', 'nothing typed is lost');
  assert.ok(context.StartingLimits.isOpen());
  server.fail = null;
  page.querySelectorAll('input')[2].validity = {badInput: true};
  await page.tap('Save');
  assert.equal(page.querySelector('.sm-error').textContent, 'Glutes, lowest: type a number.');
  page.querySelectorAll('input')[2].validity = null;
  await page.tap('Save');
  assert.deepEqual(saves().at(-1)[1], {source: 'entered', days_per_week: 5, answers: null,
    limits: {Quads: {low: 14, high: 16}, Chest: {low: 20.5, high: 20.5}}});
  assert.ok(!context.StartingLimits.isOpen());

  // Edit shows what was typed; Undo of a second save puts the first one back.
  await page.tap('Edit');
  assert.deepEqual(page.querySelectorAll('input').slice(0, 2).map(i => i.value), ['14', '16']);
  assert.equal(page.find('5').attrs['aria-pressed'], 'true');
  page.type('Quads, lowest', '10');
  await page.tap('Save', 'Undo');
  assert.equal(saves().at(-1)[0], 'PUT');
  assert.deepEqual(saves().at(-1)[1].limits.Quads, {low: 14, high: 16});
  assert.match(page.textContent, /^Your starting point is set\. Edit$/);

  // A failed Undo says so and can be tried again.
  await page.tap('Edit', 'Save');
  server.fail = 'offline';
  await page.tap('Undo');
  assert.match(page.textContent, /Undo.*Couldn't save/);
  server.fail = null;
  await page.tap('Undo');
  assert.ok(!page.querySelector('.sm-error'));

  // From typed numbers to the questions; Cancel returns to where the form was opened.
  await page.tap('Edit', 'Ask me a few questions instead');
  assert.match(page.title(), /how many lower body sets/);
  await page.tap('Cancel');
  assert.match(page.textContent, /^Your starting point is set\. Edit$/);

  // ── Not now ──
  page = start();
  await page.tap('Not now');
  assert.deepEqual(saves(), [['PUT', {source: 'dismissed'}]]);
  assert.equal(page.textContent, 'Add my limits');
  await page.tap('Add my limits');
  assert.equal(page.title(), 'Know how much each muscle can handle?');
  page.refresh();
  assert.equal(page.title(), 'Know how much each muscle can handle?', 'a refresh keeps the offer that was asked for');

  // Every muscle already has a real range: no offer.
  page = start();
  page.refresh(false);
  assert.equal(page.textContent, '');

  // ── From Settings ──
  await context.StartingLimits.open();
  assert.equal(page.title(), 'Know how much each muscle can handle?');
  assert.equal(scrolled, 1);
  await page.tap('I know my numbers');
  page.type('Quads, lowest', '9');
  await context.StartingLimits.open();
  assert.equal(page.querySelectorAll('input')[0].value, '9', 'a form in progress is left alone');
  page = start({source: 'entered', days_per_week: 3, limits: {Lats: {low: 20, high: 24}}, answers: null, saved_at: 'x'});
  assert.match(page.textContent, /^Your starting point is set\. Edit$/);
  await context.StartingLimits.open();
  assert.equal(page.title(), 'Your maximum hard sets a week');
  assert.equal(page.find('3').attrs['aria-pressed'], 'true');
  console.log('Starting limits: rules, questions, steps, saving, Undo, Not now and Settings passed.');
})().catch(e => { console.error(e); process.exitCode = 1; });
