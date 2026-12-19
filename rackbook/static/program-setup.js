/* Program setup on the Microcycles page (#316): how the athlete's main lifts rotate from one microcycle to
 * the next: each microcycle is a table with days down the side, the kinds of work across the top and the
 * movements in the boxes. Saved once and kept as the standard until edited; the
 * AI Coach is told it as facts (rackbook/program_setup.py, coaching.program_block). Switching style starts a
 * fresh setup: nothing carries over. The page supplies api(), message() and the exercise search. */
(function (root) {
  'use strict';
  const MAX_LIFTS = 40, MAX_MICRO_LIFTS = 10, MAX_ROWS = 5, MAX_LOOP = 24, ROW_CHARS = 24;
  const STYLES = {
    linear: {name: 'Linear', rows: ['Lifts'], dayCount: 3, loop: 1,
      about: 'The same lifts every microcycle. You add weight when the last one went well.',
      howto: 'Click + on a day to add a lift to it.',
      coach: 'The same lifts every microcycle. Add weight when the last microcycle went well; hold or back off when it didn’t.'},
    dup: {name: 'DUP', rows: ['Heavy', 'Medium', 'Light'], dayCount: 3, loop: 1,
      about: 'Daily undulating: the same lifts on different days at different rep ranges, heavy, medium and light.',
      howto: 'Click + under heavy, medium or light on the day a lift is done that way.',
      coach: 'Each lift is trained on different days at different rep ranges (the rows). Progress each rep range on its own.'},
    block: {name: 'Block', rows: ['Volume', 'Strength', 'Peak'], dayCount: 4, loop: 6, rowTap: true,
      about: 'Every lift follows the phase of the block: volume first, then strength, then peak. Then a new block starts.',
      howto: 'Click + on the day a lift is done. Click a phase name to move every lift in that microcycle into that phase.',
      coach: 'Every lift follows the phase of its microcycle (the rows), in loop order, then the block starts again.'},
    conjugate: {name: 'Conjugate', rows: ['ME', 'DE', 'RE'], dayCount: 4, loop: 3,
      about: 'Lifts rotate through different kinds of work (for example ME, DE and RE) from one microcycle to the next.',
      howto: 'Click + under ME, DE or RE on the day a lift gets that kind of work.',
      coach: 'Each lift rotates through the kinds of work in the rows from one microcycle to the next.'},
    custom: {name: 'Custom', rows: ['Main work'], dayCount: 4, loop: 1, rename: true,
      about: 'Anything else. Name the rows yourself, and set as many microcycles as your program needs.',
      howto: 'Click a column name to rename it. Click + on a day to add a lift.',
      coach: 'The rows are your own names. The coach follows the grid as set.'},
  };
  // Starter programs: common layouts to begin from, then edit. Each lift is matched to the athlete's own
  // exercise library by its usual name; one that is not found stays a dashed "Choose" movement until picked.
  const LIBRARY = {
    sq: ['Squat', ['Squat (Barbell)', 'Back Squat (Barbell)', 'Squat']],
    bp: ['Bench Press', ['Bench Press (Barbell)', 'Bench Press']],
    dl: ['Deadlift', ['Deadlift (Barbell)', 'Deadlift']],
    ohp: ['Overhead Press', ['Overhead Press (Barbell)', 'Shoulder Press (Standing)', 'Overhead Press']],
    pc: ['Power Clean', ['Power Clean', 'Power Clean (Barbell)']],
    row: ['Barbell Row', ['Bent Over Row (Barbell)', 'Pendlay Row (Barbell)', 'Barbell Row']],
    pu: ['Pull Up', ['Pull Up', 'Pull Up (Weighted)', 'Chin Up', 'Pull-up']],
  };
  const STARTERS = {
    linear: [
      {key: 'novice-ab', name: 'Novice A/B, 3 days', days: 3, rows: ['Lifts'],
        about: 'Two workouts that take turns: A is squat, bench and deadlift; B is squat, overhead press and power clean. Over 3 days that runs A-B-A, then B-A-B.',
        lifts: ['sq', 'bp', 'dl', 'ohp', 'pc'],
        loop: [{Lifts: {sq: '123', bp: '13', dl: '13', ohp: '2', pc: '2'}},
               {Lifts: {sq: '123', ohp: '13', pc: '13', bp: '2', dl: '2'}}]},
      {key: 'upper-lower', name: 'Upper/Lower, 4 days', days: 4, rows: ['Lifts'],
        about: 'Lower body on days 1 and 3, upper body on days 2 and 4. The same microcycle every time.',
        lifts: ['sq', 'bp', 'row', 'dl', 'ohp', 'pu'],
        loop: [{Lifts: {sq: '1', bp: '2', row: '2', dl: '3', ohp: '4', pu: '4'}}]},
    ],
    dup: [
      {key: 'full-body-hml', name: 'Full body heavy/medium/light, 3 days', days: 3, rows: ['Heavy', 'Medium', 'Light'],
        about: 'Each lift moves through heavy, medium and light days across the microcycle.',
        lifts: ['sq', 'bp', 'dl', 'ohp'],
        loop: [{Heavy: {sq: '1', bp: '2', dl: '3'}, Medium: {sq: '2', bp: '3', ohp: '1'}, Light: {sq: '3', bp: '1', dl: '1', ohp: '3'}}]},
    ],
    block: [
      {key: 'volume-strength-peak', name: 'Volume, strength, peak, 4 days', days: 4, rows: ['Volume', 'Strength', 'Peak'],
        about: 'Three volume microcycles, two strength, one peak, then the block starts again.',
        lifts: ['sq', 'bp', 'dl', 'ohp'],
        loop: ['Volume', 'Volume', 'Volume', 'Strength', 'Strength', 'Peak'].map(phase =>
          ({[phase]: {sq: '1', bp: '2', dl: '3', ohp: '4'}}))},
    ],
    conjugate: [
      {key: 'westside-4', name: 'Westside-style, 4 days', days: 4, rows: ['ME', 'DE', 'RE'],
        about: 'Day 1 max effort lower, day 2 max effort upper, day 3 dynamic effort lower, day 4 dynamic effort upper. Squat and deadlift swap each microcycle: one goes max effort on day 1, the other dynamic effort on day 3. Pull-ups for reps on the upper days.',
        lifts: ['sq', 'dl', 'bp', 'pu'],
        loop: [{ME: {sq: '1', bp: '2'}, DE: {dl: '3', bp: '4'}, RE: {pu: '24'}},
               {ME: {dl: '1', bp: '2'}, DE: {sq: '3', bp: '4'}, RE: {pu: '24'}}]},
    ],
    custom: [
      {key: 'wave-531', name: '4-microcycle wave (5/3/1-style)', days: 4, rows: ['5s', '3s', '5/3/1', 'Deload'],
        about: 'Each lift once a microcycle: a 5s microcycle, a 3s, a 5/3/1, then a deload.',
        lifts: ['sq', 'bp', 'dl', 'ohp'],
        loop: ['5s', '3s', '5/3/1', 'Deload'].map(wave => ({[wave]: {sq: '1', bp: '2', dl: '3', ohp: '4'}}))},
    ],
  };

  // A setup from a starter, with each lift matched to the library (id/title list) or left to choose.
  function fromStarter(style, key, catalog) {
    const starter = (STARTERS[style] || []).find(s => s.key === key);
    if (!starter) return null;
    const byTitle = new Map((catalog || []).map(e => [String(e.title).toLowerCase(), e]));
    const ids = {}, lifts = [];
    for (const name of starter.lifts) {
      const [label, titles] = LIBRARY[name];
      const found = titles.map(t => byTitle.get(t.toLowerCase())).find(e => e && !lifts.some(l => l.exercise_template_id === e.id));
      const lift = found ? {exercise_template_id: found.id, title: found.title} : {exercise_template_id: 'choose:' + name, title: label, choose: true};
      ids[name] = lift.exercise_template_id;
      lifts.push(lift);
    }
    const loop = starter.loop.map(micro => Object.fromEntries(starter.rows.map(row => [row,
      Object.fromEntries(Object.entries(micro[row] || {}).map(([name, days]) => [ids[name], days.split('').map(Number)]))])));
    return {style, starter: key, day_count: starter.days, lifts, rows: starter.rows.slice(), loop, anchor: null};
  }

  // A setup from the AI's reading of the athlete's description (#323, program_setup_draft.py): each movement name
  // is matched to the library by title; any other stays a dashed "Choose" movement until picked.
  function fromDraft(result, catalog) {
    const byTitle = new Map((catalog || []).map(e => [String(e.title).toLowerCase(), e]));
    const lifts = [], idOf = new Map();
    const liftFor = name => {
      const key = name.toLowerCase();
      if (!idOf.has(key)) {
        const found = byTitle.get(key);
        const known = found && lifts.find(l => l.exercise_template_id === found.id);
        const lift = known || (found ? {exercise_template_id: found.id, title: found.title}
          : {exercise_template_id: 'choose:' + key, title: name, choose: true});
        if (!known) lifts.push(lift);
        idOf.set(key, lift.exercise_template_id);
      }
      return idOf.get(key);
    };
    const loop = (result.loop || []).map(micro => Object.fromEntries(result.rows.map(row => {
      const cells = {};
      for (const [name, days] of Object.entries(micro[row] || {})) {
        if (!days.length) continue;
        const id = liftFor(name);
        cells[id] = Array.from(new Set((cells[id] || []).concat(days))).sort((x, y) => x - y);
      }
      return [row, cells];
    })));
    if (!loop.length) loop.push(Object.fromEntries(result.rows.map(r => [r, {}])));
    return {style: result.style, day_count: result.day_count, lifts, rows: result.rows.slice(), loop, anchor: null};
  }

  // Swap one movement everywhere it is used; false when the new one is already in the setup.
  function replaceLift(setup, oldId, lift) {
    if (setup.lifts.some(l => l.exercise_template_id === lift.exercise_template_id)) return false;
    const index = setup.lifts.findIndex(l => l.exercise_template_id === oldId);
    if (index < 0) return false;
    setup.lifts[index] = {exercise_template_id: lift.exercise_template_id, title: lift.title};
    for (const micro of setup.loop) for (const row of Object.keys(micro)) {
      if (oldId in micro[row]) { micro[row][lift.exercise_template_id] = micro[row][oldId]; delete micro[row][oldId]; }
    }
    return true;
  }

  const ROW_NOTE = 'Column names are your own words: the coach judges effort from your reps, RPE and check-ins, not the name.';

  // Days in a microcycle are numbered 1, 2, 3 …, the same as the workouts in a microcycle.
  const dayNumbers = n => Array.from({length: n}, (_, i) => i + 1);
  const clone = value => JSON.parse(JSON.stringify(value));

  function fresh(style) {
    const preset = STYLES[style];
    return {style, day_count: preset.dayCount, lifts: [], rows: preset.rows.slice(),
      loop: Array.from({length: preset.loop}, () => Object.fromEntries(preset.rows.map(r => [r, {}]))), anchor: null};
  }

  // Anything the athlete would lose by switching style.
  function hasWork(setup) {
    return !!setup && (setup.lifts.length > 0 || setup.loop.some(m => Object.values(m).some(c => Object.keys(c).length)));
  }

  // Same rule as rackbook/program_setup.py grid_for: the anchor's cycle counts from the anchor, others from 1.
  function gridFor(setup, cycle, micro) {
    const length = setup.loop.length, a = setup.anchor;
    const steps = a && a.cycle === cycle ? a.grid - 1 + micro - a.micro : micro - 1;
    return ((steps % length) + length) % length + 1;
  }

  function lineupByDay(setup, grid) {
    const micro = setup.loop[grid - 1] || {}, single = setup.rows.length === 1;
    const byDay = Object.fromEntries(dayNumbers(setup.day_count).map(d => [d, []]));
    for (const row of setup.rows) for (const lift of setup.lifts) {
      for (const d of (micro[row] || {})[lift.exercise_template_id] || []) {
        if (byDay[d]) byDay[d].push(single ? lift.title : lift.title + ' ' + row);
      }
    }
    return byDay;
  }

  function setDays(setup, grid, row, liftId, days) {
    const cells = setup.loop[grid - 1][row] || (setup.loop[grid - 1][row] = {});
    if (days.length) cells[liftId] = days.slice().sort((x, y) => x - y); else delete cells[liftId];
  }

  // Block: every lift ticked in this microcycle moves into one phase, keeping its days.
  function moveAllInto(setup, grid, row) {
    const micro = setup.loop[grid - 1], merged = {};
    for (const r of setup.rows) Object.assign(merged, micro[r] || {});
    for (const r of setup.rows) micro[r] = {};
    micro[row] = merged;
  }

  function renameRow(setup, old, name) {
    name = String(name || '').split(/\s+/).filter(Boolean).join(' ');
    if (!name || name === old || name.length > ROW_CHARS
        || setup.rows.some(r => r !== old && r.toLowerCase() === name.toLowerCase())) return false;
    setup.rows = setup.rows.map(r => r === old ? name : r);
    for (const micro of setup.loop) { micro[name] = micro[old] || {}; delete micro[old]; }
    return true;
  }

  function addRow(setup) {
    if (setup.rows.length >= MAX_ROWS) return false;
    let n = setup.rows.length + 1;
    while (setup.rows.some(r => r.toLowerCase() === ('row ' + n))) n++;
    setup.rows.push('Row ' + n);
    for (const micro of setup.loop) micro['Row ' + n] = {};
    return true;
  }

  function removeLift(setup, liftId) {
    setup.lifts = setup.lifts.filter(l => l.exercise_template_id !== liftId);
    for (const micro of setup.loop) for (const row of Object.keys(micro)) delete micro[row][liftId];
  }

  // The grey fill-in for the movement search (#334): the typed text, then the rest of the match. When the match
  // starts with what was typed, the rest completes the word; otherwise it follows an arrow.
  const MAX_HITS = 20;
  function typeahead(query, title) {
    if (!title) return {typed: query, rest: ''};
    if (!query.trim()) return {typed: query, rest: title};
    if (title.toLowerCase().startsWith(query.toLowerCase())) return {typed: query, rest: title.slice(query.length)};
    return {typed: query, rest: (/\s$/.test(query) ? '' : ' ') + '→ ' + title};
  }

  // ---- Boxes: the movements one day gets for one kind of work, in one loop microcycle ----
  function cellLifts(setup, grid, row, day) {
    const cells = (setup.loop[grid - 1] || {})[row] || {};
    return setup.lifts.filter(l => (cells[l.exercise_template_id] || []).includes(day));
  }

  function microLiftIds(setup, grid) {
    const ids = new Set();
    for (const cells of Object.values(setup.loop[grid - 1] || {})) for (const id of Object.keys(cells)) ids.add(id);
    return ids;
  }

  // A movement no box uses any more leaves the setup, so its list is what is actually trained.
  function pruneLifts(setup) {
    const used = new Set();
    for (const micro of setup.loop) for (const cells of Object.values(micro)) for (const id of Object.keys(cells)) used.add(id);
    setup.lifts = setup.lifts.filter(l => used.has(l.exercise_template_id));
  }

  // Adds a movement to one box: '' when done, otherwise why not (nothing changes).
  function addToCell(setup, grid, row, day, lift) {
    const id = lift.exercise_template_id, known = setup.lifts.some(l => l.exercise_template_id === id);
    if (!known && setup.lifts.length >= MAX_LIFTS) return 'Up to ' + MAX_LIFTS + ' movements in a program setup.';
    const inMicro = microLiftIds(setup, grid);
    if (!inMicro.has(id) && inMicro.size >= MAX_MICRO_LIFTS) return 'Up to ' + MAX_MICRO_LIFTS + ' movements in one microcycle.';
    if (!known) setup.lifts.push({exercise_template_id: id, title: lift.title});
    const cells = setup.loop[grid - 1][row] || (setup.loop[grid - 1][row] = {});
    const days = cells[id] || [];
    if (!days.includes(day)) cells[id] = days.concat(day).sort((x, y) => x - y);
    return '';
  }

  function removeFromCell(setup, grid, row, day, liftId) {
    const cells = setup.loop[grid - 1][row] || {};
    const days = (cells[liftId] || []).filter(d => d !== day);
    if (days.length) cells[liftId] = days; else delete cells[liftId];
    pruneLifts(setup);
  }

  // Swaps one box's movement in that box only, so a copied microcycle changes just what rotates. A starter's
  // "Choose" movement is filled in everywhere it is used. '' when done, otherwise why not (nothing changes).
  function swapInCell(setup, grid, row, day, oldId, lift) {
    if (oldId === lift.exercise_template_id) return '';
    const old = setup.lifts.find(l => l.exercise_template_id === oldId);
    if (old && old.choose && replaceLift(setup, oldId, lift)) return '';
    const before = clone(setup);
    removeFromCell(setup, grid, row, day, oldId);
    const why = addToCell(setup, grid, row, day, lift);
    if (why) Object.assign(setup, before);
    return why;
  }

  // A copy of one loop microcycle goes right after it; "Where are you now?" keeps pointing at the same one.
  function duplicateMicro(setup, grid) {
    if (setup.loop.length >= MAX_LOOP || !setup.loop[grid - 1]) return false;
    setup.loop.splice(grid, 0, clone(setup.loop[grid - 1]));
    if (setup.anchor && setup.anchor.grid > grid) setup.anchor.grid += 1;
    return true;
  }

  function removeMicroAt(setup, grid) {
    if (setup.loop.length < 2 || !setup.loop[grid - 1]) return false;
    setup.loop.splice(grid - 1, 1);
    if (setup.anchor && setup.anchor.grid > Math.min(grid, setup.loop.length)) setup.anchor.grid -= 1;
    pruneLifts(setup);
    return true;
  }

  function setDayCount(setup, n) {
    setup.day_count = n;
    const allowed = new Set(dayNumbers(n));
    for (const micro of setup.loop) for (const cells of Object.values(micro)) for (const [id, days] of Object.entries(cells)) {
      const kept = days.filter(d => allowed.has(d));
      if (kept.length) cells[id] = kept; else delete cells[id];
    }
  }

  function addMicro(setup) {
    if (setup.loop.length >= MAX_LOOP) return false;
    setup.loop.push(Object.fromEntries(setup.rows.map(r => [r, {}])));
    return true;
  }

  function removeMicro(setup) {
    return removeMicroAt(setup, setup.loop.length);
  }

  // The loop microcycle the latest saved microcycle matches, before the athlete answers.
  function suggestedGrid(setup, saved, latest) {
    const base = saved && saved.anchor ? Object.assign({}, setup, {anchor: saved.anchor}) : Object.assign({}, setup, {anchor: null});
    return gridFor(base, latest.cycle, latest.micro);
  }

  // What can be saved, or the reason it cannot.
  function problem(setup, latest) {
    if (!setup.lifts.length) return 'Add at least one movement.';
    if (setup.lifts.some(l => l.choose)) return 'Choose a movement for every dashed box.';
    if (!setup.loop.some(m => Object.values(m).some(c => Object.keys(c).length))) return 'Add a movement to at least one day.';
    if (latest && !setup.anchor) return 'Answer where you are now.';
    return '';
  }

  function body(setup) {
    return {style: setup.style, day_count: setup.day_count,
      lifts: setup.lifts.map(l => ({exercise_template_id: l.exercise_template_id, title: l.title})), rows: setup.rows,
      loop: setup.loop, anchor: setup.anchor};
  }

  function summary(saved, position) {
    const s = saved, n = s.loop.length;
    let text = STYLES[s.style].name + ' · ' + n + (n === 1 ? ' microcycle, repeated' : '-microcycle loop') + ' · '
      + s.day_count + ' days · ' + s.lifts.length + (s.lifts.length === 1 ? ' movement' : ' movements');
    if (n > 1 && position && position.next && position.next.grid)
      text += ' · next: micro ' + position.next.micro + ' follows loop microcycle ' + position.next.grid;
    return text;
  }

  // ---- Page ----
  // No popups: every change happens where it was clicked. Each box has its own +; movement search opens in
  // place of the control that asked for it; changes that clear work offer Undo instead of asking first.
  function mount(box, deps) {
    let data = null, draft = null, busy = false;
    let searching = null;   // {key, grid, row, day, replace}: the in-place movement search that is open
    let renaming = null;    // the Custom row name being edited in place
    let undo = null;        // {snapshot, where, text}: one step back, shown where the change was made
    let described = '', filling = false;  // the athlete's description of their program, while editing
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const btn = (text, fn, cls) => { const b = el('button', cls, text); b.type = 'button'; b.addEventListener('click', fn); return b; };
    const latest = () => data && data.position.latest;

    async function load() {
      try { data = await deps.api('/api/program-setup'); } catch (e) { box.replaceChildren(el('p', 'muted', e.message)); return; }
      render();
    }

    // Every edit goes through here: it drops any stale Undo and redraws.
    function edit(fn) { fn(); undo = null; render(); }
    function later() { setTimeout(() => { if (box.isConnected) render(); }, 0); }
    function undoable(where, text, fn) {
      const snapshot = draft ? clone(draft) : null;
      fn();
      undo = snapshot && hasWork(snapshot) ? {snapshot, where, text} : null;
      render();
    }
    function undoLink(where) {
      if (!undo || undo.where !== where) return null;
      const line = el('span', 'ps-undo', undo.text + ' ');
      line.append(btn('Undo', () => { draft = undo.snapshot; undo = null; render(); }, 'ps-link'));
      return line;
    }

    // A new setup starts with no style chosen: nothing is assumed until the athlete picks how they program.
    function startEdit() {
      if (!data.setup) { draft = {style: null, lifts: [], loop: []}; undo = null; render(); return; }
      draft = clone(data.setup);
      prepareAnchor();
      undo = null;
      render();
    }

    // The answer starts at the suggested loop microcycle; the athlete taps another if it is wrong.
    function prepareAnchor() {
      const l = latest();
      if (!l) { draft.anchor = null; return; }
      if (!draft.anchor || draft.anchor.cycle !== l.cycle || draft.anchor.micro !== l.micro) {
        const grid = Math.min(suggestedGrid(draft, data.setup, l), draft.loop.length);
        draft.anchor = {cycle: l.cycle, micro: l.micro, grid};
      }
      // The day starts at what was said before, moved on by what has been logged since.
      draft.anchor.day = l.finished ? null : Math.min(l.day || l.next_day || 1, draft.day_count);
    }

    function chooseStyle(style) {
      if (draft.style === style) return;
      searching = renaming = null;
      undoable('starters', 'Switched to ' + STYLES[style].name + '.', () => { draft = fresh(style); prepareAnchor(); });
    }

    // A starter replaces the draft, like switching style; lifts are matched to the athlete's library.
    async function chooseStarter(key) {
      if ((draft.starter || null) === key) return;
      const style = draft.style, starter = key && STARTERS[style].find(x => x.key === key);
      let catalog = [];
      if (key) { try { catalog = await deps.catalog(); } catch (e) { deps.message('Your exercise library could not be read, so choose each movement yourself.'); } }
      if (!draft || draft.style !== style) return;
      searching = renaming = null;
      undoable('starters', key ? 'Started from ' + starter.name + '.' : 'Cleared.', () => {
        draft = key ? fromStarter(style, key, catalog) : fresh(style);
        prepareAnchor();
      });
    }

    // The AI reads the description and fills in the whole setup, unsaved; Undo puts back what was there.
    async function fill() {
      const text = described.trim();
      if (!text) return deps.message('Describe your program first.');
      filling = true; render();
      try {
        let catalog = [];
        try { catalog = await deps.catalog(); } catch (e) { /* the AI uses the names as written; choose each movement */ }
        const result = await deps.draft(text, catalog.map(e => e.title).slice(0, 3000));
        if (!draft) return;
        searching = renaming = null;
        // No starter is shown as chosen: the setup came from the description.
        undoable('describe', 'Filled in from your description.', () => { draft = Object.assign(fromDraft(result, catalog), {starter: 'described'}); prepareAnchor(); });
        deps.message((result.trimmed ? 'Some of your description didn’t fit the setup and was left out. ' : '')
          + 'Check each microcycle, change anything that’s off, then save.');
      } catch (e) { deps.message(e.message); }
      finally { filling = false; render(); }
    }

    function renderDescribe() {
      const wrap = el('div', 'ps-describe'), input = el('textarea');
      input.rows = 3; input.maxLength = 4000; input.value = described;
      input.placeholder = 'Conjugate, 4 days. Day 1 max effort lower: rotate SSB box squat, deficit deadlift and good mornings. Day 2 max effort upper: floor press, 2-board, close-grip incline. Day 3 speed squats and pulls. Day 4 speed bench. Pull-ups on the upper days.';
      input.setAttribute('aria-label', 'Describe your program');
      input.addEventListener('input', () => { described = input.value; });
      input.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); fill(); } });
      const line = el('div', 'row ps-describe-line'), go = btn(filling ? 'Filling in…' : 'Fill in from this', fill);
      go.disabled = filling || busy;
      line.append(go);
      const undone = undoLink('describe');
      line.append(undone || el('span', 'muted', 'The AI fills in everything below. Nothing is saved until you press Save.'));
      wrap.append(el('h3', 'ps-label', 'Describe your program (optional)'), input, line);
      return wrap;
    }

    function cancel() {
      if (busy) return;
      const changed = hasWork(draft) && JSON.stringify(body(draft)) !== JSON.stringify(data.setup && body(data.setup));
      const snapshot = clone(draft);
      draft = null; searching = renaming = null; described = '';
      undo = changed ? {snapshot, where: 'card', text: 'Changes discarded.'} : null;
      render();
    }

    async function save() {
      const reason = problem(draft, latest());
      if (reason) return deps.message(reason);
      busy = true; render();
      try {
        data = await deps.api('/api/program-setup', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body(draft))});
        draft = null; searching = renaming = null; undo = null; described = '';
        deps.message('Program setup saved. The AI Coach uses it from your next message.');
      } catch (e) { deps.message(e.message); }
      finally { busy = false; render(); }
    }

    async function answer(grid) {
      const l = latest();
      busy = true; render();
      try {
        data = await deps.api('/api/program-setup/anchor', {method: 'PUT', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({cycle: l.cycle, micro: l.micro, grid})});
        deps.message('Saved: micro ' + l.micro + ' of cycle ' + l.cycle + ' follows loop microcycle ' + grid + '.');
      } catch (e) { deps.message(e.message); }
      finally { busy = false; render(); }
    }

    function render() {
      box.replaceChildren();
      if (!data) { box.append(el('p', 'muted', 'Loading your program setup…')); return; }
      if (draft) return renderEditor();
      const undone = undoLink('card');
      if (!data.setup) {
        box.classList.add('ps-start');
        const start = el('div', 'row');
        start.append(btn('Set up your program', startEdit, 'primary'));
        if (undone) start.append(undone);
        box.append(el('h2', null, 'Start here: set up your program'),
          el('p', 'muted', 'Tell the app how your main lifts rotate from one microcycle to the next. The AI Coach uses it to know where you are in your program.'),
          start);
        return;
      }
      box.classList.remove('ps-start');
      const line = el('div', 'row');
      const text = el('div', 'grow');
      text.append(el('h2', null, 'Program setup'), el('p', 'muted ps-summary', summary(data.setup, data.position)));
      line.append(text);
      if (undone) line.append(undone);
      line.append(btn('Edit', startEdit));
      box.append(line);
      if (data.position.ask) renderAsk();
    }

    // A new cycle: which loop microcycle does its latest microcycle follow?
    function renderAsk() {
      const l = latest(), n = data.setup.loop.length;
      const ask = el('div', 'ps-ask');
      ask.append(el('h3', null, 'Where are you now?'),
        el('p', 'muted', 'You’ve started cycle ' + l.cycle + '. Your latest microcycle is micro ' + l.micro
          + (l.name ? ' (' + l.name + ')' : '') + '. Which loop microcycle matches it? Until you answer, the loop starts again at 1.'));
      const choices = el('div', 'ps-grid-choices');
      for (let g = 1; g <= n; g++) {
        const b = btn(String(g), () => answer(g), g === l.grid ? 'on' : '');
        b.setAttribute('aria-label', 'Loop microcycle ' + g + (g === l.grid ? ', suggested' : ''));
        b.disabled = busy;
        choices.append(b);
      }
      ask.append(choices);
      box.append(ask);
    }

    function renderEditor() {
      const d = draft, preset = STYLES[d.style], l = latest();
      box.classList.remove('ps-start');
      box.append(el('h2', null, data.setup ? 'Edit your program setup' : 'Set up your program'));
      if (deps.draft) box.append(renderDescribe());
      box.append(el('h3', 'ps-label', 'How do you program?'));
      const styles = el('div', 'ps-styles');
      for (const [key, s] of Object.entries(STYLES)) {
        const b = btn(s.name, () => chooseStyle(key), key === d.style ? 'on' : '');
        b.setAttribute('aria-pressed', String(key === d.style));
        styles.append(b);
      }
      box.append(styles);
      if (!preset) {
        const actions = el('div', 'row ps-actions');
        actions.append(el('span', 'muted grow', 'Describe your program above, or pick the style closest to how you train. Each comes with starter programs you can change.'), btn('Cancel', cancel));
        box.append(actions);
        return;
      }
      box.append(el('p', 'muted', preset.about));
      const starters = STARTERS[d.style] || [], chosen = starters.find(x => x.key === d.starter);
      const startRow = el('div', 'ps-starters');
      startRow.append(el('span', 'muted', 'Start from:'));
      for (const [key, label] of [[null, 'Blank']].concat(starters.map(x => [x.key, x.name]))) {
        const on = (d.starter || null) === key, b = btn(label, () => chooseStarter(key), on ? 'on' : '');
        b.setAttribute('aria-pressed', String(on));
        startRow.append(b);
      }
      const undone = undoLink('starters');
      if (undone) startRow.append(undone);
      box.append(startRow);
      if (chosen) box.append(el('p', 'muted', chosen.about + ' Change anything you like.'));

      const settings = el('div', 'row ps-settings'), label = el('label', null, 'Days in a microcycle'), days = el('select');
      for (let n = 2; n <= 7; n++) { const o = el('option', null, String(n)); o.value = n; o.selected = n === d.day_count; days.append(o); }
      days.addEventListener('change', () => edit(() => { setDayCount(d, Number(days.value)); if (d.anchor && d.anchor.day > d.day_count) d.anchor.day = d.day_count; }));
      label.append(days); settings.append(label); box.append(settings);

      const nextGrid = l ? (d.anchor ? gridFor(d, l.cycle, l.micro + 1) : null) : gridFor(d, 1, 1);
      if (d.lifts.length) box.append(renderNext(nextGrid, l));
      box.append(el('p', 'muted', preset.howto + ' Click a movement to swap it in that box only, or × to take it out.'
        + ' Duplicate copies a microcycle, so you only change what rotates.'
        + (d.loop.length > 1 ? ' After the last microcycle, the loop starts again from the top.' : ' The same microcycle repeats every time.')));
      const grids = el('div', 'ps-grids');
      d.loop.forEach((micro, i) => grids.append(renderGrid(micro, i + 1, i + 1 === nextGrid)));
      box.append(grids);
      const bar = el('div', 'row ps-bar');
      const more = btn('+ Blank microcycle', () => edit(() => addMicro(d)), 'ps-small');
      more.disabled = d.loop.length >= MAX_LOOP;
      bar.append(more);
      const barUndo = undoLink('bar');
      if (barUndo) bar.append(barUndo);
      if (preset.rename) { const r = btn('+ Column', () => edit(() => addRow(d)), 'ps-small'); r.disabled = d.rows.length >= MAX_ROWS; bar.append(r); }
      box.append(bar);

      if (l) box.append(renderWhere(l));
      const coach = el('p', 'ps-coach');
      coach.append(el('strong', null, 'What the coach is told: '), preset.coach + (d.rows.length > 1 || preset.rename ? ' ' + ROW_NOTE : ''));
      box.append(coach);

      const actions = el('div', 'row ps-actions'), reason = problem(d, l), state = el('span', 'muted grow', reason);
      const saveBtn = btn('Save program setup', save, 'primary');
      saveBtn.disabled = busy || !!reason;
      actions.append(state, saveBtn, btn('Cancel', cancel));
      box.append(actions);
      focusPending();
    }

    function renderNext(grid, l) {
      const next = el('div', 'ps-next');
      if (grid == null) { next.append(el('p', 'muted', 'Answer where you are now to see what comes next.')); return next; }
      const micro = l ? l.micro + 1 : 1, cycle = l ? l.cycle : 1;
      next.append(el('h3', null, 'Up next: cycle ' + cycle + ', micro ' + micro + (draft.loop.length > 1 ? ' (loop microcycle ' + grid + ')' : '')));
      const byDay = lineupByDay(draft, grid);
      for (const [day, items] of Object.entries(byDay)) {
        const row = el('div', 'ps-next-day');
        row.append(el('b', null, 'Day ' + day), el('span', items.length ? null : 'muted', items.length ? items.join(', ') : 'no main lifts'));
        next.append(row);
      }
      return next;
    }

    // In-place movement search (#334): an input where the clicked control was and no list. The best match fills in
    // grey inside the box, Up/Down steps through the others, Enter takes it, Escape cancels; the row never grows.
    let focusTarget = null;
    function focusPending() { if (focusTarget) { const t = focusTarget; focusTarget = null; t.focus({preventScroll: true}); } }
    function openSearch(key, target) {
      searching = Object.assign({key, replace: null}, target);
      renaming = null;
      render();
    }
    function closeSearch() { if (searching) { searching = null; render(); } }
    function searchBox(placeholder) {
      const wrap = el('div', 'ps-search'), ghost = el('span', 'ps-ghost'), input = el('input'), count = el('span', 'ps-count');
      input.type = 'text'; input.placeholder = placeholder; input.autocomplete = 'off'; input.spellcheck = false;
      input.setAttribute('aria-label', placeholder);
      ghost.setAttribute('aria-hidden', 'true');
      count.setAttribute('aria-live', 'polite');
      wrap.append(ghost, input, count);
      const s = searching, exclude = new Set(cellLifts(draft, s.grid, s.row, s.day).map(x => x.exercise_template_id));
      let library = null, failed = false, hits = [], at = -1;
      function pick(exercise) {
        const lift = {exercise_template_id: exercise.id, title: exercise.title};
        searching = null;
        const why = s.replace ? swapInCell(draft, s.grid, s.row, s.day, s.replace, lift) : addToCell(draft, s.grid, s.row, s.day, lift);
        if (why) deps.message(why);
        undo = null; render();
      }
      // Before typing, Down steps through the movements already in the setup: a rotation reuses them.
      function find() {
        const query = input.value.trim(), own = draft.lifts.filter(l => !l.choose && !exclude.has(l.exercise_template_id))
          .map(l => ({id: l.exercise_template_id, title: l.title}));
        if (!query) hits = own;
        else if (library) hits = deps.find(library, query).filter(e => !exclude.has(e.id));
        else hits = own.filter(e => e.title.toLowerCase().includes(query.toLowerCase()));
        hits = hits.slice(0, MAX_HITS);
        at = query && hits.length ? 0 : -1;
        draw();
      }
      function draw() {
        const query = input.value, hit = hits[at], fill = typeahead(query, hit && hit.title);
        ghost.replaceChildren();
        if (fill.rest) ghost.append(el('span', 'ps-typed', fill.typed), document.createTextNode(fill.rest));
        wrap.classList.toggle('filled', !!fill.rest);
        input.title = hit ? hit.title : '';
        if (hit) count.textContent = hits.length > 1 ? (at + 1) + '/' + hits.length : '';
        else if (!query.trim()) count.textContent = hits.length ? '↓' : '';
        else count.textContent = library || failed ? 'No match' : '…';
      }
      function step(by) {
        if (!hits.length) return;
        at = at < 0 ? (by > 0 ? 0 : hits.length - 1) : (at + by + hits.length) % hits.length;
        draw();
      }
      input.addEventListener('input', find);
      input.addEventListener('keydown', e => {
        if (e.key === 'ArrowDown') { e.preventDefault(); step(1); }
        if (e.key === 'ArrowUp') { e.preventDefault(); step(-1); }
        if (e.key === 'Enter') { e.preventDefault(); if (hits[at]) pick(hits[at]); }
        if (e.key === 'Escape') { e.preventDefault(); closeSearch(); }
      });
      input.addEventListener('scroll', () => { ghost.scrollLeft = input.scrollLeft; });
      deps.library().then(lib => { library = lib; if (wrap.isConnected) find(); })
        .catch(err => { failed = true; deps.message(err.message); if (wrap.isConnected) draw(); });
      find();
      focusTarget = input;
      return wrap;
    }

    function renameBox(row) {
      const input = el('input', 'ps-rename');
      input.value = row; input.maxLength = ROW_CHARS; input.setAttribute('aria-label', 'Column name');
      let done = false;
      const finish = (keep, now) => {
        if (done) return; done = true;
        renaming = null;
        if (keep && input.value.trim() !== row && !renameRow(draft, row, input.value))
          deps.message('Column names must be different, and up to ' + ROW_CHARS + ' characters.');
        undo = null;
        if (now) render(); else later();
      };
      input.addEventListener('keydown', e => {
        if (e.key === 'Enter') { e.preventDefault(); finish(true, true); }
        if (e.key === 'Escape') { e.preventDefault(); finish(false, true); }
      });
      input.addEventListener('blur', () => finish(true, false));
      focusTarget = input;
      return input;
    }

    // One table per loop microcycle: days down the side, the kinds of work across the top and the movements in
    // the boxes, so reading across a line is one training day.
    function renderGrid(micro, grid, isNext) {
      const d = draft, preset = STYLES[d.style], wrap = el('div', 'ps-table-wrap'), table = el('table', 'ps-table');
      table.style.setProperty('--method-cols', String(d.rows.length));
      const colgroup = el('colgroup'); colgroup.append(el('col', 'ps-col-day'));
      for (let i = 0; i < d.rows.length; i++) colgroup.append(el('col', 'ps-col-method'));
      const title = el('div', 'ps-micro-head');
      title.append(el('span', 'ps-micro', 'Micro ' + grid));
      if (isNext) title.append(el('span', 'ps-tag', 'next'));
      const copy = btn('Duplicate', () => edit(() => duplicateMicro(d, grid)), 'ps-small');
      copy.setAttribute('aria-label', 'Duplicate micro ' + grid);
      copy.disabled = d.loop.length >= MAX_LOOP;
      if (copy.disabled) copy.title = 'Up to ' + MAX_LOOP + ' microcycles';
      title.append(copy);
      if (d.loop.length > 1) {
        const where = grid < d.loop.length ? 'grid|' + grid : 'bar';
        const remove = btn('Remove', () => undoable(where, 'Removed micro ' + grid + '.', () => removeMicroAt(d, grid)), 'ps-small ps-quiet');
        remove.setAttribute('aria-label', 'Remove micro ' + grid);
        title.append(remove);
      }
      const undone = undoLink('grid|' + grid);
      if (undone) title.append(undone);

      const head = el('tr');
      head.append(el('th', 'ps-corner'));
      for (const row of d.rows) {
        const cell = el('th', 'ps-method');
        if (preset.rename && renaming === row && grid === renamingGrid) cell.append(renameBox(row));
        else if (preset.rowTap || preset.rename) {
          const b = btn(row, () => {
            if (preset.rowTap) return edit(() => moveAllInto(d, grid, row));
            searching = null; renaming = row; renamingGrid = grid; render();
          }, 'ps-rowname');
          b.setAttribute('aria-label', preset.rowTap ? 'Move every lift in micro ' + grid + ' into ' + row : 'Rename ' + row);
          cell.append(b);
        } else cell.textContent = row;
        head.append(cell);
      }
      const thead = el('thead'); thead.append(head);

      const tbody = el('tbody');
      for (const day of dayNumbers(d.day_count)) {
        const tr = el('tr'), name = el('th', 'ps-day', 'Day ' + day);
        name.scope = 'row';
        tr.append(name);
        for (const row of d.rows) {
          const td = el('td'), cellBox = el('div', 'ps-cell'), where = 'micro ' + grid + ', day ' + day + (d.rows.length > 1 ? ', ' + row : '');
          for (const lift of cellLifts(d, grid, row, day)) {
            const id = lift.exercise_template_id, key = 'swap|' + grid + '|' + row + '|' + day + '|' + id;
            if (searching && searching.key === key) { cellBox.append(searchBox(lift.choose ? 'Find ' + lift.title : 'Swap ' + lift.title)); continue; }
            const chip = el('div', 'ps-chip' + (lift.choose ? ' choose' : ''));
            const b = btn(lift.choose ? 'Choose ' + lift.title : lift.title, () => openSearch(key, {grid, row, day, replace: id}), 'ps-chipname');
            b.setAttribute('aria-label', (lift.choose ? 'Choose a movement for ' : 'Swap ') + lift.title + ', ' + where);
            const x = btn('×', () => undoable('grid|' + grid, 'Removed ' + lift.title + ' from day ' + day + '.',
              () => removeFromCell(d, grid, row, day, id)), 'ps-x');
            x.setAttribute('aria-label', 'Take ' + lift.title + ' out of ' + where);
            chip.append(b, x);
            cellBox.append(chip);
          }
          const addKey = 'add|' + grid + '|' + row + '|' + day;
          if (searching && searching.key === addKey) cellBox.append(searchBox('Add to day ' + day));
          else {
            const add = btn('+', () => openSearch(addKey, {grid, row, day}), 'ps-plus');
            add.setAttribute('aria-label', 'Add a movement to ' + where);
            cellBox.append(add);
          }
          td.append(cellBox); tr.append(td);
        }
        tbody.append(tr);
      }

      table.append(colgroup, thead, tbody); wrap.append(table);
      const section = el('div', 'ps-micro-block' + (isNext ? ' next' : ''));
      section.append(title, wrap);
      return section;
    }
    let renamingGrid = null;

    function renderWhere(l) {
      const where = el('div', 'ps-where'), n = draft.loop.length;
      where.append(el('h3', null, 'Where are you now?'),
        el('p', 'muted', 'Your latest microcycle is cycle ' + l.cycle + ', micro ' + l.micro + (l.name ? ' (' + l.name + ')' : '')
          + '. Which of these microcycles matches it? The app counts forward from there.'));
      const choices = el('div', 'ps-grid-choices');
      for (let g = 1; g <= n; g++) {
        const on = draft.anchor && draft.anchor.grid === g;
        const b = btn(String(g), () => edit(() => { draft.anchor = Object.assign({}, draft.anchor, {cycle: l.cycle, micro: l.micro, grid: g}); }), on ? 'on' : '');
        b.setAttribute('aria-pressed', String(!!on));
        b.setAttribute('aria-label', 'Micro ' + l.micro + ' follows loop microcycle ' + g);
        choices.append(b);
      }
      where.append(choices);
      if (l.finished) {
        where.append(el('p', 'muted ps-where-day', 'You’ve finished every day of micro ' + l.micro + ', so you start micro ' + (l.micro + 1) + ' next.'));
        return where;
      }
      where.append(el('p', 'muted ps-where-day', 'Which day of micro ' + l.micro + ' are you on?'));
      const days = el('div', 'ps-grid-choices');
      dayNumbers(draft.day_count).forEach((day, i) => {
        const on = draft.anchor && draft.anchor.day === i + 1;
        const b = btn(String(day), () => edit(() => { draft.anchor = Object.assign({}, draft.anchor, {day: i + 1}); }), on ? 'on' : '');
        b.setAttribute('aria-pressed', String(!!on));
        b.setAttribute('aria-label', 'On day ' + day + ' of micro ' + l.micro);
        days.append(b);
      });
      where.append(days);
      return where;
    }

    // A click anywhere outside an open search closes it.
    document.addEventListener('pointerdown', e => {
      if (!searching || (e.target.closest && e.target.closest('.ps-search'))) return;
      searching = null;
      later();
    });
    root.addEventListener('beforeunload', e => { if (draft && hasWork(draft)) { e.preventDefault(); e.returnValue = ''; } });

    render();
    load();
    return {reload: load, editing: () => !!draft};
  }

  root.ProgramSetup = {STYLES, STARTERS, fromStarter, replaceLift, fresh, hasWork, gridFor, lineupByDay, setDays, moveAllInto, renameRow, addRow, removeLift,
    fromDraft, cellLifts, addToCell, removeFromCell, swapInCell, duplicateMicro, removeMicroAt,
    setDayCount, addMicro, removeMicro, suggestedGrid, problem, body, summary, typeahead, mount};
})(typeof window !== 'undefined' ? window : globalThis);
