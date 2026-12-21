// Dashboard home cards: Training Load and recommendation, Volume · Fatigue card and its buttons, today's workout
// preview, refresh on focus (#315 step 6). Classic script loaded just before the page script: its functions stay
// page-wide under their old names. REC_META and _fmt1, shared with other screens, stay in the page.

function _renderTodayCards(data, pendingCount) {
  const today = data?.today || {};
  const recV2 = today.recommendation_v2 || null;
  const checkinExists = today.checkin_exists != null
    ? !!today.checkin_exists
    : today.score_source === 'subjective_plus_training';

  const subjScore = recV2?.subjective_score ?? null;
  const objScore = recV2?.objective_score ?? null;
  const combScore = recV2?.combined_score ?? null;
  const readinessScore = recV2?.data_sufficient && recV2?.smoothed_score != null
    ? Number(recV2.smoothed_score).toFixed(1) : '—';
  document.getElementById('dashboard-readiness-summary').innerHTML = `
    <div class="dashboard-readiness-content">
    ${checkinExists || readinessScore !== '—' ? `
    <div class="dashboard-readiness-metrics">
      <div class="readiness-score">${readinessScore}${readinessScore === '—' ? '' : '<span class="readiness-scale"> / 20</span>'}</div>
    </div>` : ''}
    ${checkinExists ? `
    <div class="readiness-score-breakdown">
      <div class="readiness-breakdown-item">
        <div class="readiness-breakdown-label">Subjective</div>
        <div class="readiness-breakdown-value">${subjScore != null ? Number(subjScore).toFixed(1) : '—'}</div>
      </div>
      <div class="readiness-breakdown-divider"></div>
      <div class="readiness-breakdown-item">
        <div class="readiness-breakdown-label">Objective</div>
        <div class="readiness-breakdown-value">${objScore != null ? Number(objScore).toFixed(1) : '—'}</div>
      </div>
      <div class="readiness-breakdown-divider"></div>
      <div class="readiness-breakdown-item">
        <div class="readiness-breakdown-label">Combined</div>
        <div class="readiness-breakdown-value">${combScore != null ? Number(combScore).toFixed(1) : '—'}</div>
      </div>
    </div>` : ''}
    </div>
  `;

  const patterns = _safePatternStatus(recV2);
  const META = [
    {fill:'fresh',label:'Very low'},
    {fill:'normal',label:'Low'},
    {fill:'normal',label:'Moderate'},
    {fill:'elevated',label:'Elevated'},
    {fill:'stressed',label:'High'},
  ];
  const soreLabels = ['None','Mild','Moderate','Significant','Severe'];
  function gaugeCell(signal, dots, available, observedLabel) {
    if (!available || signal == null || dots == null) return `
      <td><div class="pattern-gauge-status pattern-gauge-status-pending">—</div>
      <div class="pattern-gauge-track" aria-hidden="true"></div></td>`;
    const meta = META[Math.max(0,Math.min(4,dots-1))];
    const pct = Math.max(0,Math.min(100,Number(signal)*100));
    return `<td><div class="pattern-gauge-status">${observedLabel || meta.label}</div>
      <div class="pattern-gauge-track" aria-hidden="true"><div class="pattern-gauge-fill pattern-gauge-fill-${meta.fill}" style="width:${pct.toFixed(1)}%"></div></div></td>`;
  }
  const gauges = ['knee','hip','push','pull','arms'].map(p => {
    const d = patterns[p];
    return `<tr><th scope="row">${p.charAt(0).toUpperCase()+p.slice(1)}</th>
      ${gaugeCell(d.load_signal,d.load_dots,d.load_data_sufficient)}
      ${gaugeCell(d.soreness_signal,d.soreness_dots,d.soreness_rating != null,soreLabels[d.soreness_rating])}
      ${gaugeCell(d.combined_signal,d.dots_filled,d.data_sufficient)}
    </tr>`;
  }).join('');
  document.getElementById('dashboard-pattern-card').innerHTML = `
    <h2 class="dashboard-card-title" id="dashboard-pattern-title">Pattern stress</h2>
    <table class="pattern-gauge-table" aria-labelledby="dashboard-pattern-title">
      <thead><tr><th scope="col">Pattern</th><th scope="col">Load</th><th scope="col">Soreness</th><th scope="col">Trend</th></tr></thead>
      <tbody>${gauges}</tbody>
    </table>
    <details class="today-grid-note">
      <summary>How to read these signals</summary>
      <p>Load uses training through yesterday and decays on rest days. Soreness shows your latest rating unchanged. Trend retains recent pattern fatigue as recovery improves. Missing or insufficient observations show —.</p>
    </details>`;

  const jointCard = document.getElementById('today-joint-card');
  const jointAdv = _safeJointAdvisory(recV2);
  const jointRows = [
    { key: 'upper', region: 'Upper', data: jointAdv.upper },
    { key: 'lower', region: 'Lower', data: jointAdv.lower },
  ].filter(r => r.data.level === 'advisory' || r.data.level === 'warning')
   .map(r => {
     const icon = r.data.level === 'warning' ? '❗' : '⚠';
     const levelText = r.data.level === 'warning' ? 'warning' : 'advisory';
     const patt = r.data.affected_patterns || [];
     const pattName = p => ({ knee: 'Knee', hip: 'Hip', push: 'Push', pull: 'Pull', arms: 'Arms' })[p] || p;
     const pattLabels = patt.map(pattName);
     const pattChips = patt.map(p => `<span class="today-joint-pattern today-joint-pattern-${p}">${pattName(p)}</span>`).join('');
     return `
       <div class="today-joint-row ${r.data.level === 'warning' ? 'today-joint-row-warning' : ''}">
         <div class="today-joint-title">${icon} ${escHtml(r.region)} joint health ${levelText}</div>
         <div class="today-joint-desc">${escHtml(r.data.label || `${r.region} joint advisory`)}</div>
         <div class="today-joint-desc">${escHtml(pattLabels.join(' and '))} patterns affected - be conservative with loading</div>
         <div class="today-joint-patterns">${pattChips}</div>
       </div>
     `;
   }).join('');

  if (jointCard) {
    if (jointRows) {
      jointCard.style.display = 'block';
      jointCard.innerHTML = `<div class="card-title">Joint Advisory</div><div class="today-joint-list">${jointRows}</div>`;
    } else {
      jointCard.style.display = 'none';
      jointCard.innerHTML = '';
    }
  }

}

