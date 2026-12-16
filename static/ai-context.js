// AI Coach context text for the dashboard (#146): the "show context" preview built from the
// diagnostics snapshot, its number/text formatters and the chat's HTML escaper. Moved unchanged out of
// static/index.html; it reads no page, storage or network. preview() takes the current time so tests
// can fix it; the page passes none and gets "now".
const AiContext = (() => {
  function fmtText(value) {
    if (value === null || value === undefined) return 'N/A';
    const text = String(value).trim();
    return text ? text : 'N/A';
  }

  function fmtNum(value, decimals = 2) {
    if (value === null || value === undefined || value === '') return 'N/A';
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(decimals) : fmtText(value);
  }

  function jointStateLevel(stateValue) {
    if (stateValue && typeof stateValue === 'object') {
      return fmtText(stateValue.level);
    }
    return fmtText(stateValue);
  }

  function preview(snapshot, now = new Date()) {
    const today = new Date(now);
    const todayDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    const combined = snapshot?.combined_score || {};
    const subjective = snapshot?.subjective_breakdown || {};
    const subjectiveRaw = subjective.raw || {};
    const soreness = subjectiveRaw.soreness || {};
    const objective = snapshot?.objective_breakdown || {};
    const training = snapshot?.training_load || {};
    const joint = snapshot?.joint_advisory || {};
    const jointRaw = joint.raw || {};
    const jointState = joint.state || {};
    const lines = [
      'You are an S&C assistant helping interpret this athlete snapshot.',
      `Date: ${fmtText(snapshot?.date || todayDate)}`,
      '',
      'Scores:',
      `Combined Score: ${fmtNum(combined.combined_score)}`,
      `Subjective Score: ${fmtNum(combined.subjective_score)}`,
      `Objective Score: ${fmtNum(combined.objective_score)}`,
      '',
      'Check-in Details:',
    ];

    if (snapshot?.checkin_exists) {
      lines.push(`Tiredness: ${fmtText(subjectiveRaw.tiredness)}`);
      lines.push(`Perceived Recovery: ${fmtText(subjectiveRaw.perceived_recovery)}`);
      lines.push(`Sore Quad: ${fmtText(soreness.sore_quad_dom)}`);
      lines.push(`Sore Posterior: ${fmtText(soreness.sore_posterior)}`);
      lines.push(`Sore Upper Push: ${fmtText(soreness.sore_upper_push)}`);
      lines.push(`Sore Upper Pull: ${fmtText(soreness.sore_upper_pull)}`);
      lines.push(`Sore Arms: ${fmtText(soreness.sore_arms)}`);
      lines.push(`Joint Upper Raw: ${fmtText(subjectiveRaw.joint_upper)}`);
      lines.push(`Joint Lower Raw: ${fmtText(subjectiveRaw.joint_lower)}`);
    } else {
      lines.push('No check-in recorded for today');
    }

    lines.push('');
    lines.push('Joint Advisory:');
    lines.push(`Upper Raw: ${fmtText(jointRaw.upper)}`);
    lines.push(`Lower Raw: ${fmtText(jointRaw.lower)}`);
    lines.push(`Upper State: ${jointStateLevel(jointState.upper)}`);
    lines.push(`Lower State: ${jointStateLevel(jointState.lower)}`);
    lines.push('');
    lines.push('Training Load:');
    lines.push(`ATL: ${fmtNum(training.atl)}`);
    lines.push(`CTL: ${fmtNum(training.ctl)}`);
    lines.push(`TSB: ${fmtNum(training.tsb)}`);
    lines.push('');
    lines.push('Volume Baseline:');
    lines.push(`7-day Load Volume: ${fmtNum(objective.seven_day_load_volume)}`);
    lines.push(`6-month Weekly Avg Load Volume: ${fmtNum(objective.six_month_weekly_avg_load_volume)}`);
    lines.push(`Volume Ratio: ${fmtNum(objective.ratio, 4)}`);
    lines.push('');
    lines.push('Last 7 Days Sessions:');

    const recentSessions = [];
    const sessions = Array.isArray(snapshot?.last_10_session_classifications)
      ? snapshot.last_10_session_classifications
      : [];
    const cutoff = new Date(now);
    cutoff.setHours(0, 0, 0, 0);
    cutoff.setDate(cutoff.getDate() - 6);

    sessions.forEach(session => {
      const rawDate = session?.workout_date;
      if (!rawDate) return;
      const parsed = new Date(`${rawDate}T00:00:00`);
      if (Number.isNaN(parsed.getTime())) return;
      if (parsed >= cutoff) recentSessions.push(session);
    });

    if (!recentSessions.length) {
      lines.push('No sessions in the last 7 days');
    } else {
      recentSessions.forEach(session => {
        lines.push(
          `Session: ${fmtText(session.workout_date)} | ${fmtText(session.workout_title)} | sRPE=${fmtNum(session.srpe)}`
        );
      });
    }

    return lines.join('\n');
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
      .replace(/\n/g, '<br>');
  }

  return Object.freeze({ fmtText, fmtNum, jointStateLevel, preview, escapeHtml });
})();
