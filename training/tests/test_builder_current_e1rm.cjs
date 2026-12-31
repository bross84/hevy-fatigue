// Current e1RM beside the e1RM source on the microcycle builder (#244): the number the Log page would start from.
const inlineScriptMatches = require('./helpers/html-scripts.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '..', 'mesocycles.html'), 'utf8');
for (const match of inlineScriptMatches(html)) new vm.Script(match[1]);

function el(tag, cls, text) {
  return {
    tag, cls, textContent: text ?? '', children: [], attrs: {}, isConnected: true,
    append(...items) { this.children.push(...items); },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener() {},
  };
}

const daysAgo = n => new Date(Date.now() - n * 86400000).toISOString();
const short = stamp => new Date(stamp).toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
const flush = () => new Promise(resolve => setTimeout(resolve, 0));
const NO_TS = {found: false};

// One page load: its own request cache and unit.
function page(unit, responses) {
  const calls = [];
  const context = vm.createContext({
    el, unit,
    api(url) {
      calls.push(url);
      const reply = responses[url];
      if (reply === undefined) throw new Error('unexpected ' + url);
      return typeof reply === 'function' ? reply() : Promise.resolve(reply);
    },
  });
  vm.runInContext(html.slice(html.indexOf('const e1rmRequests'), html.indexOf('function planSetEditor(')), context);
  const show = async ex => {
    const row = el('div');
    context.loadCurrentE1rm(ex, row);
    await flush();
    return row.textContent;
  };
  return {context, calls, show};
}

const movement = (id, extra = {}) => ({exercise_template_id: id, title: id, sets: [], ...extra});
const state = (lb, stamp) => ({found: true, e1rm_lb: lb, workout_start_time: stamp});
const ts = (lb, stamp) => ({found: true, e1rm_lb: lb, set_at: stamp});

async function run() {
  const recent = daysAgo(10), old = daysAgo(120);

  // Own history when there is no TS; the plan object is left alone and re-rendering does not refetch.
  let p = page('lb', {'/training-max/sq': NO_TS, '/hevy/exercise-state/sq': state(315.4, recent)});
  const ex = movement('sq', {weight_basis: 'tm'});
  const before = JSON.stringify(ex);
  assert.equal(await p.show(ex), 'Current e1RM: 315 lb · ' + short(recent));
  assert.equal(await p.show(ex), 'Current e1RM: 315 lb · ' + short(recent));
  assert.equal(p.calls.length, 2, 'cached per id');
  assert.equal(JSON.stringify(ex), before, 'nothing written into the plan');

  // The page's unit.
  p = page('kg', {'/training-max/sq': NO_TS, '/hevy/exercise-state/sq': state(315, recent)});
  assert.equal(await p.show(movement('sq')), 'Current e1RM: 143 kg · ' + short(recent));

  // A TS from the last 90 days outranks history.
  p = page('lb', {'/training-max/sq': ts(330, recent)});
  assert.equal(await p.show(movement('sq')), 'Current e1RM: 330 lb · TS · ' + short(recent));
  assert.deepEqual(p.calls, ['/training-max/sq']);

  // A stale or undated TS is not used as the current e1RM: the Log page waits for it to be confirmed.
  for (const stamp of [old, null]) {
    p = page('lb', {'/training-max/sq': ts(330, stamp), '/hevy/exercise-state/sq': state(300, recent)});
    const text = await p.show(movement('sq'));
    assert.match(text, /^Pinned TS 330 lb \(.+\) is older than 90 days or undated\. Confirm it on the Log page/);
    assert.doesNotMatch(text, /Current e1RM/);
    if (!stamp) assert.match(text, /date unavailable/);
  }

  // A chosen source: its history only, named, and no TS is read for it.
  p = page('lb', {'/hevy/exercise-state/old%20squat%2F1': state(200, recent)});
  const sourced = movement('sq', {e1rm_source: {exercise_template_id: 'old squat/1', title: '<b>Old Squat</b>'}});
  assert.equal(await p.show(sourced), 'Current e1RM: 200 lb · from <b>Old Squat</b> · ' + short(recent));
  assert.deepEqual(p.calls, ['/hevy/exercise-state/old%20squat%2F1']);

  // Nothing usable: not found, or older than 90 days.
  for (const answer of [{found: false}, state(300, old)]) {
    p = page('lb', {'/training-max/sq': NO_TS, '/hevy/exercise-state/sq': answer, '/hevy/exercise-state/src': answer});
    assert.equal(await p.show(movement('sq')), 'No e1RM from the last 90 days. Choose a similar movement as the source.');
    assert.equal(await p.show(movement('sq', {e1rm_source: {exercise_template_id: 'src', title: 'Old Squat'}})),
      'Old Squat has no e1RM from the last 90 days. Choose another movement as the source.');
  }

  // A failed request never reads as "no e1RM", and a later render tries again.
  for (const failing of ['/training-max/sq', '/hevy/exercise-state/sq']) {
    const responses = {'/training-max/sq': NO_TS, '/hevy/exercise-state/sq': state(315, recent)};
    const good = responses[failing];
    responses[failing] = () => Promise.reject(new Error('offline'));
    p = page('lb', responses);
    assert.equal(await p.show(movement('sq')), 'e1RM unavailable');
    responses[failing] = good;
    assert.equal(await p.show(movement('sq')), 'Current e1RM: 315 lb · ' + short(recent));
  }

  // A slow answer for an earlier choice does not overwrite the newer row.
  let release;
  p = page('lb', {
    '/hevy/exercise-state/slow': () => new Promise(resolve => { release = resolve; }),
    '/hevy/exercise-state/fast': state(250, recent),
  });
  const chosen = movement('sq', {e1rm_source: {exercise_template_id: 'slow', title: 'Slow'}});
  const first = el('div', null, 'Loading e1RM…');
  p.context.loadCurrentE1rm(chosen, first);
  chosen.e1rm_source = {exercise_template_id: 'fast', title: 'Fast'};
  first.isConnected = false;               // the re-render replaced it
  const second = el('div');
  p.context.loadCurrentE1rm(chosen, second);
  await flush();
  release(state(999, recent));
  await flush();
  assert.equal(second.textContent, 'Current e1RM: 250 lb · from Fast · ' + short(recent));
  assert.equal(first.textContent, 'Loading e1RM…');

  // The control starts as loading, and a completed day has no line.
  for (const done of [false, true]) {
    p = page('lb', {'/training-max/sq': NO_TS, '/hevy/exercise-state/sq': state(315, recent)});
    Object.assign(p.context, {completed: () => done, button: (text) => el('button', null, text), openPicker() {}, remember() {}});
    vm.runInContext(html.slice(html.indexOf('function weightSettings('), html.indexOf('const e1rmRequests')), p.context);
    const fields = p.context.weightSettings({id: 'day'}, movement('sq'));
    const line = fields.children.find(c => c.cls === 'muted current-e1rm');
    if (done) { assert.equal(line, undefined); assert.equal(p.calls.length, 0); }
    else assert.equal(line.textContent, 'Loading e1RM…');
  }

  console.log('Builder current e1RM: history, TS, stale TS, source, none, retry, units and late responses passed.');
}
run().catch(error => { console.error(error); process.exit(1); });
