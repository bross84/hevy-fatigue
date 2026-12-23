/* Recoverable volume card (#340): hard sets, status and MRV range per muscle group trained in the last
   microcycle's worth of sessions. Read-only; it never changes a plan. Statuses are provisional rules. */
const RecoverableVolume = (() => {
  const STATUS = {past_limit: 'Past your limit', near_limit: 'Near your limit',
    recovering_fine: 'Recovering fine', not_enough_data: 'Not enough data yet'};
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  const shortDate = iso => new Date(String(iso).slice(0, 10) + 'T00:00:00').toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
  const sets = value => { const whole = Math.floor(value); return value === whole ? String(whole) : (whole || '') + '½'; };

  function signLabel(sign) {
    if (sign.kind === 'e1rm_drop') return 'estimated max down ' + Number(sign.drop_pct).toFixed(1) + '% on ' + sign.title;
    if (sign.kind === 'tired') return 'high tiredness or poor recovery';
    if (sign.kind === 'soreness') return 'high soreness';
    if (sign.kind === 'joint_above_usual') return sign.region + ' joints above your usual';
    return String(sign.kind || '').replaceAll('_', ' ');
  }

  function fatigueLine(training) {
    const today = training?.today?.recommendation_v2;
    return today?.data_sufficient && today.smoothed_score != null
      ? 'Whole-body fatigue today is ' + Number(today.smoothed_score).toFixed(1) + ' / 20 (lower is fresher), shown for context only.' : null;
  }

  const span = r => r.low === r.high ? sets(r.low) : sets(r.low) + '–' + sets(r.high);
  const startLine = limit => (limit.source === 'answers' ? 'Starting limit: about ' : 'You entered ') + span(limit);
  // The limit drawn on a row's bar: the learned range, else the starting limit (#361), which never sets a status.
  const marked = row => row.range || row.starting_limit;

  // "Squat", "A and B", "A, B and C", then "A, B, C and 2 more".
  function liftList(titles) {
    const shown = titles.slice(0, 3);
    if (titles.length > 3) return shown.join(', ') + ' and ' + (titles.length - 3) + ' more';
    return shown.length < 2 ? shown.join('') : shown.slice(0, -1).join(', ') + ' and ' + shown.at(-1);
  }

  function help(rows, open) {
    const details = node('details', null, 'today-grid-note');
    details.open = open;
    details.append(node('summary', 'How to read this'));
    details.append(node('p', 'A brighter muscle or longer bar means more hard sets, not that you are closer to a limit. A grey track appears only on a muscle with a limit to show. Amber is near your limit and red is past it.'));
    details.append(node('p', 'Hard sets are working sets at RPE 7 or higher. A lift counts a full set for its main muscle and half a set for its others.'));
    details.append(node('p', 'A muscle is near its limit when fatigue signs show up in its last two sessions, or two different signs show up in the latest one. It is past its limit when the latest session has two or more different signs and the one before had at least one.'));
    details.append(node('p', 'Signs are a drop in estimated max, high tiredness or poor recovery, joints above your usual, and high soreness. These are provisional rules, not proven limits.'));
    if (!rows.some(r => r.range)) details.append(node('p', 'Once a muscle has gone past its limit twice in 12 months, this card also marks how many hard sets it took.'));
    else details.append(node('p', 'The striped part of a bar is the range of hard sets where that muscle went past its limit in the last 12 months.'));
    if (rows.some(r => !r.range && r.starting_limit)) details.append(node('p', 'The white mark or dashed outline is your starting limit or the number you entered. It never marks a muscle as past its limit. Once training shows your real range, that replaces it.'));
    return details;
  }

  /* Body figure, drawn here so nothing is fetched. Each shape is the left half; the right half is its mirror.
     Shapes with a muscle name light up; the rest are plain body. */
  const LIMB = [[null, 'M19 101C15 112 13 124 13 135L20 137C25 126 29 113 30 100C26 103 22 103 19 101Z'],
    [null, 'M13 138C10 145 11 153 14 157C18 158 21 150 20 140Z'], [null, 'M40 256L48 256L50 264C45 268 36 268 35 264Z']];
  const HEAD = '<ellipse class="rv-body" cx="60" cy="17" rx="10.5" ry="13.5"/><path class="rv-body" d="M54 30C57 33 63 33 66 30L68 40L60 44L52 40Z"/>';
  const FRONT = [...LIMB,
    [null, 'M53 36L51 42L39 45C45 42 50 40 53 36Z'],
    ['Shoulders', 'M37 47C27 47 22 55 22 67C27 67 33 63 36 56L43 47Z'],
    ['Chest', 'M58.5 48L45 47C40 52 37 58 36 65C39 74 49 77 58.5 72Z'],
    ['Biceps', 'M22 70C19 79 18 89 20 98C24 101 29 99 31 94C33 84 35 75 34 66C31 69 26 70 22 70Z'],
    [null, 'M58.5 76C54 79 49 79 45 78L46 100C47 112 52 122 58.5 126Z'],
    [null, 'M42 77L37 72C37 83 39 95 38 108L44 116C43 102 43 88 42 77Z'],
    [null, 'M38 112L45 120C49 126 54 129 58.5 130L58.5 143C50 139 40 133 34 128Z'],
    ['Quads', 'M33 132C29 151 30 173 36 192C41 197 50 197 52 191C56 175 58.5 161 57.5 146C49 143 40 138 33 132Z'],
    [null, 'M37 197C41 201 48 201 51 196L51 205C47 209 41 209 37 205Z'],
    [null, 'M36 209C33 223 36 241 40 254L48 254C52 239 53 223 51 209C46 213 41 213 36 209Z']];
  const BACK = [...LIMB,
    ['Back', 'M58.5 41L53 38C49 43 43 46 38 47L49 59L58.5 84Z'],
    ['Back', 'M36 48C27 48 22 56 22 67C28 67 34 64 39 59L46 58Z'],
    ['Back', 'M47 61L40 61C37 65 36 69 36 71C43 74 50 78 56 84Z'],
    ['Lats', 'M35 74C36 86 40 99 46 109L52 105C55 98 56 92 56 87C50 81 42 78 35 74Z'],
    ['Back', 'M58.5 89C57 98 54 106 48 112C50 117 54 120 58.5 121Z'],
    ['Triceps', 'M22 70C19 79 18 89 20 98C24 101 29 99 31 94C33 84 35 75 34 68C31 70 26 71 22 70Z'],
    [null, 'M37 90C39 99 38 107 37 114L46 118L45 112C41 105 38 98 37 90Z'],
    ['Glutes', 'M37 117C32 125 31 135 34 143C42 151 52 149 58.5 142L58.5 124C52 123 44 121 37 117Z'],
    ['Hamstrings', 'M33 148C30 163 32 179 36 194C41 198 49 198 52 193C56 179 58.5 163 57.5 148C50 154 40 154 33 148Z'],
    ['Calves', 'M36 200C31 212 33 226 39 236C43 239 48 239 50 235C54 224 54 210 51 199C46 204 41 204 36 200Z'],
    [null, 'M40 241L48 241L48 254L41 254Z']];

  // Only the fixed names above and numbers worked out here reach this markup, never text from the server.
  function figure(view, shapes, byMuscle, most) {
    const half = shapes.map(([muscle, d]) => {
      const row = byMuscle[muscle];
      if (!row) return '<path class="rv-body" d="' + d + '"/>';
      return '<path class="rv-muscle ' + flag(row) + '" data-muscle="' + muscle + '" style="--heat:' + heat(row, most) + '%" d="' + d + '"/>';
    }).join('');
    const box = node('div', null, 'rv-figure');
    box.innerHTML = '<svg viewBox="6 0 108 270" aria-hidden="true" focusable="false">' + HEAD + '<g>' + half
      + '</g><g transform="translate(120 0) scale(-1 1)">' + half + '</g></svg>';
    box.append(node('span', view));
    return box;
  }
  const flag = row => row.status === 'past_limit' ? 'rv-past' : row.status === 'near_limit' ? 'rv-near' : '';
  // Capped well short of solid, so the most-trained muscle never looks full.
  const heat = (row, most) => row.hard_sets > 0 && most > 0 ? Math.round(15 + 40 * (row.hard_sets / most) ** 1.3) : 0;

  function headline(rows) {
    const named = status => rows.filter(r => r.status === status).map(r => r.muscle).join(', ');
    const box = node('div', null, 'rv-headline');
    for (const [status, cls] of [['past_limit', 'rv-past'], ['near_limit', 'rv-near']]) {
      if (named(status)) box.append(node('p', named(status) + ': ' + STATUS[status].toLowerCase(), cls));
    }
    if (!box.children.length) {
      const fine = rows.filter(r => r.status === 'recovering_fine').length;
      if (!fine) box.append(node('p', STATUS.not_enough_data));
      else box.append(node('p', fine === rows.length ? 'Everything is recovering fine' : fine + ' of ' + rows.length + ' muscles recovering fine', 'rv-fine'));
    }
    return box;
  }

  // The track is this share of a row, so the longest bar never looks full and its number fits after it.
  const TRACK = 0.62;
  function bars(rows, most) {
    const at = value => most > 0 ? 100 * value / most : 0;
    const list = node('ul', null, 'rv-bars');
    for (const row of rows) {
      const item = node('li', null, 'rv-row ' + flag(row));
      item.setAttribute('data-muscle', row.muscle);
      const line = node('div', null, 'rv-line'), plot = node('div', null, 'rv-plot');
      const limit = marked(row);
      const track = node('div', null, limit ? 'rv-track rv-limited' : 'rv-track'), fill = node('div', null, 'rv-fill');
      track.setAttribute('aria-hidden', 'true');
      fill.style.setProperty('width', at(row.hard_sets).toFixed(1) + '%');
      track.append(fill);
      if (limit) {
        const zone = node('div', null, row.range ? 'rv-zone' : 'rv-zone rv-start' + (limit.low === limit.high ? ' rv-one' : ''));
        zone.style.setProperty('left', at(limit.low).toFixed(1) + '%');
        zone.style.setProperty('width', at(limit.high - limit.low).toFixed(1) + '%');
        track.append(zone);
      }
      // The number follows the bar, or the limit mark when that reaches further.
      const count = node('span', null, 'rv-count');
      count.style.setProperty('left', (TRACK * at(Math.max(row.hard_sets, limit?.high ?? 0))).toFixed(1) + '%');
      count.append(node('strong', sets(row.hard_sets)), node('small', row.method === 'all_sets_rpe_missing' ? 'all sets (RPEs missing)' : row.hard_sets === 1 ? 'hard set' : 'hard sets'));
      plot.append(track, count);
      const state = node('span', (row.status === 'recovering_fine' ? '✓ ' : '') + (STATUS[row.status] || STATUS.not_enough_data),
        row.status === 'recovering_fine' ? 'rv-state rv-fine' : 'rv-state');
      line.append(node('span', row.muscle, 'rv-name'), plot, state);
      item.append(line);
      for (const session of row.signs) {
        const labels = [...new Set(session.signs.map(signLabel))];
        item.append(node('div', shortDate(session.date) + ': ' + labels.join(', '), 'rv-detail'));
      }
      if (row.range) {
        const lifts = row.range_lifts?.length ? ', with ' + liftList(row.range_lifts) : '';
        item.append(node('div', 'Went past your limit at ' + span(row.range) + ' before' + lifts, 'rv-detail'));
      } else if (row.starting_limit) item.append(node('div', startLine(row.starting_limit), 'rv-detail'));
      list.append(item);
    }
    return list;
  }

  // Pointing at a bar or a muscle picks out the same muscle in both places.
  function link(body) {
    const pick = muscle => {
      body.classList.toggle('rv-picking', !!muscle);
      for (const el of body.querySelectorAll('[data-muscle]')) el.classList.toggle('rv-picked', !!muscle && el.getAttribute('data-muscle') === muscle);
    };
    body.addEventListener('mouseover', e => pick(e.target.closest?.('[data-muscle]')?.getAttribute('data-muscle')));
    body.addEventListener('mouseleave', () => pick(null));
  }

  // With no bars to put them on, the saved starting limits are listed as given, per week.
  function weekly(starting) {
    const given = Object.entries(starting?.limits || {});
    if (!given.length) return [];
    const list = node('ul', null, 'rv-bars rv-weekly');
    for (const [muscle, limit] of given) {
      const item = node('li', null, 'rv-row'), top = node('div', null, 'rv-row-top');
      top.append(node('span', muscle, 'rv-name'));
      item.append(top, node('div', startLine({...limit, source: starting.source}) + ' a week', 'rv-detail'));
      list.append(item);
    }
    return [list];
  }

  let reload = () => {};
  const RANK = {past_limit: 0, near_limit: 1};
  function render(card, data, training) {
    const open = !!card.querySelector('details')?.open;
    const title = node('h2', 'Recoverable volume', 'dashboard-card-title');
    title.id = 'dashboard-volume-title';
    // Without the `starting` key (an older or failed read) the card is drawn as if starting limits did not exist.
    const starts = data?.starting !== undefined && typeof StartingLimits !== 'undefined';
    const panel = starts ? [StartingLimits.panel(data.starting, !data.rows.length || data.rows.some(r => !r.range), () => reload())] : [];
    const place = (...nodes) => {
      // Moving the panel into the redrawn card drops keyboard focus, so put it back.
      const focused = panel[0]?.contains(document.activeElement) ? document.activeElement : null;
      card.replaceChildren(title, ...panel, ...nodes);
      focused?.focus({preventScroll: true});
    };
    const empty = text => place(node('div', text, 'today-chart-empty'), ...(starts ? weekly(data.starting) : []));
    if (!data) return empty('Recoverable volume is unavailable right now.');
    if (data.status === 'no_microcycle') return empty('Set up a microcycle to see hard sets per muscle.');
    if (!data.rows.length) return empty('No recent training to count yet.');
    // Flagged muscles first, then the most hard sets. Ties keep the usual muscle order.
    const rows = [...data.rows].sort((a, b) => (RANK[a.status] ?? 2) - (RANK[b.status] ?? 2) || b.hard_sets - a.hard_sets);
    const most = Math.max(...rows.map(r => Math.max(r.hard_sets, marked(r)?.high ?? 0)));
    const byMuscle = Object.fromEntries(rows.map(r => [r.muscle, r]));
    const lines = [data.session_count === 1 ? 'Your last training session.' : 'Your last ' + data.session_count + ' training sessions.'];
    if (data.break_days) lines.push(data.break_days + ' days off since then, so earlier fatigue signs are set aside.');
    lines.push(rows.some(marked) ? 'Bars compare how much you did. A grey track means that muscle has a limit marked.'
      : 'Bars compare how much you did. No limit has been found yet.');
    const fatigue = fatigueLine(training);
    if (fatigue) lines.push(fatigue);
    const body = node('div', null, 'rv'), figures = node('div', null, 'rv-figures'), main = node('div', null, 'rv-main');
    figures.append(figure('Front', FRONT, byMuscle, most), figure('Back', BACK, byMuscle, most));
    main.append(headline(rows), node('p', lines.join(' '), 'rv-context'), bars(rows, most));
    body.append(figures, main);
    link(body);
    place(body, help(rows, open));
  }

  let request = 0;
  async function load(card, loadTraining) {
    if (!card) return;
    reload = () => load(card, loadTraining);
    const mine = ++request;
    const [data, training] = await Promise.all([
      fetch('/api/recoverable-volume').then(r => { if (!r.ok) throw Error('Recoverable volume unavailable'); return r.json(); }).catch(() => null),
      Promise.resolve().then(loadTraining).catch(() => null),
    ]);
    // This also runs on every window focus: a half-finished form must not be redrawn. It reloads the card when it closes.
    if (mine !== request || (typeof StartingLimits !== 'undefined' && StartingLimits.isOpen())) return;
    render(card, data, training);
  }

  return {load, render};
})();
