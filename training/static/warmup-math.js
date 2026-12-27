/* Warm-up maths for the logger. Pure numbers: no page, draft or storage access. */
const WarmupMath = (() => {
  // The standard ladder when there were no warm-ups last time, such as a new movement: [share of first working weight, reps].
  const LADDER = Object.freeze([[0.40, 8], [0.55, 5], [0.70, 3], [0.85, 1]].map(Object.freeze));

  // Last session's warm-ups (the same share of the first working weight and the same reps), or the ladder.
  function plan(ex) {
    const prev = (ex.ref.state && ex.ref.state.previous) || [];
    const prevWork = prev.find((p) => p.type !== "warmup" && p.weight_lb > 0);
    const prevWarm = prev.filter((p) => p.type === "warmup" && p.weight_lb > 0 && p.reps > 0);
    if (prevWork && prevWarm.length) return prevWarm.map((p) => [p.weight_lb / prevWork.weight_lb, p.reps]);
    return LADDER;
  }

  // New warm-up sets for a first working weight in kg, rounded to the movement's step (in kg). Nothing at or
  // above the working weight, and no two at the same weight.
  function sets(topKg, stepKg, steps) {
    const seen = new Set(), made = [];
    for (const [ratio, reps] of steps) {
      const kg = Math.round(topKg * ratio / stepKg) * stepKg;
      const key = kg.toFixed(3);
      if (!(kg > 0) || kg >= topKg || seen.has(key)) continue;
      seen.add(key);
      made.push({ type: "warmup", kg: String(Math.round(kg * 1e6) / 1e6), reps: String(reps), rpe: "", done: false, manual: true });
    }
    return made;
  }

  return Object.freeze({ LADDER, plan, sets });
})();
