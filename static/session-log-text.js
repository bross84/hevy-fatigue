// Session Log text for the dashboard's Workouts tab (#146): the backup and scoring chips, the status note
// and the session detail's metric cells, exercise list, set list and soreness button. Moved unchanged out of
// static/index.html (kept at its old indentation, so the HTML text is byte-for-byte the same); it only builds
// HTML text from the data it is given and reads no page, storage or network. The page passes in its own
// escHtml and _fmt1.
const SessionLogText = Object.freeze({
  create({ escHtml, fmt1 }) {

// The counted/not-scored chip under a session, or '' for days scored before the change.
function backupChip(session) {
  if (session.source === 'hevy_deleted') return '<span class="session-backup-chip">Not in Hevy</span>';
  if (session.backup_state === 'queued' || session.backup_state === 'sending') return '<span class="session-backup-chip">Backing up to Hevy</span>';
  if (session.backup_state === 'needs_check' || session.backup_state === 'rejected') return '<span class="session-backup-chip check">Hevy backup needs a check</span>';
  return '';
}

function scoringChip(session) {
  if (session.scored_by === 'sets' && Number(session.unscored_sets || 0) > 0) {
    // "no RPE" only when that is the reason for all of them; some can be sets the RPE chart cannot read (#392).
    const noRpe = session.unscored_no_rpe == null || Number(session.unscored_no_rpe) === Number(session.unscored_sets);
    return `<span class="session-scoring-chip">${Number(session.unscored_sets)} of ${Number(session.lifting_sets)} sets not scored${noRpe ? ': no RPE' : ''}</span>`;
  }
  if (session.scored_by === 'not_counted') {
    return `<span class="session-scoring-chip">Not counted yet: add a session RPE under Edit</span>`;
  }
  return '';
}

function statusNote(session) {
  if (session.scored_by === 'srpe_minutes') return 'Counted as session RPE × minutes.';
  if (session.scored_by === 'before_change' && session.verification_status === 'pending') {
    return session.needs_manual_duration
      ? 'Not counted: add its minutes under Edit.'
      : 'Not counted: save its minutes and session RPE under Edit.';
  }
  return '';
}

function detailMetric(label, value) {
  return `
    <div class="session-detail-cell">
      <div class="session-detail-label">${escHtml(label)}</div>
      <div class="session-detail-value">${escHtml(String(value))}</div>
    </div>
  `;
}

function exerciseList(exercises) {
  if (!Array.isArray(exercises) || !exercises.length) {
    return '<div class="session-detail-note">No exercise rows were imported for this session.</div>';
  }
  return `<div class="session-detail-exercise-list">${exercises.map(ex => `
    <div class="session-detail-exercise">
      <div class="session-detail-exercise-head">
        <div class="session-detail-exercise-title">${escHtml(ex.exercise_title || 'Unknown exercise')}</div>
        <div class="session-detail-exercise-meta">
          <span>${escHtml(String(ex.set_count || 0))} sets</span>
          <span>${escHtml(String(ex.total_reps || 0))} reps</span>
        </div>
      </div>
      ${ex.notes ? `<div class="session-exercise-notes">${escHtml(ex.notes)}</div>` : ''}
      <div class="session-detail-exercise-meta">
        <span>Volume ${escHtml(Number(ex.total_volume || 0).toLocaleString())} lbs</span>
        <span>Top ${escHtml(fmt1(ex.top_weight || 0))} lbs</span>
        <span>${ex.avg_rpe == null ? 'Avg RPE -' : `Avg RPE ${escHtml(fmt1(ex.avg_rpe))}`}</span>
      </div>
    </div>
  `).join('')}</div>`;
}

// Sets in the order they were done (#198). A workout saved in this app shows its own record: warm-ups,
// planned and exact RPE. One logged only in Hevy shows the imported working sets.
function lb(v) { return String(Math.round(Number(v) * 10) / 10); }

function statCell(label, value) {
  return `<div><div class="stat-label">${label}</div><div class="stat-value">${value}</div></div>`;
}

// Whether this workout's pull-ups, chin-ups and dips count body weight (#392), with the question when there
// was no weigh-in that day. Buttons go on the first such exercise only: the answer covers the whole workout.
function bodyweightLine(state, withButtons) {
  if (!state || state.status === 'unavailable') return '';
  const lb = `${escHtml(fmt1(state.weight_lbs))} lb`;
  const days = `${Number(state.days_old)} ${Number(state.days_old) === 1 ? 'day' : 'days'}`;
  const button = (label, use) => `<button type="button" class="btn btn-secondary btn-sm" onclick="answerBodyweight(this, ${use})">${label}</button>`;
  let text, buttons = '';
  if (state.status === 'ask') {
    text = `Last weigh-in: ${lb}, ${days} before this workout. Use it?`;
    buttons = button('Yes', true) + button('No', false);
  } else if (state.status === 'declined') {
    text = 'Body weight not included';
    buttons = button(`Use ${lb}`, true);
  } else if (state.answered && Number(state.days_old) > 0) {
    text = `E1RM and volume include body weight (${lb}, ${days} earlier)`;
    buttons = button("Don't use", false);
  } else {
    text = `E1RM and volume include body weight (${lb})`;
  }
  return `<div class="session-exercise-notes session-bodyweight-note"><span>${text}</span>${withButtons ? buttons : ''}<span class="session-bodyweight-error" role="status"></span></div>`;
}

// One block per exercise, one row per set (set number or W, weight and reps, RPE), then E1RM, volume,
// number of lifts (total reps) and the exercise's total, peripheral and central stress.
function setList(detail) {
  const exById = {};
  (detail.exercises || []).forEach(ex => { if (ex.exercise_id) exById[ex.exercise_id] = ex; });
  const record = detail.record && detail.record.recorded ? detail.record : null;
  const rpeCell = rpe => rpe == null || rpe <= 0 ? '<span class="unrated">—</span>' : escHtml(String(rpe));
  const groups = record
    ? record.exercises.map(ex => {
        let n = 0;
        return {
          title: ex.title,
          stats: exById[ex.exercise_template_id] || null,
          rows: ex.sets.map(st => {
            const warmup = st.set_type === 'warmup';
            if (!warmup) n += 1;
            return { label: warmup ? 'W' : String(n), warmup,
                     load: st.weight_kg == null ? 'BW' : lb(st.weight_kg * 2.20462), reps: st.reps, rpe: warmup ? null : st.rpe };
          }),
        };
      })
    : (detail.exercises || []).map(ex => ({
        title: ex.exercise_title,
        stats: ex,
        rows: (detail.sets || []).filter(st => st.exercise_title === ex.exercise_title).map((st, i) => ({
          label: String(i + 1), warmup: false, load: st.weight_lbs == null ? 'BW' : lb(st.weight_lbs), reps: st.reps,
          rpe: st.rpe != null && st.rpe > 0 ? st.rpe : (st.rir != null ? 10 - st.rir : null),
        })),
      }));
  if (!groups.length) return '<div class="session-detail-note">No set rows were imported for this session.</div>';
  const dash = '—';
  const num = (v, fmt) => v == null ? dash : fmt(v);
  const firstLift = groups.findIndex(g => g.stats && g.stats.bodyweight_applies);
  return `<div class="session-set-list">${groups.map((g, i) => {
    const x = g.stats || {};
    const stress = x.stress || {};
    return `
    <div class="session-detail-exercise">
      <div class="session-detail-exercise-title">${i + 1}. ${escHtml(g.title || 'Unknown exercise')}</div>
      ${x.bodyweight_applies ? bodyweightLine(detail.bodyweight, i === firstLift) : ''}
      ${x.notes ? `<div class="session-exercise-notes">${escHtml(x.notes)}</div>` : ''}
      <div class="session-set-rows">
        <div class="session-set-head"><span class="set-no">SET</span><span>WEIGHT (LB) × REPS</span><span class="set-rpe">RPE</span></div>
        ${g.rows.map(r => `<div class="session-set-row"><span class="set-no${r.warmup ? ' warmup' : ''}">${escHtml(r.label)}</span><span>${escHtml(r.load)} × ${escHtml(String(r.reps ?? '-'))}</span><span class="set-rpe">${rpeCell(r.rpe)}</span></div>`).join('')}
      </div>
      <div class="session-stat-strip">
        ${statCell('E1RM', num(x.top_e1rm, fmt1))}
        ${statCell('VOL.', num(x.total_volume, v => Number(v).toLocaleString()))}
        ${statCell('NL', num(x.total_reps, String))}
        ${statCell('TS', num(stress.total, v => Number(v).toFixed(2)))}
        ${statCell('PS', num(stress.peripheral, v => Number(v).toFixed(2)))}
        ${statCell('CS', num(stress.central, v => Number(v).toFixed(2)))}
      </div>
    </div>`;
  }).join('')}</div>`;
}

// Pre-workout soreness for workouts saved in this app; kept in the training app's own record.
function sorenessButton(detail) {
  if (!detail.record || !detail.record.soreness_editable) return '';
  return `<div class="session-soreness"><button type="button" class="btn btn-secondary session-soreness-btn" style="width:auto;" onclick="openSessionSoreness(this)">Edit soreness</button><div class="session-soreness-editor" hidden></div></div>`;
}

    return Object.freeze({ backupChip, scoringChip, statusNote, detailMetric, exerciseList, lb, statCell, setList, sorenessButton });
  },
});
