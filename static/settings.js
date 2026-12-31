// Dashboard Settings screen: setup banner, Hevy key, AI provider, coach equipment (#315 step 2).
// Classic script loaded before the page script, so these stay page-wide functions under their old names.

async function checkSetupBanner() {
  try {
    const r = await fetch('/api/settings');
    const d = await r.json();
    const banner = document.getElementById('setup-banner');
    banner.style.display = d.api_key_set ? 'none' : 'flex';
  } catch { /* silently ignore — non-critical */ }
}

async function loadSettingsTab() {
  try {
    const r = await fetch('/api/settings');
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Could not load API key settings.');
    const el = document.getElementById('api-key-current');
    if (d.api_key_set) {
      el.textContent = `Current key: ${d.api_key_preview}`;
    } else {
      el.textContent = d.api_key_error || 'No API key saved yet.';
    }
    // Clear result box whenever the tab refreshes
    _setKeyResult('', null);
  } catch (e) {
    document.getElementById('api-key-current').textContent = 'Could not load settings.';
  }
}

// Body weight in bodyweight exercises (#392, #396): the switch and each choice save as soon as they change.
async function loadBodyweightLifts() {
  const box = document.getElementById('bodyweight-lifts');
  let error = '';
  try {
    const r = await fetch('/api/settings/bodyweight-lifts');
    if (!r.ok) throw new Error();
    box.checked = (await r.json()).enabled;
    box.disabled = false;
  } catch (e) {
    box.disabled = true;
    error = 'Could not load this setting.';
  }
  try {
    const r = await fetch('/api/settings/bodyweight-lifts/exercises');
    if (!r.ok) throw new Error();
    bodyweightExercises = (await r.json()).exercises;
  } catch (e) {
    bodyweightExercises = null;
    error = error || 'Could not load the exercises.';
  }
  bodyweightShowAll = false;
  renderBodyweightChosen();
  renderBodyweightMatches();
  _setSectionResult('bodyweight-lifts-result', error, false);
}

const BODYWEIGHT_MATCH_LIMIT = 8;
let bodyweightExercises = null;       // [{id, title, on, logged}] once loaded
const bodyweightAdded = new Set();    // IDs added while this page has been open
let bodyweightShowAll = false;

function _byTitle(a, b) {
  return a.title.toLowerCase().localeCompare(b.title.toLowerCase());
}

// Exercises not chosen whose title has every typed word: those starting with the text, then logged ones.
function _bodyweightMatches(text) {
  const typed = text.trim().toLowerCase();
  const words = typed.split(/\s+/);
  const starts = item => item.title.toLowerCase().startsWith(typed);
  return (bodyweightExercises || [])
    .filter(item => !item.on && words.every(word => item.title.toLowerCase().includes(word)))
    .sort((a, b) => starts(b) - starts(a) || b.logged - a.logged || _byTitle(a, b))
    .slice(0, BODYWEIGHT_MATCH_LIMIT);
}

function renderBodyweightMatches() {
  const box = document.getElementById('bodyweight-matches');
  const text = document.getElementById('bodyweight-search').value;
  if (!text.trim() || !bodyweightExercises) { box.innerHTML = ''; return; }
  box.innerHTML = _bodyweightMatches(text).map(item =>
    `<button type="button" class="bw-match" data-id="${escHtml(item.id)}" data-add="1">${escHtml(item.title)}</button>`
  ).join('') || '<div class="bw-none">No other bodyweight exercise matches.</div>';
}

function renderBodyweightChosen() {
  const chosen = (bodyweightExercises || []).filter(item => item.on).sort(_byTitle);
  const shown = chosen.filter(item => bodyweightShowAll || item.logged || bodyweightAdded.has(item.id));
  const hidden = chosen.length - shown.length;
  document.getElementById('bodyweight-chosen').innerHTML = shown.map(item =>
    `<button type="button" class="bw-chip" data-id="${escHtml(item.id)}" aria-label="Remove ${escHtml(item.title)}">${escHtml(item.title)} <span aria-hidden="true">×</span></button>`
  ).join('') + (hidden ? `<button type="button" class="bw-chip bw-more" data-more="1">+${hidden} not logged yet</button>` : '');
}

