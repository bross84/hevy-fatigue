// Dashboard Movement Trend card: movement search, metric and window, chart (#315 step 7).
// Classic script loaded just before the page script: its functions stay page-wide under their old names.

// ═══ Movement Trend ═══════════════════════════════════
function _destroyMvtChart() {
  if (mvtChart) { mvtChart.destroy(); mvtChart = null; }
}

function _mvtSetState(state) {
  // state: 'placeholder' | 'loading' | 'chart'
  document.getElementById('mvt-placeholder').style.display = state === 'placeholder' ? '' : 'none';
  document.getElementById('mvt-loading').style.display     = state === 'loading'     ? 'flex' : 'none';
  document.getElementById('mvt-chart-wrap').style.display  = state === 'chart'       ? '' : 'none';
}

function _mvtCloseDropdown() {
  const dd = document.getElementById('mvt-dropdown');
  if (dd) dd.style.display = 'none';
}

async function _mvtSearch(q) {
  const reqId = ++mvtSearchReqId;
  if (q.trim().length < 2) {
    _mvtCloseDropdown();
    return;
  }
  try {
    const r = await fetch(`/api/movements/search?q=${encodeURIComponent(q)}`);
    const d = await r.json();
    if (reqId !== mvtSearchReqId) return;
    const rawItems = Array.isArray(d.items) ? d.items : [];
    const fallbackTitles = Array.isArray(d.results) ? d.results : [];
    const normalized = rawItems.length
      ? rawItems.map(item => ({
          exercise_id: String(item.exercise_id || ''),
          title: String(item.title || ''),
        })).filter(item => item.title)
      : fallbackTitles.map(title => ({ exercise_id: '', title: String(title || '') })).filter(item => item.title);
    _mvtRenderDropdown(normalized);
  } catch (_) {
    if (reqId !== mvtSearchReqId) return;
    _mvtCloseDropdown();
  }
}

function _mvtRenderDropdown(items) {
  const dd = document.getElementById('mvt-dropdown');
  if (!dd) return;
  if (!items.length) {
    _mvtCloseDropdown();
    return;
  }
  dd.innerHTML = items.map(item =>
    `<div class="mvt-dropdown-item" data-exercise-id="${escHtml(item.exercise_id || '')}" data-title="${escHtml(item.title || '')}">${escHtml(item.title || '')}</div>`
  ).join('');
  dd.style.display = 'block';
}

function _mvtSelectMovement(selection) {
  mvtSearchReqId += 1;
  clearTimeout(mvtSearchTimer);
  mvtSelectedMovementId = selection.exercise_id || null;
  mvtSelectedMovementTitle = selection.title || null;
  document.getElementById('mvt-search-input').value = selection.title || '';
  _mvtCloseDropdown();
  _mvtLoadTrend();
}

function _mvtSetControls(metric, window) {
  mvtMetric = metric;
  mvtWindow = window;
  for (const [key, value] of [['metric', metric], ['window', window]]) {
    document.querySelectorAll(`#mvt-${key}-selector button`).forEach(button => {
      const active = button.dataset[key] === value;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }
}

function _mvtClear() {
  mvtTrendReqId += 1;
  mvtSelectedMovementId = null;
  mvtSelectedMovementTitle = null;
  mvtLastData = null;
  mvtSearchReqId += 1;
  clearTimeout(mvtSearchTimer);
  document.getElementById('mvt-search-input').value = '';
  _mvtCloseDropdown();
  _destroyMvtChart();
  _mvtSetState('placeholder');
  document.getElementById('mvt-placeholder').textContent = 'Search for a movement to see its trend';
}

async function _mvtLoadTrend() {
  if (!mvtSelectedMovementId && !mvtSelectedMovementTitle) return;
  const reqId = ++mvtTrendReqId;
  const metric = mvtMetric;
  mvtLastData = null;
  _destroyMvtChart();
  _mvtSetState('loading');

  const usingVolume = metric === 'volume';
  const endpoint = usingVolume ? '/api/movements/volume-trend' : '/api/movements/session-trend';
  const params = new URLSearchParams({ window: mvtWindow });
  if (mvtSelectedMovementId) params.set('exercise_id', mvtSelectedMovementId);
  else if (mvtSelectedMovementTitle) params.set('exercise', mvtSelectedMovementTitle);

  try {
    const url = `${endpoint}?${params.toString()}`;
    const r = await fetch(url);
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.detail || r.statusText);
    }
    const rows = await r.json();
    if (reqId !== mvtTrendReqId) return;
    const normalized = rows.map(row => {
      if (usingVolume) {
        return {
          date: row.week_start,
          value: row.weekly_volume,
        };
      }
      return {
        date: row.session_date,
        value: row[metric],
      };
    }).sort((a, b) => String(a.date).localeCompare(String(b.date)));

    if (!normalized.some(point => Number.isFinite(point.value))) {
      mvtLastData = null;
      _mvtSetState('placeholder');
      document.getElementById('mvt-placeholder').textContent = `No ${_mvtMetricLabel(metric)} data for this movement and window`;
      return;
    }

    mvtLastData = {
      metric,
      label: _mvtMetricLabel(metric),
      points: normalized,
    };
    _mvtSetState('chart');
    _mvtRenderChart(mvtLastData);
  } catch (err) {
    if (reqId !== mvtTrendReqId) return;
    mvtLastData = null;
    _mvtSetState('placeholder');
    document.getElementById('mvt-placeholder').textContent = `Could not load trend: ${err.message}`;
  }
}

