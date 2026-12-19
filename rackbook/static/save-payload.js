/* Builds the workout save from a draft. No page, storage or network access: the page checks the screen first
   (motivation, highlighted RPE boxes) and hands in the unit, the RPE table lookup, review evidence and the clock.
   Freezing, the save UUID, recovery and the Hevy backup stay where they are. */
const SavePayload = (() => {
  // One pre-workout check-in per pattern for the day. Keys are the stored slots; labels are what the athlete sees.
  const SORENESS_PATTERNS = Object.freeze([["squat", "Squat"], ["bench_press", "Press"], ["deadlift", "Hinge"]].map(Object.freeze));

  // Answered patterns only; an untouched or cleared pattern is unknown, never zero soreness.
  function soreness(ratings) {
    const out = {};
    for (const [key] of SORENESS_PATTERNS) {
      const r = ratings?.[key];
      if (r && (Number.isInteger(r.level) || r.pain === true)) out[key] = { level: Number.isInteger(r.level) ? r.level : null, pain: r.pain === true };
    }
    return Object.keys(out).length ? out : null;
  }

  // Ticked sets only, checked and converted; throws an Error the page shows as it is.
  function build(draft, { unit, pct, evidence, now, chartOf = () => null }) {
    const exercises = [];
    for (const ex of draft.exercises) {
      const sets = [];
      for (const [i, s] of ex.sets.entries()) {
        const where = ex.title + " (row " + (i + 1) + ")";
        if (!s.done) {
          if (s.ts) throw new Error(ex.title + ": your TS set isn't ticked yet. Tick it if you did it, or tap its TS label to make it a normal set.");
          continue;
        }
        const reps = s.reps.trim() === "" ? NaN : Number(s.reps);
        if (!Number.isInteger(reps) || reps < 0) throw new Error(where + ": enter the reps you did.");
        const kgRaw = s.kg.trim().replace(",", ".");
        const kg = kgRaw === "" ? null : Number(kgRaw);
        if (kg !== null && (isNaN(kg) || kg < 0)) throw new Error(where + ": the weight isn't a number.");
        const logged = s.arpe ?? s.rpe;
        if (s.ts && !(kg > 0 && reps > 0 && logged)) throw new Error(where + ": the TS set needs a weight, reps and an RPE.");
        sets.push({ type: s.type, weight_kg: kg, reps, rpe: !logged ? null : Number(logged), target_rpe: s.rpe ? Number(s.rpe) : null, ...(s.ts ? { ts: true } : {}),
          ...(s.review ? {review:evidence(s, logged ? pct(Number(logged), reps, ex) : null)} : {}) });
      }
      // A main lift planned with its own chart records which one (#188); the shared chart leaves the field out.
      const chart = chartOf(ex);
      if (sets.length) exercises.push({ exercise_template_id: ex.template_id, title: ex.title, notes: ex.notes, ...(ex.ref?.weightUnit ? {weight_unit:ex.ref.weightUnit} : {}), ...(chart ? {rpe_chart:chart} : {}), sets });
    }
    if (!exercises.length) throw new Error("Tap ✓ on each set you did before saving.");
    // Pattern soreness is a day-level check-in, kept whichever exercises were trained.
    return { soreness: soreness(draft.soreness), title: draft.title.trim() || "Workout", weight_unit: unit, start_time: draft.startedAt, end_time: now().toISOString(), exercises,
      ...(draft.prescription ? { prescription:draft.prescription } : {}),
      ...(draft.advisory_links?.length ? {advisory_links:draft.advisory_links} : {}),
      ...(draft.motivation != null ? {motivation:draft.motivation} : {}),
      ...(draft.sessionRpe != null ? {session_rpe:draft.sessionRpe} : {}),
      checkin_required:true,
      ...(draft.planned_session ? { planned_session: draft.planned_session } : {}) };
  }

  return Object.freeze({ SORENESS_PATTERNS, soreness, build });
})();
