/* Starting limits (#361): the offer, both forms, saving and Undo inside the Recoverable volume card.
   The suggestion rules live only here; the server checks and stores the numbers. A starting limit never
   changes a muscle's status. */
const StartingLimits = (() => {
  const MUSCLES = ['Quads', 'Glutes', 'Hamstrings', 'Chest', 'Lats', 'Back', 'Shoulders', 'Biceps', 'Triceps', 'Calves'];
  /* Usual weekly limits for intermediate lifters, from RP Strength's muscle guides:
     https://rpstrength.com/blogs/articles/<muscle>-hypertrophy-training-tips
     (quad, glute, hamstring, chest, back, side-delt, bicep, triceps, calves). RP has one figure for the whole
     back, used for both Lats and Back. Shoulders uses their side-delt figure. */
  const USUAL = {Quads: [14, 18], Glutes: [24, 30], Hamstrings: [8, 14], Chest: [16, 24], Lats: [20, 26], Back: [20, 26],
    Shoulders: [24, 30], Biceps: [20, 26], Triceps: [16, 20], Calves: [16, 24]};
  const LOWER = ['Quads', 'Glutes', 'Hamstrings', 'Calves'];
  const AREAS = {lower: {name: 'Lower body', eg: 'squats, deadlifts, lunges, leg curls'},
    upper: {name: 'Upper body', eg: 'presses, rows, pull-ups, arm work'}};
  const MIN = 1, MAX = 60, FEW = 6;
  const NO_LOG = {sets: {lower: null, upper: null}};

  // ── Suggestion rules (pure) ──
  const logged = (area, recent) => recent?.sets?.[area] ?? null;
  // Which rule sets an area's numbers: 'beat', 'bit', 'few', 'unsure' or 'middle'. The first that applies wins.
  function rule(area, answers, recent) {
    const r = answers[area] || {}, count = logged(area, recent);
    if (r.feel === 'beat') return 'beat';
    if (r.more === 'bit') return 'bit';
    if (count != null) return count < FEW ? 'few' : 'middle';
    return r.count === 'few' || r.count === 'unsure' ? r.count : 'middle';
  }
  function suggest(muscle, answers, recent) {
    const [low, high] = USUAL[muscle], why = rule(LOWER.includes(muscle) ? 'lower' : 'upper', answers, recent);
    if (why === 'beat') return Math.round(low * .75);
    return why !== 'middle' || (answers.slow || []).includes(muscle) ? low : Math.round((low + high) / 2);
  }
  function why(area, answers, recent) {
    return AREAS[area].name + {
      beat: " starts lower than usual, because it's still beat up from what you do now.",
      bit: ' starts at the low end, because a bit more was too much before.',
      few: " starts at the low end, because you haven't done much of it yet.",
      unsure: ' starts at the low end until the app has counted your sets.',
      middle: ' starts in the middle of the usual range, because you recover well.',
    }[rule(area, answers, recent)];
  }
  function questions(answers, recent) {
    const list = [];
    for (const [area, {name, eg}] of Object.entries(AREAS)) {
      const body = name.toLowerCase(), count = logged(area, recent), feel = answers[area]?.feel;
      if (count == null) list.push({area, field: 'count', title: 'In a normal week, how many ' + body + ' sets do you take to RPE 7 or higher?',
        help: "That's a set where you had 3 or fewer reps left. Think " + eg + '. A guess is fine.',
        options: [['few', 'Just a few', '1 to 5'], ['some', 'Some', '6 to 10'], ['lot', 'A lot', '11 to 20'], ['tons', 'A ton', 'More than 20'],
          ['unsure', "I'm not sure", 'No problem. The app will count them once you start logging.']]});
      list.push({area, field: 'feel', title: count == null ? 'How does your ' + body + ' respond to that?'
        : 'You took about ' + count + ' ' + body + (count === 1 ? ' set' : ' sets') + ' to RPE 7 or higher last week. How did you respond?',
        help: count == null ? '' : "Counted from your log, so you don't have to.",
        options: [['fresh', 'I bounce right back', 'Ready to go again in a day or two'],
          ['ok', 'A bit sore, but fine', 'Recovered by the next time I train it'],
          ['beat', 'Still beat up', "It hasn't recovered when I train it again"]]});
      if (feel && feel !== 'beat') list.push({area, field: 'more', title: 'Have you ever done more ' + body + ' work than that and paid for it?',
        help: 'Things like lifts going backwards, achy joints, or being tired all the time.',
        options: [['bit', 'Yes, with just a bit more'], ['much', 'Yes, but it took a lot more'], ['never', 'Not that I remember']]});
    }
    list.push({field: 'slow', title: 'Which muscles stay sore or tired the longest?', help: 'Tap all that apply, or just hit Next.'});
    return list;
  }

  // ── State. `view` is null (whatever `saved` calls for), 'offer', 'entered' or 'answers'; the last two are open forms. ──
  let root = null, changed = () => {}, view = null, back = null, offer = true, busy = false, scroll = false, error = '';
  let saved = null, previous = null, justSaved = false, recent = NO_LOG;
  let typed = {}, days = 4, answers = {}, nums = null, at = 0;
  const isForm = () => view === 'entered' || view === 'answers';
  // Open means the athlete is in the middle of a form that is on the page, so the card must not be redrawn.
  const isOpen = () => isForm() && !!root?.isConnected;

  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  function button(text, cls, click) {
    const b = node('button', text, cls);
    b.type = 'button';
    b.addEventListener('click', () => { if (!busy) click(b); });
    return b;
  }
  function heading(text) { const h = node('h3', text); h.tabIndex = -1; return h; }
  function actions(...buttons) { const box = node('div', null, 'sm-actions'); box.append(...buttons); return box; }
  function errorLine() { const p = node('p', error, 'sm-error'); p.setAttribute('role', 'alert'); return p; }
  const press = (b, on) => b.setAttribute('aria-pressed', String(on));

  // ── Moving between views ──
  function show(next) { view = next; error = ''; draw(true); }
  function leaveForm() { view = back; error = ''; draw(true); changed(); }
  function enter(kind) {
    if (!isForm()) {
      back = view;
      const limits = saved?.limits || {};
      typed = {}; days = 4; answers = {}; nums = null; at = 0;
      if (saved?.source === 'entered') {
        days = saved.days_per_week;
        for (const [m, l] of Object.entries(limits)) typed[m] = {low: String(l.low), high: l.high === l.low ? '' : String(l.high)};
      } else if (saved?.source === 'answers') {
        answers = structuredClone(saved.answers || {});
        nums = Object.fromEntries(Object.entries(limits).map(([m, l]) => [m, l.low]));
      }
    }
    if (kind === 'answers') return ask();
    show('entered');
  }
  async function fetchCurrent() {
    const res = await fetch('/api/starting-limits');
    if (!res.ok) throw Error('Starting limits unavailable');
    return res.json();
  }
  async function ask() {
    busy = true;
    try { recent = (await fetchCurrent()).recent || NO_LOG; } catch { recent = NO_LOG; }
    busy = false;
    at = nums ? questions(answers, recent).length : 0;
    show('answers');
  }
  // From Settings: the form that was saved, or the offer when there is none. A form already open is left alone.
  async function open() {
    if (!isForm() && !busy) {
      busy = true;
      try { saved = (await fetchCurrent()).saved; } catch { /* keep what the card last showed */ }
      busy = false;
      if (saved && saved.source !== 'dismissed') { view = null; await enter(saved.source); }
      else show('offer');
    }
    scroll = true;
    reveal();
  }
  function reveal() {
    if (!scroll || !root?.isConnected) return;
    scroll = false;
    root.scrollIntoView({block: 'start'});
  }

  // ── Saving ──
  async function send(method, body) {
    const res = await fetch('/api/starting-limits', {method, ...(body ? {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {})});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(Error('Save failed'), {shown: typeof data.detail === 'string' ? data.detail : ''});
    return data.saved;
  }
  async function store(method, body, done) {
    busy = true; error = '';
    try {
      const result = await send(method, body);
      done(result);
      view = null;
    } catch (e) {
      error = e.shown || "Couldn't save. Try again.";
    }
    busy = false;
    if (error) return showError();
    draw(true);
    changed();
  }
  // Only the message is added, so nothing typed or chosen is lost.
  function showError() {
    root.querySelector('.sm-error')?.remove();
    (root.querySelector('.sm-saved') || root.querySelector('.sm-box') || root).append(errorLine());
  }
  const save = body => store('PUT', body, result => { previous = saved; saved = result; justSaved = body.source !== 'dismissed'; });
  function undo() {
    const {source, days_per_week, limits, answers} = previous || {};
    store(previous ? 'PUT' : 'DELETE', previous && {source, days_per_week, limits, answers},
      result => { saved = result; previous = null; justSaved = false; });
  }
  function saveTyped() {
    const limits = {};
    for (const input of root.querySelectorAll('input')) {
      if (input.validity?.badInput) { error = input.getAttribute('aria-label') + ': type a number.'; return showError(); }
    }
    for (const m of MUSCLES) {
      const given = [typed[m]?.low, typed[m]?.high].filter(v => v != null && v !== '').map(Number);
      if (given.length) limits[m] = {low: Math.min(...given), high: Math.max(...given)};
    }
    if (!Object.keys(limits).length) { error = 'Fill in at least one muscle first.'; return showError(); }
    save({source: 'entered', days_per_week: days, limits, answers: null});
  }
  function saveAnswers() {
    // A count taken from the log is not an answer, so none is stored for that area.
    const area = a => ({count: logged(a, recent) == null ? answers[a]?.count ?? null : null, feel: answers[a]?.feel, more: answers[a]?.more ?? null});
    save({source: 'answers', days_per_week: null, limits: Object.fromEntries(MUSCLES.map(m => [m, {low: nums[m], high: nums[m]}])),
      answers: {lower: area('lower'), upper: area('upper'), slow: answers.slow || []}});
  }

  // ── Views ──
  function offerView() {
    const box = node('div', null, 'sm-box');
    box.append(heading('Know how much each muscle can handle?'),
      node('p', 'The app learns your limits as you train, but that takes a while. Give it a head start.'),
      actions(button('I know my numbers', 'btn btn-primary', () => enter('entered')),
        button('Ask me a few questions', 'btn btn-secondary', () => enter('answers')),
        button('Not now', 'sm-link', () => save({source: 'dismissed'}))));
    return box;
  }
  function savedView() {
    const line = node('div', null, 'sm-saved');
    if (saved.source === 'dismissed') {
      line.append(button('Add my limits', 'sm-link', () => show('offer')));
      return line;
    }
    const text = node('span', justSaved ? 'Saved.' : 'Your starting point is set.');
    text.setAttribute('role', 'status');
    line.append(text);
    if (justSaved) line.append(button('Undo', 'sm-link', undo));
    line.append(button('Edit', 'sm-link', () => enter(saved.source)));
    return line;
  }
  function typedView() {
    const box = node('div', null, 'sm-box sm-know'), row = node('div', null, 'sm-days'), label = node('span', 'Training days a week');
    label.id = 'starting-limits-days';
    const group = node('span', null, 'btn-group');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-labelledby', label.id);
    const choices = [2, 3, 4, 5, 6, 7].map(d => button(String(d), null, () => { days = d; mark(); }));
    const mark = () => choices.forEach((b, i) => { b.className = i + 2 === days ? 'active' : ''; press(b, i + 2 === days); });
    mark();
    group.append(...choices);
    row.append(label, group);
    const list = node('ul', null, 'sm-list');
    for (const m of MUSCLES) {
      const item = node('li');
      const field = (key, name) => {
        const input = node('input');
        Object.assign(input, {type: 'number', min: '0', max: String(MAX), step: '0.5', inputMode: 'decimal', value: typed[m]?.[key] ?? ''});
        input.setAttribute('aria-label', m + ', ' + name);
        input.addEventListener('input', () => { (typed[m] ??= {})[key] = input.value; root.querySelector('.sm-error')?.remove(); });
        return input;
      };
      item.append(node('b', m), field('low', 'lowest'), node('span', 'to'), field('high', 'highest'));
      list.append(item);
    }
    box.append(heading('Your maximum hard sets a week'),
      node('p', 'Count sets that were hard: RPE 7 or higher, about 3 reps or fewer left. A lift counts as a full set for its main muscle and half a set for the others. Fill in only the muscles you know. One number is fine.'),
      row, list, actions(button('Save', 'btn btn-primary', saveTyped), button('Cancel', 'btn btn-secondary', leaveForm),
        button('Ask me a few questions instead', 'sm-link', () => enter('answers'))));
    return box;
  }
  function answer(q, value) {
    const r = answers[q.area] ??= {};
    if (r[q.field] !== value) { r[q.field] = value; nums = null; }
    if (q.field === 'feel' && value === 'beat') delete r.more;
    at++;
    show('answers');
  }
  const goBack = () => { if (!at) return leaveForm(); at--; show('answers'); };
  function questionView(q) {
    const box = node('div', null, 'sm-box q-box');
    box.append(node('div', q.area ? AREAS[q.area].name : 'Last one', 'q-step'), heading(q.title));
    if (q.help) box.append(node('p', q.help));
    if (q.area) {
      const options = node('div', null, 'q-opts');
      for (const [value, text, detail] of q.options) {
        const b = button(text, 'q-opt', () => answer(q, value));
        if (detail) b.append(node('small', detail));
        press(b, answers[q.area]?.[q.field] === value);
        options.append(b);
      }
      box.append(options, actions(button(at ? 'Back' : 'Cancel', 'btn btn-secondary', goBack)));
      return box;
    }
    const chips = node('div', null, 'q-chips');
    for (const m of MUSCLES) {
      const b = button(m, 'q-opt', () => {
        const slow = answers.slow || [], on = !slow.includes(m);
        answers.slow = on ? [...slow, m] : slow.filter(x => x !== m);
        nums = null;
        press(b, on);
      });
      press(b, (answers.slow || []).includes(m));
      chips.append(b);
    }
    box.append(chips, actions(button('Next', 'btn btn-primary', () => { at++; show('answers'); }), button('Back', 'btn btn-secondary', goBack)));
    return box;
  }
  function resultView() {
    nums = Object.fromEntries(MUSCLES.map(m => [m, nums?.[m] ?? suggest(m, answers, recent)]));
    const box = node('div', null, 'sm-box q-box'), list = node('ul', null, 'q-nums'), outputs = {}, slow = answers.slow || [];
    const bump = (m, by) => { nums[m] = Math.max(MIN, Math.min(MAX, nums[m] + by)); outputs[m].textContent = String(nums[m]); };
    const all = by => MUSCLES.forEach(m => bump(m, by));
    for (const m of MUSCLES) {
      const item = node('li'), less = button('−', null, () => bump(m, -1)), more = button('+', null, () => bump(m, 1));
      less.setAttribute('aria-label', m + ', one less');
      more.setAttribute('aria-label', m + ', one more');
      outputs[m] = node('output', String(nums[m]));
      item.append(node('b', m), less, outputs[m], more);
      list.append(item);
    }
    const reasons = Object.keys(AREAS).map(a => why(a, answers, recent));
    if (slow.length) reasons.push('No higher than the low end for ' + slow.join(', ') + ', because of what stays sore.');
    box.append(heading("Here's a starting limit for each muscle. Sound right?"),
      node('p', "The most hard sets a week you can probably recover from, based on what's usual for lifters with a few years of training."),
      node('p', reasons.join(' ')),
      actions(button('Sounds right', 'btn btn-primary', saveAnswers), button('I can handle more', 'btn btn-secondary', () => all(2)),
        button("That's too much", 'btn btn-secondary', () => all(-2))),
      list, node('p', 'This is only a starting point. Once your training shows your real limit, that replaces it.'),
      actions(button('Back', 'btn btn-secondary', goBack)));
    return box;
  }

  let drawn = '';
  const key = () => [view, offer, saved?.source, saved?.saved_at, justSaved].join('|');
  function draw(focus) {
    if (!root) return;
    drawn = key();
    let content = null;
    if (view === 'entered') content = typedView();
    else if (view === 'answers') { const q = questions(answers, recent)[at]; content = q ? questionView(q) : resultView(); }
    else if (view === 'offer' || (!saved && offer)) content = offerView();
    else if (saved) content = savedView();
    root.replaceChildren(...(content ? [content] : []));
    if (focus) (root.querySelector('h3') || root.querySelector('button'))?.focus({preventScroll: true});
  }

  /* The card's panel. `starting` is the saved value (null when there is none), `showOffer` is false when training has
     already shown every muscle's range, and `onChange` reloads the card after a save, a cancel or an Undo. */
  function panel(starting, showOffer, onChange) {
    root ??= node('div', null, 'sm-panel');
    changed = onChange;
    offer = showOffer;
    if (!isForm()) {
      if (starting?.saved_at !== saved?.saved_at) { justSaved = false; previous = null; }
      saved = starting;
    }
    if (drawn !== key()) draw();
    if (scroll) setTimeout(reveal);
    return root;
  }

  return {panel, open, isOpen, suggest, why, questions};
})();
