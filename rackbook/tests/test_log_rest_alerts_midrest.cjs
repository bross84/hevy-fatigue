const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const html = read('log.html').replaceAll('\r\n', '\n');

// The running-rest sheet offers the same alerts row as the idle sheet.
const running = html.slice(html.indexOf('if (restEnd !== null) {\n      restSheet = openSheet('),
  html.indexOf('const ex = restNextEx(), items'));
assert.match(running, /\.\.\.restAlertItems\(\)/);
assert.match(running, /v === "alerts"\) openRestAlert\(restSheet\.buttons\.alerts\)/);
assert.match(html, /function restAlertItems\(\)[\s\S]*?v: "alerts", cls: "rest-alert", stay: true, label: RestBeeps.label/);
assert.match(html, /items\.push\(\.\.\.restAlertItems\(\)\)/);

const store = new Map();
const calls = [];
const messages = [];
let putStatus = 204;
const subscription = {endpoint: 'https://web.push.apple.com/test-device',
  toJSON: () => ({endpoint: subscription.endpoint, keys: {p256dh: 'k', auth: 'a'}})};
const exercise = {id: 'bench', title: 'Bench Press', sets: [{done: true}, {}, {}]};
const context = vm.createContext({
  AbortSignal, Promise, setImmediate, setTimeout: (...args) => setTimeout(...args).unref(),
  RestBeeps: {label: () => 'Rest alert · Off', async open(button, saved) {
    await context.RestAlerts.setPush(true); saved();
  }},
  localStorage: {
    getItem: key => store.has(key) ? store.get(key) : null,
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: key => store.delete(key)
  },
  navigator: {userAgent: 'Android', platform: 'Linux', maxTouchPoints: 5,
    serviceWorker: {ready: Promise.resolve({pushManager: {getSubscription: async () => subscription}})}},
  PushManager: function () {}, matchMedia: () => ({matches: false}),
  Notification: {permission: 'default', async requestPermission() { this.permission = 'granted'; return 'granted'; }},
  document: {createElement: () => ({append() {}})},
  trainingUrl: p => '/training' + p, restExercise: () => exercise,
  say: (text, opts) => messages.push([text, opts]),
  async fetch(url, options) {
    calls.push([url, options.method]);
    const status = options.method === 'PUT' ? putStatus : 204;
    return {ok: status < 300, status};
  },
  restEnd: null
});
context.globalThis = context;
vm.runInContext(read('static/rest-alerts.js'), context);
const slice = (a, b) => html.slice(html.indexOf(a), html.indexOf(b));
vm.runInContext(slice('  // The same rest-alerts row', '  $("restPill").addEventListener'), context);
const settle = () => new Promise(resolve => setTimeout(resolve, 20));
const button = () => ({textContent: '', append() {}, disabled: false});

(async () => {
  // The row is offered while off, and turning it on mid-rest schedules the current rest.
  const [row] = vm.runInContext('restAlertItems()', context);
  assert.equal(row.v, 'alerts');
  assert.equal(row.cls, 'rest-alert');
  assert.equal(row.stay, true);
  assert.equal(row.label, 'Rest alert · Off');
  context.restEnd = Date.now() + 90000;
  await vm.runInContext('openRestAlert', context)(button());
  await settle();
  assert.equal(store.get('training.restAlertEndpoint'), subscription.endpoint);
  assert.deepEqual(calls.map(c => c[1]), ['POST', 'PUT']);
  assert.equal(calls[1][0], '/training/api/push/rest-alert');

  // With no rest running, turning alerts on does not schedule anything.
  store.clear(); calls.length = 0; context.restEnd = null; context.Notification.permission = 'default';
  await vm.runInContext('openRestAlert', context)(button());
  await settle();
  assert.deepEqual(calls.map(c => c[1]), ['POST']);

  // A 404 from the rest-alert PUT means the server lost the subscription: clear the flag and say so.
  calls.length = 0; putStatus = 404; context.restEnd = Date.now() + 60000;
  context.RestAlerts.sync(context.restEnd, exercise);
  await settle();
  assert.equal(store.has('training.restAlertEndpoint'), false);
  assert.equal(JSON.stringify(messages), JSON.stringify([['Rest alerts stopped on this phone. Turn them on again.', {sticky: true}]]));
  assert.equal(context.RestAlerts.describe().label, 'Turn on rest alerts');

  // Other failures stay quiet and keep the flag; the queue keeps working afterwards.
  store.set('training.restAlertEndpoint', subscription.endpoint); messages.length = 0; calls.length = 0;
  putStatus = 503;
  context.RestAlerts.sync(context.restEnd, exercise);
  await settle();
  assert.equal(store.get('training.restAlertEndpoint'), subscription.endpoint);
  assert.equal(messages.length, 0);
  putStatus = 204;
  context.RestAlerts.sync(context.restEnd, exercise);
  context.RestAlerts.sync(null);
  await settle();
  assert.deepEqual(calls.map(c => c[1]), ['PUT', 'PUT', 'DELETE']);
  console.log('Rest alerts row, mid-rest scheduling and lost-subscription message pass.');
})().catch(error => { console.error(error); process.exitCode = 1; });
