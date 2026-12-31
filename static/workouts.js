// Dashboard Workouts tab: Session Log list, filters, paging, details, edits, soreness, Hevy pull, archive (#315 step 3).
// Classic script loaded before the page script, so these stay page-wide functions under their old names.
async function loadWorkouts() {
  workoutsLoaded = true;
  loadSessionLog();
}

// Session Log filters (#200): by what a session contains, never by a session-type label.
function _sessionFilterMatches(session) {
  const lifting = Number(session.lifting_sets || 0) > 0;
  if (sessionLogFilter === 'lifting') return lifting;
  if (sessionLogFilter === 'cardio') return !lifting;
  if (sessionLogFilter === 'no-srpe') return !lifting && session.srpe == null;
  return true;
}

function _sessionFatigueAnnotation(session) {
  const summary = session?.pattern_summary;
  if (summary && Object.keys(summary).length) {
    return Object.entries(summary)
      .map(([k, v]) => `${k.charAt(0).toUpperCase() + k.slice(1)} ${v}%`)
      .join(' · ');
  }
  const history = sessionLogFatiguePayload?.history || [];
  const item = history.find(h => h.date === (session?.workout_date || session?.date));
  if (!item) return '';
  return `ATL ${_fmt1(item.atl)} · CTL ${_fmt1(item.ctl)} · TSB ${_fmt1(item.tsb)}`;
}

function setSessionLogFilter(filterKey) {
  sessionLogFilter = filterKey;
  renderSessionLog();
}

// Older sessions load as the list nears its end (#234); the button only appears if that fails or the browser can't watch scrolling.
function _sessionLogEndInner() {
  if (sessionLogLoadFailed || typeof IntersectionObserver === 'undefined') {
    return `<button class="btn btn-secondary" onclick="loadMoreSessionLog()">${sessionLogLoadFailed ? "Couldn't load more. Try again" : 'Load More'}</button>`;
  }
  return '<span class="muted">Loading more…</span>';
}

function _watchSessionLogEnd() {
  if (sessionLogObserver) { sessionLogObserver.disconnect(); sessionLogObserver = null; }
  const end = document.getElementById('session-log-end');
  if (!end || !sessionLogHasMore || sessionLogLoadFailed || typeof IntersectionObserver === 'undefined') return;
  sessionLogObserver = new IntersectionObserver(entries => {
    if (entries.some(e => e.isIntersecting)) loadMoreSessionLog();
  }, { rootMargin: '600px 0px' });
  sessionLogObserver.observe(end);
}

async function loadMoreSessionLog() {
  if (sessionLogLoading || !sessionLogHasMore) return;
  sessionLogLoading = true;
  sessionLogLoadFailed = false;
  try {
    await _loadSessionLogPage(true);
  } catch (e) {
    sessionLogLoadFailed = true;
    const end = document.getElementById('session-log-end');
    if (end) end.innerHTML = _sessionLogEndInner();
    _watchSessionLogEnd();
  } finally {
    sessionLogLoading = false;
  }
}

function _resetSessionLogDetail(card) {
  const wrap = card.querySelector('.session-detail-wrap');
  const detailBtn = card.querySelector('.session-detail-btn');
  if (wrap) wrap.style.display = 'none';
  detailBtn?.setAttribute('aria-expanded', 'false');
}

function openSessionLogEdit(btn) {
  const card = btn.closest('.session-log-item');
  if (!card) return;
  const editWrap = card.querySelector('.session-edit-wrap');
  const detailBtn = card.querySelector('.session-detail-btn');
  if (!editWrap) return;

  editWrap.style.display = 'block';
  if (detailBtn) detailBtn.disabled = true;
  editWrap.querySelector('.sv-duration').focus();
}

function _resetSessionLogEdit(card) {
  const editWrap = card.querySelector('.session-edit-wrap');
  const detailBtn = card.querySelector('.session-detail-btn');
  const statusEl = card.querySelector('.session-edit-status');
  if (editWrap) editWrap.style.display = 'none';
  if (detailBtn) detailBtn.disabled = false;
  if (statusEl) statusEl.textContent = '';
}

