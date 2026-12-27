/* Plate maths for the logger's plate loader. Pure numbers: no page, draft or storage access. */
const PlateMath = (() => {
  // 0.5 and 0.25 kg are for small jumps such as weighted pull-ups.
  const PLATES_KG = Object.freeze([25, 20, 15, 10, 5, 2.5, 1.25, 0.5, 0.25]);
  const PLATES_LB = Object.freeze([45, 35, 25, 10, 5, 2.5]);

  // Which kg plates go on each end of the bar for a total. "No bar" is a bar of zero weight; the plates are
  // still per side. Whatever the plates cannot make is reported as the total weight short, not split per side.
  function platePlan(kg, ex) {
    const noBar = ex.ref.barKg === 0;
    const bar = noBar ? 0 : ex.ref.barKg;
    const sides = 2;
    let rem = (kg - bar - ex.ref.chainKg) / sides;
    if (rem < -1e-6) return { below: true, counts: [], short: 0, noBar };
    const counts = [];
    for (const p of PLATES_KG) {
      const n = Math.floor(rem / p + 1e-9);
      if (n > 0) { counts.push([p, n]); rem -= n * p; }
    }
    return { below: false, counts, short: rem > 1e-6 ? rem * sides : 0, noBar };
  }

  return Object.freeze({ PLATES_KG, PLATES_LB, platePlan });
})();
