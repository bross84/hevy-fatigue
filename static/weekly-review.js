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

  // The server's label (High/Normal/Low) names a dose comparison, not a verdict; displayed words say
  // that plainly so it can't be misread as a fatigue/readiness reading like other apps' "stress."
  const STRESS_DISPLAY_LABEL = {High: 'Above usual', Normal: 'At usual', Low: 'Below usual'};

  function stressRows(stress) {
    const wrap = node('div');
    wrap.append(node('p', 'Dose vs your usual', 'wr-h'));
    for (const p of PATTERN_ORDER) {
      const row = stress[p];
      const line = node('div', null, 'wr-stress-row');
      line.append(node('span', PATTERN_LABEL[p]));
      const track = node('div', null, 'wr-stress-track');
      if (row.provisional || row.median == null) {
        track.setAttribute('aria-label', PATTERN_LABEL[p] + ': usual dose level not set yet');
        line.append(track, node('span', 'Usual not set yet', 'wr-stress-status wr-stress-status-low'));
      } else {
        const scale = Math.max(row.latest, row.median * 2, 0.0001);
        const bar = node('div', null, 'wr-stress-bar wr-stress-bar-' + row.label.toLowerCase());
        bar.style.width = Math.min(100, row.latest / scale * 100) + '%';
        const tick = node('div', null, 'wr-stress-tick');
        tick.style.left = Math.min(100, row.median / scale * 100) + '%';
        track.append(bar, tick);
        const displayLabel = STRESS_DISPLAY_LABEL[row.label] || row.label;
        track.setAttribute('aria-label', PATTERN_LABEL[p] + ': latest ' + row.latest + ', usual ' + row.median + ', ' + displayLabel);
        const status = displayLabel + (row.high_streak >= 2 ? ' · ' + row.high_streak + ' wks' : '');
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

  // Whether last week is actually closed out (every session trained or marked skipped) is exactly
  // what gates a weekly call: week_context() refuses one while a session is still pending. Surfacing
  // it here, before the athlete taps Plan next week, replaces a silent failure with a plain reason.
  function readinessNote(pendingSessions) {
    const note = node('p', null, 'wr-next-readiness');
    if (pendingSessions > 0) {
      note.append(node('span', pendingSessions + (pendingSessions === 1 ? ' session still open' : ' sessions still open'), 'wr-next-open'),
        node('span', ' · train or mark ' + (pendingSessions === 1 ? 'it' : 'them') + ' before planning next week'));
    } else {
      note.append(node('span', 'Week complete', 'wr-next-ready'), node('span', ' · every session trained or marked skipped'));
    }
    return note;
  }

  // Next week only ever comes from the weekly coaching call (read here, never started here); Opening
  // the Dashboard never triggers a call — Plan next week, Accept, Repeat this week, Try again and
  // sending a chat reply are all explicit taps (see nextWeekSection), each a request to an existing
  // weekly-call or AI Coach route. conversation is the full read (all turns, for the inline chat
  // history), already fetched once by load(); this only interprets its latest turn. /api/weekly-call
  // (no latest=1) already excludes a plan whose next week is set, so that state never reaches here —
  // the whole card disappears instead (see load()).
  async function loadNextWeek(callId, planId, conversation) {
    let dayChanges = null, summary = null, nextName = null, failure = null, turnText = null, turnId = null;
    const turns = (conversation && conversation.turns) || [];
    const turn = turns.length ? turns[turns.length - 1] : null;
    try {
      if (turn && (turn.status === 'failed' || turn.status === 'interrupted')) {
        failure = (typeof turn.failure === 'string' && turn.failure.trim()) || 'That weekly call did not finish.';
      } else if (turn && turn.status === 'complete') {
        const preview = await postJSON(trainingUrl('/api/weekly-call/' + encodeURIComponent(planId) + '/preview'),
          {text: turn.response, conversation_id: callId, turn_id: turn.id});
        if (preview.valid) {
          dayChanges = preview.day_changes; summary = preview.weekly_summary; nextName = preview.call.next_name;
          turnText = turn.response; turnId = turn.id;
        } else failure = 'No usable plan was found in that reply.';
      }
    } catch (error) { /* preview failed; not_started/failed below still render something sensible */ }
    if (failure) return {kind: 'failed', failure, turnCount: turns.length, turns};
    if (!dayChanges) return {kind: 'not_started', turns};
    const noChanges = dayChanges.days.every(d => !d.added_day && !d.removed_day && d.changes.length === 0);
    return {kind: noChanges ? 'ready_no_changes' : 'ready', nextName, dayChanges, summary, turnText, turnId, turns};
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

  // The call's own first turn (sequence 1) always carries the fixed weekly-call instructions, not
  // something the athlete said; every later turn is a reply they actually typed below, so only those
  // show as a "you" bubble. _aiMarkdown/_aiEscapeHtml are the AI Coach tab's own renderers (loaded
  // before this file); referenceUrls points link-checking at this conversation's own evidence rather
  // than whatever the AI Coach tab currently has open.
  function chatMessages(turns, evidence) {
    const wrap = node('div', null, 'wr-chat-messages');
    if (!turns.length) {
      wrap.append(node('p', 'No conversation for this week yet.', 'wr-chat-placeholder'));
      return wrap;
    }
    const referenceUrls = ((evidence && evidence.references) || []).map(r => r.url);
    const bubble = (role, html) => {
      const msg = node('div', null, 'wr-chat-msg ' + role);
      const b = node('div', null, 'wr-chat-bubble');
      b.innerHTML = html;
      msg.append(b);
      return msg;
    };
    turns.forEach((turn, index) => {
      if (index > 0) wrap.append(bubble('user', _aiEscapeHtml(turn.message)));
      if (turn.response) wrap.append(bubble('assistant', _aiMarkdown(turn.response, referenceUrls)));
      if (turn.status !== 'complete') {
        const note = 'Recorded response status: ' + turn.status + '.' +
          (typeof turn.failure === 'string' && turn.failure.trim() ? ' Reason: ' + turn.failure.trim() : '') +
          ' This message will not be automatically resent.';
        wrap.append(bubble('assistant', _aiEscapeHtml(note)));
      }
    });
    return wrap;
  }

  // Sends one athlete-typed reply in the weekly call's own conversation, reusing the exact send
  // route and streaming reader (AICoach.readStream) the AI Coach tab uses — not a reimplementation.
  // expected_sequence is simply the turn count already read, same guard the server already enforces.
  async function sendMessage(conversation, message, setStatus) {
    const settings = await getJSON('/api/settings/ai');
    if (!settings.configured) throw new Error('Configure AI in Settings. Your check-in and workout logging remain available.');
    const model = settings.model || settings.default_model;
    if (!model) throw new Error('Choose a model in Settings first.');
    setStatus('AI Coach is reading your message…');
    const response = await fetch('/api/ai/conversations/' + encodeURIComponent(conversation.id) + '/messages', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: crypto.randomUUID(), message, model, expected_sequence: conversation.turns.length}),
    });
    if (response.status === 409) return; // conversation moved on elsewhere; reload shows its latest state
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(typeof err.detail === 'string' ? err.detail : 'That message failed to send.');
    }
    if (!response.body) throw new Error('Response interrupted. Reload to check its saved status.');
    const done = await AICoach.readStream(response, {fallback: 'That message failed to send.'});
    if (!done) throw new Error('Response interrupted. Reload to check its saved status; no automatic resend.');
  }

  function chatInputRow(conversation, status, reload) {
    const row = node('div', null, 'wr-chat-input-row');
    const input = document.createElement('textarea');
    input.className = 'wr-chat-input'; input.rows = 1;
    const send = node('button', 'Send', 'wr-chat-send');
    send.type = 'button';
    const pending = conversation.turns.some(t => t.status === 'pending');
    if (pending) {
      input.placeholder = 'A response is pending. Reload to check its status.';
      input.disabled = true; send.disabled = true;
    } else {
      input.placeholder = conversation.turns.length ? 'Reply to the coach…' : 'Ask the coach something…';
    }
    input.addEventListener('input', () => {
      input.style.height = 'auto';
      input.style.height = Math.min(input.scrollHeight, 160) + 'px';
    });
    const doSend = async () => {
      const message = input.value.trim();
      if (!message || send.disabled) return;
      input.value = ''; input.style.height = 'auto';
      send.disabled = true; input.disabled = true;
      status.textContent = '';
      try { await sendMessage(conversation, message, text => { status.textContent = text; }); reload(); }
      catch (error) {
        status.textContent = (error.message || 'That message failed to send.') + ' Nothing was changed.';
        send.disabled = false; input.disabled = false;
      }
    };
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); doSend(); }
    });
    send.addEventListener('click', doSend);
    row.append(input, send);
    return row;
  }

  // The conversation stays part of this card for as long as the week is still due (not a toggle or a
  // link out to AI Coach): every reachable state (not_started, failed, ready, ready_no_changes) renders
  // the same message history and reply box, with only the heading, day-changes list and action buttons
  // varying by state. Once next week is accepted or repeated, the whole card disappears (see load()).
  function nextWeekSection(nextWeek, ctx) {
    const section = node('div', null, 'wr-next');
    const status = node('p', null, 'wr-next-status');
    const buttons = node('div', null, 'wr-next-buttons');
    const addButton = (label, primary, action) => buttons.append(actionButton(label, primary, status, action));
    const writeUrl = tail => trainingUrl('/api/weekly-call/' + encodeURIComponent(ctx.planId) + tail);
    const repeatThisWeek = () => postJSON(writeUrl('/run-it-back')).then(ctx.reload);

    const head = node('div', null, 'wr-next-head');
    if (nextWeek.kind === 'not_started') head.append(node('p', 'Next week', 'wr-title'), node('span', 'Not started', 'wr-next-state'));
    else if (nextWeek.kind === 'failed') head.append(node('p', 'Next week', 'wr-title'), node('span', "Didn't finish", 'wr-next-state'));
    else head.append(node('p', 'Next week' + (nextWeek.nextName ? ' · ' + nextWeek.nextName : ''), 'wr-title'), node('span', 'Ready to accept', 'wr-next-state'));
    section.append(head);

    if (nextWeek.kind === 'not_started' || nextWeek.kind === 'failed') section.append(readinessNote(ctx.pendingSessions));

    section.append(chatMessages(nextWeek.turns, ctx.conversation && ctx.conversation.evidence));

    if (nextWeek.kind === 'ready' || nextWeek.kind === 'ready_no_changes') {
      section.append(...dayChangeRows(nextWeek.dayChanges, nextWeek.summary));
      section.append(node('p', 'Everything else stays as before · ' + nextWeek.dayChanges.unchanged_movements + ' movements unchanged', 'wr-next-note'));
      if (nextWeek.summary && nextWeek.summary.watch) section.append(node('p', 'Watch this week: ' + nextWeek.summary.watch, 'wr-next-note'));
    }

    if (ctx.conversation) section.append(chatInputRow(ctx.conversation, status, ctx.reload));

    if (nextWeek.kind === 'not_started') {
      addButton('Plan next week', true, setStatus => AICoach.reviewWeek(ctx.planId, 'call', null, setStatus).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
    } else if (nextWeek.kind === 'failed') {
      addButton('Try again', true, setStatus => AICoach.reviewWeek(ctx.planId, 'call', null, setStatus, () => {}, nextWeek.turnCount).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
    } else {
      addButton('Accept as next week', true, () => postJSON(writeUrl('/next-week'),
        {text: nextWeek.turnText, conversation_id: ctx.callId, turn_id: nextWeek.turnId}).then(ctx.reload));
      addButton('Repeat this week', false, repeatThisWeek);
    }
    if (buttons.children.length) section.append(buttons, status);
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
    if (nextWeek) box.append(nextWeekSection(nextWeek, {...ctx, pendingSessions: data.microcycle.pending_sessions}));
    box.hidden = false;
  }

  let request = 0;
  async function load(box) {
    const mine = ++request;
    try {
      const call = await getJSON(trainingUrl('/api/weekly-call'));
      if (mine !== request) return;
      if (!call) { box.hidden = true; box.replaceChildren(); return; }
      const planId = call.source.id;
      const data = await getJSON('/api/weekly-review/' + encodeURIComponent(planId));
      if (mine !== request) return;
      let conversation = null;
      try { conversation = await getJSON('/api/ai/conversations/' + encodeURIComponent(call.call_id)); } catch (error) { conversation = null; }
      if (mine !== request) return;
      let nextWeek;
      try { nextWeek = await loadNextWeek(call.call_id, planId, conversation); } catch (error) { nextWeek = {kind: 'not_started', turns: (conversation && conversation.turns) || []}; }
      if (mine !== request) return;
      render(box, data, nextWeek, {planId, callId: call.call_id, conversation, reload: () => load(box)});
    } catch (error) {
      if (mine === request) { box.hidden = true; box.replaceChildren(); }
    }
  }

  return {load};
})();