function cancelSessionLogEdit(btn) {
  const card = btn.closest('.session-log-item');
  if (!card) return;
  _resetSessionLogEdit(card);
  card.querySelector('.session-edit-btn')?.focus();
}

async function saveSessionLogEdit(btn) {
  const card = btn.closest('.session-log-item');
  if (!card) return;

  const sessionId = card.getAttribute('data-session-id');
  const durationRaw = card.querySelector('.sv-duration')?.value;
  const srpeRaw = card.querySelector('.sv-srpe')?.value;
  const statusEl = card.querySelector('.session-edit-status');

  const durationNum = durationRaw === '' ? NaN : Number(durationRaw);
  if (!Number.isFinite(durationNum) || durationNum < 1 || durationNum > 480) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = 'Enter a valid duration between 1 and 480 minutes.';
    return;
  }

  // #200: no session-type label. Saving a pending session confirms it, so an older day still
  // waiting on its inputs gets counted once they are in.
  const payload = {
    duration_minutes: Math.round(durationNum),
    verify: card.getAttribute('data-pending') === '1',
  };

  if (srpeRaw !== '' && srpeRaw != null) {
    const srpeNum = Number(srpeRaw);
    if (!Number.isFinite(srpeNum) || srpeNum < 0 || srpeNum > 10) {
      statusEl.style.color = 'var(--danger)';
      statusEl.textContent = 'Session RPE must be between 0 and 10.';
      return;
    }
    payload.srpe = srpeNum;
  }

  statusEl.style.color = 'var(--muted)';
  statusEl.textContent = 'Saving…';
  btn.disabled = true;

  try {
    const r = await fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}/verify`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Save failed.');

    await loadSessionLog();
  } catch (e) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = e.message || 'Save failed.';
  } finally {
    btn.disabled = false;
  }
}

async function _sorenessRequest(id, options) {
  const res = await fetch(trainingUrl('/workout-soreness/') + encodeURIComponent(id), options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Couldn't save soreness.");
  return data;
}

async function openSessionSoreness(btn) {
  const id = btn.closest('.session-log-item')?.getAttribute('data-session-id');
  const box = btn.parentElement.querySelector('.session-soreness-editor');
  if (!id || !box) return;
  btn.disabled = true; box.hidden = false;
  box.innerHTML = '<div class="session-detail-note">Loading check-ins…</div>';
  try {
    const ratings = await _sorenessRequest(id);
    const changes = {};
    const draw = (message = '') => {
      box.innerHTML = `<div class="session-detail-note">Soreness before this workout. These check-ins are saved with your logged workouts.</div>
        ${[['squat', 'Squat'], ['bench_press', 'Press'], ['deadlift', 'Hinge']].map(([key, title]) => {
          const rating = ratings[key] || (ratings[key] = {level: null, pain: false});
          return `<fieldset data-key="${key}"><legend>${title}</legend><div class="session-soreness-levels">
            ${['None', 'Mild', 'Moderate', 'Severe'].map((label, level) => `<button type="button" class="btn btn-secondary" data-level="${level}" aria-pressed="${rating.level === level}" aria-label="${title} soreness: ${label}">${label}</button>`).join('')}
            </div><label class="pain-label"><input type="checkbox" ${rating.pain ? 'checked' : ''}> Pain or injury</label></fieldset>`;
        }).join('')}
        <div class="session-edit-status" role="status" style="font-size:12px;color:var(--danger);">${escHtml(message)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary session-soreness-save" style="width:auto;">Save soreness</button>
          <button type="button" class="btn session-soreness-cancel" style="width:auto;">Cancel</button>
        </div>`;
      box.querySelectorAll('fieldset').forEach(group => {
        const key = group.getAttribute('data-key');
        group.querySelectorAll('[data-level]').forEach(b => b.addEventListener('click', () => {
          const level = Number(b.getAttribute('data-level'));
          ratings[key].level = ratings[key].level === level ? null : level;
          changes[key] = ratings[key]; draw();
        }));
        group.querySelector('input').addEventListener('change', e => { ratings[key].pain = e.target.checked; changes[key] = ratings[key]; });
      });
      box.querySelector('.session-soreness-cancel').addEventListener('click', () => { box.hidden = true; box.innerHTML = ''; btn.disabled = false; });
      box.querySelector('.session-soreness-save').addEventListener('click', async () => {
        box.querySelectorAll('button, input').forEach(el => { el.disabled = true; });
        try {
          await _sorenessRequest(id, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(changes)});
          box.innerHTML = '<div class="session-detail-note">Soreness saved.</div>'; btn.disabled = false;
        } catch (err) { draw(err.message); }
      });
    };
    draw();
  } catch (err) {
    box.innerHTML = `<div class="session-detail-note" style="color:var(--danger)">${escHtml(err.message)}</div>`;
    btn.disabled = false;
  }
}

function _renderSessionDetail(detail) {
  const session = detail.session || {};
  const note = session.sync_note ? `<div class="session-detail-note">${escHtml(session.sync_note)}</div>` : '';
  const problem = ((session.backup_state === 'needs_check' || session.backup_state === 'rejected')
    || (session.backup_state === 'queued' && /^Waiting for the new exercise/.test(session.backup_error || ''))) && session.backup_error
    ? `<div class="session-detail-note">${escHtml(session.backup_error)}</div>` : '';
  const remove = session.hevy_workout_id
    ? `<div class="session-detail-delete"><button class="btn btn-secondary" style="width:auto;" onclick="deleteSavedWorkout(this)">Delete workout</button><div class="session-detail-note" style="display:none;"></div></div>` : '';
  const fixes = session.hevy_workout_id && session.source !== 'app' && (detail.sets || []).length
    ? `<div class="session-detail-delete session-weight-fix"><div style="display:flex;gap:8px;flex-wrap:wrap;"><button class="btn btn-secondary" style="width:auto;" onclick="openSetWeightEditor(this)">Edit set weights</button><button class="btn btn-secondary" style="width:auto;" onclick="pullWorkoutFromHevy(this)">Pull from Hevy</button></div><div class="session-weight-editor" hidden></div><div class="session-detail-note session-weight-fix-note" style="display:none;"></div></div>` : '';
  return note + problem + _renderSessionDetailBody(detail) + fixes + remove;
}

function _weightFixNote(btn, text, isError) {
  const note = btn.closest('.session-weight-fix').querySelector('.session-weight-fix-note');
  note.style.display = text ? 'block' : 'none';
  note.style.color = isError ? 'var(--danger)' : '';
  note.textContent = text || '';
}

function openSetWeightEditor(btn) {
  const card = btn.closest('.session-log-item');
  const sessionId = card?.getAttribute('data-session-id');
  const detail = sessionDetailCache[sessionId];
  const editor = btn.closest('.session-weight-fix').querySelector('.session-weight-editor');
  if (!detail || !editor) return;
  if (!editor.hidden) { editor.hidden = true; return; }
  _weightFixNote(btn, '');
  editor.innerHTML = `<div class="session-detail-note">Weights in lbs. A weight changed here stays until Hevy holds a different one for that set.</div>
    ${(detail.sets || []).map(st => `<div class="verify-field" style="margin:6px 0;">
      <label>${escHtml(st.exercise_title || 'Exercise')} · set ${Number(st.set_number) + 1} · ${st.reps ?? '-'} reps</label>
      <input type="number" min="0.1" max="2000" step="0.05" inputmode="decimal" class="sv-set-weight" data-set-id="${Number(st.id)}" data-original="${st.weight_lbs ?? ''}" value="${st.weight_lbs ?? ''}">
    </div>`).join('')}
    <div style="display:flex;gap:8px;margin-top:8px;"><button class="btn btn-primary" style="width:auto;padding:8px 12px;" onclick="saveSetWeights(this)">Save weights</button><button class="btn" style="width:auto;padding:8px 12px;" onclick="this.closest('.session-weight-editor').hidden = true">Cancel</button></div>`;
  editor.hidden = false;
}

async function saveSetWeights(btn) {
  const card = btn.closest('.session-log-item');
  const sessionId = card?.getAttribute('data-session-id');
  const editor = btn.closest('.session-weight-editor');
  const changed = [...editor.querySelectorAll('.sv-set-weight')].filter(i => i.value !== '' && Number(i.value) !== Number(i.dataset.original));
  if (!changed.length) { editor.hidden = true; return; }
  btn.disabled = true;
  try {
    for (const input of changed) {
      const r = await fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}/sets/${encodeURIComponent(input.dataset.setId)}/weight`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ weight_lbs: Number(input.value) }),
      });
      const result = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Enter a weight above 0 and up to 2000 lbs.');
    }
    delete sessionDetailCache[sessionId];
    await _reloadSessionDetail(card, sessionId);
  } catch (e) {
    btn.disabled = false;
    _weightFixNote(btn, e.message || 'Could not save the weights.', true);
  }
}

