// Dashboard Trends tab: readiness and pattern charts, plus the Volume · Fatigue chart helpers (#315 step 5).
// Classic script loaded just before the page script: its functions stay page-wide under their old names.

// ═══ Trends tab ═══════════════════════════════════════

async function ensureTrainingLoadPayload() {
  if (_trainingLoadPayload) return _trainingLoadPayload;
  if (_trainingLoadFetchPromise) return _trainingLoadFetchPromise;

  _trainingLoadFetchPromise = fetch('/api/training-load?days=180')
    .then(r => r.json())
    .then(d => {
      _trainingLoadPayload = d || {};
      _tlHistory = _trainingLoadPayload.history || [];
      _tlThresholds = _trainingLoadPayload.thresholds || null;
      return _trainingLoadPayload;
    })
    .finally(() => {
      _trainingLoadFetchPromise = null;
    });

  return _trainingLoadFetchPromise;
}

async function ensureReadinessCombinedHistoryPayload() {
  if (_readinessCombinedHistoryPayload) return _readinessCombinedHistoryPayload;
  if (_readinessCombinedHistoryFetchPromise) return _readinessCombinedHistoryFetchPromise;

  _readinessCombinedHistoryFetchPromise = fetch('/api/readiness/combined-history?days=30')
    .then(r => r.json().then(d => ({ ok: r.ok, data: d })))
    .then(({ ok, data }) => {
      if (!ok) throw new Error(data?.detail || 'Failed to load readiness history.');
      _readinessCombinedHistoryPayload = Array.isArray(data) ? data : [];
      return _readinessCombinedHistoryPayload;
    })
    .finally(() => {
      _readinessCombinedHistoryFetchPromise = null;
    });

  return _readinessCombinedHistoryFetchPromise;
}

function invalidateTodayCaches() {
  _trainingLoadPayload = null;
  _readinessCombinedHistoryPayload = null;
}

function _destroyTodayReadinessChart() {
  if (todayReadinessChart) {
    todayReadinessChart.destroy();
    todayReadinessChart = null;
  }
}

function _destroyTodayPatternFatigueChart() {
  if (todayPatternFatigueChart) {
    todayPatternFatigueChart.destroy();
    todayPatternFatigueChart = null;
  }
}

function _todayReadinessBandsPlugin(history=[]) {
  return {
    id: 'todayReadinessBands',
    beforeDatasetsDraw(chart) {
      const {ctx,chartArea,scales}=chart;
      if(!chartArea||!scales?.y||!scales?.x)return;
      ctx.save();ctx.fillStyle='rgba(82,178,207,0.22)';
      history.forEach((day,index)=>{
        const range=day.historical_range;if(!range?.sufficient)return;
        const x=scales.x.getPixelForValue(index);
        const left=index===0?chartArea.left:(scales.x.getPixelForValue(index-1)+x)/2;
        const right=index===history.length-1?chartArea.right:(x+scales.x.getPixelForValue(index+1))/2;
        const top=scales.y.getPixelForValue(range.upper),bottom=scales.y.getPixelForValue(range.lower);
        ctx.fillRect(left,top,right-left,Math.max(1,bottom-top));
      });
      ctx.restore();
    },
  };
}

let _todayPatternRange = 7;
let _todayPatternSignal = 'atl'; // 'atl' | 'tonnage'

