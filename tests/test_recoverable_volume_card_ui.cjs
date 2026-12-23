/* Exercise the real Recoverable volume card (static/recoverable-volume.js, #340), not a stub of its output. */
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.own = ''; this.attrs = {}; this.className = ''; this.vars = {}; this.style = {setProperty: (k, v) => { this.vars[k] = v; }}; }
  addEventListener(k, f) { (this.on ??= {})[k] = f; }
  click() { this.on.click(); }
  set textContent(v) { this.own = String(v); this.children = []; }
  get textContent() { return this.own + this.children.map(c => c.textContent).join(' '); }
  append(...nodes) { this.children.push(...nodes); for (const n of nodes) n.parent = this; }
  replaceChildren(...nodes) { this.own = ''; for (const c of this.children) c.parent = null; this.children = []; this.append(...nodes); }
  setAttribute(k, v) { this.attrs[k] = v; }
  get isConnected() { return !!this.live || !!this.parent?.isConnected; }
  contains(n) { return n === this || this.children.some(c => c.contains(n)); }
  focus() { context.document.activeElement = this; }
  all(tag) { return this.children.flatMap(c => [...(c.tag === tag ? [c] : []), ...c.all(tag)]); }
  querySelector(tag) { return this.all(tag)[0] || null; }
}
let respond;
const context = {document: {createElement: tag => new Node(tag)}, fetch: url => { assert.equal(url, '/api/recoverable-volume'); return respond(); },
  setTimeout, structuredClone, Promise, Date, Error, Number, String, Math, Set, Object};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/recoverable-volume.js'), 'utf8') + ';this.RecoverableVolume=RecoverableVolume', context);
const RV = context.RecoverableVolume;

const row = (muscle, status, extra = {}) => ({muscle, status, hard_sets: 6, method: 'rpe_7_plus', signs: [], range: null, ...extra});
const data = (rows, extra = {}) => ({status: 'ok', session_count: 4, break_days: null, rows, ...extra});
const show = (d, training = null) => { const card = new Node('div'); RV.render(card, d, training); return card; };
const bodyRows = card => card.querySelector('ul').all('li');
const named = card => bodyRows(card).map(r => r.attrs['data-muscle']);
const figures = card => card.all('div').filter(n => n.className === 'rv-figure').map(n => n.innerHTML);

// Flagged muscles lead, then the most hard sets; the headline names them and only they carry a status.
let card = show(data([row('Lats', 'recovering_fine', {hard_sets: 4}), row('Chest', 'near_limit'), row('Back', 'recovering_fine', {hard_sets: 9}),
  row('Quads', 'past_limit', {hard_sets: 3}), row('Calves', 'not_enough_data', {hard_sets: 1})]));
assert.deepEqual(named(card), ['Quads', 'Chest', 'Back', 'Lats', 'Calves']);
assert.deepEqual(card.all('p').slice(0, 2).map(p => p.textContent), ['Quads: past your limit', 'Chest: near your limit']);
assert.deepEqual(bodyRows(card).map(r => r.className.trim()), ['rv-row rv-past', 'rv-row rv-near', 'rv-row', 'rv-row', 'rv-row']);
assert.match(bodyRows(card)[0].textContent, /Past your limit/);
assert.match(bodyRows(card)[2].textContent, /✓ Recovering fine/);
assert.match(bodyRows(card)[4].textContent, /Not enough data yet/);
assert.match(card.textContent, /Your last 4 training sessions\./);
assert.match(card.textContent, /provisional rules/);

// The figure lights the same muscles, flagged ones in their own colour; untrained muscles stay plain.
const [front, back] = figures(card);
assert.match(front, /class="rv-muscle rv-past" data-muscle="Quads"/);
assert.match(front, /class="rv-muscle rv-near" data-muscle="Chest"/);
assert.match(back, /data-muscle="Back" style="--heat:55%"/, 'the most-trained muscle is never solid');
assert.ok(!front.includes('data-muscle="Biceps"') && !back.includes('data-muscle="Glutes"'));

// Headline with nothing flagged.
const head = rows => show(data(rows)).querySelector('p').textContent;
assert.equal(head([row('Quads', 'recovering_fine'), row('Lats', 'recovering_fine')]), 'Everything is recovering fine');
assert.equal(head([row('Quads', 'recovering_fine'), row('Lats', 'not_enough_data')]), '1 of 2 muscles recovering fine');
assert.equal(head([row('Quads', 'not_enough_data')]), 'Not enough data yet');

