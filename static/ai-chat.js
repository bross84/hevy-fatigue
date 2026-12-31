// AI Coach chat: training reviews, saved conversations, context preview and meter (#315 step 2).
// Classic script loaded before the page script, so these stay page-wide functions under their old names.

function setAIContextPreview(text) {
  const el = document.getElementById('ai-chat-context-preview');
  if (!el) return;
  el.textContent = text || 'Context unavailable.';
}

function toggleAIContextPreview() {
  const el = document.getElementById('ai-chat-context-preview');
  const btn = document.getElementById('ai-chat-context-toggle');
  if (!el || !btn) return;
  const visible = el.style.display === 'block';
  el.style.display = visible ? 'none' : 'block';
  btn.textContent = visible ? 'show context' : 'hide context';
}

// referenceUrls lets a caller outside the AI Coach tab (the Dashboard's own inline coaching chat)
// pass its own conversation's reference list explicitly, instead of this always reading the AI Coach
// tab's current aiConversation global — which would check a reply against the wrong conversation's
// references, or the tab's "no review loaded" leniency, when called from elsewhere.
function _aiMarkdown(content, referenceUrls) {
  const template = document.createElement('template');
  template.innerHTML = marked.parse(WeeklySummary.strip(PlanChange.strip(PlanProposal.strip(content).text).text).text);
  const allowed = new Set(['P','BR','STRONG','EM','UL','OL','LI','H1','H2','H3','H4','BLOCKQUOTE','PRE','CODE','HR','TABLE','THEAD','TBODY','TR','TH','TD','A']);
  const hasContext = referenceUrls !== undefined || !!aiConversation;
  const references = new Set(referenceUrls !== undefined ? referenceUrls : (aiConversation?.evidence?.references || []).map(r => r.url));
  for (const el of [...template.content.querySelectorAll('*')]) {
    if (!allowed.has(el.tagName)) { el.replaceWith(document.createTextNode(el.textContent)); continue; }
    const href = el.getAttribute('href');
    for (const attr of [...el.attributes]) el.removeAttribute(attr.name);
    if (el.tagName === 'A' && href && /^https?:\/\//i.test(href) && (!hasContext || references.has(href))) {
      el.setAttribute('href', href); el.setAttribute('target', '_blank'); el.setAttribute('rel', 'noopener noreferrer');
    } else if (el.tagName === 'A' && href) { el.append(document.createTextNode(' (unverified link)')); }
  }
  return template.innerHTML;
}

async function coachingJSON(path, options) {
  const r = await fetch(path, options);
  const data = await r.json();
  if (!r.ok) throw Error(_extractApiErrorDetail(data.detail, 'Could not load training review.'));
  return data;
}

function renderTrainingReview(view) {
  aiConversation = view;
  aiChatHistory = [];
  _renderAIChatPlaceholder();
  for (const turn of view.turns) {
    _appendAIMessage('user', turn.message);
    if (turn.response) {
      _appendAIMessage('assistant', turn.response);
      if (turn.status === 'complete') {
        const host = document.getElementById('ai-chat-messages');
        const reply = {text: turn.response, conversationId: view.id, turnId: turn.id};
        const week = view.evidence && view.evidence.week_context;
        PlanProposal.mount(host, reply, week && week.kind === 'call' ? {call: {sourcePlanId: week.plan_id}} : {});
        PlanChange.mount(host, reply);
      }
    }
    if (turn.status !== 'complete') _appendAIMessage('assistant', 'Recorded response status: '+turn.status+'.'+
      (typeof turn.failure === 'string' && turn.failure.trim() ? ' Reason: '+turn.failure.trim() : '')+
      ' This message will not be automatically resent.');
  }
  if (JointCall.contextOf(view)) JointCall.mountDecision(document.getElementById('ai-chat-messages'), view);
  const e = view.evidence;
  document.getElementById('ai-evidence-date').textContent = 'Evidence captured '+new Date(e.captured_at).toLocaleString()+
    ' · '+e.coverage.sessions+' sessions · '+e.window.start+' to '+e.window.end+'. Start a new review to include newer training. AI proposals may contain errors; check the evidence and references.';
  setAIContextPreview(JSON.stringify(e, null, 2));
  renderAIContextMeter(view.context_usage);
  if (view.retry_pending_turn_id) {
    _setAIChatStatus('The earlier daily request is still pending. Retry daily interpretation to send a new request using the saved check-in.');
  } else if (view.turns.some(t=>t.status==='pending')) _setAIChatStatus('A response is pending. Reload to check it; start a new review if it remains interrupted. No automatic resend.', true);
}

