// Dashboard Exercises tab (catalog table, conflicts, info box) and Exercise Metrics tab (#315 step 4).
// Classic script loaded just before the page script, after the page markup: its functions stay page-wide under their
// old names, and its listeners find their elements.

// ═══ Exercises info toggle ════════════════════════════
function toggleExInfo() {
  const box     = document.getElementById('ex-info-box');
  const chevron = document.getElementById('ex-info-chevron');
  const open    = box.style.display !== 'none';
  box.style.display    = open ? 'none' : 'block';
  chevron.style.transform = open ? 'rotate(-90deg)' : 'rotate(0deg)';
  localStorage.setItem('ex-info-open', open ? '0' : '1');
}

// ═══ Exercises tab ════════════════════════════════════
async function loadExerciseConflicts() {
  const wrap = document.getElementById('ex-conflict-wrap');
  if (!wrap) return;
  wrap.innerHTML = '<div class="loading-wrap"><span class="spinner"></span> Checking for conflicts…</div>';
  try {
    const r = await fetch('/api/exercises/conflicts');
    const rows = await r.json();
    if (!r.ok) throw new Error(rows.detail || 'Failed to load conflicts.');
    exerciseConflictRows = Array.isArray(rows) ? rows : [];
    exerciseConflictEditingId = null;
    _setExConflictCollapsed(exerciseConflictRows.length === 0);
    renderExerciseConflictTable();
    _updateExConflictBadge();
  } catch (e) {
    wrap.innerHTML = `<div style="color:var(--danger)">Failed to load conflicts: ${escHtml(e.message || '')}</div>`;
  }
}

function _setExConflictCollapsed(collapsed) {
  exConflictCollapsed = !!collapsed;
  const body = document.getElementById('ex-conflict-body');
  const chevron = document.getElementById('ex-conflict-chevron');
  if (body) body.style.display = exConflictCollapsed ? 'none' : 'block';
  if (chevron) chevron.style.transform = exConflictCollapsed ? 'rotate(-90deg)' : 'rotate(0deg)';
}

function toggleExConflictCard() {
  _setExConflictCollapsed(!exConflictCollapsed);
}

function _updateExConflictBadge() {
  const count = exerciseConflictRows.length;
  ['ex-conflict-badge', 'ex-conflict-badge-mobile'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (count > 0) {
      el.textContent = count;
      el.style.display = 'inline-block';
    } else {
      el.style.display = 'none';
    }
  });
}

async function _updateWoPendingBadge() {
  try {
    const r = await fetch('/api/workout-sessions/pending-count?days=45');
    if (!r.ok) return;
    const data = await r.json();
    const count = data.count || 0;
    ['wo-pending-badge', 'wo-pending-badge-mobile'].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      if (count > 0) {
        el.textContent = count;
        el.style.display = 'inline-block';
      } else {
        el.style.display = 'none';
      }
    });
  } catch { /* silent — badge is ambient only */ }
}

function renderExerciseConflictTable() {
  const wrap = document.getElementById('ex-conflict-wrap');
  if (!wrap) return;
  if (!exerciseConflictRows.length) {
    wrap.innerHTML = '<div class="exercise-canonical-empty">No conflicts detected.</div>';
    return;
  }
  const rows = exerciseConflictRows.map(row => {
    const isEditing = exerciseConflictEditingId === row.exercise_id;
    const nameCell = isEditing
      ? `<input type="text" class="search-input ex-conflict-input" data-exercise-id="${escHtml(row.exercise_id)}" value="${escHtml(row.hevy_title)}" autocomplete="off" style="width:100%;">`
      : `<span>${escHtml(row.hevy_title)}</span>`;
    const actionCell = isEditing
      ? `<div class="exercise-canonical-edit-actions">
           <button class="btn btn-primary" style="width:auto;padding:8px 12px;" data-exercise-id="${escHtml(row.exercise_id)}" onclick="resolveExerciseConflict(this.dataset.exerciseId)">Set Name</button>
           <button class="btn btn-secondary" style="width:auto;padding:8px 12px;" onclick="cancelExerciseConflictEdit()">Cancel</button>
         </div>`
      : `<div style="display:flex;gap:6px;">
           <button class="btn btn-sm btn-primary" data-exercise-id="${escHtml(row.exercise_id)}" onclick="editExerciseConflict(this.dataset.exerciseId)">Set Name</button>
           <button class="btn btn-sm btn-secondary" data-exercise-id="${escHtml(row.exercise_id)}" onclick="dismissExerciseConflict(this.dataset.exerciseId)">Dismiss</button>
         </div>`;
    return `<tr>
      <td>${escHtml(row.stored_title)}</td>
      <td>${nameCell}</td>
      <td>${actionCell}</td>
    </tr>`;
  }).join('');
  wrap.innerHTML = `<div class="table-scroll"><table>
    <thead><tr>
      <th>Stored Name</th>
      <th>Hevy Name (new)</th>
      <th>Action</th>
    </tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`;
}

