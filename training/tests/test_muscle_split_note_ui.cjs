// Missing-split note on the microcycle builder (#342): set/fallback/unmapped/no-host states.
const inlineScriptMatches = require('./helpers/html-scripts.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '..', 'mesocycles.html'), 'utf8');
for (const match of inlineScriptMatches(html)) new vm.Script(match[1]);

function el(tag, cls, text) {
  return {
    tag, cls, text, children: [], attrs: {}, events: {}, isConnected: true,
    classList: {
      set: new Set(),
      add(c) { this.set.add(c); },
      remove(c) { this.set.delete(c); },
      contains(c) { return this.set.has(c); },
    },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, fn) { this.events[k] = fn; },
  };
}

let response = {};
let lastBody = null;
function api(url, opts) {
  assert.equal(url, '/api/muscle-split-status');
  lastBody = JSON.parse(opts.body);
  return Promise.resolve(response);
}

const context = vm.createContext({ trainingUrl: p => p, el, api });
vm.runInContext(html.slice(html.indexOf('function rpeAssignmentField('), html.indexOf('function renderSession(')), context);

// loadMuscleSplitStatus isn't async (fire-and-forget .then chains): let the microtask queue
// drain past the fetch, then its two chained .then()s, before asserting on the DOM.
function flush() { return new Promise(resolve => setTimeout(resolve, 0)); }

async function run() {
  // A saved split: no note.
  response = { 'bench press': 'set' };
  let row = el('div');
  context.loadMuscleSplitStatus([['Bench Press', row]]);
  await flush();
  assert.deepEqual(row.children, []);
  assert.equal(row.classList.contains('warn'), false);

  // No host registered (route returns {} for every title): no note either.
  response = {};
  row = el('div');
  context.loadMuscleSplitStatus([['Overhead Press', row]]);
  await flush();
  assert.deepEqual(row.children, [], 'no host registered shows no note');

  // Fallback: Hevy's own stored muscles, with a working deep link to the mapping card.
  response = { 'jm press': 'fallback' };
  row = el('div');
  context.loadMuscleSplitStatus([['JM Press', row]]);
  await flush();
  assert.equal(row.children[0], 'No muscle split — ');
  let link = row.children[1];
  assert.equal(link.text, "using Hevy's muscle list");
  assert.equal(link.href, '/?openMapping=JM%20Press#exercises');
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noopener');
  assert.equal(row.classList.contains('warn'), false);

  // Unmapped: no split, nothing from Hevy either; shown as a warning.
  response = { 'custom band pull-apart': 'unmapped' };
  row = el('div');
  context.loadMuscleSplitStatus([['Custom Band Pull-Apart', row]]);
  await flush();
  assert.equal(row.children.length, 1);
  link = row.children[0];
  assert.equal(link.text, 'No muscles mapped');
  assert.equal(link.href, '/?openMapping=Custom%20Band%20Pull-Apart#exercises');
  assert.equal(row.classList.contains('warn'), true);

  // The same movement planned on two days shares one fetch (same exercise, same title string).
  response = { 'front squat': 'fallback' };
  const rowA = el('div'), rowB = el('div');
  context.loadMuscleSplitStatus([['Front Squat', rowA], ['Front Squat', rowB]]);
  await flush();
  assert.equal(lastBody.titles.length, 1, 'one request covers both rows for the same movement');
  assert.equal(rowA.children[1].text, "using Hevy's muscle list");
  assert.equal(rowB.children[1].text, "using Hevy's muscle list");

  console.log('Builder missing-split note: set/fallback/unmapped/no-host states and shared fetch passed.');
}
run();
