// Session Log text runs from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/session-log-text.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const esc = s => (s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const fmt1 = n => { const v = Number(n); return Number.isFinite(v) ? v.toFixed(1) : '0.0'; };
const T = vm.runInContext('SessionLogText', ctx).create({ escHtml: esc, fmt1 });

// The dashboard loads it before its own script, keeps its old names and has no second copy.
assert.match(html, /<script src="\/static\/session-log-text\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('session-log-text.js') < html.indexOf('// ═══ Theme'));
for (const name of ['_sessionBackupChip', '_sessionScoringChip', '_sessionStatusNote', '_sessionDetailMetric',
  '_sessionDetailExerciseList', '_lb', '_statCell', '_sessionSetList', '_sessionSorenessButton'])
  assert.ok(!html.includes(`function ${name}(`), 'no second copy: ' + name);
assert.match(html, /\} = SessionLogText\.create\(\{ escHtml: s => escHtml\(s\), fmt1: n => _fmt1\(n\) \}\);/);
assert.ok(Object.isFrozen(T));

// Backup chip: Hevy backup state under a session.
assert.match(T.backupChip({ source: 'hevy_deleted' }), />Not in Hevy</);
assert.match(T.backupChip({ backup_state: 'queued' }), />Backing up to Hevy</);
assert.match(T.backupChip({ backup_state: 'sending' }), />Backing up to Hevy</);
assert.match(T.backupChip({ backup_state: 'needs_check' }), /class="session-backup-chip check">Hevy backup needs a check/);
assert.match(T.backupChip({ backup_state: 'rejected' }), /needs a check/);
assert.equal(T.backupChip({ backup_state: 'sent' }), '');

// Scoring chip and status note.
assert.match(T.scoringChip({ scored_by: 'sets', unscored_sets: 3, lifting_sets: 18 }), />3 of 18 sets not scored: no RPE</);
assert.equal(T.scoringChip({ scored_by: 'sets', unscored_sets: 0, lifting_sets: 18 }), '');
// #392: "no RPE" only when that is the reason for every unscored set.
assert.match(T.scoringChip({ scored_by: 'sets', unscored_sets: 3, unscored_no_rpe: 3, lifting_sets: 18 }), />3 of 18 sets not scored: no RPE</);
assert.match(T.scoringChip({ scored_by: 'sets', unscored_sets: 3, unscored_no_rpe: 1, lifting_sets: 18 }), />3 of 18 sets not scored</);
assert.match(T.scoringChip({ scored_by: 'sets', unscored_sets: 2, unscored_no_rpe: 0, lifting_sets: 18 }), />2 of 18 sets not scored</);
assert.match(T.scoringChip({ scored_by: 'not_counted' }), /add a session RPE under Edit/);
assert.equal(T.statusNote({ scored_by: 'srpe_minutes' }), 'Counted as session RPE × minutes.');
assert.equal(T.statusNote({ scored_by: 'before_change', verification_status: 'pending', needs_manual_duration: true }), 'Not counted: add its minutes under Edit.');
assert.equal(T.statusNote({ scored_by: 'before_change', verification_status: 'pending' }), 'Not counted: save its minutes and session RPE under Edit.');
assert.equal(T.statusNote({ scored_by: 'before_change', verification_status: 'verified' }), '');

// Metric cell and exercise list escape what they show.
assert.match(T.detailMetric('Load <x>', 12), /Load &lt;x&gt;[\s\S]*>12</);
assert.match(T.exerciseList([]), /No exercise rows were imported/);
assert.match(T.exerciseList(null), /No exercise rows were imported/);
const list = T.exerciseList([{ exercise_title: 'Squat & Co', set_count: 3, total_reps: 15, total_volume: 4500, top_weight: 315, avg_rpe: 8, notes: 'belt' },
  { set_count: 1 }]);