async function renderTodayPatternFatigueCard() {
  const card = document.getElementById('today-pattern-fatigue-card');
  if (!card) return;

  try {
    const payload = await ensureTrainingLoadPayload();
    const history = _trendSlice(payload?.history || [], 30);
    const hasPatternLoads = history.some(h => h && typeof h === 'object' && h.pattern_loads && h.pattern_loads.knee && h.pattern_loads.hip && h.pattern_loads.push && h.pattern_loads.pull);

    card.innerHTML = `
      <div class="card-title">Per-Pattern Fatigue Trend<span style="position:relative;display:inline-flex;align-items:center;margin-left:6px;cursor:default;" onmouseenter="this.querySelector('.pf-tooltip').style.display='block'" onmouseleave="this.querySelector('.pf-tooltip').style.display='none'"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color:var(--muted);vertical-align:middle;" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><circle cx="12" cy="8" r="0.5" fill="currentColor"/></svg><span class="pf-tooltip" style="display:none;position:absolute;top:20px;right:0;width:260px;background:var(--card);border:0.5px solid var(--border);border-radius:8px;padding:10px 12px;font-size:12px;color:var(--text-secondary);z-index:100;line-height:1.5;">Shows the 7-day EWMA training load (ATL) per movement pattern across your full training history. The 7/14/30 day buttons control the smoothing window applied to the data - wider windows produce smoother lines. ATL shows stress-weighted load; Tonnage shows raw volume EWMA.</span></span></div>
      <div class="chart-controls">
      <div class="trend-range" id="today-pattern-range">
        <button class="btn btn-secondary${_todayPatternRange === 7 ? ' active' : ''}" data-pattern-range="7">7 Day</button>
        <button class="btn btn-secondary${_todayPatternRange === 14 ? ' active' : ''}" data-pattern-range="14">14 Day</button>
        <button class="btn btn-secondary${_todayPatternRange === 30 ? ' active' : ''}" data-pattern-range="30">30 Day</button>
      </div>
      <div class="trend-range" id="today-pattern-signal">
        <button class="btn btn-secondary${_todayPatternSignal === 'atl' ? ' active' : ''}" data-pattern-signal="atl">ATL</button>
        <button class="btn btn-secondary${_todayPatternSignal === 'tonnage' ? ' active' : ''}" data-pattern-signal="tonnage">Tonnage</button>
      </div>
      </div>
      ${(!history.length || !hasPatternLoads)
        ? '<div class="today-chart-empty">Pattern data unavailable for this date range.</div>'
        : '<div class="today-chart-wrap"><canvas id="today-pattern-fatigue-chart"></canvas></div>'
      }
    `;

    if (!history.length || !hasPatternLoads) {
      _destroyTodayPatternFatigueChart();
      return;
    }

    _destroyTodayPatternFatigueChart();
    _renderTrendPatternChart(history, 'today-pattern-fatigue-chart', _todayPatternRange, _todayPatternSignal);
  } catch {
    _destroyTodayPatternFatigueChart();
    card.innerHTML = '<div class="card-title">Per-Pattern Fatigue Trend<span style="position:relative;display:inline-flex;align-items:center;margin-left:6px;cursor:default;" onmouseenter="this.querySelector(\'.pf-tooltip\').style.display=\'block\'" onmouseleave="this.querySelector(\'.pf-tooltip\').style.display=\'none\'"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color:var(--muted);vertical-align:middle;" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><circle cx="12" cy="8" r="0.5" fill="currentColor"/></svg><span class="pf-tooltip" style="display:none;position:absolute;top:20px;right:0;width:260px;background:var(--card);border:0.5px solid var(--border);border-radius:8px;padding:10px 12px;font-size:12px;color:var(--text-secondary);z-index:100;line-height:1.5;">Shows the 7-day EWMA training load (ATL) per movement pattern across your full training history. The 7/14/30 day buttons control the smoothing window applied to the data - wider windows produce smoother lines. ATL shows stress-weighted load; Tonnage shows raw volume EWMA.</span></span></div><div class="today-chart-empty">Unable to load pattern data.</div>';
  }
}

document.addEventListener('click', async function _todayPatternRangeHandler(e) {
  const btn = e.target.closest('#today-pattern-range button[data-pattern-range]');
  if (!btn) return;
  _todayPatternRange = Number(btn.dataset.patternRange);
  document.querySelectorAll('#today-pattern-range button').forEach(b => b.classList.toggle('active', b === btn));
  await renderTodayPatternFatigueCard();
});

document.addEventListener('click', async function _todayPatternSignalHandler(e) {
  const btn = e.target.closest('#today-pattern-signal button[data-pattern-signal]');
  if (!btn) return;
  _todayPatternSignal = btn.dataset.patternSignal;
  document.querySelectorAll('#today-pattern-signal button').forEach(b => b.classList.toggle('active', b === btn));
  await renderTodayPatternFatigueCard();
});

