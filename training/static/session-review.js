/* Capture the original prescription and completed-set evidence. */
const SessionCapture = (() => {
  let serial = 0;
  const id = () => globalThis.crypto?.randomUUID?.() || 'set-' + Date.now() + '-' + (++serial);
  const number = value => value === '' || value == null || !Number.isFinite(Number(value)) ? null : Number(value);
  function start(draft, source, chart, revision = null) {
    draft.prescription = {version:1, source, name:draft.title, plan_revision:revision,
      plan_id:draft.planned_session?.mesocycle_id || null, session_id:draft.planned_session?.session_id || null,
      rpe_chart:[...chart].map(([key, percentage])=>({rpe:Number(key.split('|')[0]),reps:Number(key.split('|')[1]),percentage})),
      exercises:source==='ad_hoc'?[]:draft.exercises.map(ex=>({id:ex.id,exercise_template_id:ex.template_id,title:ex.title,notes:ex.notes || '',
        ...ex.weightSettings,
        sets:ex.sets.map(s=>({id:s.review_id ||= id(),reps:number(s.tRepsMax == null ? s.reps : s.tReps),
          ...(s.tRepsMax == null ? {} : {reps_max:s.tRepsMax}),rpe:number(s.rpe),weight_kg:number(s.kg),type:s.type,ts:Boolean(s.ts)}))}))};
  }
  function complete(ex, s) {
    s.review = {set_id:s.review_id ||= id(), exercise_id:ex.id ||= id(),
      suggested_weight_kg:ex.ref.autoWeights===false?null:number(s.autoSuggestion), manual_weight:Boolean(s.manual),
      ls_enabled:ex.ref.autoWeights!==false&&Boolean(ex.ref.ls), basis:ex.ref.autoWeights===false?'manual':ex.ref.basis || 'e1rm',
      completed_at:new Date().toISOString(),
      rpe_source:s.actualSource || 'unknown', actual_percentage:null};
  }
  function evidence(s, percentage) {
    return s.review ? {...s.review, rpe_source:s.arpe ? (s.actualSource || 'unknown') : 'unrated', actual_percentage:percentage || null} : null;
  }
  return {start, complete, evidence};
})();