assert.match(list, /Squat &amp; Co/);
assert.match(list, /Volume 4,500 lbs/);
assert.match(list, /Top 315\.0 lbs/);
assert.match(list, /Avg RPE 8\.0/);
assert.match(list, /Unknown exercise[\s\S]*Avg RPE -/);
assert.match(list, /session-exercise-notes">belt</);

// Pounds to one decimal, and the stat cell.
assert.equal(T.lb(100 * 2.20462), '220.5');
assert.equal(T.lb(315), '315');
assert.equal(T.statCell('NL', '8'), '<div><div class="stat-label">NL</div><div class="stat-value">8</div></div>');

// Set list from a workout saved in this app: warm-ups marked W, kg shown in lb, bodyweight, warm-up RPE hidden.
const record = { recorded: true, exercises: [{ title: 'Squat', exercise_template_id: 'sq', sets: [
  { set_type: 'warmup', weight_kg: 60, reps: 5, rpe: 5 }, { set_type: 'normal', weight_kg: 100, reps: 3, rpe: 8 },
  { set_type: 'normal', weight_kg: null, reps: 10, rpe: 0 }] }] };
const saved = T.setList({ record, exercises: [{ exercise_id: 'sq', top_e1rm: 361.2, total_volume: 2260, total_reps: 8,
  notes: 'top set', stress: { total: 7.75, peripheral: 4.25, central: 3.5 } }] });
assert.match(saved, /1\. Squat/);
assert.match(saved, /set-no warmup">W<\/span><span>132\.3 × 5<\/span><span class="set-rpe"><span class="unrated">—/);
assert.match(saved, /set-no">1<\/span><span>220\.5 × 3<\/span><span class="set-rpe">8</);
assert.match(saved, /set-no">2<\/span><span>BW × 10<\/span><span class="set-rpe"><span class="unrated">—/);
assert.match(saved, /E1RM<\/div><div class="stat-value">361\.2/);
assert.match(saved, /VOL\.<\/div><div class="stat-value">2,260/);
assert.match(saved, /TS<\/div><div class="stat-value">7\.75/);

// Logged only in Hevy: imported sets numbered per exercise, RIR turned into RPE, missing stats as dashes.
const hevy = T.setList({ exercises: [{ exercise_title: 'Bench', top_e1rm: null, total_volume: null, total_reps: 5 }],
  sets: [{ exercise_title: 'Bench', weight_lbs: 185, reps: 5, rpe: null, rir: 2 }, { exercise_title: 'Other', weight_lbs: 1, reps: 1 }] });
assert.match(hevy, /set-no">1<\/span><span>185 × 5<\/span><span class="set-rpe">8</);
assert.doesNotMatch(hevy, /Other/);
assert.match(hevy, /E1RM<\/div><div class="stat-value">—/);
assert.match(T.setList({ exercises: [] }), /No set rows were imported/);

// Body weight in pull-ups, chin-ups and dips (#392): one line under the title of each such exercise.
const lifts = state => T.setList({ bodyweight: state, exercises: [
  { exercise_title: 'Squat', bodyweight_applies: false },
  { exercise_title: 'Pull Up', bodyweight_applies: true, notes: 'strict' },
  { exercise_title: 'Triceps Dip', bodyweight_applies: true }] });
const bw = (status, days_old, answered) => ({ status, weight_lbs: 171.5, days_old, answered });
const notes = html => html.match(/<div class="session-exercise-notes session-bodyweight-note">[\s\S]*?<\/div>/g) || [];
// The line's words are in its first span; the buttons and the error message follow it.
const text = html => html.match(/<span>([^<]*)<\/span>/)[1];
const buttons = html => (html.match(/<button[^>]*>[^<]*/g) || []).map(b => b.replace(/^[^>]*>/, ''));
for (const [state, line, offered] of [
  [bw('included', 0, false), 'E1RM and volume include body weight (171.5 lb)', []],
  [bw('included', 9, false), 'E1RM and volume include body weight (171.5 lb)', []],
  [bw('included', 4, true), 'E1RM and volume include body weight (171.5 lb, 4 days earlier)', ["Don't use"]],
  [bw('included', 1, true), 'E1RM and volume include body weight (171.5 lb, 1 day earlier)', ["Don't use"]],
  [bw('ask', 4, false), 'Last weigh-in: 171.5 lb, 4 days before this workout. Use it?', ['Yes', 'No']],
  [bw('ask', 1, false), 'Last weigh-in: 171.5 lb, 1 day before this workout. Use it?', ['Yes', 'No']],
  [bw('declined', 4, true), 'Body weight not included', ['Use 171.5 lb']],
]) {
  const out = lifts(state), found = notes(out);
  assert.equal(found.length, 2, line);
  assert.deepEqual([text(found[0]), text(found[1])], [line, line]);
  assert.deepEqual(buttons(found[0]), offered, line);
  assert.deepEqual(buttons(found[1]), [], 'buttons on the first matching exercise only: ' + line);
  assert.ok(out.indexOf('2. Pull Up') < out.indexOf(found[0]) && out.indexOf(found[0]) < out.indexOf('>strict<'), 'between title and notes');
}
assert.match(lifts(bw('ask', 4, false)), /onclick="answerBodyweight\(this, true\)">Yes<[\s\S]*onclick="answerBodyweight\(this, false\)">No</);
assert.match(lifts(bw('included', 4, true)), /onclick="answerBodyweight\(this, false\)">Don't use</);
assert.match(lifts(bw('declined', 4, true)), /onclick="answerBodyweight\(this, true\)">Use 171\.5 lb</);
assert.equal(notes(lifts({ status: 'unavailable', weight_lbs: null, days_old: null, answered: false })).length, 0);
assert.equal(notes(lifts(null)).length, 0);

// Soreness button only for this app's own editable records.
assert.equal(T.sorenessButton({}), '');
assert.equal(T.sorenessButton({ record: { soreness_editable: false } }), '');
assert.match(T.sorenessButton({ record: { soreness_editable: true } }), /onclick="openSessionSoreness\(this\)">Edit soreness</);
console.log('session log text: ok');