function editExerciseConflict(exerciseId) {
  cancelExerciseOverrideForm();
  exerciseConflictEditingId = exerciseId;
  renderExerciseConflictTable();
}

function cancelExerciseConflictEdit() {
  exerciseConflictEditingId = null;
  renderExerciseConflictTable();
}

async function resolveExerciseConflict(exerciseId) {
  const input = document.querySelector(`.ex-conflict-input[data-exercise-id="${CSS.escape(exerciseId)}"]`);
  const canonical_title = input ? input.value.trim() : '';
  if (!canonical_title) { alert('Please enter a canonical name.'); return; }
  try {
    const r = await fetch(`/api/exercises/conflicts/${encodeURIComponent(exerciseId)}/resolve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ canonical_title }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || 'Failed to resolve conflict.');
    await loadExerciseConflicts();
  } catch (e) {
    alert('Error: ' + (e.message || 'Unknown error'));
  }
}

async function dismissExerciseConflict(exerciseId) {
  try {
    const r = await fetch(`/api/exercises/conflicts/${encodeURIComponent(exerciseId)}/dismiss`, { method: 'POST' });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || 'Failed to dismiss conflict.');
    await loadExerciseConflicts();
  } catch (e) {
    alert('Error: ' + (e.message || 'Unknown error'));
  }
}

function _exOverrideSetStatus(msg, ok = null) {
  const el = document.getElementById('ex-override-status');
  if (!el) return;
  el.textContent = msg || '';
  if (!msg) {
    el.style.color = 'var(--muted)';
    return;
  }
  if (ok === true) el.style.color = 'var(--success)';
  else if (ok === false) el.style.color = 'var(--danger)';
  else el.style.color = 'var(--muted)';
}

function _exOverrideCloseDropdown() {
  const dd = document.getElementById('ex-override-dropdown');
  if (dd) dd.style.display = 'none';
}

function cancelExerciseOverrideForm() {
  const form = document.getElementById('ex-override-form');
  if (form) form.style.display = 'none';
  exOverrideSelected = null;
  _exOverrideSetStatus('');
  _exOverrideCloseDropdown();
}

function openExerciseOverrideForm() {
  if (exerciseConflictEditingId) {
    cancelExerciseConflictEdit();
  }
  const form = document.getElementById('ex-override-form');
  const searchInput = document.getElementById('ex-override-search-input');
  const canonicalInput = document.getElementById('ex-override-canonical-title');
  if (!form || !searchInput || !canonicalInput) return;
  exOverrideSelected = null;
  searchInput.value = '';
  canonicalInput.value = '';
  _exOverrideSetStatus('');
  form.style.display = 'block';
  searchInput.focus();
}

function _exOverrideRenderDropdown(items) {
  const dd = document.getElementById('ex-override-dropdown');
  if (!dd) return;
  if (!items.length) {
    _exOverrideCloseDropdown();
    return;
  }
  dd.innerHTML = items.map(item => `
    <div class="mvt-dropdown-item" data-exercise-id="${escHtml(item.exercise_id || '')}" data-title="${escHtml(item.title || '')}">
      ${escHtml(item.title || '')}
    </div>
  `).join('');
  dd.style.display = 'block';
}

async function _exOverrideSearch(q) {
  const reqId = ++exOverrideSearchReqId;
  const term = q.trim();
  if (term.length < 2) {
    _exOverrideCloseDropdown();
    return;
  }
  try {
    const r = await fetch(`/api/movements/search?q=${encodeURIComponent(term)}`);
    if (reqId !== exOverrideSearchReqId) return;
    const d = await r.json();
    const rawItems = Array.isArray(d.items) ? d.items : [];
    const fallbackTitles = Array.isArray(d.results) ? d.results : [];
    const normalized = rawItems.length
      ? rawItems.map(item => ({
          exercise_id: String(item.exercise_id || ''),
          title: String(item.title || ''),
        })).filter(item => item.exercise_id && item.title)
      : fallbackTitles.map(title => ({ exercise_id: '', title: String(title || '') })).filter(item => item.title);
    _exOverrideRenderDropdown(normalized);
  } catch (_) {
    if (reqId !== exOverrideSearchReqId) return;
    _exOverrideCloseDropdown();
  }
}

async function saveExerciseOverride() {
  const canonicalInput = document.getElementById('ex-override-canonical-title');
  const saveBtn = document.getElementById('ex-override-save-btn');
  if (!canonicalInput || !saveBtn) return;

  if (!exOverrideSelected || !exOverrideSelected.exercise_id) {
    _exOverrideSetStatus('Select an exercise from the autocomplete list first.', false);
    return;
  }

  const canonical_title = canonicalInput.value.trim();
  if (!canonical_title) {
    _exOverrideSetStatus('Canonical name is required.', false);
    return;
  }

  _exOverrideSetStatus('Saving…');
  saveBtn.disabled = true;
  try {
    const r = await fetch('/api/exercises/canonical', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        exercise_id: exOverrideSelected.exercise_id,
        canonical_title,
      }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || 'Save failed.');
    cancelExerciseOverrideForm();
    await loadExerciseConflicts();
  } catch (e) {
    _exOverrideSetStatus(e.message || 'Save failed.', false);
  } finally {
    saveBtn.disabled = false;
  }
}

function _exOverrideInitHandlers() {
  const searchInput = document.getElementById('ex-override-search-input');
  const canonicalInput = document.getElementById('ex-override-canonical-title');
  const dropdown = document.getElementById('ex-override-dropdown');
  if (!searchInput || !canonicalInput || !dropdown || exOverrideHandlersBound) return;
  exOverrideHandlersBound = true;

  searchInput.addEventListener('input', () => {
    clearTimeout(exOverrideSearchTimer);
    exOverrideSelected = null;
    const value = searchInput.value;
    if (value.trim().length < 2) {
      exOverrideSearchReqId += 1;
      _exOverrideCloseDropdown();
      return;
    }
    exOverrideSearchTimer = setTimeout(() => _exOverrideSearch(value), 300);
  });

  dropdown.addEventListener('click', e => {
    const item = e.target.closest('.mvt-dropdown-item');
    if (!item) return;
    const title = item.dataset.title || '';
    const exerciseId = item.dataset.exerciseId || '';
    searchInput.value = title;
    exOverrideSelected = { exercise_id: exerciseId, title };
    if (!canonicalInput.value.trim()) canonicalInput.value = title;
    _exOverrideSetStatus('');
    _exOverrideCloseDropdown();
  });
}

async function loadExercises() {
  try {
    const r = await fetch('/api/exercises/mappings');
    exercises = await r.json();
    renderExTable();
  } catch {
    document.getElementById('ex-table-wrap').innerHTML =
      '<div style="color:var(--danger)">Failed to load exercise mappings.</div>';
  }
}

function patternChips(ex) {
  if (ex.is_conditioning) return '<span class="chip chip-cond">Excluded from Stress</span>';
  const chips = [];
  if (ex.pct_quad_dom   > 0) chips.push(`<span class="chip chip-quad">Quad ${pct(ex.pct_quad_dom)}</span>`);
  if (ex.pct_posterior  > 0) chips.push(`<span class="chip chip-posterior">Hip ${pct(ex.pct_posterior)}</span>`);
  if (ex.pct_upper_push > 0) chips.push(`<span class="chip chip-push">Push ${pct(ex.pct_upper_push)}</span>`);
  if (ex.pct_upper_pull > 0) chips.push(`<span class="chip chip-pull">Pull ${pct(ex.pct_upper_pull)}</span>`);
  if (ex.pct_arms       > 0) chips.push(`<span class="chip chip-arms">Arms ${pct(ex.pct_arms)}</span>`);
  if (!chips.length) chips.push('<span class="chip chip-unassigned">Unassigned</span>');
  return chips.join('');
}

// Muscle groups (#342), in display order. Keys match the mv-m* modal fields in index.html.
const MUSCLE_GROUP_FIELDS = [
  ['pct_m_quads', 'Quads'], ['pct_m_glutes', 'Glutes'], ['pct_m_hamstrings', 'Hamstrings'],
  ['pct_m_chest', 'Chest'], ['pct_m_lats', 'Lats'], ['pct_m_back', 'Back'],
  ['pct_m_shoulders', 'Shoulders'], ['pct_m_biceps', 'Biceps'], ['pct_m_triceps', 'Triceps'],
  ['pct_m_calves', 'Calves'],
];

function muscleChips(ex) {
  if (ex.is_conditioning) return '';
  if (ex.muscle_split_status === 'fallback') {
    return '<span class="chip chip-fallback">No split · using Hevy muscles</span>';
  }
  if (ex.muscle_split_status === 'unmapped') {
    return '<span class="chip chip-fallback">No muscles mapped</span>';
  }
  const chips = MUSCLE_GROUP_FIELDS
    .filter(([field]) => ex[field] > 0)
    .map(([field, label]) => `<span class="chip chip-muscle">${label} ${pct(ex[field])}</span>`);
  return chips.join('');
}

function renderExTable() {
  const search    = document.getElementById('ex-search').value.toLowerCase();
  const unrevOnly = document.getElementById('ex-unreviewed').checked;
  const filtered  = exercises.filter(ex => {
    if (search && !ex.exercise_title.toLowerCase().includes(search)) return false;
    if (unrevOnly && ex.is_reviewed) return false;
    return true;
  });

  // Sort
  filtered.sort((a, b) => {
    if (exSort === 'recent') {
      if (!a.last_used && !b.last_used) return a.exercise_title.localeCompare(b.exercise_title);
      if (!a.last_used) return 1;
      if (!b.last_used) return -1;
      return b.last_used.localeCompare(a.last_used);
    }
    if (exSort === 'used') {
      const diff = (b.use_count || 0) - (a.use_count || 0);
      return diff !== 0 ? diff : a.exercise_title.localeCompare(b.exercise_title);
    }
    return a.exercise_title.localeCompare(b.exercise_title);
  });

  document.getElementById('ex-count').textContent = `${filtered.length} of ${exercises.length}`;

  if (!filtered.length) {
    document.getElementById('ex-table-wrap').innerHTML =
      '<div class="loading-wrap" style="color:var(--muted)">No exercises match.</div>';
    return;
  }

  window._exFiltered = filtered;

  document.getElementById('ex-table-wrap').innerHTML = `<div class="table-scroll"><table>
    <thead><tr>
      <th>Exercise</th>
      <th>Split</th>
      <th class="col-hide">Source</th>
      <th>Status</th>
      <th></th>
    </tr></thead>
    <tbody>
    ${filtered.map((ex, i) => `<tr>
      <td style="font-weight:500;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
          title="${escHtml(ex.exercise_title)}">${escHtml(ex.exercise_title)}</td>
      <td>
        <div class="split-row-label">Pattern</div>
        <div class="split-row">${patternChips(ex)}</div>
        <div class="split-row-label">Muscle</div>
        <div class="split-row">${muscleChips(ex)}</div>
      </td>
      <td class="col-hide"><span class="badge badge-${ex.source}">${ex.source}</span></td>
      <td><span class="badge ${ex.is_reviewed ? 'badge-reviewed' : 'badge-unreviewed'}">
        ${ex.is_reviewed ? '✓' : '!'}</span></td>
      <td><button class="btn btn-sm btn-secondary" onclick="openModal(window._exFiltered[${i}])">Edit</button></td>
    </tr>`).join('')}
    </tbody>
  </table></div>`;
}

document.getElementById('ex-search').addEventListener('input', renderExTable);
document.getElementById('ex-unreviewed').addEventListener('change', renderExTable);

document.getElementById('ex-sort').addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn) return;
  exSort = btn.dataset.sort;
  document.querySelectorAll('#ex-sort button').forEach(b => b.classList.toggle('active', b === btn));
  renderExTable();
});

// ═══ Exercise Metrics Tab ════════════════════════════════════════════════

let _exmAllExercises = [];   // full list from last fetch

function filterAndRenderExerciseList() {
  const activeBtn = document.querySelector('.exm-filter-btn.active');
  const filterVal = activeBtn ? activeBtn.dataset.filter : 'all';
  const search = (document.getElementById('exm-search')?.value || '').toLowerCase().trim();

  let list = _exmAllExercises;
  if (filterVal === 'active') list = list.filter(e => e.is_active);
  if (search) list = list.filter(e => (e.title || '').toLowerCase().includes(search));

  const container = document.getElementById('exm-list');
  if (!container) return;

  if (list.length === 0) {
    container.innerHTML = '<div style="padding:20px;color:var(--muted);text-align:center;">No exercises match.</div>';
    return;
  }

  container.innerHTML = list.map(ex => `
    <div class="exm-row">
    <div class="exm-card" onclick="loadExerciseDetail('${ex.exercise_id}')">
      ${_exmThumb(ex.exercise_id, ex.title)}
      <div class="exm-card-left">
        <div class="exm-card-title">${ex.title || ex.exercise_id}</div>
        <div class="exm-card-meta">
          <span>${_exmDaysLabel(ex.last_trained_days_ago)}</span>
          ${ex.pattern ? `<span>·</span>${_exmPatternPill(ex.pattern)}` : ''}
        </div>
      </div>
      <span class="exm-card-chevron">►</span>
    </div>
    </div>
  `).join('');
  for (const button of container.querySelectorAll('.exm-thumb')) {
    if (button.dataset.id === _exmPicturesOpen) _exmShowPictures(button);
  }
}

// ── Exercise pictures (#192) ──
// Every exercise has a thumbnail: its picture, or an empty frame to add one. Clicking it opens the pictures right there.
let _exmPicturesOpen = null;   // the one exercise in the list whose pictures are open

function _exmThumbFace(id) {
  if (ExercisePictures.has(id)) return `<img src="${escHtml(ExercisePictures.url(id, 'card'))}" alt="" loading="lazy">`;
  return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h11M4 5v14h15v-9M4 16l4-4 4 4 3-3 4 4M19 3v6M16 6h6"/></svg>';
}

function _exmThumb(id, title) {
  if (!ExercisePictures.ready()) return '';   // without the list of pictures, an empty frame could be wrong
  const label = `${ExercisePictures.has(id) ? 'Pictures of' : 'Add pictures of'} ${title || id}`;
  return `<button type="button" class="exm-thumb${ExercisePictures.has(id) ? '' : ' empty'}" data-id="${escHtml(id)}" data-title="${escHtml(title || id)}"
    aria-expanded="false" aria-label="${escHtml(label)}" title="${escHtml(label)}" onclick="toggleExercisePictures(event, this)">${_exmThumbFace(id)}</button>`;
}

function _exmHost(button) { return button.closest('.exm-row, .exm-detail-pictures'); }

function _exmShowPictures(button) {
  const box = ExercisePictures.editor(button.dataset.id, button.dataset.title);
  if (!box) return;
  _exmHost(button).append(box);
  button.setAttribute('aria-expanded', 'true');
}

function _exmHidePictures(button) {
  _exmHost(button).querySelector('.ex-pics')?.remove();
  button.setAttribute('aria-expanded', 'false');
}

function toggleExercisePictures(event, button) {
  event.stopPropagation();   // the row around it opens the exercise
  const wasOpen = button.getAttribute('aria-expanded') === 'true';
  const inList = Boolean(button.closest('#exm-list'));
  if (inList) document.querySelectorAll('#exm-list .exm-thumb[aria-expanded="true"]').forEach(_exmHidePictures);
  else if (wasOpen) _exmHidePictures(button);
  if (inList) _exmPicturesOpen = wasOpen ? null : button.dataset.id;
  if (!wasOpen) _exmShowPictures(button);
}

ExercisePictures.onChange(id => {
  document.querySelectorAll('.exm-thumb').forEach(button => {
    if (button.dataset.id !== id) return;
    const has = ExercisePictures.has(id);
    const label = `${has ? 'Pictures of' : 'Add pictures of'} ${button.dataset.title}`;
    button.classList.toggle('empty', !has);
    button.innerHTML = _exmThumbFace(id);
    button.title = label;
    button.setAttribute('aria-label', label);
  });
});

// A picture dropped beside its slot must not replace the page.
for (const type of ['dragover', 'drop']) window.addEventListener(type, event => {
  if (event.dataTransfer?.types?.includes('Files')) event.preventDefault();
});

async function loadExerciseMetrics(filter) {
  const list = document.getElementById('exm-list');
  const summary = document.getElementById('exm-summary');
  if (list) list.innerHTML = '<div style="padding:20px;text-align:center;color:var(--muted);"><span class="spinner"></span> Loading…</div>';
  if (summary) summary.textContent = '';

  // Reset filter buttons to match the requested filter
  document.querySelectorAll('.exm-filter-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.filter === filter);
  });

  try {
    const q = `filter=${encodeURIComponent(filter)}`;
    const pictures = ExercisePictures.load();   // never fails; without an answer the list just has no thumbnails
    let res = await fetch(`/api/exercises/metrics?${q}`);
    if (res.status === 404) {
      // Fallback for deployments still exposing the legacy singular route.
      res = await fetch(`/api/exercise/metrics?${q}`);
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    await pictures;
    _exmAllExercises = data.exercises || [];

    const total = _exmAllExercises.length;
    const active = _exmAllExercises.filter(e => e.is_active).length;
    if (summary) summary.textContent = `Total: ${total} · Active: ${active}`;

    filterAndRenderExerciseList();
  } catch (e) {
    if (list) list.innerHTML = `<div style="padding:20px;color:var(--danger);">Failed to load exercises: ${e.message}</div>`;
  }
}

const exmCharts = {};
let _exmCurrentExerciseId = null;

function _exmDestroyCharts() {
  Object.keys(exmCharts).forEach(k => { exmCharts[k]?.destroy(); delete exmCharts[k]; });
}

function _exmBuildLineChart(canvasId, points, color, yLabel) {
  const c = themeColors();
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  exmCharts[canvasId]?.destroy();
  exmCharts[canvasId] = new Chart(canvas.getContext('2d'), {
    type: 'line',
    data: {
      labels: points.map(p => p.date),
      datasets: [{
        label: yLabel,
        data: points.map(p => ({ x: p.date, y: p.value })),
        borderColor: color,
        backgroundColor: color + '33',
        borderWidth: 2,
        pointRadius: 3,
        pointHoverRadius: 5,
        pointBackgroundColor: color,
        pointBorderColor: c.card,
        pointBorderWidth: 1,
        tension: 0.3,
        spanGaps: false,
        fill: false,
      }],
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
            title: (items) => {
              const raw = items[0]?.raw;
              if (raw && raw.x) {
                const d = new Date(raw.x + 'T00:00:00');
                if (!Number.isNaN(d.getTime())) {
                  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
                }
              }
              return items[0]?.label;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            color: c.muted,
            font: { size: 10 },
            maxTicksLimit: 7,
            callback: function(value) {
              return _dateLabel(this.getLabelForValue(value));
            },
          },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
        y: {
          ticks: { color: c.muted, font: { size: 10 }, maxTicksLimit: 5 },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
      },
    },
  });
}

function _exmBuildBarChart(canvasId, points, color, yLabel) {
  const c = themeColors();
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  exmCharts[canvasId]?.destroy();
  exmCharts[canvasId] = new Chart(canvas.getContext('2d'), {
    type: 'bar',
    data: {
      labels: points.map(p => p.date),
      datasets: [{
        label: yLabel,
        data: points.map(p => ({ x: p.date, y: p.value })),
        backgroundColor: color + '99',
        borderColor: color,
        borderWidth: 1,
        borderRadius: 3,
      }],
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
            title: (items) => {
              const raw = items[0]?.raw;
              if (raw && raw.x) {
                const d = new Date(raw.x + 'T00:00:00');
                if (!Number.isNaN(d.getTime())) {
                  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
                }
              }
              return items[0]?.label;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            color: c.muted,
            font: { size: 10 },
            maxTicksLimit: 7,
            callback: function(value) {
              return _dateLabel(this.getLabelForValue(value));
            },
          },
          grid: { color: 'rgba(128,128,128,0.08)' },
        },
        y: {
          ticks: { color: c.muted, font: { size: 10 }, maxTicksLimit: 5 },
          grid: { color: 'rgba(128,128,128,0.08)' },
          beginAtZero: true,
        },
      },
    },
  });
}

let exmDetailReqId = 0;
let exmBrowseMovement = null;

async function loadExerciseDetail(exerciseId, windowDays = 0) {
  const reqId = ++exmDetailReqId;
  const opening = !_exmCurrentExerciseId;
  if (opening) {
    exmBrowseMovement = {
      exercise_id: mvtSelectedMovementId, title: mvtSelectedMovementTitle, metric: mvtMetric, window: mvtWindow,
    };
    _mvtSetControls('e1rm', '6m');
  }
  _exmCurrentExerciseId = exerciseId;
  _exmDestroyCharts();

  const detail  = document.getElementById('exm-detail');
  const listEl  = document.getElementById('exm-list');
  const header  = document.querySelector('.exm-header');
  if (!detail) return;
  if (listEl)  listEl.style.display  = 'none';
  if (header)  header.style.display  = 'none';
  detail.style.display = 'block';

  const trendHome = document.getElementById('movement-trend-home');
  const trendCard = document.getElementById('movement-trend-card');
  trendHome.hidden = true;
  trendHome.append(trendCard);
  const content = document.getElementById('exm-detail-content');
  content.innerHTML = '<div style="padding:20px;text-align:center;color:var(--muted);"><span class="spinner"></span> Loading\u2026</div>';
  if (opening) detail.scrollIntoView({block: 'start'});

  let data;
  try {
    const q = `exercise_id=${encodeURIComponent(exerciseId)}&window_days=${windowDays}`;
    let res = await fetch(`/api/exercises/metrics?${q}`);
    if (res.status === 404) {
      // Keep detail view compatible with legacy route naming.
      res = await fetch(`/api/exercise/metrics?${q}`);
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    data = await res.json();
  } catch (e) {
    if (reqId !== exmDetailReqId) return;
    content.innerHTML = `<div style="padding:20px;color:var(--danger);">Failed to load: ${e.message}</div>`;
    return;
  }
  if (reqId !== exmDetailReqId) return;

  const pr     = data.personal_records || {};
  const top3   = data.top_3_best_sets  || [];
  const charts = data.charts           || {};

  const topSetsRows = top3.map(s => `
    <tr>
      <td>${_dateLabel(s.date)}</td>
      <td>${_exmFmtVal(s.weight_lbs)} lbs</td>
      <td>${s.reps} reps</td>
    </tr>
  `).join('') || '<tr><td colspan="3" style="color:var(--muted)">No data</td></tr>';

  const winBtns = [
    { label: '30d', days: 30  },
    { label: '60d', days: 60  },
    { label: '90d', days: 90  },
    { label: '1y',  days: 365 },
    { label: 'All', days: 0   },
  ].map(b => `
    <button class="exm-window-btn${b.days === windowDays ? ' active' : ''}"
            onclick="_exmWindowClick(${b.days})">${b.label}</button>
  `).join('');

  content.innerHTML = `
    <div class="exm-detail-pictures">${_exmThumb(exerciseId, data.title)}</div>
    <div class="exm-detail-header">
      <div class="exm-detail-title">${data.title || exerciseId}</div>
      <div class="exm-detail-last">${_exmDaysLabel(data.last_trained_days_ago)}</div>
    </div>
    <div class="exm-trends">
      ${_exmTrendTag(data.load_trend, 'Load')}
      ${_exmTrendTag(data.e1rm_trend, 'e1RM')}
    </div>
    <div class="exm-detail-sesscount">Total Sessions: ${data.total_sessions ?? '\u2014'}</div>
    ${data.includes_bodyweight ? '<div class="exm-detail-sesscount">Weights, volume and e1RM include body weight. The Load trend uses the weight you logged.</div>' : ''}
    <div id="exm-movement-trend"></div>

    <div class="exm-stats-row">
      <div class="exm-top-sets-section">
        <div class="card-title" style="font-size:13px;">Top 3 Best Sets</div>
        <table class="exm-top-sets-table">
          <thead><tr><th>Date</th><th>Weight</th><th>Reps</th></tr></thead>
          <tbody>${topSetsRows}</tbody>
        </table>
      </div>
      <div class="exm-pr-section">
        <div class="card-title" style="font-size:13px;">Personal Records</div>
        <div class="exm-pr-list">
          <div class="exm-pr-item">
            <span class="exm-pr-label">Est. 1RM</span>
            <span class="exm-pr-pill">${pr.estimated_1rm != null ? _exmFmtVal(pr.estimated_1rm) + ' lbs' : '\u2014'}</span>
          </div>
          <div class="exm-pr-item">
            <span class="exm-pr-label">Best Volume</span>
            <span class="exm-pr-pill">${pr.best_set_volume != null ? _exmFmtVal(pr.best_set_volume) + ' lbs' : '\u2014'}</span>
          </div>
          <div class="exm-pr-item">
            <span class="exm-pr-label">Max Weight</span>
            <span class="exm-pr-pill">${pr.max_weight != null ? _exmFmtVal(pr.max_weight) + ' lbs' : '\u2014'}</span>
          </div>
        </div>
      </div>
    </div>

    <div class="exm-window-toggle">${winBtns}</div>

    <div class="exm-chart-grid">
      <div class="exm-chart-wrap">
        <div class="card-title" style="font-size:13px;">Max Weight Over Time</div>
        <div class="exm-chart-canvas-wrap"><canvas id="exm-chart-maxweight"></canvas></div>
      </div>
      <div class="exm-chart-wrap">
        <div class="card-title" style="font-size:13px;">Avg Volume per Set</div>
        <div class="exm-chart-canvas-wrap"><canvas id="exm-chart-avgvol"></canvas></div>
      </div>
    </div>
    <div class="exm-chart-wrap exm-chart-full">
      <div class="card-title" style="font-size:13px;">Volume (Session)</div>
      <div class="exm-chart-canvas-wrap"><canvas id="exm-chart-sessionvol"></canvas></div>
    </div>
  `;

  document.getElementById('mvt-search-wrap').hidden = true;
  document.getElementById('exm-movement-trend').append(trendCard);
  _mvtSelectMovement({exercise_id: data.exercise_id || exerciseId, title: data.title || exerciseId});

  const c = themeColors();
  _exmBuildLineChart('exm-chart-maxweight', charts.max_weight_over_time || [], c.accent,    'Max Weight (lbs)');
  _exmBuildLineChart('exm-chart-avgvol',    charts.avg_volume_per_set   || [], c.posterior, 'Avg Vol/Set (lbs)');
  _exmBuildBarChart( 'exm-chart-sessionvol',charts.session_volume       || [], c.push,      'Session Volume (lbs)');
}

function _exmWindowClick(days) {
  if (_exmCurrentExerciseId) loadExerciseDetail(_exmCurrentExerciseId, days);
}

document.getElementById('exm-back-btn')?.classList.add('exm-back-btn');
document.getElementById('exm-back-btn')?.addEventListener('click', () => {
  exmDetailReqId += 1;
  _exmDestroyCharts();
  _exmCurrentExerciseId = null;
  const trendHome = document.getElementById('movement-trend-home');
  trendHome.append(document.getElementById('movement-trend-card'));
  trendHome.hidden = false;
  document.getElementById('mvt-search-wrap').hidden = false;
  if (exmBrowseMovement) _mvtSetControls(exmBrowseMovement.metric, exmBrowseMovement.window);
  if (exmBrowseMovement?.exercise_id || exmBrowseMovement?.title) _mvtSelectMovement(exmBrowseMovement);
  else _mvtClear();
  exmBrowseMovement = null;
  document.getElementById('exm-detail').style.display  = 'none';
  const listEl = document.getElementById('exm-list');
  const header = document.querySelector('.exm-header');
  if (listEl)  listEl.style.display  = '';
  if (header)  header.style.display  = '';
});

document.getElementById('exm-search')?.addEventListener('input', filterAndRenderExerciseList);

document.querySelectorAll('.exm-filter-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.exm-filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    filterAndRenderExerciseList();
  });
});
