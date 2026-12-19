// Dashboard: text from the server or a date box is shown as text, never read as page markup (#326).
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const html = fs.readFileSync('static/index.html', 'utf8');
const grab = (start, end) => { const a = html.indexOf(start), b = html.indexOf(end, a); assert.ok(a >= 0 && b > a, 'missing ' + start); return html.slice(a, b); };

// Check-in status line.
const el = { innerHTML: '' };
const ctx = { document: { getElementById: id => (assert.equal(id, 'checkin-status'), el) } };
vm.createContext(ctx);
// setStatus lives in static/checkin.js (#315 step 7); escHtml stays in the page.
const checkin = fs.readFileSync('static/checkin.js', 'utf8');
const setStatusCode = checkin.slice(checkin.indexOf('function setStatus(type, msg)'), checkin.indexOf('\n}\n', checkin.indexOf('function setStatus(type, msg)')));
assert.ok(setStatusCode.startsWith('function setStatus(type, msg)'));
vm.runInContext(grab('function escHtml(s)', '\n}\n') + '\n}\n' + setStatusCode + '\n}\n', ctx);
ctx.setStatus('error', 'Error: <img src=x onerror=alert(1)> & "quoted"');
assert.equal(el.innerHTML, '<div class="alert alert-error">Error: &lt;img src=x onerror=alert(1)&gt; &amp; &quot;quoted&quot;</div>');
ctx.setStatus('success', '✓ Added entry for 2026-12-18 — Intensity Load: 4 | Volume Load: 5');
assert.equal(el.innerHTML, '<div class="alert alert-success">✓ Added entry for 2026-12-18 — Intensity Load: 4 | Volume Load: 5</div>', 'ordinary messages look the same');

// Volume · Fatigue custom date boxes.
// The Volume · Fatigue card lives in static/dashboard-cards.js (#315 step 6).
const cards = fs.readFileSync('static/dashboard-cards.js', 'utf8');
const card = cards.slice(cards.indexOf('async function renderDashboardVFCard()'), cards.indexOf('const { start, end }'));
assert.ok(card.startsWith('async function renderDashboardVFCard()'));
assert.match(card, /id="dashboard-vf-start-date" value="\$\{escHtml\(_dashboardVfCustomStart \|\| ''\)\}"/);
assert.match(card, /id="dashboard-vf-end-date" value="\$\{escHtml\(_dashboardVfCustomEnd \|\| ''\)\}"/);

console.log('Dashboard escaping: check-in status and Volume · Fatigue dates shown as text passed.');