async function pullWorkoutFromHevy(btn) {
  const card = btn.closest('.session-log-item');
  const sessionId = card?.getAttribute('data-session-id');
  if (!sessionId) return;
  btn.disabled = true;
  _weightFixNote(btn, 'Asking Hevy…');
  try {
    const r = await fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}/refresh-from-hevy`, { method: 'POST' });
    const result = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not pull the workout from Hevy.');
    delete sessionDetailCache[sessionId];
    await _reloadSessionDetail(card, sessionId, result.message);
  } catch (e) {
    btn.disabled = false;
    _weightFixNote(btn, e.message || 'Could not pull the workout from Hevy.', true);
  }
}

// "Use the last weigh-in?" for this workout's pull-ups and dips (#392). Changes in place; no popup.
async function answerBodyweight(btn, use) {
  const card = btn.closest('.session-log-item');
  const sessionId = card?.getAttribute('data-session-id');
  const line = btn.closest('.session-bodyweight-note');
  if (!sessionId || !line) return;
  const buttons = line.querySelectorAll('button');
  const note = line.querySelector('.session-bodyweight-error');
  buttons.forEach(b => { b.disabled = true; });
  note.textContent = '';
  try {
    const r = await fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}/bodyweight`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ use }),
    });
    const result = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not save that.');
    delete sessionDetailCache[sessionId];
    await _reloadSessionDetail(card, sessionId);
  } catch (e) {
    buttons.forEach(b => { b.disabled = false; });
    note.textContent = e.message || 'Could not save that.';
  }
}

