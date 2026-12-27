// #192: the app's own exercise pictures in the browser. No real picture is used anywhere.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const source = read('static/exercise-pictures.js'), css = read('static/exercise-pictures.css'), html = read('log.html');

function element(tag) {
  return { tag, className: '', children: [], listeners: {}, removed: false,
    append(...xs) { this.children.push(...xs); }, addEventListener(n, f) { this.listeners[n] = f; },
    remove() { this.removed = true; } };
}
let answer = null;
const ctx = vm.createContext({
  document: { createElement: element },
  trainingUrl: (p) => '/training' + p,
  fetch: async () => { if (answer instanceof Error) throw answer; return answer; },
});
vm.runInContext(source, ctx);
const P = vm.runInContext('ExercisePictures', ctx);

(async () => {
  answer = new Error('offline');
  await P.load();
  assert.equal(P.has('a'), false, 'a failed load leaves the pages as they are');
  assert.equal(P.loop('a', 'Squat'), null);

  answer = { ok: true, json: async () => ({ pictures: { 'a/b c': { v: 'v 1', loop: true }, one: { v: 'v2', loop: false } }, usage: { one: 3 } }) };
  await P.load();
  assert.ok(P.has('a/b c') && P.has('one') && !P.has('toString'));
  assert.equal(P.url('a/b c', 'card'), '/training/exercise-pictures/a%2Fb%20c/card?v=v%201');
  assert.deepEqual([P.usage('one'), P.usage('other')], [3, 0]);

  const two = P.loop('a/b c', 'Squat');
  assert.equal(two.className, 'ex-loop two');
  assert.deepEqual(Array.from(two.children, (i) => i.alt), ['Squat, start position', 'Squat, finish position']);
  two.children[0].listeners.error();
  assert.ok(two.removed, 'a picture that fails to load takes the whole loop away');
  const single = P.loop('one', 'Plank');
  assert.equal(single.className, 'ex-loop', 'one picture never fades');
  assert.deepEqual(Array.from(single.children, (i) => i.alt), ['Plank, finish position']);
  assert.equal(P.loop('none', 'Curl'), null);

  answer = new Error('offline');
  await P.load();
  assert.ok(P.has('one'), 'the last index is kept');

  // figureBox: a 100×100 picture with a light background and a dark block.
  const picture = (x0, y0, x1, y1) => {
    const px = new Uint8ClampedArray(100 * 100 * 4).fill(219);
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) px.set([20, 20, 20, 255], (y * 100 + x) * 4);
    return px;
  };
  const box = (b) => [b.x, b.y, b.side];
  assert.deepEqual(box(P.figureBox(picture(40, 20, 60, 80), 100)), [16, 16, 68], 'the block plus 4%, squared');
  assert.deepEqual(box(P.figureBox(picture(0, 0, 0, 0), 100)), [0, 0, 100], 'nothing found: the whole picture');
  assert.deepEqual(box(P.figureBox(picture(90, 50, 100, 90), 100)), [52, 46, 48], 'kept inside the picture');

  const reduced = css.slice(css.indexOf('@media (prefers-reduced-motion: reduce)'));
  assert.match(reduced, /img\.finish \{ animation: none; \}/);
  assert.match(reduced, /img\.start \{ visibility: hidden; \}/);

  const script = html.indexOf('exercise-pictures.js?v=');
  assert.ok(script > 0 && script < html.indexOf('  function squareCard('), 'loaded before the picker');
  assert.ok(html.includes('exercise-pictures.css?v='));
  console.log('exercise picture tests passed');
})();