async function selectTrainingReview(id) {
  if (!id || aiChatStreaming || aiReviewLoading) return;
  aiReviewLoading = true; _setAIChatStreaming(false);
  try { _setAIChatStatus(''); renderTrainingReview(await coachingJSON('/api/ai/conversations/'+encodeURIComponent(id))); }
  catch(e) { _setAIChatStatus(e.message, true); }
  finally { aiReviewLoading = false; _setAIChatStreaming(false); }
}

// Deleting a saved review (#227) hides it from this list and the coach's memory of past reviews.
function _showDeleteReviewConfirm(open) {
  const panel = document.getElementById('ai-review-delete-confirm');
  const trigger = document.getElementById('ai-review-delete');
  if (!panel || !trigger) return;
  panel.hidden = !open;
  trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function askDeleteTrainingReview() {
  const select = document.getElementById('ai-conversation-select');
  if (aiChatStreaming || aiReviewLoading || !select?.value) return;
  _showDeleteReviewConfirm(true);
  document.getElementById('ai-review-delete-cancel')?.focus();
}

function cancelDeleteTrainingReview() {
  _showDeleteReviewConfirm(false);
  document.getElementById('ai-review-delete')?.focus();
}

async function confirmDeleteTrainingReview() {
  const select = document.getElementById('ai-conversation-select');
  const id = select?.value;
  if (!id || aiChatStreaming || aiReviewLoading) return;
  const ok = document.getElementById('ai-review-delete-ok');
  if (ok) ok.disabled = true;
  try {
    await coachingJSON('/api/ai/conversations/'+encodeURIComponent(id), {method:'DELETE'});
  } catch (e) {
    _setAIChatStatus(e.message, true);
    return;
  } finally {
    if (ok) ok.disabled = false;
  }
  _showDeleteReviewConfirm(false);
  const params = new URLSearchParams(location.search);
  if (params.get('coaching_conversation') === id) {
    params.delete('coaching_conversation');
    const query = params.toString();
    history.replaceState(null, '', location.pathname + (query ? '?' + query : '') + location.hash);
  }
  aiConversation = null;
  aiChatHistory = [];
  _renderAIChatPlaceholder();
  renderAIContextMeter(null);
  document.getElementById('ai-evidence-date').textContent = 'Training context is shared with your selected AI provider when you send a message.';
  await loadCoachingConversations();
  _setAIChatStatus('Review deleted.');
  document.getElementById('ai-conversation-select')?.focus();
}

document.addEventListener('keydown', event => {
  const panel = document.getElementById('ai-review-delete-confirm');
  if (event.key === 'Escape' && panel && !panel.hidden) cancelDeleteTrainingReview();
});

async function loadCoachingConversations() {
  if (aiChatStreaming || aiReviewLoading) return;
  aiReviewLoading = true; _setAIChatStreaming(false);
  try {
    const params=new URLSearchParams(location.search);
    if(params.get('coaching_week')&&!aiWeeklyHandled){
      aiWeeklyHandled=true;
      await AICoach.reviewWeek(params.get('coaching_week'),params.get('coaching_kind') || 'end',null,
        text=>_setAIChatStatus(text),view=>{
          params.delete('coaching_week');params.delete('coaching_kind');params.set('coaching_conversation',view.id);
          history.replaceState(null,'',location.pathname+'?'+params.toString()+'#ai');
        });
    }
    if(params.get('coaching_joint')&&!aiJointHandled){
      aiJointHandled=true;
      _setAIChatStatus('Preparing your joint coaching call…');
      const view=await coachingJSON('/api/ai/joint-calls',{method:'POST'});
      params.delete('coaching_joint');params.set('coaching_conversation',view.id);
      history.replaceState(null,'',location.pathname+'?'+params.toString()+'#ai');
      // The call and its decision card stay available even when the AI reply cannot be sent.
      try { await AICoach.reviewPrepared(view,view.first_message,text=>_setAIChatStatus(text)); }
      catch(e) { jointCallError=e.message; }
    }
    const rows = await coachingJSON('/api/ai/conversations');
    const select = document.getElementById('ai-conversation-select');
    select.replaceChildren(new Option('Select a saved review', ''));
    for (const row of rows) select.add(new Option((row.label?row.label+' · ':'')+new Date(row.created_at).toLocaleString(), row.id));
    const requested=params.get('coaching_conversation');
    const id = requested || (rows.some(r=>r.id===aiConversation?.id) ? aiConversation.id : rows[0]?.id);
    if(requested&&!rows.some(r=>r.id===requested))select.add(new Option('Saved coaching review',requested));
    if (id) { select.value = id; _setAIChatStatus(''); renderTrainingReview(await coachingJSON('/api/ai/conversations/'+encodeURIComponent(id))); }
    if (jointCallError) { _setAIChatStatus(jointCallError, true); jointCallError = null; }
  } catch(e) { _setAIChatStatus(e.message, true); }
  finally { aiReviewLoading = false; _setAIChatStreaming(false); }
}

async function startTrainingReview() {
  if (aiChatStreaming || aiReviewLoading || !aiChatConfigured) return;
  await sendAIMessage('Review my training in at most 200 words: Overall — how the week went; Trends — brief e1RM, volume and stress bullets; Next week — should I keep or change the plan, and why? Distinguish weekly observations from longer-term trends and flag missing evidence briefly. No exercise-by-exercise inventory, alternatives or follow-up questions; I will ask if I need more detail.', true);
}

function _appendAIMessage(role, content, streaming = false) {
  const container = document.getElementById('ai-chat-messages');
  if (!container) return null;
  const placeholder = container.querySelector('.ai-chat-placeholder');
  if (placeholder) placeholder.remove();

  const bubbleContent = role === 'user'
    ? _aiEscapeHtml(content)
    : (streaming ? _aiEscapeHtml(content || '') : _aiMarkdown(content));

  const wrapper = document.createElement('div');
  wrapper.className = `ai-chat-msg ${role}`;
  wrapper.innerHTML = `
    <div class="ai-chat-msg-label">${role === 'user' ? 'You' : 'Assistant'}</div>
    <div class="ai-chat-bubble${streaming ? ' streaming' : ''}">${bubbleContent}</div>
  `;
  container.appendChild(wrapper);
  container.scrollTop = container.scrollHeight;
  return wrapper.querySelector('.ai-chat-bubble');
}

// Conversation space meter: the server measures the whole request a send would make.
const AI_CONTEXT_NOTES = {
  nearly_full: 'Nearly full. Start a new review soon for long questions.',
  full: 'This conversation is full and stays saved. Tap Review my training to start a new one.',
};
// What the bar's percentage mostly measures is what every message carries (coach instructions, the training
// report, planning state), so the words say how much chat still fits. Older servers send no estimate.
function aiContextRoomText(usage) {
  const n = usage.messages_left;
  if (typeof n !== 'number' || !isFinite(n) || n < 0) return null;
  if (n === 0) return 'Almost no room left';
  const shown = n <= 10 ? n : Math.round(n / 5) * 5;
  return 'Room for about ' + shown + ' more ' + (shown === 1 ? 'message' : 'messages');
}
function renderAIContextMeter(usage) {
  const meter = document.getElementById('ai-context-meter'), note = document.getElementById('ai-context-note');
  if (!meter || !note) return;
  const valid = usage && typeof usage.percent === 'number' && ['ok', 'nearly_full', 'full'].includes(usage.status);
  meter.hidden = !valid; note.hidden = !valid || usage.status === 'ok';
  if (!valid) { note.textContent = ''; return; }
  const percent = usage.status === 'full' ? 100 : Math.max(0, Math.min(100, Math.round(usage.percent)));
  meter.className = 'ai-context-meter ' + usage.status;
  note.className = 'ai-context-note ' + usage.status;
  document.getElementById('ai-context-fill').style.width = percent + '%';
  document.getElementById('ai-context-track').setAttribute('aria-valuenow', String(percent));
  document.getElementById('ai-context-percent').textContent = usage.status === 'full' ? 'Full' : (aiContextRoomText(usage) || percent + '% used');
  note.textContent = AI_CONTEXT_NOTES[usage.status] || '';
}

function _setAIChatStatus(msg, isError = false) {
  const el = document.getElementById('ai-chat-status');
  if (!el) return;
  el.textContent = msg || '';
  el.className = 'ai-chat-status' + (isError ? ' error' : '');
}

function _renderAIChatPlaceholder() {
  const container = document.getElementById('ai-chat-messages');
  if (!container) return;
  container.innerHTML = '<div class="ai-chat-placeholder">Ask anything about today\'s readiness, fatigue profile, and session choices.</div>';
}

async function loadAIContext() {
  try {
    const r = await fetch('/api/diagnostics/snapshot');
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Could not load readiness context.'));
    aiReadinessContext = _buildAIContextPreviewFromSnapshot(d);
    setAIContextPreview(aiReadinessContext);
    await loadCoachingConversations();
  } catch (e) {
    aiReadinessContext = null;
    setAIContextPreview('Could not load readiness context.');
    _setAIChatStatus(e.message || 'Could not load readiness context.', true);
  }
}

function _setAIChatStreaming(active) {
  aiChatStreaming = !!active;
  const input = document.getElementById('ai-chat-input');
  const sendBtn = document.getElementById('ai-chat-send');
  const clearBtn = document.getElementById('ai-chat-clear');
  if (input) input.disabled = aiChatStreaming;
  if (sendBtn) sendBtn.disabled = !aiChatConfigured || aiChatStreaming || aiReviewLoading || !!aiConversation?.turns.some(t=>t.status==='pending');
  const retryBtn = document.getElementById('ai-daily-retry');
  if (retryBtn) {
    retryBtn.hidden = !canRetryDailyInterpretation(aiConversation);
    retryBtn.disabled = !aiChatConfigured || aiChatStreaming || aiReviewLoading;
  }
  const reviewBtn = document.getElementById('ai-training-review');
  if (reviewBtn) reviewBtn.disabled = !aiChatConfigured || aiChatStreaming || aiReviewLoading;
  if (clearBtn) clearBtn.disabled = aiChatStreaming;
  for (const id of ['ai-conversation-select','ai-review-reload']) { const el=document.getElementById(id); if(el) el.disabled=aiChatStreaming || aiReviewLoading; }
  const deleteBtn = document.getElementById('ai-review-delete');
  if (deleteBtn) deleteBtn.disabled = aiChatStreaming || aiReviewLoading || !document.getElementById('ai-conversation-select')?.value;
  if (aiChatStreaming || aiReviewLoading) _showDeleteReviewConfirm(false);
}

function canRetryDailyInterpretation(view) {
  return !!view?.retry_pending_turn_id ||
    (!!view?.evidence?.daily_context && !!view.turns.length &&
      view.turns.every(turn => ['failed', 'interrupted'].includes(turn.status)));
}

function retryDailyInterpretation() {
  if (!canRetryDailyInterpretation(aiConversation)) return;
  return sendAIMessage(aiConversation.turns[0].message, false, aiConversation.retry_pending_turn_id);
}

async function sendAIMessage(reviewMessage = null, newReview = false, retryPendingTurnId = null) {
  const input = document.getElementById('ai-chat-input');
  if (!input || aiChatStreaming || aiReviewLoading || !aiChatConfigured) return;
  const message = reviewMessage || input.value.trim();
  const model = _getAIModelValue();
  if (!message) return;
  if (!model) {
    _setAIChatStatus('Choose a model in Settings first.', true);
    return;
  }

  if (!reviewMessage) { input.value = ''; input.style.height = 'auto'; }
  _setAIChatStreaming(true);
  _setAIChatStatus('Thinking...');

  let bubbleEl = null;
  let assistantText = '';
  let follow = null;
  const chatBox = document.getElementById('ai-chat-messages');

  try {
    if (newReview || !aiConversation) {
      const view = await coachingJSON('/api/ai/conversations', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:crypto.randomUUID()})});
      renderTrainingReview(view);
      const select = document.getElementById('ai-conversation-select');
      select.add(new Option(new Date(view.created_at).toLocaleString(), view.id)); select.value = view.id;
    }
    _appendAIMessage('user', message);
    bubbleEl = _appendAIMessage('assistant', '', true);
    // Follow the reply only while you are at its end; scrolling up to reread is left alone.
    if (chatBox) follow = AICoach.followReply({
      gap: () => chatBox.scrollHeight - chatBox.scrollTop - chatBox.clientHeight,
      toEnd: () => { chatBox.scrollTop = chatBox.scrollHeight; },
      listenOn: chatBox, host: chatBox,
    });
    const r = await fetch('/api/ai/conversations/'+encodeURIComponent(aiConversation.id)+'/messages', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({id:crypto.randomUUID(), message, model, expected_sequence:aiConversation.turns.length,
        ...(retryPendingTurnId ? {retry_pending_turn_id:retryPendingTurnId} : {})}),
    });

    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(_extractApiErrorDetail(err.detail, 'Chat request failed.'));
    }
    if (!r.body) throw new Error('No response stream returned by server.');

    const doneReceived = await AICoach.readStream(r, {
      fallback: 'AI response failed.',
      onDelta: delta => {
        assistantText += delta;
        if (bubbleEl) bubbleEl.innerHTML = _aiMarkdown(assistantText);
        if (follow) follow.update();
      },
    });
    if (!doneReceived) throw Error('Response interrupted. Reload the saved review before continuing.');

    if (!assistantText.trim()) {
      assistantText = 'No response content returned.';
    }
    if (bubbleEl) {
      bubbleEl.classList.remove('streaming');
      bubbleEl.innerHTML = _aiMarkdown(assistantText);
    }

    const recorded = await coachingJSON('/api/ai/conversations/'+encodeURIComponent(aiConversation.id));
    // The thread is rebuilt from the saved turns; put the reader back where they were (or at the end).
    const keepAt = follow && !follow.isPinned() && chatBox ? chatBox.scrollTop : null;
    if (follow) { follow.stop(); follow = null; }
    renderTrainingReview(recorded);
    if (chatBox) chatBox.scrollTop = keepAt === null ? chatBox.scrollHeight : keepAt;
    if (recorded.turns.at(-1)?.status !== 'complete') throw Error('The response did not complete. Its recorded status is shown above.');
    _setAIChatStatus('');
  } catch (e) {
    if (bubbleEl) {
      bubbleEl.classList.remove('streaming');
      bubbleEl.innerHTML = `<span style="color:var(--danger)">Error: ${_aiEscapeHtml(e.message || 'Unknown error')}</span>`;
    }
    // The server saved the failed turn, so read the turns again or the next send is refused.
    if (aiConversation) {
      try {
        const saved = await coachingJSON('/api/ai/conversations/'+encodeURIComponent(aiConversation.id));
        if (aiConversation && saved.id === aiConversation.id) {
          aiConversation.turns = saved.turns;
          aiConversation.retry_pending_turn_id = saved.retry_pending_turn_id;
        }
      } catch (readError) { /* keep what was already read */ }
    }
    if (!reviewMessage) {
      input.value = message;
      input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 180) + 'px';
    }
    _setAIChatStatus((e.message || 'Chat request failed.')+(reviewMessage ? '' : ' Your message is back in the box.')+' Nothing was automatically retried.', true);
  } finally {
    if (follow) follow.stop();
    _setAIChatStreaming(false);
    if (input) input.focus();
  }
}

function _initAIChatHandlers() {
  if (aiChatHandlersBound) return;
  const input = document.getElementById('ai-chat-input');
  if (!input) return;
  aiChatHandlersBound = true;

  input.addEventListener('input', () => {
    input.style.height = 'auto';
    const newHeight = Math.min(input.scrollHeight, 180);
    input.style.height = `${newHeight}px`;
    input.style.overflowY = input.scrollHeight > 180 ? 'auto' : 'hidden';
  });

  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!document.getElementById('ai-chat-send')?.disabled) sendAIMessage();
    }
  });

  _renderAIChatPlaceholder();
  _setAIChatConfiguredState(false);
}