function renderTodayReadinessChart(history) {
  const card = document.getElementById('today-readiness-trend-card');
  if (!card) return;

  if (!Array.isArray(history) || !history.length) {
    _destroyTodayReadinessChart();
    card.innerHTML = '<div class="card-title">Fatigue Trend</div><div class="today-chart-empty">No readiness trend data yet.</div>';
    return;
  }

  const latest=history[history.length-1],range=latest?.historical_range;
  const rangeText=range?.sufficient
    ? `Usual range ${Number(range.lower).toFixed(1)}–${Number(range.upper).toFixed(1)} · ${range.observations} valid observations in the prior ${range.window_days} days`
    : `Personal range collecting · ${range?.observations ?? 0}/${range?.minimum_observations ?? 14} valid observations; at least ${range?.minimum_span_days ?? 28} days of observed span required`;
  card.innerHTML = `
    <div class="today-chart-legend"><span class="today-chart-legend-swatch" id="today-readiness-legend-swatch"></span><span class="today-chart-legend-label">Fatigue Trend</span></div>
    <div class="today-chart-bands-legend"><span>Solid: smoothed fatigue · Dashed: raw combined score · Shading: your usual range (the middle 80% of your recent days)</span></div>
    <p class="today-chart-note">${escHtml(rangeText)}</p>
    <div class="today-chart-wrap"><canvas id="today-readiness-chart"></canvas></div>
    <div class="today-chart-note">Your usual range is descriptive, not an optimal recovery zone. The 0–20 scale and raw ratings are unchanged. Each day's range excludes that day and future data; missing or ineligible observations are not zero.</div>
  `;

  const c = themeColors();
  const ctx = document.getElementById('today-readiness-chart').getContext('2d');
  const labels = history.map(item => _dateLabel(item.date));
  const points = history.map(item => !item.data_sufficient || item.smoothed_score == null ? null : Number(item.smoothed_score));
  _destroyTodayReadinessChart();

  todayReadinessChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: 'Fatigue trend',
          data: points,
          borderColor: c.accent,
          backgroundColor: c.accent + '33',
          pointBackgroundColor: c.accent,
          pointBorderColor: c.card,
          pointBorderWidth: 1.5,
          pointRadius: 2.5,
          pointHoverRadius: 6,
          pointHitRadius: 12,
          borderWidth: 2.5,
          tension: 0.35,
          spanGaps: false,
        },
        {label:'Raw combined',data:history.map(day=>day.combined_score ?? null),
          borderColor:c.accent,borderDash:[5,4],borderWidth:1,pointRadius:1,
          spanGaps:false,tension:0},
      ],
    },
    options: {
      ..._trendChartBaseOptions(),
      plugins: {
        ..._trendChartBaseOptions().plugins,
        legend: { display: false },
        tooltip: {
          ..._trendChartBaseOptions().plugins.tooltip,
          callbacks: {
            title(items) {
              const idx = items?.[0]?.dataIndex ?? 0;
              return _dateLabel(history[idx].date);
            },
            label(ctxItem) {
              if (ctxItem.parsed?.y == null) return 'Combined: no check-in';
              return `${ctxItem.datasetIndex===1?'Raw combined':'Fatigue trend'}: ${Number(ctxItem.parsed.y).toFixed(1)}`;
            },
            afterBody(items) {
              const idx = items?.[0]?.dataIndex ?? 0;
              const day = history[idx] || {};
              return [
                day.historical_range?.sufficient ? `Prior usual range: ${day.historical_range.lower}–${day.historical_range.upper} (${day.historical_range.observations} observations)` : 'Personal range: insufficient history',
                `Relative position: ${(day.historical_position || 'unavailable').replaceAll('_',' ')}`,
                `Combined: ${day.combined_score == null ? 'unavailable' : Number(day.combined_score).toFixed(1)}`,
                `Objective: ${day.objective_score == null ? 'unavailable' : Number(day.objective_score).toFixed(1)}`,
                `Subjective: ${day.subjective_score == null ? 'none' : Number(day.subjective_score).toFixed(1)}`,
              ];
            },
          },
        },
      },
      scales: {
        ..._trendChartBaseOptions().scales,
        x: {
          ..._trendChartBaseOptions().scales.x,
          grid: { color: 'rgba(128,128,128,0.15)' },
          ticks: { ..._trendChartBaseOptions().scales.x.ticks, maxTicksLimit: 7 },
        },
        y: {
          ..._trendChartBaseOptions().scales.y,
          min: 0,
          max: 20,
          grid: { color: 'rgba(128,128,128,0.15)' },
          ticks: { ..._trendChartBaseOptions().scales.y.ticks, stepSize: 1 },
        },
      },
    },
    plugins: [_todayReadinessBandsPlugin(history)],
  });
    const swatch = document.getElementById('today-readiness-legend-swatch');
    if (swatch) swatch.style.backgroundColor = c.accent;
}