function renderDashboardRecentSessions(payload) {
  const card = document.getElementById('dashboard-recent-card');
  if (!card) return;

  const source = Array.isArray(payload?.recent_sessions)
    ? payload.recent_sessions
    : Array.isArray(payload?.sessions)
      ? payload.sessions
      : Array.isArray(payload?.today?.recent_sessions)
        ? payload.today.recent_sessions
        : [];

  const sessions = source.slice(0, 7);
  if (!sessions.length) {
    card.innerHTML = '<div class="dashboard-card-title">Recent sessions</div><div class="today-chart-empty">No recent sessions found.</div>';
    return;
  }

  const rows = sessions.map(session => {
    const title = escHtml(session.workout_title || session.title || 'Session');
    const dateLabel = escHtml(_dateLabel(session.workout_date || session.date || todayStr()));
    const duration = session.duration_minutes != null ? `${Number(session.duration_minutes)} min` : null;
    const srpe = session.srpe != null ? `sRPE ${_fmt1(Number(session.srpe))}` : null;
    const meta = [dateLabel, duration, srpe].filter(Boolean).join(' · ');
    return `
      <div class="recent-session-item" style="cursor:pointer;" onclick="navigateToSession('${escHtml(String(session.hevy_workout_id))}')">
        <div class="recent-session-title">${title}</div>
        <div class="recent-session-meta">${meta}</div>
      </div>
    `;
  }).join('');

  card.innerHTML = `<div class="dashboard-card-title">Recent sessions</div>${rows}`;
}

async function navigateToSession(hevy_workout_id) {
  activateTab('workouts');
  await new Promise(r => setTimeout(r, 100));

  if (sessionLogFilter !== 'all') {
    sessionLogFilter = 'all';
    renderSessionLog();
  }

  if (!sessionLogRows.length) {
    await loadSessionLog();
  }

  let card = document.querySelector(`.session-log-item[data-session-id="${CSS.escape(hevy_workout_id)}"]`);
  let guard = 0;
  while (!card && sessionLogHasMore && guard < 20) {
    await _loadSessionLogPage(true);
    card = document.querySelector(`.session-log-item[data-session-id="${CSS.escape(hevy_workout_id)}"]`);
    guard += 1;
  }

  if (!card) return;
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  const detailWrap = card.querySelector('.session-detail-wrap');
  if (detailWrap && detailWrap.style.display === 'none') {
    const btn = card.querySelector('.session-detail-btn');
    if (btn) toggleSessionDetail(btn);
  }
}

