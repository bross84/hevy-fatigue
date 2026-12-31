// Dashboard Hevy Sync: manual and full sync, auto-sync timer, sync status (#315 step 7).
// Classic script loaded just before the page script: its functions stay page-wide under their old names.

// ═══ Hevy Sync ════════════════════════════════════════
// Helper: manage busy state for both sync buttons
function _setSyncButtonsDisabled(disabled, syncText = null, fullSyncText = null) {
  const syncBtn = document.getElementById('sync-btn');
  const fullSyncBtn = document.getElementById('sync-full-btn');
  if (syncBtn) {
    syncBtn.disabled = disabled;
    if (syncText) syncBtn.textContent = syncText;
  }
  if (fullSyncBtn) {
    fullSyncBtn.disabled = disabled;
    if (fullSyncText) fullSyncBtn.textContent = fullSyncText;
  }
}

// ── Quiet auto-sync (#195) ──────────────────────────────────────────────────
// When the dashboard opens or comes back into view, pull new Hevy workouts at most once
// every five minutes, never while another sync runs and never blocking the page.
const AUTO_SYNC_MS = 5 * 60 * 1000;
let _autoSyncBusy = false;
let _autoSyncKeyChecked = null;

function _markSynced(iso) {
  localStorage.setItem('hevy_last_sync_iso', iso || new Date().toISOString());
  _showSyncNote();
}

