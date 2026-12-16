// Exercise and movement-trend text runs from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/exercise-text.js'), 'utf8');
const trends = fs.readFileSync(path.join(__dirname, '../rackbook/static/exercise-trends.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(trends + ';' + source, ctx);
const esc = s => (s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const summary = vm.runInContext('exerciseTrendSummary', ctx);
const X = vm.runInContext('ExerciseText', ctx).create({ escHtml: esc, trendSummary: (t, m) => summary(t, m) });

// The dashboard loads it after exercise-trends.js and before its own script, keeps its old names, no second copy.
assert.match(html, /<script src="\/static\/exercise-text\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('exercise-trends.js') < html.indexOf('exercise-text.js'));
assert.ok(html.indexOf('exercise-text.js') < html.indexOf('// ═══ Theme'));
for (const name of ['_exmDaysLabel', '_exmPatternPill', '_exmFmtVal', '_exmTrendTag', '_mvtDateLabel', '_mvtMetricLabel',
  '_mvtMetricUnit', '_mvtFormatValue', 'plannedSetsText']) assert.ok(!html.includes(`function ${name}(`), 'no second copy: ' + name);
assert.ok(!html.includes('const _EXM_PATTERN_CHIP = {'));
assert.match(html, /\} = ExerciseText\.create\(\{ escHtml: s => escHtml\(s\), trendSummary: \(t, m\) => exerciseTrendSummary\(t, m\) \}\);/);
assert.ok(Object.isFrozen(X));

// "Last trained": never, today, yesterday, days up to two weeks, then rounded weeks.
assert.equal(X.exmDaysLabel(null), 'never');
assert.equal(X.exmDaysLabel(0), 'Today');
assert.equal(X.exmDaysLabel(1), 'Yesterday');
assert.equal(X.exmDaysLabel(14), '14 days ago');
assert.equal(X.exmDaysLabel(15), '2 weeks ago');
assert.equal(X.exmDaysLabel(60), '9 weeks ago');

// Pattern chip classes, unassigned for anything else, nothing without a pattern.
assert.equal(X.exmPatternPill('Hip'), '<span class="chip chip-posterior">Hip</span>');
assert.equal(X.exmPatternPill('Arms'), '<span class="chip chip-arms">Arms</span>');
assert.equal(X.exmPatternPill('Core'), '<span class="chip chip-unassigned">Core</span>');
assert.equal(X.exmPatternPill(null), '');
assert.equal(X.EXM_PATTERN_CHIP.Conditioning, 'chip-cond');

// Values: dash when missing, one decimal at most.
assert.equal(X.exmFmtVal(null), '—');
assert.equal(X.exmFmtVal(315), (315).toLocaleString(undefined, { maximumFractionDigits: 1 }));
assert.equal(X.exmFmtVal(102.25), (102.25).toLocaleString(undefined, { maximumFractionDigits: 1 }));

// Trend tag uses exercise-trends.js's summary and escapes it; nothing when there is no summary.
assert.equal(X.exmTrendTag(null, 'e1rm'), '');
const trend = { status: 'ok', points: [] };
const expected = summary(trend, 'e1rm');
assert.equal(X.exmTrendTag(trend, 'e1rm'), expected
  ? `<span class="exm-trend-tag" title="${esc(expected.title)}">${esc(expected.text)}</span>` : '');

// Movement-trend chart labels.
assert.equal(X.mvtDateLabel('2026-12-15'), 'Dec 15');
assert.equal(X.mvtDateLabel('bad'), 'bad');
assert.equal(X.mvtDateLabel(null), '', 'A missing date shows blank');
assert.equal(X.mvtMetricLabel('e1rm'), 'e1RM');
assert.equal(X.mvtMetricLabel('top_set'), 'Top Set');
assert.equal(X.mvtMetricLabel('avg_weight'), 'Avg Weight');
assert.equal(X.mvtMetricLabel('anything'), 'Volume');
assert.equal(X.mvtMetricUnit('volume'), 'lbs-volume');
assert.equal(X.mvtMetricUnit('e1rm'), 'lbs');
assert.equal(X.mvtFormatValue(null), 'n/a');
assert.equal(X.mvtFormatValue('x'), 'n/a');
assert.equal(X.mvtFormatValue(225), '225.0');

// Planned sets: like sets grouped, ranges, mixed RPEs, TS kept separate.
assert.equal(X.plannedSetsText([{ reps: 8, reps_max: 10, rpe: 8 }, { reps: 8, reps_max: 10, rpe: 8 }, { reps: 8, rpe: 8 }]), '2x8–10@8, 1x8@8');
assert.equal(X.plannedSetsText([{ reps: 3, rpe: 8, ts: true }, { reps: 5, rpe: 7 }, { reps: 5, rpe: 7.5 }, { reps: 5 }]), '1x3@8 TS, 3x5@7,7.5,?');
assert.equal(X.plannedSetsText([{ reps: 5 }, { reps: 5 }]), '2x5');
assert.equal(X.plannedSetsText(null), '');
console.log('exercise text: ok');
