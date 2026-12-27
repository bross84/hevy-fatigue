function exerciseTrendSummary(trend, metric) {
  const labels = {
    progressing: 'Gaining',
    flat: 'Steady',
    declining: 'Declining',
    insufficient_evidence: 'Not enough data',
  };
  if (!trend || !Object.hasOwn(labels, trend.status)) return null;
  const change = trend.change_pct;
  let percent = '';
  if (Number.isFinite(change)) {
    percent = change && Math.abs(change) < 0.05
      ? ' (<0.1%)' : ` ${change > 0 ? '+' : ''}${change.toFixed(1)}%`;
  }
  const group = trend.sessions_per_group;
  const days = trend.lookback_days;
  let title = '';
  let counts = '';
  if (Number.isInteger(group) && Number.isInteger(trend.eligible_sessions)) {
    const measure = metric === 'Load' ? 'heaviest working weight' : 'charted estimated 1RM';
    title = `Median ${measure} in the latest ${group} sessions vs the ${group} before them`;
    if (Number.isInteger(days)) title += ` within ${days} days`;
    if (trend.status === 'insufficient_evidence') {
      const scope = Number.isInteger(days) ? ` in ${days} days` : ' sessions';
      counts = ` (${trend.eligible_sessions} of ${group * 2}${scope})`;
    }
  }
  return {text: `${metric} · ${labels[trend.status]}${percent}${counts}`, title};
}
