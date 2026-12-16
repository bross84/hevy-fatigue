// Dashboard data helpers (#146): the readiness card's state class and safe pattern/joint defaults, short date
// labels, the trend charts' 30-day slice and rolling average, and the Vol-Fatigue date range. Moved unchanged out
// of static/index.html (kept at their old indentation); they read no page, storage or network. vfDateRange takes
// the current time so tests can fix it; the page passes none and gets "now".
const DashboardData = (() => {

function stateClass(state) {
  const k = (state || 'nodata').toLowerCase();
  if (['large_increase','increase','continue','decrease','large_decrease'].includes(k)) {
    return `today-state-${k}`;
  }
  return 'today-state-nodata';
}

function safePatternStatus(r2) {
  return Object.fromEntries(['knee','hip','push','pull','arms'].map(p => [p, r2?.pattern_status?.[p] || {}]));
}

function safeJointAdvisory(r2) {
  const fallback = {
    upper: { score: 0, level: 'none', label: null, affected_patterns: [] },
    lower: { score: 0, level: 'none', label: null, affected_patterns: [] },
  };
  if (!r2 || !r2.joint_advisory) return fallback;
  const upper = r2.joint_advisory.upper || {};
  const lower = r2.joint_advisory.lower || {};
  return {
    upper: {
      score: Number(upper.score || 0),
      level: upper.level || 'none',
      label: upper.label || null,
      affected_patterns: Array.isArray(upper.affected_patterns) ? upper.affected_patterns : [],
    },
    lower: {
      score: Number(lower.score || 0),
      level: lower.level || 'none',
      label: lower.label || null,
      affected_patterns: Array.isArray(lower.affected_patterns) ? lower.affected_patterns : [],
    },
  };
}

function weekdayLabel(iso) {
  const d = new Date(iso + 'T00:00:00');
  return d.toLocaleDateString(undefined, { weekday: 'short' });
}

function dateLabel(iso) {
  const d = new Date(iso + 'T00:00:00');
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function trendSlice(history, days) {
  if (!Array.isArray(history) || !history.length) return [];
  if (history.length <= 30) return history;
  return history.slice(history.length - 30);
}

function trendRollingAvg(values, windowDays) {
  if (!Array.isArray(values) || windowDays <= 0) return values;
  return values.map((_, i) => {
    const start = Math.max(0, i - windowDays + 1);
    const slice = values.slice(start, i + 1);
    return +(slice.reduce((a, b) => a + b, 0) / slice.length).toFixed(3);
  });
}

function vfDateRange(activeRange, customStart, customEnd, now = new Date()) {
  if (activeRange === 'custom') {
    return { start: customStart, end: customEnd };
  }
  const endDate = new Date(now);
  endDate.setHours(0, 0, 0, 0);
  const startDate = new Date(endDate);
  startDate.setDate(startDate.getDate() - (activeRange * 7));
  
  const formatISO = (d) => {
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  };
  
  return { start: formatISO(startDate), end: formatISO(endDate) };
}

return Object.freeze({ stateClass, safePatternStatus, safeJointAdvisory, weekdayLabel, dateLabel, trendSlice,
  trendRollingAvg, vfDateRange });
})();