function _trendChartBaseOptions() {
  const c = themeColors();
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: { labels: { color: c.muted, font: { size: 11 } } },
      tooltip: {
        backgroundColor: c.card,
        borderColor: c.border,
        borderWidth: 1,
        titleColor: c.text,
        bodyColor: c.muted,
        padding: 10,
      },
    },
    scales: {
      x: {
        ticks: { color: c.muted, font: { size: 10 }, maxTicksLimit: 12 },
        grid: { color: 'rgba(255,255,255,0.05)' },
      },
      y: {
        ticks: { color: c.muted, font: { size: 10 } },
        grid: { color: 'rgba(255,255,255,0.05)' },
      },
    },
  };
}

function _renderTrendPatternChart(history, canvasId, windowDays = 14, signal = 'atl') {
  const c = themeColors();
  const ctx = document.getElementById(canvasId).getContext('2d');
  const labels = history.map(h => _dateLabel(h.date));
  const field = signal === 'tonnage' ? 'ton_atl' : 'atl';
  const kneeRaw = history.map(h => Number(h.pattern_loads?.knee?.[field] || 0));
  const hipRaw = history.map(h => Number(h.pattern_loads?.hip?.[field] || 0));
  const pushRaw = history.map(h => Number(h.pattern_loads?.push?.[field] || 0));
  const pullRaw = history.map(h => Number(h.pattern_loads?.pull?.[field] || 0));
  const armsRaw = history.map(h => Number(h.pattern_loads?.arms?.[field] || 0));
  const kneeSmoothed = _trendRollingAvg(kneeRaw, windowDays);
  const hipSmoothed = _trendRollingAvg(hipRaw, windowDays);
  const pushSmoothed = _trendRollingAvg(pushRaw, windowDays);
  const pullSmoothed = _trendRollingAvg(pullRaw, windowDays);
  const armsSmoothed = _trendRollingAvg(armsRaw, windowDays);

  const chart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: 'Knee',
          data: kneeSmoothed,
          borderColor: c.quad,
          backgroundColor: c.quad + '33',
          pointRadius: 2,
          pointHoverRadius: 5,
          borderWidth: 2,
          tension: 0.35,
        },
        {
          label: 'Hip',
          data: hipSmoothed,
          borderColor: c.posterior,
          backgroundColor: c.posterior + '33',
          pointRadius: 2,
          pointHoverRadius: 5,
          borderWidth: 2,
          tension: 0.35,
        },
        {
          label: 'Push',
          data: pushSmoothed,
          borderColor: c.push,
          backgroundColor: c.push + '33',
          pointRadius: 2,
          pointHoverRadius: 5,
          borderWidth: 2,
          tension: 0.35,
        },
        {
          label: 'Pull',
          data: pullSmoothed,
          borderColor: c.pull,
          backgroundColor: c.pull + '33',
          pointRadius: 2,
          pointHoverRadius: 5,
          borderWidth: 2,
          tension: 0.35,
        },
        {
          label: 'Arms',
          data: armsSmoothed,
          borderColor: c.arms,
          backgroundColor: c.arms + '33',
          pointRadius: 2,
          pointHoverRadius: 5,
          borderWidth: 2,
          tension: 0.35,
        },
      ],
    },
    options: {
      ..._trendChartBaseOptions(),
      scales: {
        ..._trendChartBaseOptions().scales,
        x: {
          ..._trendChartBaseOptions().scales.x,
        },
        y: {
          ..._trendChartBaseOptions().scales?.y,
          title: {
            display: true,
            text: signal === 'tonnage' ? 'Tonnage (EWMA)' : 'ATL',
            color: c.muted,
            font: { size: 11 },
          },
        },
      },
      plugins: {
        ..._trendChartBaseOptions().plugins,
        tooltip: {
          ..._trendChartBaseOptions().plugins.tooltip,
          callbacks: {
            title(items) {
              const idx = items?.[0]?.dataIndex ?? 0;
              return _dateLabel(history[idx].date);
            },
            label(ctxItem) {
              const plotted = Number(ctxItem.parsed?.y ?? 0);
              if (ctxItem.dataset.label === 'Knee') return `Knee: ${_fmt1(plotted)}`;
              if (ctxItem.dataset.label === 'Hip') return `Hip: ${_fmt1(plotted)}`;
              if (ctxItem.dataset.label === 'Push') return `Push: ${_fmt1(plotted)}`;
              if (ctxItem.dataset.label === 'Arms') return `Arms: ${_fmt1(plotted)}`;
              return `Pull: ${_fmt1(plotted)}`;
            },
          },
        },
      },
    },
  });

  if (canvasId === 'today-pattern-fatigue-chart') {
    todayPatternFatigueChart = chart;
  }
}