async function _reloadSessionDetail(card, sessionId, message) {
  const wrap = card.querySelector('.session-detail-wrap');
  const [r, record] = await Promise.all([
    fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}`),
    fetch(trainingUrl('/workout-record/') + encodeURIComponent(sessionId)).then(res => res.ok ? res.json() : null).catch(() => null),
  ]);
  const detail = await r.json();
  if (!r.ok) throw new Error(detail.detail || 'Failed to reload the session.');
  detail.record = record;
  sessionDetailCache[sessionId] = detail;
  wrap.innerHTML = _renderSessionDetail(detail);
  if (message) {
    const note = wrap.querySelector('.session-weight-fix-note');
    if (note) { note.style.display = 'block'; note.textContent = message; }
  }
}

// Why a strength session's sets are or are not scored (#392).
function _sessionScoringSentence(scoring) {
  if (!scoring) return 'Per-set stress, scored with the rules in use on this date.';
  const unscored = Number(scoring.unscored_sets || 0), total = Number(scoring.lifting_sets);
  if (!unscored) return 'Every lifting set has an RPE and is scored.';
  const noRpe = scoring.unscored_no_rpe == null ? unscored : Number(scoring.unscored_no_rpe);
  if (noRpe === unscored) return `Only sets with an RPE add stress: ${unscored} of ${total} sets have none and are not scored.`;
  return `${unscored} of ${total} sets are not scored: ${noRpe ? `${noRpe} have no RPE and ` : ''}${unscored - noRpe} can't be read from the RPE chart (timed, or more than 30 reps).`;
}

function _renderSessionDetailBody(detail) {
  const summary = detail.summary || {};
  const session = detail.session || {};
  const stress = detail.stress || null;
  const exercisesHtml = _sessionDetailExerciseList(detail.exercises || []);
  const description = session.description ? `<div class="session-detail-description">${escHtml(session.description)}</div>` : '';
  const soreness = _sessionSorenessButton(detail);

  if (detail.detail_type === 'strength' || detail.detail_type === 'hypertrophy') {
    return `
      ${description}
      <div class="session-detail-grid">
        ${_sessionDetailMetric('Sets', summary.set_count || 0)}
        ${_sessionDetailMetric('Volume', `${Number(summary.volume || 0).toLocaleString()} lbs`)}
        ${_sessionDetailMetric('Avg RPE', summary.avg_rpe == null ? '—' : _fmt1(summary.avg_rpe))}
        ${_sessionDetailMetric('Central', _fmt1(stress?.central || 0))}
        ${_sessionDetailMetric('Peripheral', _fmt1(stress?.peripheral || 0))}
        ${_sessionDetailMetric('Exercises', summary.exercise_count || 0)}
        ${session.srpe == null ? '' : _sessionDetailMetric('Session RPE', _fmt1(session.srpe))}
      </div>
      ${detail.srpe_adjustment?.note ? `<div class="session-detail-note srpe-feel-note">${escHtml(detail.srpe_adjustment.note)}</div>` : ''}
      <div class="session-detail-note">${_sessionScoringSentence(detail.scoring)}</div>
      <div class="session-detail-section">
        <div class="session-detail-section-title">Sets, in the order done</div>
        ${_sessionSetList(detail)}
      </div>
      ${soreness}
    `;
  }

  if (detail.detail_type === 'conditioning') {
    const pattern = stress?.pattern_distribution || {};
    return `
      ${description}
      <div class="session-detail-grid">
        ${_sessionDetailMetric('Duration', session.duration_minutes == null ? 'Pending' : `${session.duration_minutes} min`)}
        ${_sessionDetailMetric('sRPE', session.srpe == null ? '—' : _fmt1(session.srpe))}
        ${_sessionDetailMetric('Session Load', stress ? _fmt1(stress.raw) : '—')}
        ${_sessionDetailMetric('Central', stress ? _fmt1(stress.central) : '—')}
        ${_sessionDetailMetric('Peripheral', stress ? _fmt1(stress.peripheral) : '—')}
        ${_sessionDetailMetric('Exercises', summary.exercise_count || 0)}
      </div>
      <div class="session-detail-note">Counted as session RPE × minutes, then spread using the average mapped exercise split for the session. Knee ${_fmt1((pattern.knee || 0) * 100)}%, Hip ${_fmt1((pattern.hip || 0) * 100)}%, Push ${_fmt1((pattern.push || 0) * 100)}%, Pull ${_fmt1((pattern.pull || 0) * 100)}%, Arms ${_fmt1((pattern.arms || 0) * 100)}%.</div>
      <div class="session-detail-section">
        <div class="session-detail-section-title">Exercise Summary</div>
        ${exercisesHtml}
      </div>
      ${soreness}
    `;
  }

  if (detail.detail_type === 'cardio') {
    return `
      ${description}
      <div class="session-detail-grid">
        ${_sessionDetailMetric('Duration', session.duration_minutes == null ? 'Pending' : `${session.duration_minutes} min`)}
        ${_sessionDetailMetric('sRPE', session.srpe == null ? '—' : _fmt1(session.srpe))}
        ${_sessionDetailMetric('Session Load', stress ? _fmt1(stress.raw) : '—')}
        ${_sessionDetailMetric('Central', stress ? _fmt1(stress.central) : '—')}
        ${_sessionDetailMetric('Peripheral', stress ? _fmt1(stress.peripheral) : '—')}
        ${_sessionDetailMetric('Exercises', summary.exercise_count || 0)}
      </div>
      <div class="session-detail-note">Counted as session RPE × minutes, split 30% whole-body / 70% local because none of its exercises maps to Knee, Hip, Push, Pull or Arms.</div>
      <div class="session-detail-section">
        <div class="session-detail-section-title">Exercise Summary</div>
        ${exercisesHtml}
      </div>
      ${soreness}
    `;
  }

  const pending = detail.pending_requirements || {};
  return `
    ${description}
    <div class="session-detail-grid">
      ${_sessionDetailMetric('Duration', session.duration_minutes == null ? 'Pending' : `${session.duration_minutes} min`)}
      ${_sessionDetailMetric('sRPE Needed', pending.needs_srpe ? 'Yes' : 'No')}
      ${_sessionDetailMetric('Sets', summary.set_count || 0)}
      ${_sessionDetailMetric('Exercises', summary.exercise_count || 0)}
      ${_sessionDetailMetric('Avg RPE', summary.avg_rpe == null ? '—' : _fmt1(summary.avg_rpe))}
    </div>
    <div class="session-detail-note">${detail.scoring ? 'Not counted yet: add a session RPE under Edit.' : (pending.needs_manual_duration ? 'Not counted: add its minutes under Edit.' : 'Not counted: save its minutes and session RPE under Edit.')}</div>
    <div class="session-detail-section">
      <div class="session-detail-section-title">Exercise Summary</div>
      ${exercisesHtml}
    </div>
    ${soreness}
  `;
}

async function deleteSavedWorkout(btn) {
  const card = btn.closest('.session-log-item');
  const sessionId = card?.getAttribute('data-session-id');
  if (!sessionId) return;
  const title = card.querySelector('.session-log-title')?.firstChild?.textContent || 'this workout';
  if (!confirm(`Delete "${title}"? It moves to Archived workouts, where you can restore it. It stops counting toward your training stress.`)) return;
  const note = btn.parentElement.querySelector('.session-detail-note');
  btn.disabled = true;
  try {
    const r = await fetch(`/api/workouts/${encodeURIComponent(sessionId)}/delete`, { method: 'POST' });
    const result = await r.json();
    if (!r.ok) throw new Error(result.detail || 'Could not delete the workout.');
    delete sessionDetailCache[sessionId];
    await loadSessionLog();
    if (result.message) alert(result.message);
  } catch (e) {
    note.style.display = 'block';
    note.textContent = e.message || 'Could not delete the workout.';
    btn.disabled = false;
  }
}

async function loadArchivedWorkouts() {
  const wrap = document.getElementById('archived-workouts-wrap');
  if (!wrap) return;
  try {
    const r = await fetch('/api/workouts/archived');
    const items = await r.json();
    if (!r.ok || !Array.isArray(items) || !items.length) { wrap.innerHTML = ''; return; }
    wrap.innerHTML = `<div class="archived-workouts"><div class="card-title">Archived workouts</div>${items.map(item => `
      <div class="archived-item" data-key="${escHtml(String(item.key))}">
        <div>${escHtml(item.title || 'Untitled workout')} · ${escHtml(item.date || '')}</div>
        <div class="session-detail-note">${item.reason === 'deleted_here'
          ? (item.hevy_delete_pending ? 'Deleted here · delete it in Hevy by hand' : 'Deleted here')
          : 'Deleted in Hevy'}</div>
        <button class="btn btn-secondary" style="width:auto;" onclick="restoreArchivedWorkout(this)">Restore</button>
      </div>`).join('')}</div>`;
  } catch (e) {
    wrap.innerHTML = '';
  }
}

async function restoreArchivedWorkout(btn) {
  const key = btn.closest('.archived-item')?.getAttribute('data-key');
  if (!key) return;
  btn.disabled = true;
  try {
    const r = await fetch(`/api/workouts/archived/${encodeURIComponent(key)}/restore`, { method: 'POST' });
    if (!r.ok) throw new Error((await r.json()).detail || 'Could not restore the workout.');
    await loadSessionLog();
  } catch (e) {
    btn.disabled = false;
    btn.insertAdjacentHTML('afterend', `<div class="session-detail-note">${escHtml(e.message || 'Could not restore the workout.')}</div>`);
  }
}

async function toggleSessionDetail(btn) {
  const card = btn.closest('.session-log-item');
  if (!card) return;
  const sessionId = card.getAttribute('data-session-id');
  const wrap = card.querySelector('.session-detail-wrap');
  if (!sessionId || !wrap) return;

  const isOpen = wrap.style.display !== 'none';
  if (isOpen) {
    _resetSessionLogDetail(card);
    return;
  }

  btn.setAttribute('aria-expanded', 'true');
  wrap.style.display = 'block';

  if (sessionDetailCache[sessionId]) {
    wrap.innerHTML = _renderSessionDetail(sessionDetailCache[sessionId]);
    return;
  }

  wrap.innerHTML = '<div class="loading-wrap"><span class="spinner"></span> Loading session detail…</div>';
  try {
    // The training app's own record (#198) is optional: a workout logged only in Hevy has none.
    const [r, record] = await Promise.all([
      fetch(`/api/workout-sessions/${encodeURIComponent(sessionId)}`),
      fetch(trainingUrl('/workout-record/') + encodeURIComponent(sessionId)).then(res => res.ok ? res.json() : null).catch(() => null),
    ]);
    const detail = await r.json();
    if (!r.ok) throw new Error(detail.detail || 'Failed to load session detail.');
    detail.record = record;
    sessionDetailCache[sessionId] = detail;
    wrap.innerHTML = _renderSessionDetail(detail);
  } catch (e) {
    wrap.innerHTML = `<div style="color:var(--danger)">Failed to load session detail: ${escHtml(e.message || '')}</div>`;
  }
}

function sessionRpeOptions(current, lifting) {
  const choices = [[4, 'Easy'], [6, 'Normal'], [8, 'Moderate'], [9, 'Hard']];
  if (current != null && !choices.some(([v]) => v === Number(current))) {
    choices.push([Number(current), 'Saved ' + Number(current)]);
  }
  return `<option value="">${lifting ? 'optional' : 'needed to count it'}</option>` +
    choices.map(([v, label]) =>
      `<option value="${v}"${current != null && Number(current) === v ? ' selected' : ''}>${label}</option>`
    ).join('');
}

function renderSessionLog(appendRows) {
  const wrap = document.getElementById('session-log-wrap');
  if (!wrap) return;

  const filtered = sessionLogRows.filter(_sessionFilterMatches);
  const filterButtons = [
    ['all', 'All'],
    ['lifting', 'Lifting'],
    ['cardio', 'Cardio and classes'],
    ['no-srpe', 'No session RPE'],
  ].map(([key, label]) => `<button class="${sessionLogFilter === key ? 'active' : ''}" onclick="setSessionLogFilter('${key}')">${label}</button>`).join('');

  const countText = () => `Showing ${filtered.length} loaded session${filtered.length === 1 ? '' : 's'}${sessionLogHasMore ? ' (more available)' : ''}`;
  const endBlock = () => sessionLogHasMore ? `<div class="session-log-load-more" id="session-log-end">${_sessionLogEndInner()}</div>` : '';
  const card = session => `
        <div class="session-log-item" data-session-id="${escHtml(String(session.hevy_workout_id))}" data-pending="${session.verification_status === 'pending' ? '1' : '0'}">
          <div class="session-log-summary">
            <button type="button" class="session-detail-btn" aria-label="Workout details for ${escHtml(session.workout_title || 'Untitled workout')} on ${escHtml(session.workout_date)}" aria-expanded="false" onclick="toggleSessionDetail(this)"></button>
            <div class="session-log-head">
              <div>
                <div class="session-log-title">${escHtml(session.workout_title || 'Untitled workout')}${_sessionBackupChip(session)}</div>
                <div class="session-log-meta">
                  <span>${escHtml(session.workout_date)}</span>
                  <span>${session.duration_minutes == null ? 'Duration pending' : `${Math.round(Number(session.duration_minutes))} min`}</span>
                  <span>${session.srpe == null ? 'sRPE -' : `sRPE ${_fmt1(session.srpe)}`}</span>
                </div>
              </div>
            </div>
            <div class="session-log-fatigue">${escHtml(_sessionFatigueAnnotation(session))}</div>
            ${_sessionScoringChip(session) ? `<div class="session-log-scoring">${_sessionScoringChip(session)}</div>` : ''}
            <div class="session-log-status-note">${escHtml(_sessionStatusNote(session))}</div>
          </div>
          <button type="button" class="btn btn-secondary session-edit-btn" onclick="openSessionLogEdit(this)">Edit</button>
          <div class="session-edit-wrap" style="display:none;border-top:1px solid var(--border);margin-top:10px;padding-top:10px;">
            <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">Editing</div>
            <div class="verify-fields" style="margin-bottom:8px;">
              <div class="verify-field">
                <label>Duration (min)</label>
                <input type="number" min="1" max="480" class="sv-duration" value="${session.duration_minutes == null ? '' : Number(session.duration_minutes)}" placeholder="required">
              </div>
              <div class="verify-field sv-srpe-row">
                <label>Session RPE</label>
                <select class="sv-srpe" aria-label="Session RPE">
                  ${sessionRpeOptions(session.srpe, Number(session.lifting_sets || 0) > 0)}
                </select>
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <button class="btn btn-primary" style="width:auto;padding:8px 12px;" onclick="saveSessionLogEdit(this)">Save</button>
              <button class="btn" style="width:auto;padding:8px 12px;" onclick="cancelSessionLogEdit(this)">Cancel</button>
            </div>
            <div class="session-edit-status" style="font-size:12px;margin-top:8px;"></div>
          </div>
          <div class="session-detail-wrap" style="display:none;"></div>
        </div>
      `;

  // A new page adds its cards under the old ones, so an open Edit or Show Details is left alone.
  const list = wrap.querySelector('.session-log-list');
  if (appendRows && list && filtered.length) {
    list.insertAdjacentHTML('beforeend', appendRows.filter(_sessionFilterMatches).map(card).join(''));
    const count = wrap.querySelector('.session-log-count');
    if (count) count.textContent = countText();
    const end = document.getElementById('session-log-end');
    if (end) end.remove();
    list.insertAdjacentHTML('afterend', endBlock());
    _watchSessionLogEnd();
    return;
  }

  if (!filtered.length) {
    wrap.innerHTML = `
      <div class="session-log-toolbar">
        <div class="btn-group">${filterButtons}</div>
        <div class="session-log-count">0 sessions</div>
      </div>
      <div class="session-log-empty">No sessions match the current filter.</div>
      ${endBlock()}
    `;
    _watchSessionLogEnd();  // a filter that matches nothing loaded yet keeps loading older pages
    return;
  }

  wrap.innerHTML = `
    <div class="session-log-toolbar">
      <div class="btn-group">${filterButtons}</div>
      <div class="session-log-count">${countText()}</div>
    </div>
    <div class="session-log-list">
      ${filtered.map(card).join('')}
    </div>
    ${endBlock()}
  `;
  _watchSessionLogEnd();
}

async function loadSessionLog() {
  const wrap = document.getElementById('session-log-wrap');
  if (!wrap) return;

  wrap.innerHTML = '<div class="loading-wrap"><span class="spinner"></span> Loading session log…</div>';

  sessionLogRows = [];
  sessionLogOffset = 0;
  sessionLogHasMore = false;
  sessionLogLoadFailed = false;
  sessionLogGen++;

  try {
    sessionLogFatiguePayload = await ensureTrainingLoadPayload().catch(() => null);
    await _loadSessionLogPage(false);
    loadArchivedWorkouts();
  } catch (e) {
    wrap.innerHTML = `<div style="color:var(--danger)">Failed to load session log: ${escHtml(e.message || '')}</div>`;
  }
}

async function _loadSessionLogPage(append) {
  const wrap = document.getElementById('session-log-wrap');
  if (!wrap) return;

  if (!append && sessionLogRows.length === 0) {
    wrap.innerHTML = '<div class="loading-wrap"><span class="spinner"></span> Loading session log…</div>';
  }

  const gen = sessionLogGen;
  const r = await fetch(`/api/workout-sessions?limit=${SESSION_LOG_PAGE_SIZE}&offset=${sessionLogOffset}`);
  const sessions = await r.json();
  if (!r.ok) throw new Error(sessions.detail || 'Failed to load workout sessions.');
  if (gen !== sessionLogGen) return;  // the log was reloaded while this page was on its way

  const page = Array.isArray(sessions) ? sessions : [];
  if (append) {
    sessionLogRows = sessionLogRows.concat(page);
  } else {
    sessionLogRows = page;
  }
  sessionLogOffset += page.length;
  sessionLogHasMore = page.length === SESSION_LOG_PAGE_SIZE;
  renderSessionLog(append ? page : undefined);
}
