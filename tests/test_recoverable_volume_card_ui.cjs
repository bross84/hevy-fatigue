/* Exercise the real Recoverable volume card (static/recoverable-volume.js, #340), not a stub of its output. */
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.own = ''; this.attrs = {}; this.className = ''; this.vars = {}; this.style = {setProperty: (k, v) => { this.vars[k] = v; }}; }
  addEventListener() {}
  set textContent(v) { this.own = String(v); this.children = []; }
  get textContent() { return this.own + this.children.map(c => c.textContent).join(' '); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.own = ''; this.children = nodes; }
  setAttribute(k, v) { this.attrs[k] = v; }
  all(tag) { return this.children.flatMap(c => [...(c.tag === tag ? [c] : []), ...c.all(tag)]); }
  querySelector(tag) { return this.all(tag)[0] || null; }
}
let respond;
const context = {document: {createElement: tag => new Node(tag)}, fetch: url => { assert.equal(url, '/api/recoverable-volume'); return respond(); },
  Promise, Date, Error, Number, String, Math, Set, Object};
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
assert.ok(!bodyRows(card)[2].textContent.includes('Recovering fine'), 'the headline says it once');
assert.match(bodyRows(card)[4].textContent, /Not enough data yet/);
assert.match(card.textContent, /Your last 4 training sessions\./);
assert.match(card.textContent, /provisional rules/);

// The figure lights the same muscles, flagged ones in their own colour; untrained muscles stay plain.
const [front, back] = figures(card);
assert.match(front, /class="rv-muscle rv-past" data-muscle="Quads"/);
assert.match(front, /class="rv-muscle rv-near" data-muscle="Chest"/);
assert.match(back, /data-muscle="Back" style="--heat:100%"/);
assert.ok(!front.includes('data-muscle="Biceps"') && !back.includes('data-muscle="Glutes"'));

// Headline with nothing flagged.
const head = rows => show(data(rows)).querySelector('p').textContent;
assert.equal(head([row('Quads', 'recovering_fine'), row('Lats', 'recovering_fine')]), 'Everything is recovering fine');
assert.equal(head([row('Quads', 'recovering_fine'), row('Lats', 'not_enough_data')]), '1 of 2 muscles recovering fine');
assert.equal(head([row('Quads', 'not_enough_data')]), 'Not enough data yet');

// Bars and the earlier limit range share one scale.
card = show(data([row('Quads', 'recovering_fine', {hard_sets: 7.5, range: {low: 9, high: 12}}), row('Chest', 'recovering_fine', {range: {low: 8, high: 8}}), row('Lats', 'recovering_fine', {hard_sets: 3})]));
const part = (r, cls) => r.all('div').find(n => n.className === cls);
assert.equal(part(bodyRows(card)[0], 'rv-fill').vars.width, '62.5%');
assert.deepEqual(part(bodyRows(card)[0], 'rv-zone').vars, {left: '75.0%', width: '25.0%'});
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
  console.log('Recoverable volume card: figure, headline, bars, reasons, ranges, fallback, empty states passed.');
})();