// Bars and the earlier limit range share one scale.
card = show(data([row('Quads', 'recovering_fine', {hard_sets: 7.5, range: {low: 9, high: 12}}), row('Chest', 'recovering_fine', {range: {low: 8, high: 8}}), row('Lats', 'recovering_fine', {hard_sets: 3})]));
const part = (r, cls) => r.all('div').find(n => n.className === cls);
const count = r => r.all('span').find(n => n.className === 'rv-count');
assert.equal(part(bodyRows(card)[0], 'rv-fill').vars.width, '62.5%');
assert.deepEqual(part(bodyRows(card)[0], 'rv-zone').vars, {left: '75.0%', width: '25.0%'});
assert.equal(count(bodyRows(card)[0]).vars.left, '62.0%', 'the number sits past the limit mark');
assert.ok(part(bodyRows(card)[0], 'rv-track rv-limited'), 'a muscle with a limit has a track');
assert.ok(part(bodyRows(card)[2], 'rv-track'), 'one without a limit has none');
assert.match(card.textContent, /A grey track means that muscle has a limit marked\./);
assert.match(bodyRows(card)[0].textContent, /7½.*Went past your limit at 9–12 before/);
assert.match(bodyRows(card)[1].textContent, /Went past your limit at 8 before/);
assert.equal(part(bodyRows(card)[2], 'rv-zone'), undefined);

// The lifts a range was found with follow it: at most three names, shown as text.
const limitLine = range_lifts => bodyRows(show(data([row('Quads', 'recovering_fine', {range: {low: 9, high: 12}, range_lifts})])))[0]
  .all('div').find(n => n.className === 'rv-detail').textContent;
const before = 'Went past your limit at 9–12 before';
assert.equal(limitLine(['Squat']), before + ', with Squat');
assert.equal(limitLine(['Squat', 'Split Squat']), before + ', with Squat and Split Squat');
assert.equal(limitLine(['Squat', 'Split Squat', 'Leg Press']), before + ', with Squat, Split Squat and Leg Press');
assert.equal(limitLine(['A', 'B', 'C', 'D', 'E']), before + ', with A, B, C and 2 more');
assert.equal(limitLine(['<b>Squat</b>']), before + ', with <b>Squat</b>');
assert.equal(limitLine(undefined), before);
assert.ok(!figures(show(data([row('Quads', 'recovering_fine', {range: {low: 9, high: 12}, range_lifts: ['<b>Squat</b>']})]))).join('').includes('<b>'));

// With no limit anywhere the longest bar stops short and the card says there is none.
card = show(data([row('Chest', 'recovering_fine', {hard_sets: 15.5}), row('Quads', 'recovering_fine', {hard_sets: 10})]));
assert.equal(part(bodyRows(card)[0], 'rv-fill').vars.width, '100.0%');
assert.equal(count(bodyRows(card)[0]).vars.left, '62.0%');
assert.ok(bodyRows(card).every(r => !part(r, 'rv-track rv-limited')));
assert.match(card.textContent, /No limit has been found yet\./);

// No hard sets at all never divides by zero.
card = show(data([row('Quads', 'recovering_fine', {hard_sets: 0})]));
assert.equal(part(bodyRows(card)[0], 'rv-fill').vars.width, '0.0%');

// Reasons sit under the bar, one line per session, repeated signs once.
card = show(data([row('Quads', 'past_limit', {signs: [
  {date: '2026-12-17', signs: [{kind: 'tired'}]},
  {date: '2026-12-19', signs: [{kind: 'soreness'}, {kind: 'soreness'}, {kind: 'joint_above_usual', region: 'lower'}, {kind: 'e1rm_drop', title: '<b>Squat</b>', drop_pct: 3.42}]}]})]));
const lines = bodyRows(card)[0].all('div').filter(n => n.className === 'rv-detail').map(n => n.textContent);
assert.equal(lines.length, 2);
assert.match(lines[0], /high tiredness or poor recovery$/);
assert.match(lines[1], /: high soreness, lower joints above your usual, estimated max down 3\.4% on <b>Squat<\/b>$/);
assert.ok(!figures(card).join('').includes('<b>'), 'exercise names are text, never markup');

// Fallback count, half a set, break and fatigue context.
card = show(data([row('Lats', 'recovering_fine', {method: 'all_sets_rpe_missing', hard_sets: 0.5})], {break_days: 5}),
  {today: {recommendation_v2: {data_sufficient: true, smoothed_score: 14.24}}});
assert.match(bodyRows(card)[0].textContent, /½ all sets \(RPEs missing\)/);
assert.match(card.textContent, /5 days off since then/);
assert.match(card.textContent, /Whole-body fatigue today is 14\.2 \/ 20 \(lower is fresher\), shown for context only\./);

