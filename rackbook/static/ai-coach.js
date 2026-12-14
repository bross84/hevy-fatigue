/* The AI Coach's browser code, shared by the dashboard, the daily card and the logger.
   Host AI requests use /api/ai; logger-owned requests still use trainingUrl. It only reads
   and requests: whether a reply may be resent is decided by the server, and it never edits a plan. A plan
   changes only through the athlete's own taps on the proposal/change cards (ADR 0002). */
const AICoach = (() => {
  async function json(path,options) {
    const response=await fetch(path,options),data=await response.json();
    if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Weekly review unavailable.');
    return data;
  }
  const openUrl=id=>'/?coaching_conversation='+encodeURIComponent(id)+'#ai';
  const callUrl=id=>'/?coaching_week='+encodeURIComponent(id)+'&coaching_kind=call#ai';
  const MESSAGES={
    start:'Review this planned training week before day 1. Use my confirmed motivation and note, daily check-ins, recent performance, actual spacing and previous coaching discussions. Explain whether to keep the plan or propose a change. Separate engagement from fatigue; state any missing goal or constraint briefly without follow-up questions. Do not apply programming changes.',
    end:'Review the microcycle I just finished like my remote coach. Compare the planned work with actual saved sessions, effort, motivation, check-ins and spacing; a skipped day was not trained. Use the movement progress summary, and how my earlier saved proposals turned out, as context rather than conclusions. Revisit our opening discussion if there was one, explain what worked and what is uncertain, and propose the next microcycle or phase for us to discuss. Use the short Overall, Trends (e1RM, Volume, Stress), and Next week format; no follow-up questions. Do not apply changes.',
    call:'This is our weekly coaching call. Review the finished microcycle in at most 200 words: Overall — how the week went; Trends — three short bullets for e1RM, Volume and Stress; Next week — keep or change the plan, with a brief evidence-based reason. Distinguish the finished week from rolling stress and longer-term progress windows. Missing data is not failed training. No exercise inventory, alternatives or follow-up questions; I will ask for detail. Keeping everything the same is a fine answer. If next week is not set up, include one plan proposal for my acceptance, with only justified changes. If it already exists, suggest one plan change or say to keep it. A new phase needs my agreement before building it. Do not apply changes.'};
  async function reviewWeek(planId,kind,sessionId=null,onStatus=()=>{},onPrepared=()=>{},expectedSequence=0) {
    onStatus('Preparing your weekly coaching context…');
    let view=await json('/api/ai/week-reviews',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({plan_id:planId,kind,session_id:sessionId})});
    onPrepared(view);
    // expectedSequence lets a caller explicitly retry a failed/interrupted turn (e.g. the Dashboard's
    // Try again) by passing the turn count it already read; existing callers keep the default of 0,
    // which only sends on a truly fresh conversation, same as before this parameter existed.
    return reviewPrepared(view,MESSAGES[kind]||MESSAGES.call,onStatus,expectedSequence);
  }
  async function reviewPrepared(view,message,onStatus=()=>{},expectedSequence=0,retryPendingTurnId=null) {
    // A stale daily turn needs explicit Retry and the server's matching turn ID.
    if(view.turns.length!==expectedSequence)return view;
    if(retryPendingTurnId && view.retry_pending_turn_id!==retryPendingTurnId)return view;
    if(view.turns.some(turn=>!['failed','interrupted'].includes(turn.status) &&
      turn.id!==retryPendingTurnId))return view;
    const settings=await json('/api/settings/ai');
    if(!settings.configured)throw Error('Configure AI in Settings. Your check-in and workout logging remain available.');
    // The model is saved on the server in Settings; the server also enforces it.
    const model=settings.model || settings.default_model;
    if(!model)throw Error('Choose a model in Settings first.');
    onStatus('AI Coach is reviewing your check-in and training context…');
    const response=await fetch('/api/ai/conversations/'+encodeURIComponent(view.id)+'/messages',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:crypto.randomUUID(),message,model,expected_sequence:expectedSequence,
        ...(retryPendingTurnId ? {retry_pending_turn_id:retryPendingTurnId} : {})})});
    if(response.status===409)return json('/api/ai/conversations/'+encodeURIComponent(view.id));
    if(!response.ok){const err=await response.json();throw Error(typeof err.detail==='string'?err.detail:'Weekly review failed.');}
    if(!response.body)throw Error('Review response interrupted. Open AI Coach to check its saved status.');
    const done=await readStream(response,{fallback:'Review failed.'});
    if(!done)throw Error('Review interrupted. Open AI Coach to check it; no automatic resend.');
    return json('/api/ai/conversations/'+encodeURIComponent(view.id));
  }
  // Resolves true once the server sends [DONE]; false if the stream ends first.
  // Throws on an error event. Reply text is passed to onDelta as it arrives.
  async function readStream(response, {onDelta = () => {}, fallback = 'AI response failed.'} = {}) {
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) return false;
      buffer += decoder.decode(chunk.value, {stream: true});
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';
      for (const line of lines) {
        if (!line.startsWith('data:')) continue;
        const value = line.slice(5).trim();
        if (value === '[DONE]') return true;
        let event;
        try { event = JSON.parse(value); } catch (error) { continue; }
        if (event.error) throw Error(event.error.message || fallback);
        const delta = event.choices?.[0]?.delta?.content || event.choices?.[0]?.text || '';
        if (delta) onDelta(delta);
      }
    }
  }
  // Keeps a streaming reply in view only while the reader is at its end, like any chat app: scroll up to
  // reread and it leaves you alone, and a "Jump to latest" button brings you back. `gap()` says how many
  // pixels of the reply are below the visible area (0 or less = the end is showing); `toEnd()` scrolls
  // down by that much; `listenOn` is whatever scrolls (the chat box, or the window for the card).
  function followReply({gap, toEnd, listenOn, host, label = 'Jump to latest ↓'}) {
    const NEAR = 48;
    const measure = () => { const g = gap(); return Number.isFinite(g) ? g : 0; };
    const jump = document.createElement('button');
    jump.type = 'button'; jump.className = 'ai-jump-latest'; jump.textContent = label; jump.hidden = true;
    let pinned = true, stopped = false;
    const sync = () => { if (stopped) return; pinned = measure() <= NEAR; jump.hidden = pinned; };
    jump.addEventListener('click', () => { pinned = true; toEnd(); jump.hidden = true; });
    if (listenOn) listenOn.addEventListener('scroll', sync, {passive: true});
    if (host) host.append(jump);
    return {
      // Call after the reply grows. Scrolls only while pinned; otherwise offers the jump button.
      update() { if (stopped) return; if (pinned) toEnd(); else jump.hidden = false; },
      isPinned: () => pinned,
      stop() {
        stopped = true; jump.hidden = true;
        if (listenOn && listenOn.removeEventListener) listenOn.removeEventListener('scroll', sync);
        if (jump.remove) jump.remove();
      },
    };
  }
  return {reviewWeek,reviewPrepared,readStream,followReply,openUrl,callUrl,endUrl:callUrl,callMessage:MESSAGES.call};
})();
