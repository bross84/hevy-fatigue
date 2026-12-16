// Exercise and movement-trend text for the dashboard (#146): the Exercises page's "last trained" label, pattern
// chip, value format and trend tag, the movement-trend chart's date/metric labels and value format, and the
// planned-sets text ("2x8–10@8, 1x8@8"). Moved unchanged out of static/index.html (kept at their old indentation);
// they read no page, storage or network. The page passes in its own escHtml and exercise-trends.js's
// exerciseTrendSummary.
const ExerciseText = Object.freeze({
  create({ escHtml, trendSummary }) {

function mvtDateLabel(dateStr) {
  const [y, m, d] = String(dateStr).split('-').map(Number);
  if (!y || !m || !d) return String(dateStr || '');
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function mvtMetricLabel(metric) {
  if (metric === 'e1rm') return 'e1RM';
  if (metric === 'top_set') return 'Top Set';
  if (metric === 'avg_weight') return 'Avg Weight';
  return 'Volume';
}

function mvtMetricUnit(metric) {
  return metric === 'volume' ? 'lbs-volume' : 'lbs';
}

function mvtFormatValue(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 'n/a';
  return Number(value).toFixed(1);
}

function plannedSetsText(sets) {
  const groups = [];
  for (const x of sets || []) {
    const cur = groups[groups.length - 1], prev = cur && cur[cur.length - 1];
    if (prev && prev.reps === x.reps && (prev.reps_max ?? null) === (x.reps_max ?? null) && !!prev.ts === !!x.ts) cur.push(x); else groups.push([x]);
  }
  return groups.map(g => {
    const rpes = g.map(x => x.rpe);
    const rpe = rpes.every(r => r == null) ? '' : '@' + (rpes.every(r => r === rpes[0]) ? rpes[0] : rpes.map(r => r == null ? '?' : r).join(','));
    const reps = g[0].reps_max == null ? String(g[0].reps ?? '') : g[0].reps + '–' + g[0].reps_max;
    return g.length + 'x' + reps + rpe + (g[0].ts ? ' TS' : '');
  }).join(', ');
}

const EXM_PATTERN_CHIP = {
  'Knee':          'chip-quad',
  'Hip':           'chip-posterior',
  'Push':          'chip-push',
  'Pull':          'chip-pull',
  'Arms':          'chip-arms',
  'Conditioning':  'chip-cond',
};

function exmDaysLabel(days) {
  if (days === null || days === undefined) return 'never';
  if (days === 0) return 'Today';
  if (days === 1) return 'Yesterday';
  if (days <= 14) return `${days} days ago`;
  return `${Math.round(days / 7)} weeks ago`;
}

function exmPatternPill(pattern) {
  if (!pattern) return '';
  const cls = EXM_PATTERN_CHIP[pattern] || 'chip-unassigned';
  return `<span class="chip ${cls}">${pattern}</span>`;
}

function exmFmtVal(v) {
  if (v === null || v === undefined) return '—';
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: 1 });
}

function exmTrendTag(trend, metric) {
  const summary = trendSummary(trend, metric);
  return summary ? `<span class="exm-trend-tag" title="${escHtml(summary.title)}">${escHtml(summary.text)}</span>` : '';
}

    return Object.freeze({ EXM_PATTERN_CHIP, exmDaysLabel, exmPatternPill, exmFmtVal, exmTrendTag, mvtDateLabel,
      mvtMetricLabel, mvtMetricUnit, mvtFormatValue, plannedSetsText });
  },
});
