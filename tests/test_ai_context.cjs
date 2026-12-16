// The AI Coach context text runs from its own file, so these checks load the real file rather than cutting page text.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/ai-context.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const A = vm.runInContext('AiContext', ctx);

// The dashboard loads it before its own script, keeps its old names and has no second copy.
assert.match(html, /<script src="\/static\/ai-context\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('ai-context.js') < html.indexOf('// ═══ Theme'), 'Loads before the dashboard script');
assert.ok(html.indexOf('ai-context.js') < html.indexOf('weekly-review.js'), 'Loads before the weekly review, which uses the escaper');
assert.doesNotMatch(html, /function (_aiFmtText|_aiFmtNum|_aiJointStateLevel|_buildAIContextPreviewFromSnapshot|_aiEscapeHtml)\(/);
assert.match(html, /preview: _buildAIContextPreviewFromSnapshot, escapeHtml: _aiEscapeHtml \} = AiContext;/);
assert.ok(Object.isFrozen(A));

// Formatters: blanks read N/A, numbers keep the asked decimals, words pass through.
assert.equal(A.fmtText(null), 'N/A');
assert.equal(A.fmtText(undefined), 'N/A');
assert.equal(A.fmtText('   '), 'N/A');
assert.equal(A.fmtText(0), '0', 'Zero is a real rating');
assert.equal(A.fmtText(' Squat '), 'Squat');
assert.equal(A.fmtNum(''), 'N/A');
assert.equal(A.fmtNum(null), 'N/A');
assert.equal(A.fmtNum(7), '7.00');
assert.equal(A.fmtNum('1.23456', 4), '1.2346');
assert.equal(A.fmtNum(0), '0.00');
assert.equal(A.fmtNum('high'), 'high');
assert.equal(A.jointStateLevel({ level: 'watch' }), 'watch');
assert.equal(A.jointStateLevel({}), 'N/A');
assert.equal(A.jointStateLevel('none'), 'none');
assert.equal(A.jointStateLevel(null), 'N/A');

// Escaper: HTML characters are made safe and new lines become breaks.
assert.equal(A.escapeHtml(`<b a="1">Tom's & co</b>\nnext`), '&lt;b a=&quot;1&quot;&gt;Tom&#39;s &amp; co&lt;/b&gt;<br>next');
assert.equal(A.escapeHtml(null), '');
assert.equal(A.escapeHtml(0), '', 'Falsy values read as blank, as before');

// Preview with a check-in, joint states and sessions around the 7-day edge (now is 15 Dec, noon).
const now = new Date(2026, 11, 15, 12, 0, 0);
const snap = {
  date: '2026-12-15', checkin_exists: true,
  combined_score: { combined_score: 8.5, subjective_score: 9, objective_score: 6.25 },
  subjective_breakdown: { raw: { tiredness: 2, perceived_recovery: 1, joint_upper: 0, joint_lower: 3,
    soreness: { sore_quad_dom: 1, sore_posterior: 0, sore_upper_push: 2, sore_upper_pull: 1, sore_arms: null } } },
  objective_breakdown: { seven_day_load_volume: 1200, six_month_weekly_avg_load_volume: 1000, ratio: 1.2 },
  training_load: { atl: 55.31, ctl: 50.38, tsb: -4.93 },
  joint_advisory: { raw: { upper: 0, lower: 3 }, state: { upper: { level: 'none' }, lower: { level: 'watch' } } },
  last_10_session_classifications: [
    { workout_date: '2026-12-15', workout_title: 'Upper', srpe: 7 },
    { workout_date: '2026-12-09', workout_title: 'Lower', srpe: null },
    { workout_date: '2026-12-08', workout_title: 'Too old', srpe: 6 },
    { workout_date: 'not a date', workout_title: 'Broken', srpe: 6 },
    { workout_title: 'No date' },
  ],
};
const text = A.preview(snap, now);
assert.equal(text.split('\n')[0], 'You are an S&C assistant helping interpret this athlete snapshot.');
for (const line of ['Date: 2026-12-15', 'Combined Score: 8.50', 'Objective Score: 6.25', 'Tiredness: 2',
  'Sore Upper Push: 2', 'Sore Arms: N/A', 'Joint Lower Raw: 3', 'Upper State: none', 'Lower State: watch',
  'ATL: 55.31', 'TSB: -4.93', 'Volume Ratio: 1.2000', 'Session: 2026-12-15 | Upper | sRPE=7.00',
  'Session: 2026-12-09 | Lower | sRPE=N/A']) assert.ok(text.split('\n').includes(line), line);
assert.doesNotMatch(text, /Too old|Broken|No date/, 'Only dated sessions from the last 7 days (today and six before)');
assert.ok(text.endsWith('Session: 2026-12-09 | Lower | sRPE=N/A'));

// Without a check-in, sessions or a date: the gaps say so and today's date fills in.
const bare = A.preview({}, now).split('\n');
assert.ok(bare.includes('Date: 2026-12-15'));
assert.ok(bare.includes('No check-in recorded for today'));
assert.ok(bare.includes('Combined Score: N/A'));
assert.equal(bare.at(-1), 'No sessions in the last 7 days');
assert.equal(A.preview(null, now).split('\n').at(-1), 'No sessions in the last 7 days');
assert.ok(!bare.some(l => l.startsWith('Tiredness')));

// Called without a time, it uses now (the page's own call).
const d = new Date(), today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
assert.ok(A.preview({}).includes(`Date: ${today}`));
console.log('ai context: ok');
