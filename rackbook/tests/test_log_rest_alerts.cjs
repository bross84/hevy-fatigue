const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const html = read('log.html');
const calls = [];
let offline = false;
const exercise = {id: 'bench', title: 'Bench Press', sets: [
  {type: 'warmup', done: true}, {done: true}, {done: true}, {}, {}, {}
]};
const context = vm.createContext({
  Date: {now: () => 1000}, localStorage: {getItem: () => 'this-device'}, AbortSignal,
  trainingUrl: p => '/training' + p, restExercise: () => exercise,
  async fetch(url, options) {
    calls.push([url, options.method, JSON.parse(options.body)]);
    if (offline) throw Error('offline');
    return {ok: true};
  },
  restEnd: null, restTotal: 0, restTimer: null, restDone: false, restKept: false, restExId: null,
  restLoop() {}, restSave() {}, restRender() {}, clearInterval() {}, setInterval: () => 1
});
vm.runInContext(read('static/rest-alerts.js'), context);
const slice = (a, b) => html.slice(html.indexOf(a), html.indexOf(b));
vm.runInContext(slice('  function restStart(secs', '  async function keepAwake'), context);
vm.runInContext(slice('  function restNudge(', '  $("restMinus").addEventListener'), context);
async function checkWorker() {
  const handlers = {}, notifications = [], opened = [];
  let focused = 0, closed = 0, windows = [];
  const scope = 'https://example.test/training/';
  vm.runInNewContext(read('static/sw.js'), {URL, self: {
    addEventListener(name, handler) { handlers[name] = handler; },
    registration: {scope, showNotification(title, options) { notifications.push([title, options]); }},
    clients: {matchAll: async () => windows, openWindow: async url => opened.push(url)}
  }});
  function run(name, event) {
    let completion;
    handlers[name]({...event, waitUntil(promise) { completion = Promise.resolve(promise); }});
    assert.ok(completion);
    return completion;
  }
  await run('push', {data: {json() { throw Error('invalid'); }}});
  await run('push', {data: {json: () => ({title: "Rest's up", body: 'Bench Press, set 3 of 5'})}});
  assert.equal(notifications.length, 2);
  assert.ok(notifications.every(([title, options]) => title === "Rest's up" && options.tag === 'rest'));
  assert.equal(notifications[1][1].body, 'Bench Press, set 3 of 5');
  const click = {notification: {close() { closed++; }}};
  await run('notificationclick', click);
  windows = [{url: scope + 'log?plan=fixture', focus: async () => focused++}];
  await run('notificationclick', click);
  assert.deepEqual(opened, [scope + 'log']);
  assert.equal(focused, 1);
  assert.equal(closed, 2);
}
(async () => {
  await checkWorker();
  context.restStart(120, exercise);
  context.restNudge(15);
  context.restNudge(-15);
  assert.equal(context.restEnd, 121000);
  context.restStop();
  await new Promise(setImmediate);
  assert.deepEqual(calls.map(c => c[1]), ['PUT', 'PUT', 'PUT', 'DELETE']);
  assert.ok(calls.every(c => c[0] === '/training/api/push/rest-alert' && c[2].endpoint === 'this-device'));
  assert.deepEqual(calls.slice(0, 3).map(c => c[2].remaining_seconds), [120, 135, 120]);
  assert.equal(calls[0][2].exercise_title, 'Bench Press');
  assert.equal(calls[0][2].next_set_label, 'set 3 of 5');
  assert.match(html, /if \(v === "skip"\) restStop\(\)/);
  offline = true;
  context.restStart(90, exercise);
  context.restNudge(-15);
  await new Promise(setImmediate);
  assert.equal(context.restEnd, 76000);
  assert.equal(context.restTotal, 75);
  context.restStop();
  await new Promise(setImmediate);
  assert.equal(context.restEnd, null);
  assert.equal(context.restDone, false);
  console.log('Rest alert hooks pass, including offline timer controls.');
})().catch(error => { console.error(error); process.exitCode = 1; });
