// The picture slots on the Exercises page: add, change, remove and undo in the exercise's own row.
// No real picture is used anywhere.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

const page = [];
function element(tag) {
  const n = { tag, className: '', children: [], dataset: {}, attributes: {}, listeners: {}, _text: '',
    append(...xs) { this.children.push(...xs); }, replaceChildren(...xs) { this.children = xs; },
    addEventListener(name, f) { this.listeners[name] = f; }, setAttribute(k, v) { this.attributes[k] = v; },
    contains: () => false, querySelector: () => null, remove() {},
    get textContent() { return this._text + this.children.map((c) => typeof c === 'string' ? c : c.textContent).join(''); },
    set textContent(v) { this._text = v; this.children = []; },
    getContext: () => ({ fillRect() {}, drawImage() {}, getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) }),
    toDataURL: () => 'data:image/jpeg;base64,NEW' };
  return n;
}
let stored = {}, refuse = null;
const sent = [];
const respond = (body) => ({ ok: true, json: async () => body, arrayBuffer: async () => new TextEncoder().encode(body).buffer });
const ctx = vm.createContext({
  document: { createElement: element, querySelectorAll: () => page, activeElement: null },
  trainingUrl: (p) => p, btoa, Uint8Array, URL: { createObjectURL: (f) => 'blob:' + f.name, revokeObjectURL() {} },
  createImageBitmap: async (f) => { if (f.bad) throw new Error('no'); return { width: f.w || 10, height: f.h || 10 }; },
  fetch: async (url, options = {}) => {
    const [, , key, which] = url.split('?')[0].split('/');
    if (!key) return respond({ pictures: stored });
    if (options.method) {
      if (refuse) return { ok: false, status: 500, json: async () => ({ detail: refuse }) };
      if (options.method === 'DELETE') { delete stored[key]; sent.push('DELETE'); return respond({}); }
      const body = JSON.parse(options.body); sent.push(body);
      stored[key] = { v: 'v' + sent.length, loop: body.start !== null };
      return respond(stored[key]);
    }
    return respond('old ' + which);
  },
});
vm.runInContext(read('static/exercise-pictures.js'), ctx);
const P = vm.runInContext('ExercisePictures', ctx);
const old = (which) => btoa('old ' + which);
const all = (n) => typeof n === 'string' ? [] : [n, ...n.children.flatMap(all)];
const find = (box, text) => all(box).find((n) => n.tag === 'button' && n.textContent.includes(text));
const input = (box, text) => all(box).find((n) => n.children.includes(find(box, text))).children[1];
const pick = (box, text, ...files) => { const i = input(box, text); i.files = files; return i.listeners.change(); };
const loops = (box) => all(box).filter((n) => n.className.startsWith('ex-loop')).length;
const settle = () => new Promise((r) => setTimeout(r, 20));
const open = (id) => { const box = P.editor(id, 'Squat'); page.push(box); return box; };