function _dashboardVfDateRange() {
  const range = _vfDateRange(_dashboardVfActiveRange, _dashboardVfCustomStart, _dashboardVfCustomEnd);
  return range;
}

async function renderDashboardVFCard() {
  const card = document.getElementById('dashboard-vf-card');
  if (!card) return;

  card.innerHTML = `
    <div class="dashboard-card-title">Volume · Fatigue</div>
    <div class="chart-controls">
    <div class="vf-range-row" id="dashboard-vf-signal-btns">
      <button class="btn btn-secondary${_dashboardVfSignal === 'tonnage' ? ' active' : ''}" data-dvf-signal="tonnage">Tonnage</button>
      <button class="btn btn-secondary${_dashboardVfSignal === 'rpe' ? ' active' : ''}" data-dvf-signal="rpe">RPE Load</button>
      <button class="btn btn-secondary${_dashboardVfSignal === 'sets' ? ' active' : ''}" data-dvf-signal="sets">Sets</button>
    </div>
    <div class="vf-range-row" id="dashboard-vf-range-btns">
      <button class="btn btn-secondary${_dashboardVfActiveRange === 4 ? ' active' : ''}" data-dashboard-vf-range="4" aria-label="4 weeks" title="4 weeks">4W</button>
      <button class="btn btn-secondary${_dashboardVfActiveRange === 8 ? ' active' : ''}" data-dashboard-vf-range="8" aria-label="8 weeks" title="8 weeks">8W</button>
      <button class="btn btn-secondary${_dashboardVfActiveRange === 12 ? ' active' : ''}" data-dashboard-vf-range="12" aria-label="12 weeks" title="12 weeks">12W</button>
      <button class="btn btn-secondary${_dashboardVfActiveRange === 'custom' ? ' active' : ''}" data-dashboard-vf-range="custom">Custom</button>
    </div>
    </div>
    <div class="vf-custom-range" id="dashboard-vf-custom-range" style="display:${_dashboardVfActiveRange === 'custom' ? 'flex' : 'none'};">
      <input type="date" id="dashboard-vf-start-date" value="${escHtml(_dashboardVfCustomStart || '')}">
      <span class="vf-date-sep">to</span>
      <input type="date" id="dashboard-vf-end-date" value="${escHtml(_dashboardVfCustomEnd || '')}">
      <button class="btn btn-primary" id="dashboard-vf-custom-apply">Apply</button>
    </div>
    <div class="vf-chart-wrap"><canvas id="dashboard-vf-chart"></canvas></div>
    <div style="display:flex;gap:16px;margin-top:6px;font-size:11px;color:var(--muted);flex-wrap:wrap;" id="dashboard-vf-legend">
      <span style="display:flex;align-items:center;gap:4px;"><span style="width:10px;height:10px;border-radius:2px;background:var(--accent);opacity:0.8;"></span><span id="dvf-legend-signal">Tonnage</span></span>
      <span style="display:flex;align-items:center;gap:4px;"><span style="width:20px;height:0;border-top:2px dashed #F59E0B;display:inline-block;"></span>Fatigue</span>
    </div>
    <div class="vf-chart-note" id="dashboard-vf-note"></div>
  `;

  const { start, end } = _dashboardVfDateRange();
  if (!start || !end) {
    // Custom chosen but no dates applied yet (e.g. a signal button was pressed).
    if (_dashboardVfChart) { _dashboardVfChart.destroy(); _dashboardVfChart = null; }
    card.querySelector('.vf-chart-wrap').innerHTML = '<div class="today-chart-empty">Choose a start and end date, then press Apply.</div>';
    return;
  }
  try {
    const response = await fetch(`/api/volfatigue/summary?start_date=${encodeURIComponent(start)}&end_date=${encodeURIComponent(end)}`);
    if (!response.ok) throw new Error(`API error: ${response.status}`);
    const data = await response.json();

    if (!data.data || !data.data.length) {
      if (_dashboardVfChart) { _dashboardVfChart.destroy(); _dashboardVfChart = null; }
      card.querySelector('.vf-chart-wrap').innerHTML = '<div class="today-chart-empty">No data available for this window.</div>';
      return;
    }

    const c = themeColors();
    const labels = data.data.map(d => _dateLabel(d.date));
    const readiness = data.data.map(d => d.rolling_readiness);

    let signalData, signalLabel, signalColor, signalAxis, noteText;
    if (_dashboardVfSignal === 'tonnage') {
      signalData  = data.data.map(d => d.daily_tonnage);
      signalLabel = 'Tonnage';
      signalColor = c.warn;
      signalAxis  = 'Lbs';
      noteText    = 'Daily tonnage (lbs lifted) vs. 7-day rolling fatigue. Zero bars are rest days.';
    } else if (_dashboardVfSignal === 'rpe') {
      signalData  = data.data.map(d => d.daily_stress);
      signalLabel = 'RPE Load';
      signalColor = c.accent;
      signalAxis  = 'Stress';
      noteText    = 'Daily RPE Load vs. 7-day rolling fatigue. RPE Load is a stress score combining set intensity and volume — heavier sets at higher RPE score higher than the same weight at lower effort. Zero bars are rest days.';
    } else {
      signalData  = data.data.map(d => d.daily_set_count);
      signalLabel = 'Set Count';
      signalColor = c.push;
      signalAxis  = 'Sets';
      noteText    = 'Daily working sets vs. 7-day rolling fatigue. Zero bars are rest days.';
    }

    const noteEl = document.getElementById('dashboard-vf-note');
    if (noteEl) noteEl.textContent = noteText;

    if (_dashboardVfChart) { _dashboardVfChart.destroy(); _dashboardVfChart = null; }
    _dashboardVfChart = _vfBuildBarLineChart('dashboard-vf-chart', signalData, signalLabel, signalColor, signalAxis, readiness, labels, data.data);
    const legendSignal = document.getElementById('dvf-legend-signal');
    if (legendSignal) legendSignal.textContent = signalLabel;
    const legendDot = document.querySelector('#dashboard-vf-legend span span');
    if (legendDot) legendDot.style.background = signalColor;

  } catch (err) {
    console.error('Dashboard VF error:', err);
    if (_dashboardVfChart) { _dashboardVfChart.destroy(); _dashboardVfChart = null; }
    const wrap = card.querySelector('.vf-chart-wrap');
    if (wrap) wrap.innerHTML = '<div class="today-chart-empty">Unable to load data.</div>';
    return;
  }
}

