// Dashboard check-in form and its slider/number sync helpers (#315 step 7).
// Classic script loaded just before the page script: its functions stay page-wide under their old names.

// ═══ Slider ↔ number input sync helpers ═══════════════
// Called by the range slider moving → updates the number box
function syncNum(sliderId, numId) {
  document.getElementById(numId).value = document.getElementById(sliderId).value;
}
// Called by the number box changing → clamps 0–4 and updates the slider
function syncRange(numId, sliderId) {
  const v = Math.min(4, Math.max(0, parseInt(document.getElementById(numId).value) || 0));
  document.getElementById(numId).value  = v;
  document.getElementById(sliderId).value = v;
}

// ═══ Check-in ════════════════════════════════════════
function _setCheckinPromptVisible(show) {
  const banner = document.getElementById('checkin-prompt-banner');
  if (!banner) return;
  banner.style.display = show ? 'flex' : 'none';
}

async function checkTodayReadiness() {
  renderCheckinFormIntoModal();
  const dateInput = document.getElementById('ci-date');
  if (!dateInput) return;
  if (dateInput.value !== todayStr()) {
    _setCheckinTodayVisibility(false);
    return;
  }
  try {
    const r = await fetch('/api/readiness/today');
    if (r.ok) {
      const d = await r.json();
      _setCheckinTodayVisibility(true, d);
      _setCheckinPromptVisible(false);
      const btn = document.getElementById('ci-submit');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Already logged today';
      }
      return;
    }
    _setCheckinTodayVisibility(false);
    _setCheckinPromptVisible(true);
  } catch {}
}

function setStatus(type, msg) {
  document.getElementById('checkin-status').innerHTML = `<div class="alert alert-${escHtml(String(type))}">${escHtml(String(msg))}</div>`;
}

async function _handleCheckinSubmit(e) {
  e.preventDefault();
  const btn           = document.getElementById('ci-submit');
  const submittedDate = document.getElementById('ci-date').value;
  const isToday       = submittedDate === todayStr();

  btn.disabled = true;

  if (isToday) {
    // Auto-sync before calculating stress so yesterday's workouts are up to date
    btn.textContent = 'Syncing Hevy data…';
    await runSync({ silent: true });
  }

  btn.textContent = 'Submitting…';
  const payload = {
    date:               submittedDate,
    sore_quad_dom:      +document.getElementById('ci-sq').value,
    sore_posterior:     +document.getElementById('ci-sp').value,
    sore_upper_push:    +document.getElementById('ci-spu').value,
    sore_upper_pull:    +document.getElementById('ci-spl').value,
    sore_arms:          +document.getElementById('ci-sa').value,
    joint_upper:        +document.getElementById('ci-ju').value,
    joint_lower:        +document.getElementById('ci-jl').value,
    tiredness:          +document.getElementById('ci-t').value,
    perceived_recovery: +document.getElementById('ci-r').value,
  };
  try {
    const r = await fetch('/api/readiness', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (r.ok) {
      // Reset all check-in fields after any successful submission
      ['ci-t','ci-r','ci-sq','ci-sp','ci-spu','ci-spl','ci-sa','ci-ju','ci-jl'].forEach(id => _setCheckinScaleValue(id, 0));
      if (_todayCheckinSubmitted && !isToday) {
        // Backdated save while today's summary exists: collapse back to
        // today's canonical read-only values from backend.
        document.getElementById('ci-date').value = todayStr();
        await checkTodayReadiness();
        closeCheckinModal();
        loadTrainingLoadCard();
      } else if (isToday) {
        document.getElementById('ci-date').value = todayStr();
        _setCheckinTodayVisibility(true, {
          ...payload,
          date: todayStr(),
          central_stress: d.central_stress,
          peripheral_stress: d.peripheral_stress,
          perceived_recovery: payload.perceived_recovery,
          tiredness: payload.tiredness,
        });
        btn.disabled    = true;
        btn.textContent = 'Already logged today';
        _setCheckinPromptVisible(false);
        invalidateTodayCaches();
        loadTrainingLoadCard();
        closeCheckinModal();
      } else {
        setStatus('success', `✓ Added entry for ${submittedDate} — Intensity Load: ${d.central_stress} | Volume Load: ${d.peripheral_stress}`);
        // Leave the form open so the user can keep adding past entries back-to-back
        btn.disabled    = false;
        btn.textContent = 'Add Past Entry';
        if (logLoaded)    { logLoaded = false; loadLog(); }
        closeCheckinModal();
        checkTodayReadiness();
        loadTrainingLoadCard();
      }
      if(submittedDate<=todayStr())DailyCoach.run(submittedDate);
    } else if (r.status === 409) {
      setStatus('error', `An entry for ${submittedDate} already exists — open the Log tab to edit it.`);
      btn.disabled    = false;
      btn.textContent = isToday ? 'Submit Check-in' : 'Add Past Entry';
    } else {
      setStatus('error', `Error: ${d.detail || 'Unknown error'}`);
      btn.disabled    = false;
      btn.textContent = isToday ? 'Submit Check-in' : 'Add Past Entry';
    }
  } catch {
    setStatus('error', 'Network error — is the server running?');
    btn.disabled    = false;
    btn.textContent = isToday ? 'Submit Check-in' : 'Add Past Entry';
  }
}
