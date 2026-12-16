// Dashboard data helpers run from their own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/dashboard-data.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const D = vm.runInContext('DashboardData', ctx);

// The dashboard loads it before its own script, keeps its old names and has no second copy.
assert.match(html, /<script src="\/static\/dashboard-data\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('dashboard-data.js') < html.indexOf('// ═══ Theme'));
for (const name of ['_stateClass', '_safePatternStatus', '_safeJointAdvisory', '_weekdayLabel', '_dateLabel', '_trendSlice',
  '_trendRollingAvg', '_vfDateRange']) assert.ok(!html.includes(`function ${name}(`), 'no second copy: ' + name);
assert.match(html, /vfDateRange: _vfDateRange \} = DashboardData;/);
assert.ok(Object.isFrozen(D));

// Readiness card state class: the five levels, anything else is "no data".
assert.equal(D.stateClass('Large_Increase'), 'today-state-large_increase');
assert.equal(D.stateClass('continue'), 'today-state-continue');
assert.equal(D.stateClass('insufficient_data'), 'today-state-nodata');
assert.equal(D.stateClass(null), 'today-state-nodata');

// Safe defaults: every pattern present, joint advisory filled in and numbers made numbers.
assert.deepEqual(JSON.parse(JSON.stringify(D.safePatternStatus(null))), { knee: {}, hip: {}, push: {}, pull: {}, arms: {} });
assert.equal(D.safePatternStatus({ pattern_status: { hip: { load_dots: 3 } } }).hip.load_dots, 3);
const none = D.safeJointAdvisory(undefined);
assert.deepEqual(JSON.parse(JSON.stringify(none.upper)), { score: 0, level: 'none', label: null, affected_patterns: [] });
const ja = D.safeJointAdvisory({ joint_advisory: { upper: { score: '2', level: 'watch', label: 'Elbow', affected_patterns: ['push'] },
  lower: { affected_patterns: 'knee' } } });
assert.equal(ja.upper.score, 2);
assert.equal(ja.upper.label, 'Elbow');
assert.deepEqual([...ja.upper.affected_patterns], ['push']);
assert.equal(ja.lower.level, 'none');
assert.deepEqual([...ja.lower.affected_patterns], [], 'A non-list becomes an empty list');

// Date labels read the ISO day as a local day.
assert.equal(D.dateLabel('2026-12-15'), new Date(2026, 11, 15).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }));
assert.equal(D.weekdayLabel('2026-12-15'), new Date(2026, 11, 15).toLocaleDateString(undefined, { weekday: 'short' }));

// Trend slice keeps the last 30 days; rolling average over the window, rounded to 3 places.
const days = Array.from({ length: 45 }, (_, i) => i);
assert.deepEqual([...D.trendSlice(days, 30)], days.slice(15));
assert.deepEqual([...D.trendSlice([1, 2], 30)], [1, 2]);
assert.deepEqual([...D.trendSlice(null, 30)], []);
assert.deepEqual([...D.trendRollingAvg([3, 6, 9, 12], 3)], [3, 4.5, 6, 9]);
assert.deepEqual([...D.trendRollingAvg([1, 2, 2], 3)], [1, 1.5, 1.667]);
assert.equal(D.trendRollingAvg('x', 3), 'x');
const same = [1, 2];
assert.equal(D.trendRollingAvg(same, 0), same, 'A zero window returns the list untouched');

// Vol-Fatigue range: custom passes through; N weeks ends today (local) and starts 7N days earlier.
assert.deepEqual({ ...D.vfDateRange('custom', '2026-01-01', '2026-02-01') }, { start: '2026-01-01', end: '2026-02-01' });
const now = new Date(2026, 11, 15, 23, 30);
assert.deepEqual({ ...D.vfDateRange(4, null, null, now) }, { start: '2026-11-17', end: '2026-12-15' });
assert.deepEqual({ ...D.vfDateRange(12, null, null, new Date(2026, 2, 1, 0, 5)) }, { start: '2025-12-07', end: '2026-03-01' });
assert.ok(now.getHours() === 23, 'The time passed in is not changed');
const d = new Date(), today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
assert.equal(D.vfDateRange(4).end, today, 'Without a time it uses now (the page\'s own call)');
console.log('dashboard data: ok');