(async () => {
  assert.equal(P.editor('a', 'Squat'), null, 'no empty slots before it is known which exercises have pictures');
  await P.load();
  assert.equal(P.editor(undefined, 'Squat'), null);

  let box = open('a');
  assert.ok(find(box, 'Add finish') && find(box, 'Add start') && !find(box, 'Cancel') && !find(box, 'Remove'));

  await pick(box, 'Add finish', { name: 'x.txt', bad: true });
  assert.match(box.textContent, /isn't a picture/);
  assert.equal(sent.length, 0);

  await pick(box, 'Add start', { name: 'top.png' });
  assert.equal(sent.length, 0, 'a start picture alone waits');
  assert.match(box.textContent, /Add the finish picture to save both/);
  page.length = 0; box = open('a');
  assert.match(box.textContent, /Add the finish picture/, 'the waiting start picture survives the card being rebuilt');
  await pick(box, 'Add finish', { name: 'bottom.png' });
  assert.deepEqual(sent.pop(), { start: 'NEW', finish: 'NEW', card: 'NEW' }, 'saved without a Save button');
  assert.equal(loops(box), 1);
  assert.ok(!find(box, 'Add start') && P.has('a'));

  find(box, 'Change pictures').listeners.click();
  assert.ok(find(box, 'Replace finish') && find(box, 'Replace start'));
  find(box, 'Cancel').listeners.click();
  assert.equal(loops(box), 1);
  find(box, 'Change pictures').listeners.click();
  await pick(box, 'Replace finish', { name: 'n.png' });
  assert.deepEqual(sent.pop(), { start: old('start'), finish: 'NEW', card: 'NEW' }, 'the other picture is kept as it was');
  find(box, 'Change pictures').listeners.click();
  await pick(box, 'Replace start', { name: 'n.png' });
  assert.deepEqual(sent.pop(), { start: 'NEW', finish: old('finish'), card: old('card') });

  refuse = 'The disk is full.';
  find(box, 'Change pictures').listeners.click();
  await pick(box, 'Replace finish', { name: 'n.png' });
  assert.match(box.textContent, /The disk is full/);
  find(box, 'Remove').listeners.click(); await settle();
  assert.ok(P.has('a'), 'a refused removal keeps the pictures');
  refuse = null;

  find(box, 'Remove').listeners.click(); await settle();
  assert.equal(sent.pop(), 'DELETE');
  assert.ok(!P.has('a') && find(box, 'Add finish'));
  find(box, 'Undo').listeners.click(); await settle();
  assert.deepEqual(sent.pop(), { start: old('start'), finish: old('finish'), card: old('card') });
  assert.ok(P.has('a') && !find(box, 'Undo'));

  // One finish picture, then the start later. Two files at once are sorted by name.
  page.length = 0; box = open('b');
  await pick(box, 'Add finish', { name: 'f.png' });
  assert.deepEqual(sent.pop(), { start: null, finish: 'NEW', card: 'NEW' });
  await pick(box, 'Add start', { name: 's.png' });
  assert.deepEqual(sent.pop(), { start: 'NEW', finish: old('finish'), card: old('card') });
  page.length = 0; box = open('c');
  await pick(box, 'Add start', { name: 'pull_finish.png', w: 20 }, { name: 'pull_start.png' });
  assert.deepEqual(sent.pop(), { start: 'NEW', finish: 'NEW', card: 'NEW' });
  assert.match(box.textContent, /different shapes/);

  // A picture that ships with the app can be replaced but not removed.
  stored = { d: { v: 's', loop: false, bundled: true } }; await P.load();
  page.length = 0; box = open('d');
  find(box, 'Change pictures').listeners.click();
  assert.ok(find(box, 'Replace finish') && find(box, 'Cancel') && !find(box, 'Remove'));

  // Pages hear about every save and removal, so thumbnails follow.
  const told = []; P.onChange((id) => told.push(id));
  find(box, 'Cancel').listeners.click(); find(box, 'Change pictures').listeners.click();
  await pick(box, 'Replace finish', { name: 'n.png' });
  find(box, 'Change pictures').listeners.click();
  find(box, 'Remove').listeners.click(); await settle();
  assert.deepEqual(told, ['d', 'd']);

  assert.ok(!read('log.html').includes('ExercisePictures.editor'), 'pictures are not added from the workout log');

  // The Exercises page: a thumbnail on every row, whether or not there is a picture.
  const source = read('../static/exercises.js');
  const code = source.slice(source.indexOf('// ── Exercise pictures (#192) ──'), source.indexOf('ExercisePictures.onChange('));
  const pictures = { ready: () => true, has: (id) => id === 'yes', url: (id, which) => `/p/${id}/${which}` };
  const host = vm.createContext({ ExercisePictures: pictures, escHtml: (s) => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;') });
  vm.runInContext(code, host);
  assert.match(host._exmThumb('yes', 'Squat'), /class="exm-thumb"[\s\S]*Pictures of Squat[\s\S]*<img src="\/p\/yes\/card"/);
  assert.match(host._exmThumb('no', 'Curl "EZ" <b>'), /class="exm-thumb empty"[\s\S]*Add pictures of Curl &quot;EZ&quot; &lt;b>[\s\S]*<svg/);
  pictures.ready = () => false;
  assert.equal(host._exmThumb('no', 'Curl'), '', 'no empty frames before it is known which exercises have pictures');
  assert.equal(source.split('_exmThumb(ex.exercise_id').length, 2, 'every row in the list has one');
  console.log('exercise picture slot tests passed');
})();