async function chooseBodyweight(button, id, on) {
  const search = document.getElementById('bodyweight-search');
  button.disabled = true;
  _setSectionResult('bodyweight-lifts-result', '', null);
  try {
    const r = await fetch(`/api/settings/bodyweight-lifts/exercises/${encodeURIComponent(id)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on }),
    });
    if (!r.ok) throw new Error();
    const saved = await r.json();
    const item = bodyweightExercises.find(entry => entry.id === id);
    if (item) Object.assign(item, saved);
    if (on) { bodyweightAdded.add(id); search.value = ''; }
    // Workout details already on screen are out of date; the Session Log reloads when next opened.
    sessionDetailCache = {};
    workoutsLoaded = false;
    renderBodyweightChosen();
    renderBodyweightMatches();
    if (on) search.focus();
  } catch (e) {
    button.disabled = false;
    _setSectionResult('bodyweight-lifts-result', 'Could not save this exercise.', false);
  }
}

function bodyweightClick(event) {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.more) { bodyweightShowAll = true; renderBodyweightChosen(); return; }
  return chooseBodyweight(button, button.dataset.id, button.dataset.add === '1');
}

function bodyweightSearchKey(event) {
  if (event.key === 'Escape') {
    event.preventDefault();
    document.getElementById('bodyweight-search').value = '';
    renderBodyweightMatches();
  } else if (event.key === 'Enter') {
    event.preventDefault();
    const first = document.getElementById('bodyweight-matches').querySelector('button');
    if (first && !first.disabled) return chooseBodyweight(first, first.dataset.id, true);
  }
}

async function saveBodyweightLifts(box) {
  const enabled = box.checked;
  box.disabled = true;
  _setSectionResult('bodyweight-lifts-result', '', null);
  try {
    const r = await fetch('/api/settings/bodyweight-lifts', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
    });
    if (!r.ok) throw new Error();
    // Workout details already on screen are out of date; the Session Log reloads when next opened.
    sessionDetailCache = {};
    workoutsLoaded = false;
  } catch (e) {
    box.checked = !enabled;
    _setSectionResult('bodyweight-lifts-result', 'Could not save this setting.', false);
  }
  box.disabled = false;
}
// end: body weight in lifts

function toggleKeyVisibility() {
  const inp = document.getElementById('api-key-input');
  inp.type = inp.type === 'password' ? 'text' : 'password';
}

function _setKeyResult(msg, ok) {
  const el = document.getElementById('api-key-result');
  if (!msg) { el.style.display = 'none'; return; }
  el.textContent = msg;
  el.className = 'settings-result ' + (ok ? 'ok' : 'error');
  el.style.display = 'block';
}

function _setSectionResult(id, msg, ok) {
  const el = document.getElementById(id);
  if (!msg) { el.style.display = 'none'; return; }
  el.textContent = msg;
  el.className = 'settings-result ' + (ok ? 'ok' : 'error');
  el.style.display = 'block';
}

function _extractApiErrorDetail(detail, fallback) {
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const chunks = detail.map(item => {
      if (!item || typeof item !== 'object') return '';
      const loc = Array.isArray(item.loc) ? item.loc.join('.') : '';
      const msg = item.msg || '';
      return loc && msg ? `${loc}: ${msg}` : (msg || loc);
    }).filter(Boolean);
    if (chunks.length) return chunks.join('; ');
  }
  return fallback;
}

let aiProviders = [];

function _getAIModelValue() {
  return (aiSelectedModel || '').trim();
}

// The AI Coach tab only reports the model; it is chosen and saved in Settings.
function _renderAIModelNote(settings) {
  const el = document.getElementById('ai-model-note');
  if (!el) return;
  const label = (aiProviders.find(p => p.id === settings?.provider) || {}).label || 'your provider';
  const link = document.createElement('a');
  link.href = '#settings';
  link.textContent = 'Settings';
  link.addEventListener('click', e => { e.preventDefault(); activateTab('settings'); });
  el.replaceChildren(
    document.createTextNode(aiSelectedModel ? `Model: ${aiSelectedModel} via ${label}. Change it in ` : 'No model chosen yet. Choose one in '),
    link,
    document.createTextNode('.'));
}

function toggleAIOptions() {
  const panel = document.getElementById('ai-chat-options');
  const toggle = document.getElementById('ai-chat-options-toggle');
  if (!panel || !toggle) return;
  panel.hidden = !panel.hidden;
  toggle.setAttribute('aria-expanded', String(!panel.hidden));
}

function showAIModelPrice() {
  const el = document.getElementById('ai-model-price');
  const input = document.getElementById('ai-model-input');
  const provider = document.getElementById('ai-provider-select');
  if (!el || !input) return;
  const choice = AI_MODEL_OPTIONS.find(([id]) => id === input.value.trim());
  el.textContent = choice && provider?.value === 'openrouter'
    ? `Listed input $${choice[2]} / output $${choice[3]} per 1M tokens, checked Nov 5, 2026. History and reasoning affect total cost; provider rates can vary.`
    : 'Check this model\u2019s current pricing with your provider.';
}

// A model ID from one provider means nothing to another, so picking a provider clears the model.
function aiProviderPicked() {
  const input = document.getElementById('ai-model-input');
  if (input) input.value = '';
  aiProviderChanged();
}

function aiProviderChanged() {
  const select = document.getElementById('ai-provider-select');
  const address = document.getElementById('ai-address-field');
  if (address && select) address.hidden = select.value !== 'other';
  // The suggestions are OpenRouter's model names, so only OpenRouter offers them.
  const input = document.getElementById('ai-model-input');
  if (input && select) {
    if (select.value === 'openrouter') input.setAttribute('list', 'ai-model-suggestions');
    else input.removeAttribute('list');
  }
  showAIModelPrice();
}

function _fillAISettingsForm(d) {
  aiProviders = d.providers || aiProviders;
  const select = document.getElementById('ai-provider-select');
  if (select) {
    select.replaceChildren(...aiProviders.map(p => new Option(p.label, p.id)));
    select.value = d.provider;
  }
  const setValue = (id, value) => { const el = document.getElementById(id); if (el) el.value = value; };
  setValue('ai-base-url-input', d.base_url || '');
  setValue('ai-model-input', d.model || '');
  const key = document.getElementById('ai-api-key-input');
  if (key) {
    key.value = '';
    key.placeholder = d.configured
      ? `Saved, ends in ${String(d.api_key_preview || '').replace(/^\u00b7+/, '')}. Leave blank to keep it.`
      : 'Paste the key for this provider...';
  }
  const remove = document.getElementById('btn-remove-ai-key');
  if (remove) remove.hidden = !d.configured;
  const list = document.getElementById('ai-model-suggestions');
  if (list) list.replaceChildren(...AI_MODEL_OPTIONS.map(([id, label]) => new Option(label, id)));
  aiSelectedModel = d.model || '';
  _renderAIModelNote(d);
  aiProviderChanged();
}

function _setAIChatConfiguredState(configured) {
  aiChatConfigured = !!configured;
  const notice = document.getElementById('ai-chat-unconfigured');
  const sendBtn = document.getElementById('ai-chat-send');
  if (notice) notice.style.display = aiChatConfigured ? 'none' : 'block';
  if (sendBtn) sendBtn.disabled = !aiChatConfigured || aiChatStreaming || aiReviewLoading || !!aiConversation?.turns.some(t=>t.status==='pending');
  const reviewBtn = document.getElementById('ai-training-review');
  if (reviewBtn) reviewBtn.disabled = !aiChatConfigured || aiChatStreaming || aiReviewLoading;
}

async function loadAISettings() {
  _setSectionResult('ai-settings-result', '', null);
  try {
    const r = await fetch('/api/settings/ai');
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Could not load AI settings.'));
    _fillAISettingsForm(d);
    _setAIChatConfiguredState(!!d.configured && !!d.model);
    return !!d.configured;
  } catch (e) {
    _setSectionResult('ai-settings-result', `\u2717 ${e.message || 'Could not load AI settings.'}`, false);
    _setAIChatConfiguredState(false);
    return false;
  }
}

let coachEquipmentLoaded = false;

function _coachEquipmentSummary(state) {
  const el = document.getElementById('ai-equipment-summary');
  if (!el) return;
  const n = (state.items || []).length;
  el.textContent = !state.configured ? 'Available equipment: not set'
    : `Available equipment: ${n} item${n === 1 ? '' : 's'}${state.notes ? ' + notes' : ''}`;
}

function _renderCoachEquipment(state) {
  const grid = document.getElementById('ai-equipment-grid');
  if (!grid) return;
  const chosen = new Set(state.items || []);
  grid.innerHTML = (state.catalog || []).map(item =>
    `<label><input type="checkbox" value="${escHtml(item.id)}" ${chosen.has(item.id) ? 'checked' : ''}> ${escHtml(item.label)}</label>`
  ).join('');
  document.getElementById('ai-equipment-notes').value = state.notes || '';
  _coachEquipmentSummary(state);
}

// Until the athlete saves a program setup (Microcycles page, #316), the AI Coach tab points to it.
async function loadProgramSetupPointer() {
  const box = document.getElementById('ai-program-setup');
  if (!box) return;
  document.getElementById('ai-program-setup-link').href = trainingUrl('/microcycles') + '#program-setup';
  try {
    const r = await fetch(trainingUrl('/api/program-setup'));
    if (!r.ok) return;
    const d = await r.json();
    box.hidden = !!d.setup;
  } catch (e) { /* leave the pointer as it was */ }
}

async function loadCoachEquipment() {
  const status = document.getElementById('ai-equipment-status');
  if (!status) return;
  try {
    const r = await fetch('/api/ai/equipment');
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Could not load equipment.'));
    _renderCoachEquipment(d);
    coachEquipmentLoaded = true;
    status.textContent = '';
  } catch (e) {
    status.textContent = e.message || 'Could not load equipment.';
  }
}

async function saveCoachEquipment() {
  if (!coachEquipmentLoaded) return;
  const btn = document.getElementById('ai-equipment-save');
  const status = document.getElementById('ai-equipment-status');
  const items = [...document.querySelectorAll('#ai-equipment-grid input:checked')].map(i => i.value);
  const notes = document.getElementById('ai-equipment-notes').value;
  btn.disabled = true;
  status.textContent = 'Saving…';
  try {
    const r = await fetch('/api/ai/equipment', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items, notes }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Save failed.'));
    _renderCoachEquipment(d);
    status.textContent = d.configured ? 'Saved. New reviews use this list.' : 'Cleared. The coach will ask instead of assuming.';
  } catch (e) {
    status.textContent = e.message || 'Save failed.';
  } finally {
    btn.disabled = false;
  }
}

async function _putAISettings() {
  const body = {
    provider: document.getElementById('ai-provider-select').value,
    base_url: document.getElementById('ai-base-url-input').value,
    model: document.getElementById('ai-model-input').value,
  };
  const key = document.getElementById('ai-api-key-input').value.trim();
  if (key) body.api_key = key;
  const r = await fetch('/api/settings/ai', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Save failed.'));
  _fillAISettingsForm(d);
  _setAIChatConfiguredState(!!d.configured && !!d.model);
  return d;
}

async function saveAISettings() {
  const buttons = ['btn-save-ai', 'btn-test-ai'].map(id => document.getElementById(id));
  buttons.forEach(b => { if (b) b.disabled = true; });
  try {
    await _putAISettings();
    _setSectionResult('ai-settings-result', '\u2713 AI settings saved.', true);
  } catch (e) {
    _setSectionResult('ai-settings-result', `\u2717 ${e.message || 'Save failed.'}`, false);
  } finally {
    buttons.forEach(b => { if (b) b.disabled = false; });
  }
}

async function testAISettings() {
  const buttons = ['btn-save-ai', 'btn-test-ai'].map(id => document.getElementById(id));
  buttons.forEach(b => { if (b) b.disabled = true; });
  _setSectionResult('ai-settings-result', 'Saving and testing\u2026', true);
  try {
    await _putAISettings();
    const r = await fetch('/api/settings/ai/test', { method: 'POST' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Test failed.'));
    _setSectionResult('ai-settings-result', `${d.ok ? '\u2713' : '\u2717'} Saved. ${d.detail}`, !!d.ok);
  } catch (e) {
    _setSectionResult('ai-settings-result', `\u2717 ${e.message || 'Test failed.'}`, false);
  } finally {
    buttons.forEach(b => { if (b) b.disabled = false; });
  }
}

async function removeAIKey() {
  if (!confirm('Remove the saved AI key? The AI Coach stops working until you save a new one.')) return;
  try {
    const r = await fetch('/api/settings/ai/key', { method: 'DELETE' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(_extractApiErrorDetail(d.detail, 'Could not remove the key.'));
    _fillAISettingsForm(d);
    _setAIChatConfiguredState(false);
    _setSectionResult('ai-settings-result', '\u2713 Key removed.', true);
  } catch (e) {
    _setSectionResult('ai-settings-result', `\u2717 ${e.message || 'Could not remove the key.'}`, false);
  }
}

async function saveApiKey() {
  const key = document.getElementById('api-key-input').value.trim();
  if (!key) { _setKeyResult('Please paste your API key first.', false); return; }

  const btn = document.getElementById('btn-save-key');
  btn.disabled = true;
  btn.textContent = 'Saving…';

  try {
    const r = await fetch('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hevy_api_key: key }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Save failed.');

    document.getElementById('api-key-current').textContent = `Current key: ${d.api_key_preview}`;
    document.getElementById('api-key-input').value = '';
    document.getElementById('api-key-input').type  = 'password';
    _setKeyResult('✓ API key saved. Click "Test Connection" to verify it works.', true);
    checkSetupBanner();   // hide the dashboard banner if it was showing
  } catch (e) {
    _setKeyResult('✗ ' + e.message, false);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Save Key';
  }
}

async function testApiKey() {
  const btn = document.getElementById('btn-test-key');
  btn.disabled = true;
  btn.textContent = 'Testing…';

  try {
    const r = await fetch('/api/settings/test');
    const d = await r.json();
    if (d.ok) {
      _setKeyResult('✓ Connected to Hevy API successfully.', true);
    } else {
      _setKeyResult('✗ Connection failed — check that your API key is correct.', false);
    }
  } catch (e) {
    _setKeyResult('✗ Network error: ' + e.message, false);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Test Connection';
  }
}
