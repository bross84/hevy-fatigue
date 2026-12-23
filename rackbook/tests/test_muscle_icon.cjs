// #192: exercise picker cards show a muscle-group figure drawn by the app, never an image fetched from Hevy.
// A card whose exercise has one of the app's own pictures shows that instead (test_exercise_pictures_ui.cjs).
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/muscle-icon.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../log.html'), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(source, ctx);
const M = vm.runInContext('MuscleIcon', ctx);

// The page loads the script before the logger, and the card uses it with no image URL anywhere.
assert.match(html, /<script src="\/training\/static\/muscle-icon\.js\?v=\d+"><\/script>/);
assert.ok(html.indexOf('muscle-icon.js') < html.indexOf('  function squareCard('), 'Icons load before the picker');
const card = html.slice(html.indexOf('  function squareCard('), html.indexOf('  function section('));
assert.match(card, /MuscleIcon\.svg\(muscle\)/, 'Each card draws the figure for its muscle');
assert.match(card, /\} else withFigure\(\);/, 'A card without a picture still draws the figure');
assert.doesNotMatch(card + source, /thumbnail_url|<img|https?:\/\//, 'No Hevy-hosted or outside image');

const view = (s) => /data-view="(front|back)"/.exec(s)[1];
const highlights = (s) => (s.match(/class="mi-hi"/g) || []).length;

// Every Hevy muscle group gets a highlight, on the side of the body the muscle is on.
const groups = ['abdominals', 'abductors', 'adductors', 'biceps', 'calves', 'chest', 'forearms', 'full_body', 'glutes',
  'hamstrings', 'lats', 'lower_back', 'neck', 'quadriceps', 'shoulders', 'traps', 'triceps', 'upper_back'];
for (const g of groups) assert.ok(highlights(M.svg(g)) > 0, g + ' is highlighted');
for (const g of ['chest', 'biceps', 'quadriceps', 'abdominals']) assert.equal(view(M.svg(g)), 'front', g);
for (const g of ['triceps', 'lats', 'hamstrings', 'glutes', 'calves', 'traps', 'upper_back', 'lower_back'])
  assert.equal(view(M.svg(g)), 'back', g);

// Biceps and triceps no longer look alike: different side and different shape.
assert.notEqual(M.svg('biceps'), M.svg('triceps'));

// Names are matched loosely; cardio is a heart; anything else is the plain figure, never an error.
assert.equal(M.svg('Upper Back'), M.svg('upper_back'));
assert.equal(M.svg('lower-back'), M.svg('lower_back'));
assert.equal(highlights(M.svg('cardio')), 1);
for (const none of ['other', '', null, undefined, 'tongue']) {
  const s = M.svg(none);
  assert.equal(highlights(s), 0, String(none) + ' gets the plain figure');
  assert.equal(view(s), 'front');
}
// Decorative only: screen readers read the title and muscle text instead.
assert.match(M.svg('chest'), /aria-hidden="true"/);
console.log('muscle icon tests passed');
