/* e1RM and TM maths for the logger. No page, draft or storage access: the page hands in the RPE table lookup,
   its number reader and the two checks that read the draft (an unconfirmed stale TS, a recent history e1RM). */
const E1rmMath = (() => {
  function create(deps) {
    const { pct, lbOfKg, num, staleTsPending, historyReference } = deps;

    // One set's e1RM in lb: its weight / the table percentage for its reps and RPE (the logged RPE once ticked,
    // the planned one before). Null without a weight, reps and an RPE the table knows. The exercise picks the chart
    // (a main lift's own chart once switched).
    function setE1rm(s, ex) {
      const lb = lbOfKg(num(s.kg)), reps = parseInt(s.reps, 10), rpe = parseFloat(s.done ? (s.arpe ?? s.rpe) : s.rpe);
      if (!(lb > 0) || !(reps > 0) || isNaN(rpe)) return null;
      const p = pct(rpe, reps, ex);
      return p ? lb / p : null;
    }

    // The e1RM of the nearest earlier set that is ticked done and has weight, reps and an RPE.
    function lastSetE1rm(ex, index) {
      for (let j = index - 1; j >= 0; j--) {
        const p = ex.sets[j];
        if (!p.done || p.type === "warmup") continue;
        const e1 = setE1rm(p, ex);
        if (e1) return e1;
      }
      return null;
    }

    // The highest e1RM among the sets ticked done so far (weight / table percentage for the logged RPE), or null.
    function bestSetToday(ex) {
      let best = null, working = 0;
      ex.sets.forEach((s) => {
        if (s.type !== "warmup") working += 1;
        if (!s.done || s.type === "warmup") return;
        const e1 = setE1rm(s, ex);
        if (!e1) return;
        if (!best || e1 >= best.e1) best = { e1, set: working, lb: lbOfKg(num(s.kg)), reps: parseInt(s.reps, 10), rpe: parseFloat(s.arpe ?? s.rpe) };
      });
      return best;
    }

    // The TS is the movement's e1RM and no other set outranks it, however high its own e1RM comes out: a set marked
    // TS and ticked done in this workout, else the latest saved TS. Only a movement with no TS mixes in its best set.
    function anchorE1rm(ex) {
      for (const s of ex.sets) {
        if (!s.ts || !s.done || s.type === "warmup") continue;
        const e1 = setE1rm(s, ex);
        if (e1) return e1;
      }
      if (ex.weightSettings?.e1rm_source) return null;
      const ts = ex.ref.ts;
      return ts && ts.found && !staleTsPending(ex) ? ts.e1rm_lb : null;
    }

    // The movement's current e1RM: its TS if it has one, else its best set today, until a set is done the one from
    // the last session.
    function currentE1rm(ex) {
      const anchor = anchorE1rm(ex);
      if (anchor) return { value: anchor, best: null };
      if (!ex.weightSettings?.e1rm_source) {
        if (staleTsPending(ex)) return null;
        const best = bestSetToday(ex);
        if (best) return { value: best.e1, best };
      }
      const st = historyReference(ex);
      return st && st.found ? { value: st.e1rm_lb, best: null } : null;
    }

    // The movement's TM: the latest saved TS's e1RM x the TM %. Until a TS has been saved it falls back to the
    // best set of the last session, so a movement keeps its weights while you have no TS yet.
    function tmValue(ex) {
      const ts = ex.ref.ts, st = historyReference(ex);
      if (!ex.weightSettings?.e1rm_source && ts?.found) return staleTsPending(ex) ? null : ts.e1rm_lb * ex.ref.tmPct;
      return st && st.found ? st.e1rm_lb * ex.ref.tmPct : null;
    }

    return Object.freeze({ setE1rm, lastSetE1rm, bestSetToday, anchorE1rm, currentE1rm, tmValue });
  }

  return Object.freeze({ create });
})();