document.addEventListener('click', function _dvfSignalHandler(e) {
  const btn = e.target.closest('#dashboard-vf-signal-btns button[data-dvf-signal]');
  if (!btn) return;
  _dashboardVfSignal = btn.dataset.dvfSignal;
  renderDashboardVFCard();
});

document.addEventListener('click', function _dvfRangeHandler(e) {
  const btn = e.target.closest('#dashboard-vf-range-btns button[data-dashboard-vf-range]');
  if (!btn) return;
  const val = btn.dataset.dashboardVfRange;
  if (val === 'custom') {
    _dashboardVfActiveRange = 'custom';
    if (!_dashboardVfCustomStart || !_dashboardVfCustomEnd) {
      // No dates yet: show the pickers and keep the current chart until Apply.
      document.querySelectorAll('#dashboard-vf-range-btns button').forEach(b => b.classList.toggle('active', b === btn));
      const cr = document.getElementById('dashboard-vf-custom-range');
      if (cr) cr.style.display = 'flex';
      return;
    }
    renderDashboardVFCard();
  } else {
    _dashboardVfActiveRange = parseInt(val, 10);
    const cr = document.getElementById('dashboard-vf-custom-range');
    if (cr) cr.style.display = 'none';
    renderDashboardVFCard();
  }
});

document.addEventListener('click', function _dvfCustomApplyHandler(e) {
  if (e.target.id !== 'dashboard-vf-custom-apply') return;
  const s = document.getElementById('dashboard-vf-start-date')?.value;
  const end = document.getElementById('dashboard-vf-end-date')?.value;
  if (!s || !end || s > end) return;
  _dashboardVfCustomStart = s;
  _dashboardVfCustomEnd = end;
  _dashboardVfActiveRange = 'custom';
  renderDashboardVFCard();
});

