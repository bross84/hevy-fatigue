// Dashboard Log tab: daily entries list, edit and delete (#315 step 7).
// Classic script loaded just before the page script: its functions stay page-wide under their old names.

// ═══ Log tab ══════════════════════════════════════════

async function loadLog() {
  logLoaded = true;
  const wrap  = document.getElementById('log-wrap');
  const count = document.getElementById('log-count');
  try {
    const res     = await fetch('/api/readiness/log');
    const entries = await res.json();

    if (!entries.length) {
      count.textContent = '';
      wrap.innerHTML = '<div class="loading-wrap" style="color:var(--muted)">No check-ins yet — submit your first daily check-in on the Dashboard.</div>';
      return;
    }

    count.textContent = `${entries.length} entr${entries.length === 1 ? 'y' : 'ies'}`;

    function _sparkline(values, width = 56, height = 18) {
      const nums = (values || []).filter(v => v != null).map(Number).filter(Number.isFinite);
      if (!nums.length) return '';
      if (nums.length === 1) {
        const y = height - ((nums[0] / 20) * height);
        return `<svg class="sparkline" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none"><line x1="0" y1="${y.toFixed(2)}" x2="${width}" y2="${y.toFixed(2)}" stroke="var(--accent)" stroke-width="1.8" /></svg>`;
      }
      const pts = nums.map((v, idx) => {
        const x = (idx / (nums.length - 1)) * width;
        const y = height - ((Math.max(0, Math.min(20, v)) / 20) * height);
        return `${x.toFixed(2)},${y.toFixed(2)}`;
      }).join(' ');
      return `<svg class="sparkline" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none"><polyline fill="none" stroke="var(--accent)" stroke-width="1.8" points="${pts}" /></svg>`;
    }

    wrap.innerHTML = `<div class="table-scroll"><table>
      <thead><tr>
        <th>Date</th>
        <th>Fatigue</th>
        <th>Tired</th>
        <th>Recovery</th>
        <th>Soreness</th>
        <th class="col-hide">Joints</th>
        <th></th>
      </tr></thead>
      <tbody>
      ${entries.map((e, i) => {
        const rec = REC_META[e.recommendation_adjusted] || REC_META.continue;
        const fatigueVal = e.fatigue_score != null && Number.isFinite(+e.fatigue_score) ? (+e.fatigue_score).toFixed(1) : '—';
        const trendWindow = entries.slice(i, i + 7).map(x => x.fatigue_score).reverse();
        return `<tr>
        <td style="white-space:nowrap;">${e.date}</td>
        <td><span class="fatigue-cell"><span style="font-weight:600;">${fatigueVal}</span>${_sparkline(trendWindow)}</span></td>
        <td><span class="sev-badge sev-${e.tiredness}">${e.tiredness}</span></td>
        <td><span class="sev-badge sev-${e.perceived_recovery}">${e.perceived_recovery}</span></td>
        <td>
          <div class="sore-cell">
            <span title="Quad/Knee"><span class="dot dot-quad"></span>${e.sore_quad_dom}</span>
            <span title="Hip/Posterior"><span class="dot dot-posterior"></span>${e.sore_posterior}</span>
            <span title="Upper Push"><span class="dot dot-push"></span>${e.sore_upper_push}</span>
            <span title="Upper Pull"><span class="dot dot-pull"></span>${e.sore_upper_pull}</span>
            <span title="Arms"><span class="dot dot-arms"></span>${e.sore_arms ?? '–'}</span>
          </div>
        </td>
        <td class="col-hide" style="font-size:12px;">U:${e.joint_upper} L:${e.joint_lower}</td>
        <td><button class="btn btn-sm btn-secondary" onclick='openLogEdit(${JSON.stringify(e)})'>Edit</button></td>
      </tr>`;
      }).join('')}
      </tbody>
    </table></div>`;
  } catch {
    wrap.innerHTML = '<div style="color:var(--danger)">Failed to load log.</div>';
    logLoaded = false;
  }
}

function openLogEdit(entry) {
  logEditDate = entry.date;

  document.getElementById('log-modal-title').textContent    = `Edit Check-in — ${entry.date}`;
  document.getElementById('log-modal-subtitle').textContent = 'System-calculated stress scores are preserved.';
  document.getElementById('log-modal-status').textContent   = '';

  // Soreness dropdowns
  document.getElementById('le-sq').value  = entry.sore_quad_dom   ?? 0;
  document.getElementById('le-sp').value  = entry.sore_posterior  ?? 0;
  document.getElementById('le-spu').value = entry.sore_upper_push ?? 0;
  document.getElementById('le-spl').value = entry.sore_upper_pull ?? 0;
  document.getElementById('le-sa').value  = entry.sore_arms == null ? '' : entry.sore_arms;
  // Joint dropdowns
  document.getElementById('le-ju').value  = entry.joint_upper     ?? 0;
  document.getElementById('le-jl').value  = entry.joint_lower     ?? 0;
  // Tiredness and recovery sliders
  document.getElementById('le-t').value  = entry.tiredness          ?? 0;
  document.getElementById('lv-t').value  = entry.tiredness          ?? 0;
  document.getElementById('le-r').value  = entry.perceived_recovery ?? 0;
  document.getElementById('lv-r').value  = entry.perceived_recovery ?? 0;

  document.getElementById('log-modal').classList.add('active');
}

function closeLogModal() {
  document.getElementById('log-modal').classList.remove('active');
  logEditDate = null;
}

async function saveLogEntry() {
  if (!logEditDate) return;
  const savedDate=logEditDate;
  const statusEl = document.getElementById('log-modal-status');

  const payload = {
    sore_quad_dom:      parseInt(document.getElementById('le-sq').value),
    sore_posterior:     parseInt(document.getElementById('le-sp').value),
    sore_upper_push:    parseInt(document.getElementById('le-spu').value),
    sore_upper_pull:    parseInt(document.getElementById('le-spl').value),
    sore_arms:          document.getElementById('le-sa').value === '' ? null : parseInt(document.getElementById('le-sa').value),
    joint_upper:        parseInt(document.getElementById('le-ju').value),
    joint_lower:        parseInt(document.getElementById('le-jl').value),
    tiredness:          parseInt(document.getElementById('le-t').value),
    perceived_recovery: parseInt(document.getElementById('le-r').value),
  };

  statusEl.style.color = 'var(--muted)';
  statusEl.textContent = 'Saving…';

  try {
    const res = await fetch(`/api/readiness/${logEditDate}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || res.statusText);
    }
    closeLogModal();
    // Reload the log table and invalidate related tabs
    logLoaded = false;
    loadLog();
    invalidateTodayCaches();
    loadTrainingLoadCard();
    if(savedDate<=todayStr())DailyCoach.run(savedDate);
  } catch (err) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = `Save failed: ${err.message}`;
  }
}

async function deleteLogEntry() {
  if (!logEditDate) return;
  const deletedDate=logEditDate;
  if (!confirm(`Delete the check-in for ${logEditDate}? This cannot be undone.`)) return;

  const statusEl = document.getElementById('log-modal-status');
  statusEl.style.color = 'var(--muted)';
  statusEl.textContent = 'Deleting…';

  try {
    const res = await fetch(`/api/readiness/${logEditDate}`, { method: 'DELETE' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || res.statusText);
    }
    closeLogModal();
    logLoaded = false;
    loadLog();
    DailyCoach.clear(deletedDate);
    invalidateTodayCaches();
    checkTodayReadiness();
    loadTrainingLoadCard();
  } catch (err) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = `Delete failed: ${err.message}`;
  }
}