// Nothing to show.
assert.match(show(null).textContent, /unavailable right now/);
assert.match(show(data([], {status: 'no_microcycle', session_count: null})).textContent, /Set up a microcycle/);
assert.match(show(data([])).textContent, /No recent training/);

(async () => {
  // A failed read says so; a failed readiness read does not take the card down.
  const box = new Node('div');
  respond = async () => ({ok: false});
  await RV.load(box, async () => null);
  assert.match(box.textContent, /unavailable right now/);
  respond = async () => ({ok: true, json: async () => data([row('Quads', 'recovering_fine')])});
  await RV.load(box, async () => { throw Error('no readiness'); });
  assert.equal(bodyRows(box).length, 1);
  // Refreshing on focus keeps the help open.
  box.querySelector('details').open = true;
  await RV.load(box, async () => null);
  assert.equal(box.querySelector('details').open, true);

  // ── Starting limits (#361), with the real panel ──
  const plain = show(data([row('Quads', 'recovering_fine')])).textContent;
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/starting-limits.js'), 'utf8') + ';this.StartingLimits=StartingLimits', context);
  assert.equal(show(data([row('Quads', 'recovering_fine')])).textContent, plain, 'no starting key: the card is unchanged');
  assert.ok(!plain.includes('head start'));
  const offered = d => show(d).textContent.includes('Give it a head start');
  const learned = {range: {low: 9, high: 12}}, both = {low: 14, high: 16, source: 'entered'}, one = {low: 16, high: 16, source: 'answers'};
  assert.ok(offered(data([row('Quads', 'recovering_fine')], {starting: null})));
  assert.ok(offered(data([row('Quads', 'recovering_fine', learned), row('Lats', 'recovering_fine')], {starting: null})));
  assert.ok(!offered(data([row('Quads', 'recovering_fine', learned)], {starting: null})), 'nothing left to give a start to');
  assert.ok(offered(data([], {starting: null})) && offered(data([], {status: 'no_microcycle', starting: null})));

  const entered = {source: 'entered', days_per_week: 4, answers: null, saved_at: 'a', limits: {Quads: {low: 14, high: 16}, Lats: {low: 20.5, high: 20.5}}};
  card = show(data([row('Quads', 'recovering_fine', {starting_limit: both}), row('Chest', 'recovering_fine', {starting_limit: one}),
    row('Lats', 'recovering_fine', {...learned, starting_limit: both})], {starting: entered}));
  const text = i => bodyRows(card)[i].textContent, zone = i => bodyRows(card)[i].all('div').find(n => n.className.startsWith('rv-zone'));
  assert.match(text(0), /You entered 14–16$/);
  assert.match(text(1), /Starting limit: about 16$/);
  assert.match(text(2), /Went past your limit at 9–12 before$/);
  assert.ok(!text(2).includes('You entered'), 'a learned range replaces the starting limit');
  assert.deepEqual([0, 1, 2].map(i => zone(i).className), ['rv-zone rv-start', 'rv-zone rv-start rv-one', 'rv-zone']);
  assert.deepEqual(zone(0).vars, {left: '87.5%', width: '12.5%'}, 'the starting limit sets the shared scale too');
  assert.ok(bodyRows(card).every(r => r.className.trim() === 'rv-row'), 'and never a status');
  assert.match(card.textContent, /It never marks a muscle as past its limit/);

  // Without bars the weekly numbers are listed.
  for (const extra of [{status: 'no_microcycle'}, {}]) {
    const list = show(data([], {...extra, starting: entered})).textContent;
    assert.match(list, /Quads You entered 14–16 a week/);
    assert.match(list, /Lats You entered 20½ a week/);
  }

  // A refresh while a form is open leaves the form alone; closing it refreshes the card.
  const page = new Node('div');
  page.live = true;
  let loads = 0;
  respond = async () => { loads++; return {ok: true, json: async () => data([row('Quads', 'recovering_fine')], {starting: null})}; };
  await RV.load(page, async () => null);
  const press = name => page.all('button').find(b => b.textContent === name).click();
  press('I know my numbers');
  const input = page.all('input')[0];
  input.value = '14';
  await RV.load(page, async () => null);
  assert.equal(page.all('input')[0], input);
  assert.equal(input.value, '14');
  const before361 = loads;
  press('Cancel');
  await new Promise(r => setTimeout(r));
  assert.equal(loads, before361 + 1);
  assert.equal(page.all('input').length, 0);
  assert.ok(page.textContent.includes('Give it a head start'));
  console.log('Recoverable volume card: figure, headline, bars, reasons, ranges, fallback, empty states passed.');
})();
