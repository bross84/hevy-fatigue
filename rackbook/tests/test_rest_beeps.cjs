const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = require("node:fs").readFileSync(require("node:path").join(__dirname, "../static/rest-beeps.js"), "utf8");

function fixture(enabled, mixed = true) {
  const events = {}, notes = [], modes = [];
  let contexts = 0, closed = 0, mode = "auto", finish;
  const document = {hidden: false, addEventListener(name, fn) { events[name] = fn; }};
  const session = {get type() { return mode; }, set type(value) { mode = value; modes.push(value); }};
  const context = vm.createContext({
    navigator: {userAgent: "iPhone", audioSession: mixed ? session : undefined}, document,
    localStorage: {getItem: () => JSON.stringify({enabled, warning: true, tone: "timer", volume: 50})},
    Date: {now: () => 0}, setTimeout(fn) { finish = fn; return 1; }, clearTimeout() { finish = null; },
    AudioContext: class {
      constructor() { contexts++; this.state = "running"; this.currentTime = 0; }
      createGain() { return {gain: {setValueAtTime() {}, linearRampToValueAtTime() {}}, connect() {}}; }
      createOscillator() {
        return {frequency: {}, connect(node) { return node; }, start() { notes.push(this.frequency.value); }, stop() {}};
      }
      async close() { closed++; }
    }
  });
  vm.runInContext(source, context);
  return {api: context.RestBeeps, notes, modes, counts: () => [contexts, closed],
    finish: () => finish(), hide() { document.hidden = true; events.visibilitychange(); }};
}
for (const f of [fixture(false), fixture(true, false)]) {
  f.api.start(20000);
  f.api.tick(20000, 20000);
  assert.deepEqual(f.counts(), [0, 0]);
  assert.deepEqual(f.modes, []);
}
const f = fixture(true);
f.api.start(30000);
f.api.start(45000);
f.api.tick(30000, 15000);
assert.deepEqual(f.notes, []);
f.api.tick(45000, 30000);
f.api.tick(45000, 30250);
f.api.tick(45000, 45000);
f.api.tick(45000, 45250);
assert.deepEqual(f.notes, [660, 660, 880, 880, 880]);
f.finish();
assert.deepEqual(f.counts(), [1, 1]);
assert.deepEqual(f.modes, ["ambient", "auto"]);
for (const action of ["skip", "hidden", "late"]) {
  const run = fixture(true);
  run.api.start(10000);
  if (action === "skip") run.api.stop();
  if (action === "hidden") run.hide();
  run.api.tick(10000, action === "late" ? 18000 : 10000);
  assert.deepEqual(run.notes, []);
  assert.deepEqual(run.counts(), [1, 1]);
}
console.log("Rest beeps mix only, expire once, and stay silent when disabled, unavailable, skipped, hidden or late.");