function _mvtRenderChart(payload) {
  if (!payload || !Array.isArray(payload.points)) return;
  _destroyMvtChart();
  const c = themeColors();
  const ctx = document.getElementById('mvt-chart').getContext('2d');

  const labels = payload.points.map(p => _mvtDateLabel(p.date));
  const values = payload.points.map(p => (p.value === null || p.value === undefined ? null : Number(p.value)));

  const finite = values.filter(v => Number.isFinite(v));
  let yMin = 0;
  let yMax = 1;
  if (finite.length) {
    const minVal = Math.min(...finite);
    const maxVal = Math.max(...finite);
    const span = Math.max(maxVal - minVal, 1);
    const pad = span * 0.10;
    yMin = Math.max(0, minVal - pad);
    yMax = maxVal + pad;
    if (yMax <= yMin) yMax = yMin + 1;
  }

  mvtChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: payload.label,
          data: values,
          borderColor: c.accent,
          backgroundColor: c.accent,
          borderWidth: 2,
          pointRadius: 4,
          pointHoverRadius: 6,
          pointBackgroundColor: c.accent,
          pointBorderColor: c.card,
          pointBorderWidth: 2,
          tension: 0.3,
          spanGaps: false,
          fill: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: c.card,
          borderColor: c.border,
          borderWidth: 1,
          titleColor: c.text,
          bodyColor: c.muted,
          padding: 10,
          callbacks: {
            title(items) {
              const idx = items?.[0]?.dataIndex;
              if (idx === undefined || idx === null) return '';
              return labels[idx] || '';
            },
            label(item) {
              return `${payload.label}: ${_mvtFormatValue(item.raw)} ${_mvtMetricUnit(payload.metric)}`;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            color: c.muted,
            font: { size: 10 },
            maxTicksLimit: 6,
          },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
        y: {
          type: 'linear',
          suggestedMin: yMin,
          suggestedMax: yMax,
          title: { display: true, text: payload.label, color: c.muted, font: { size: 10 } },
          ticks: { color: c.muted, font: { size: 10 } },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
      },
    },
  });
}

function _mvtInitHandlers() {
  const input = document.getElementById('mvt-search-input');
  if (!input || mvtHandlersBound) return;
  mvtHandlersBound = true;
  _mvtSetControls(mvtMetric, mvtWindow);

  input.addEventListener('input', () => {
    clearTimeout(mvtSearchTimer);
    const val = input.value;
    if (val.trim().length < 2) {
      mvtSearchReqId += 1;
      _mvtCloseDropdown();
      return;
    }
    mvtSearchTimer = setTimeout(() => _mvtSearch(val), 300);
  });

  document.getElementById('mvt-dropdown').addEventListener('click', e => {
    const item = e.target.closest('.mvt-dropdown-item');
    if (!item) return;
    _mvtSelectMovement({
      exercise_id: item.dataset.exerciseId || '',
      title: item.dataset.title || '',
    });
  });

  document.getElementById('mvt-clear-btn').addEventListener('click', () => _mvtClear());

  document.getElementById('mvt-metric-selector').addEventListener('click', e => {
    const btn = e.target.closest('button[data-metric]');
    if (!btn) return;
    const next = String(btn.dataset.metric || '').toLowerCase();
    if (!next || next === mvtMetric) return;
    _mvtSetControls(next, mvtWindow);
    if (mvtSelectedMovementId || mvtSelectedMovementTitle) _mvtLoadTrend();
  });

  document.getElementById('mvt-window-selector').addEventListener('click', e => {
    const btn = e.target.closest('button[data-window]');
    if (!btn) return;
    const next = String(btn.dataset.window || '').toLowerCase();
    if (!next || next === mvtWindow) return;
    _mvtSetControls(mvtMetric, next);
    if (mvtSelectedMovementId || mvtSelectedMovementTitle) _mvtLoadTrend();
  });
}