// ═══ Volume · Fatigue chart helpers ═════════════════════════════════════════

function _vfBuildBarLineChart(canvasId, barData, barLabel, barColor, barAxisTitle, readinessData, labels, rawData) {
  const c = themeColors();
  const ctx = document.getElementById(canvasId)?.getContext('2d');
  if (!ctx) return null;

  const maxBar = Math.ceil(Math.max(...barData.filter(v => v !== null && v > 0), 1));
  const readinessColor = '#F59E0B';

  return new Chart(ctx, {
    data: {
      labels,
      datasets: [
        {
          type: 'bar',
          label: barLabel,
          data: barData,
          backgroundColor: barColor + '33',
          borderColor: barColor,
          borderWidth: 1.5,
          borderRadius: 3,
          yAxisID: 'y',
          order: 2,
        },
        {
          type: 'line',
          label: 'Fatigue',
          data: readinessData,
          borderColor: readinessColor,
          backgroundColor: 'transparent',
          borderWidth: 2,
          borderDash: [5, 3],
          pointRadius: 3,
          pointHoverRadius: 5,
          pointBackgroundColor: readinessColor,
          tension: 0.35,
          yAxisID: 'y1',
          order: 1,
          spanGaps: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title(items) {
              const idx = items?.[0]?.dataIndex ?? 0;
              return _dateLabel(rawData[idx]?.date || labels[idx]);
            },
            label(ctxItem) {
              const value = ctxItem.parsed?.y;
              if (ctxItem.dataset.label === 'Fatigue') {
                return value !== null && value !== undefined ? `Fatigue: ${_fmt1(value)}` : 'Fatigue: —';
              }
              if (value === 0) return 'Rest day';
              return `${ctxItem.dataset.label}: ${_fmt1(value)}`;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            color: c.muted,
            font: { size: 11 },
            maxTicksLimit: 10,
            maxRotation: 0,
          },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
        y: {
          position: 'left',
          title: { display: true, text: barAxisTitle, color: c.muted, font: { size: 11 } },
          ticks: {
            color: c.muted,
            font: { size: 11 },
            callback: v => {
              if (barAxisTitle === 'Lbs' && v >= 1000) return Math.round(v / 1000) + 'k';
              return Math.ceil(v);
            },
          },
          grid: { color: 'rgba(128,128,128,0.08)' },
          min: 0,
          max: Math.ceil(maxBar * 1.1),
        },
        y1: {
          position: 'right',
          title: { display: true, text: 'Fatigue', color: readinessColor, font: { size: 11 } },
          ticks: { color: readinessColor, font: { size: 11 } },
          grid: { drawOnChartArea: false },
          min: 0,
          max: 20,
        },
      },
    },
  });
}

async function saveMapping() {
  if (!editingTitle || editingId == null) return;
  const btn = document.getElementById('modal-save');
  btn.disabled = true; btn.textContent = 'Saving…';

  const canonicalInput = document.getElementById('mv-canonical-name');

  const payload = {
    pct_quad_dom:    +document.getElementById('mv-quad').value / 100,
    pct_posterior:   +document.getElementById('mv-post').value / 100,
    pct_upper_push:  +document.getElementById('mv-push').value / 100,
    pct_upper_pull:  +document.getElementById('mv-pull').value / 100,
    pct_arms:        +document.getElementById('mv-arms').value / 100,
    is_conditioning: document.getElementById('mv-cond').checked,
    is_reviewed:     true,
    exercise_id:     editingExerciseId,
    canonical_name:  canonicalInput ? canonicalInput.value : '',
  };
  for (const [key, column] of Object.entries(MUSCLE_COLUMN_MAP)) {
    payload[column] = +document.getElementById(`mv-m-${key}`).value / 100;
  }

  const mappingKey = String(editingId);

  try {
    const r = await fetch(`/api/exercises/mappings/${encodeURIComponent(mappingKey)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (r.ok) {
      await r.json();
      closeModal();
      await loadExercises();
    } else {
      const err = await r.json().catch(() => ({}));
      alert(`Save failed (${r.status}): ${err.detail || r.statusText}`);
    }
  } catch (e) { alert(`Network error: ${e.message}`); }

  btn.disabled = false; btn.textContent = 'Save & Mark Reviewed';
}
