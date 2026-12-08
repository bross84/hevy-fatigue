/* Week in review (Dashboard card): a computed, no-AI summary of the finished microcycle, from
   coaching.weekly_review (host) and the logging app's weekly-call status. It never starts a call;
   that only happens when the athlete taps Plan next week (a later step). */
const WeeklyReview = (() => {
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  const PATTERN_ORDER = ['push', 'pull', 'knee', 'hip'];
  const PATTERN_LABEL = {push: 'Push', pull: 'Pull', knee: 'Knee', hip: 'Hip'};

  const shortDate = iso => new Date(iso + 'T00:00:00').toLocaleDateString(undefined, {day: 'numeric', month: 'short'});
  const dateRange = (first, last) => first === last ? shortDate(first) : shortDate(first) + ' – ' + shortDate(last);
  const rangeText = range => range.min === range.max ? String(range.min) : range.min + '–' + range.max;

  async function getJSON(path) {
    const response = await fetch(path);
    if (!response.ok) throw new Error('Week in review unavailable');
    return response.json();
  }

  async function postJSON(path, body) {
    const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That weekly call request failed.');
    return data;
  }

  async function pickCall() {
    const due = await getJSON(trainingUrl('/api/weekly-call'));
    if (due) return due;
    return getJSON(trainingUrl('/api/weekly-call?latest=1'));
  }

  function tile(label, value, sub) {
    const t = node('div', null, 'wr-tile');
    t.append(node('p', label, 'wr-tile-label'), node('p', value, 'wr-tile-value'));
    if (sub) t.append(node('p', sub, 'wr-tile-sub'));
    return t;
  }

  function sessionsTile(m) {
    if (m.planned_sessions == null) return tile('Sessions', '—', 'No plan on record');
    const t = tile('Sessions', m.completed_sessions + ' / ' + m.planned_sessions, null);
    const bar = node('div', null, 'wr-session-bar');
    bar.setAttribute('aria-label', m.completed_sessions + ' trained, ' + m.skipped_sessions + ' skipped, ' +
      m.pending_sessions + ' pending of ' + m.planned_sessions + ' sessions');
    for (let i = 0; i < m.completed_sessions; i++) bar.append(node('span', null, 'wr-seg wr-seg-trained'));
    for (let i = 0; i < m.skipped_sessions; i++) bar.append(node('span', null, 'wr-seg wr-seg-skipped'));
    for (let i = 0; i < m.pending_sessions; i++) bar.append(node('span', null, 'wr-seg wr-seg-pending'));
    t.append(bar);
    return t;
  }

  function setsTile(m) {
    const sub = m.sets_delta == null ? null : (m.sets_delta > 0 ? '+' : '') + m.sets_delta + ' vs last full week';
    return tile('Working sets', String(m.working_sets), sub);
  }

  function checkinsTiles(checkins) {
    const tiredness = checkins.tiredness ? tile('Tiredness', rangeText(checkins.tiredness), checkins.tiredness.word)
      : tile('Tiredness', '—', 'No check-ins');
    const jointsSub = checkins.joints ? checkins.joints.word + (checkins.joints.no_flags ? ', no flags' : '') : 'No check-ins';
    const joints = tile('Joints', checkins.joints ? rangeText(checkins.joints) : '—', jointsSub);
    return [tiredness, joints];
  }

  function microcyclesChart(list) {
    const wrap = node('div');
    wrap.append(node('p', 'Sets per microcycle', 'wr-h'));
    const scale = Math.max(1, ...list.map(m => m.working_sets));
    const bars = node('div', null, 'wr-micro-bars');
    const labels = node('div', null, 'wr-micro-labels');
    for (const m of list) {
      const col = node('div', null, 'wr-micro-col');
      const bar = node('div', null, 'wr-micro-bar' + (m.current ? ' wr-micro-current' : '') + (m.skipped_sessions ? ' wr-micro-skipped' : ''));
      bar.style.height = Math.max(4, Math.round(m.working_sets / scale * 90)) + 'px';
      bar.setAttribute('aria-label', m.name + ': ' + m.working_sets + ' sets' + (m.skipped_sessions ? ' (a session was skipped)' : ''));
      col.append(node('div', String(m.working_sets), 'wr-micro-value'), bar);
      bars.append(col);
      labels.append(node('span', m.name, 'wr-micro-label'));
    }
    wrap.append(bars, labels);
    if (list.some(m => m.skipped_sessions)) wrap.append(node('p', 'Striped = a session was skipped', 'wr-note'));
    return wrap;
  }

  function stressRows(stress) {
    const wrap = node('div');
    wrap.append(node('p', 'Stress vs your usual', 'wr-h'));
    for (const p of PATTERN_ORDER) {
      const row = stress[p];
      const line = node('div', null, 'wr-stress-row');
      line.append(node('span', PATTERN_LABEL[p]));
      const track = node('div', null, 'wr-stress-track');
      if (row.provisional || row.median == null) {
        track.setAttribute('aria-label', PATTERN_LABEL[p] + ': usual stress level not set yet');
        line.append(track, node('span', 'Usual not set yet', 'wr-stress-status wr-stress-status-low'));
      } else {
        const scale = Math.max(row.latest, row.median * 2, 0.0001);
        const bar = node('div', null, 'wr-stress-bar wr-stress-bar-' + row.label.toLowerCase());
        bar.style.width = Math.min(100, row.latest / scale * 100) + '%';
        const tick = node('div', null, 'wr-stress-tick');
        tick.style.left = Math.min(100, row.median / scale * 100) + '%';
        track.append(bar, tick);
        track.setAttribute('aria-label', PATTERN_LABEL[p] + ': latest ' + row.latest + ', usual ' + row.median + ', ' + row.label);
        const status = row.label + (row.high_streak >= 2 ? ' · ' + row.high_streak + ' wks' : '');
        line.append(track, node('span', status, 'wr-stress-status wr-stress-status-' + row.label.toLowerCase()));
      }
      wrap.append(line);
    }
    wrap.append(node('p', 'Line = your usual level', 'wr-note'));
    return wrap;
  }

  function legendItem(cls, text) {
    const item = node('span', null, 'wr-trend-legend-item');
    item.append(node('span', null, 'wr-swatch wr-swatch-' + cls), node('span', text));
    return item;
  }

  function trendsBlock(trends) {
    const wrap = node('div');
    wrap.append(node('p', 'Lift trends', 'wr-h'));
    const counts = trends.counts;
    const total = Math.max(1, counts.progressing + counts.flat + counts.declining + counts.insufficient_evidence);
    const bar = node('div', null, 'wr-trend-bar');
    for (const [key, cls] of [['progressing', 'progressing'], ['flat', 'flat'], ['declining', 'declining'], ['insufficient_evidence', 'insufficient']]) {
      const seg = node('span', null, 'wr-trend-' + cls);
      seg.style.width = (counts[key] / total * 100) + '%';
      bar.append(seg);
    }
    bar.setAttribute('aria-label', 'Progressing ' + counts.progressing + ', holding ' + counts.flat + ', declining ' + counts.declining +
      ', too new to judge ' + counts.insufficient_evidence);
    const legend = node('div', null, 'wr-trend-legend');
    legend.append(legendItem('progressing', trends.top_progressing
      ? 'Progressing ' + counts.progressing + ' · ' + trends.top_progressing.title + ' +' + trends.top_progressing.change_pct + '%'
      : 'Progressing ' + counts.progressing));
    legend.append(legendItem('flat', 'Holding ' + counts.flat));
    legend.append(legendItem('declining', 'Declining ' + counts.declining));
    legend.append(legendItem('insufficient', 'Too new to judge ' + counts.insufficient_evidence));
    wrap.append(bar, legend);
    return wrap;
  }

  const REASON_LABEL = {stress: 'Stress', trend: 'Trend', checkin: 'Check-in', joints: 'Joints', volume: 'Volume'};

  // Next week only ever comes from the weekly coaching call (read here, never started here); Opening
  // the Dashboard never triggers a call — Plan next week, Accept, Repeat this week, Undo and Try again
  // are all explicit taps (see nextWeekSection), each a request to an existing weekly-call route.
  async function loadNextWeek(call, planId) {
    let dayChanges = null, summary = null, nextName = null, failure = null, turnText = null, turnId = null, turnCount = 0;
    try {
      const conversation = await getJSON('/api/ai/conversations/' + encodeURIComponent(call.call_id));
      const turns = (conversation && conversation.turns) || [];
      turnCount = turns.length;
      const turn = turns.length ? turns[turns.length - 1] : null;
      if (turn && (turn.status === 'failed' || turn.status === 'interrupted')) {
        failure = (typeof turn.failure === 'string' && turn.failure.trim()) || 'That weekly call did not finish.';
      } else if (turn && turn.status === 'complete') {
        const preview = await postJSON(trainingUrl('/api/weekly-call/' + encodeURIComponent(planId) + '/preview'),
          {text: turn.response, conversation_id: call.call_id, turn_id: turn.id});
        if (preview.valid) {
          dayChanges = preview.day_changes; summary = preview.weekly_summary; nextName = preview.call.next_name;
          turnText = turn.response; turnId = turn.id;
        } else failure = 'No usable plan was found in that reply.';
      }
    } catch (error) { /* read failed; not_started below still renders something sensible */ }
    if (call.next) return {kind: call.next.origin === 'repeat' ? 'run_it_back' : 'accepted', next: call.next, dayChanges, summary};
    if (failure) return {kind: 'failed', failure, turnCount};
    if (!dayChanges) return {kind: 'not_started'};
    const noChanges = dayChanges.days.every(d => !d.added_day && !d.removed_day && d.changes.length === 0);
    return {kind: noChanges ? 'ready_no_changes' : 'ready', nextName, dayChanges, summary, turnText, turnId};
  }

  function changeText(change) {
    if (change.op === 'added') return 'New: ' + change.now;
    if (change.op === 'removed') return 'Removed';
    if (change.op === 'swap') return 'Swapped for ' + change.title;
    return change.was + ' → ' + change.now;
  }

  function changeRow(day, change, reason) {
    const row = node('div', null, 'wr-change-row');
    row.append(node('span', null, 'wr-change-icon wr-change-icon-' + change.op));
    const body = node('div');
    const title = change.op === 'swap' ? change.was.split(' · ')[0] : change.title;
    body.append(node('p', 'Day ' + day.day + ' · ' + title, 'wr-change-name'));
    if (reason) {
      const why = node('p', reason.why + ' ', 'wr-change-why');
      why.append(node('span', REASON_LABEL[reason.tag] || reason.tag, 'wr-change-tag'));
      body.append(why);
    }
    row.append(body, node('div', changeText(change), 'wr-change-value'));
    return row;
  }

  function dayChangeRows(dayChanges, summary) {
    const reasons = new Map();
    for (const r of (summary && summary.reasons) || []) reasons.set(r.day + '|' + r.exercise_template_id, r);
    const rows = [];
    for (const day of dayChanges.days) {
      if (day.added_day) rows.push(node('p', 'Day ' + day.day + ' · ' + day.name + ' added', 'wr-next-note'));
      if (day.removed_day) rows.push(node('p', 'Day ' + day.day + ' · ' + day.name + ' removed', 'wr-next-note'));
      for (const change of day.changes) rows.push(changeRow(day, change, reasons.get(day.day + '|' + change.exercise_template_id)));
    }
    return rows;
  }

  // Every write here is the athlete's own tap, to the existing weekly-call routes; nothing here starts
  // or resends a call by itself. A button disables only itself while its own request is in flight, and
  // the whole card reloads from the server (never from local assumptions) once an action succeeds.
  function actionButton(label, primary, status, action) {
    const button = node('button', label, 'btn ' + (primary ? 'btn-primary' : 'btn-secondary'));
    button.type = 'button';
    button.addEventListener('click', async () => {
      button.disabled = true;
      status.textContent = '';
      try { await action(text => { status.textContent = text; }); }
      catch (error) { status.textContent = (error.message || 'That action failed.') + ' Nothing was changed.'; button.disabled = false; }
    });
    return button;
  }

  function linkButton(label, href) {
    const a = node('a', label, 'btn btn-secondary');
    a.href = href;
    return a;
  }

  function nextWeekSection(nextWeek, ctx) {
    const section = node('div', null, 'wr-next');
    const status = node('p', null, 'wr-next-status');
    const buttons = node('div', null, 'wr-next-buttons');
    const addButton = (label, primary, action) => buttons.append(actionButton(label, primary, status, action));
    const writeUrl = tail => trainingUrl('/api/weekly-call/' + encodeURIComponent(ctx.planId) + tail);
    const repeatThisWeek = () => postJSON(writeUrl('/run-it-back')).then(ctx.reload);

    if (nextWeek.kind === 'not_started') {
      section.append(node('p', 'Next week', 'wr-title'), node('p', "Your coach hasn't planned next week yet.", 'wr-next-lead'));
      addButton('Plan next week', true, setStatus => AICoach.reviewWeek(ctx.planId, 'call', null, setStatus).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
      section.append(buttons, status);
      return section;
    }
    if (nextWeek.kind === 'failed') {
      section.append(node('p', 'Next week', 'wr-title'), node('p', nextWeek.failure, 'wr-next-lead'));
      addButton('Try again', true, setStatus => AICoach.reviewWeek(ctx.planId, 'call', null, setStatus, () => {}, nextWeek.turnCount).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
      section.append(buttons, status);
      return section;
    }
    if (nextWeek.kind === 'ready' || nextWeek.kind === 'ready_no_changes') {
      section.append(node('p', 'Next week · ' + (nextWeek.nextName || ''), 'wr-title'));
      const lead = nextWeek.kind === 'ready_no_changes' ? 'Same week again'
        : (nextWeek.summary ? nextWeek.summary.take : 'Your coach has a plan for next week.');
      section.append(node('p', lead, 'wr-next-lead'));
      section.append(...dayChangeRows(nextWeek.dayChanges, nextWeek.summary));
      section.append(node('p', 'Everything else stays as before · ' + nextWeek.dayChanges.unchanged_movements + ' movements unchanged', 'wr-next-note'));
      if (nextWeek.summary && nextWeek.summary.watch) section.append(node('p', 'Watch this week: ' + nextWeek.summary.watch, 'wr-next-note'));
      addButton('Accept as next week', true, () => postJSON(writeUrl('/next-week'),
        {text: nextWeek.turnText, conversation_id: ctx.callId, turn_id: nextWeek.turnId}).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
      buttons.append(linkButton('Talk it through', AICoach.openUrl(ctx.callId)));
      section.append(buttons, status);
      return section;
    }
    // accepted or run_it_back: the next microcycle is already active.
    section.append(node('p', (nextWeek.next.name || 'Next week') + ' is set', 'wr-title'));
    if (nextWeek.dayChanges) section.append(...dayChangeRows(nextWeek.dayChanges, nextWeek.summary));
    if (nextWeek.next.can_undo) {
      addButton('Undo', false, () => postJSON(writeUrl('/undo')).then(ctx.reload));
      section.append(buttons, status);
    } else section.append(node('p', nextWeek.next.undo_problem, 'wr-next-note'));
    const link = node('a', "Last week's review", 'wr-next-link');
    link.href = '#';
    link.addEventListener('click', event => { event.preventDefault(); ctx.card.scrollIntoView({behavior: 'smooth', block: 'start'}); });
    section.append(link);
    return section;
  }

  function render(box, data, nextWeek, ctx) {
    box.replaceChildren();
    const header = node('div', null, 'wr-header');
    const titles = node('div');
    titles.append(node('p', 'Week in review', 'wr-title'),
      node('p', data.microcycle.name + ' · ' + dateRange(data.microcycle.first_date, data.microcycle.last_date), 'wr-subtitle'));
    header.append(titles);
    const tiles = node('div', null, 'wr-tiles');
    tiles.append(sessionsTile(data.microcycle), setsTile(data.microcycle), ...checkinsTiles(data.checkins));
    const grid = node('div', null, 'wr-grid');
    grid.append(microcyclesChart(data.microcycles), stressRows(data.stress));
    box.append(header, tiles, grid, trendsBlock(data.trends));
    if (data.gaps && data.gaps.length) box.append(node('p', data.gaps[0], 'wr-gap'));
    if (nextWeek) box.append(nextWeekSection(nextWeek, {...ctx, card: box}));
    box.hidden = false;
  }

  let request = 0;
  async function load(box) {
    const mine = ++request;
    try {
      const call = await pickCall();
      if (mine !== request) return;
      if (!call) { box.hidden = true; box.replaceChildren(); return; }
      const planId = call.source.id;
      const data = await getJSON('/api/weekly-review/' + encodeURIComponent(planId));
      if (mine !== request) return;
      let nextWeek;
      try { nextWeek = await loadNextWeek(call, planId); } catch (error) { nextWeek = {kind: 'not_started'}; }
      if (mine !== request) return;
      render(box, data, nextWeek, {planId, callId: call.call_id, reload: () => load(box)});
    } catch (error) {
      if (mine === request) { box.hidden = true; box.replaceChildren(); }
    }
  }

  return {load};
})();