window.addEventListener('focus', () => {
  if (document.getElementById('tab-dashboard').classList.contains('active')) {
    WeeklyReview.load(document.getElementById('weekly-review-card'));
    JointCall.loadNotice(document.getElementById('joint-call-notice'));
    RecoverableVolume.load(document.getElementById('dashboard-volume-card'), ensureTrainingLoadPayload);
  }
});
async function loadTodayWorkoutPreview() {
  const box = document.getElementById('dashboard-today-workout');
  if (!box) return;
  const hide = () => { box.hidden = true; box.replaceChildren(); };
  try {
    const res = await fetch(trainingUrl('/api/mesocycles'));
    if (!res.ok) throw new Error('unavailable');
    const plan = (await res.json()).find(p => p.active && !p.archived);
    const done = new Set(((plan && plan.completed) || []).map(c => c.session_id));
    const next = plan && plan.weeks.flatMap(w => w.sessions).find(x => !done.has(x.id));
    if (!next) return hide();
    const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
    const head = mk('div', 'today-workout-head');
    const text = mk('div');
    text.append(mk('div', 'today-workout-label', 'Up next · ' + plan.name), mk('div', 'today-workout-name', next.name));
    const toggle = mk('button', 'btn btn-secondary', 'Preview day'); toggle.type = 'button';
    const list = mk('ul', 'today-workout-list'); list.id = 'dashboard-today-workout-list'; list.hidden = true;
    toggle.setAttribute('aria-controls', list.id); toggle.setAttribute('aria-expanded', 'false');
    for (const move of next.exercises) {
      const li = mk('li');
      li.append(mk('div', 'today-workout-move', move.title), mk('div', 'today-workout-moves', plannedSetsText(move.sets)));
      if (move.notes) li.append(mk('div', 'today-workout-note', move.notes));
      list.append(li);
    }
    if (!next.exercises.length) list.append(mk('li', 'today-workout-moves', 'No movements planned for this day.'));
    toggle.addEventListener('click', () => {
      list.hidden = !list.hidden;
      toggle.textContent = list.hidden ? 'Preview day' : 'Hide preview';
      toggle.setAttribute('aria-expanded', String(!list.hidden));
    });
    head.append(text, toggle);
    const inner = mk('div', 'today-workout-inner'); inner.append(head, list);
    box.replaceChildren(inner); box.hidden = false;
  } catch { hide(); }
}
async function loadTrainingLoadCard() {
  loadTodayWorkoutPreview();
  WeeklyReview.load(document.getElementById('weekly-review-card'));
  JointCall.loadNotice(document.getElementById('joint-call-notice'));
  RecoverableVolume.load(document.getElementById('dashboard-volume-card'), ensureTrainingLoadPayload);
  const dashboardWrap = document.querySelector('.dashboard-wrap');
  if (!dashboardWrap) return;
  try {
    const [trainingRes, readinessHistory] = await Promise.all([
      ensureTrainingLoadPayload(),
      ensureReadinessCombinedHistoryPayload(),
    ]);
    _renderTodayCards(trainingRes, 0);
    if (document.getElementById('tab-dashboard').classList.contains('active')) {
      DailyCoach.mount(todayStr(), !!trainingRes?.today?.checkin_exists);
    }
    renderTodayReadinessChart(readinessHistory);
    renderTodayPatternFatigueCard();
    renderDashboardRecentSessions(trainingRes);
    renderDashboardVFCard();
  } catch {
    _destroyTodayReadinessChart();
    const readinessSummary = document.getElementById('dashboard-readiness-summary');
    if (readinessSummary) {
      readinessSummary.innerHTML = '<div class="readiness-label">Readiness data unavailable right now.</div>';
    }
    const patternCard = document.getElementById('dashboard-pattern-card');
    if (patternCard) {
      patternCard.innerHTML = '<h2 class="dashboard-card-title">Pattern stress</h2><div class="today-chart-empty">Pattern data unavailable right now.</div>';
    }
    const jointCard = document.getElementById('today-joint-card'); if (jointCard) { jointCard.style.display = 'none'; jointCard.innerHTML = ''; }
  }
}