function _syncAgeLabel() {
  const last = Date.parse(localStorage.getItem('hevy_last_sync_iso') || '');
  if (!last) return '';
  const mins = Math.floor((Date.now() - last) / 60000);
  if (mins < 1) return 'Synced just now';
  if (mins < 60) return `Synced ${mins} min ago`;
  return 'Synced ' + new Date(last).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

function _showSyncNote(state) {
  const note = document.getElementById('sync-note');
  if (!note) return;
  note.classList.toggle('fail', state === 'fail');
  if (state === 'syncing') { note.textContent = 'Syncing…'; return; }
  if (state === 'fail') {
    note.textContent = 'Sync failed · ';
    const retry = document.createElement('button');
    retry.type = 'button'; retry.textContent = 'Retry';
    retry.addEventListener('click', () => autoSync({ force: true }));
    note.append(retry);
    return;
  }
  note.textContent = _syncAgeLabel();
}

async function autoSync({ force = false, first = false } = {}) {
  if (_autoSyncBusy) return;
  // Claim the run before the first wait, so a second trigger during the key check cannot start another sync.
  _autoSyncBusy = true;
  try {
    if (_autoSyncKeyChecked === null) {
      try {
        const s = await (await fetch('/api/settings')).json();
        _autoSyncKeyChecked = !!s.api_key_set;
      } catch (e) { return; }
    }
    if (!_autoSyncKeyChecked) return;           // no Hevy key yet: nothing to sync, say nothing
    const last = Date.parse(localStorage.getItem('hevy_last_sync_iso') || '') || 0;
    if (!force && Date.now() - last < AUTO_SYNC_MS) { _showSyncNote(); return; }
    _showSyncNote('syncing');
    const r = await fetch('/api/sync', { method: 'POST' });
    const d = await r.json().catch(() => ({}));
    if (d.status === 'already_running' || d.status === 'paused' || d.status === 'off') { _showSyncNote(); return; }
    if (!r.ok || d.error) { _showSyncNote('fail'); return; }
    _markSynced(d.synced_at);
    // Redraw only when something came in, or on the first sync after opening the page.
    if (first || d.new_sets > 0) {
      invalidateTodayCaches();
      loadTrainingLoadCard();
      if (workoutsLoaded) loadWorkouts();
    }
  } catch (e) {
    _showSyncNote('fail');
  } finally {
    _autoSyncBusy = false;
  }
}

async function runSync({ silent = false } = {}) {
  const statusEl = document.getElementById('sync-status');

  if (!silent) {
    _setSyncButtonsDisabled(true, '⟳ Syncing…', '⟻ Force Full Sync');
    statusEl.innerHTML = '';
  }

  try {
    const url = silent ? '/api/sync?force=true' : '/api/sync';
    const r = await fetch(url, { method: 'POST' });
    const d = await r.json();
    if (r.ok && d.status === 'complete' && !d.error) _markSynced(d.synced_at);

    if (!silent) {
      if (d.status === 'already_running') {
        statusEl.innerHTML = '<div class="alert alert-info">Sync already in progress…</div>';
      } else if (d.status === 'paused' || d.status === 'off') {
        statusEl.innerHTML = `<div class="alert alert-info">Hevy backup is ${d.status}, so nothing was imported. Switch it On in Hevy backup above.</div>`;
      } else if (d.status === 'cooldown') {
        const mins = Math.ceil(d.retry_after_seconds / 60);
        statusEl.innerHTML = `<div class="alert alert-info">Already synced recently — try again in ${mins} min.</div>`;
      } else if (r.ok && !d.error) {
        const syncedLabel = d.synced_at
          ? new Date(d.synced_at).toLocaleString()
          : 'unknown time';
        const msg = `✓ Sync complete — ${syncedLabel}`;
        statusEl.innerHTML = `<div class="alert alert-success">${msg}</div>`;
        invalidateTodayCaches();
        // Refresh dashboard data surfaces
        loadTrainingLoadCard();
        if (exercises.length || document.getElementById('tab-exercises').classList.contains('active')) {
          loadExercises();
        }
        if (workoutsLoaded) loadWorkouts();
      } else {
        statusEl.innerHTML = `<div class="alert alert-error">Sync failed: ${d.error || d.detail || 'Unknown error'}</div>`;
      }
    }
  } catch (err) {
    if (!silent) {
      statusEl.innerHTML = `<div class="alert alert-error">Network error — is the server running?</div>`;
    }
  } finally {
    if (!silent) {
      _setSyncButtonsDisabled(false, '⟳ Sync Now', '⟻ Force Full Sync');
    }
  }
}

async function runFullSync() {
  const statusEl = document.getElementById('sync-status');
  
  // Show confirmation dialog
  const confirmed = window.confirm(
    'This will delete and reimport all workout data from Hevy.\n\nCheck-ins, canonical names, and the sRPE, type, duration and verified marks you entered for each workout will be kept.\n\nContinue?'
  );
  if (!confirmed) return;

  _setSyncButtonsDisabled(true, '⟳ Sync Now', '⟻ Reimporting all data…');
  statusEl.innerHTML = '';

  try {
    const r = await fetch('/api/sync/full', { method: 'POST' });
    const d = await r.json();

    if (d.status === 'already_running') {
      statusEl.innerHTML = '<div class="alert alert-info">Sync already in progress…</div>';
    } else if (d.status === 'paused' || d.status === 'off') {
      statusEl.innerHTML = `<div class="alert alert-info">Hevy backup is ${d.status}, so nothing was reimported and nothing was deleted.</div>`;
    } else if (r.ok) {
      const syncedLabel = d.synced_at
        ? new Date(d.synced_at).toLocaleString()
        : 'unknown time';
      const msg = `✓ Full sync complete — ${syncedLabel}`;
      statusEl.innerHTML = `<div class="alert alert-success">${msg}</div>`;
      localStorage.setItem('hevy_last_sync_iso', d.synced_at || new Date().toISOString());
      invalidateTodayCaches();
      // Refresh all data surfaces
      loadTrainingLoadCard();
      if (exercises.length || document.getElementById('tab-exercises').classList.contains('active')) {
        loadExercises();
      }
      if (workoutsLoaded) loadWorkouts();
    } else {
      statusEl.innerHTML = `<div class="alert alert-error">Sync failed: ${d.detail || 'Unknown error'}</div>`;
    }
  } catch (err) {
    statusEl.innerHTML = `<div class="alert alert-error">Network error — is the server running?</div>`;
  } finally {
    _setSyncButtonsDisabled(false, '⟳ Sync Now', '⟻ Force Full Sync');
  }
}
