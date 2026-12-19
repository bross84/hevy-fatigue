// Settings: model trial switch and history, Hevy backup mode (#315 step 2). Loaded at the end of the page.
/* Performance model trial on/off and history (moved from the retired training settings page). The setting is stored by
   the training app, so where the switch lives changes nothing about recording, timing or saved trial records. */
const trialSettingRefs = Object.fromEntries(['trialEnabled','trialSettingState','trialSettingStatus','trialHistory'].map(id=>[id,document.getElementById(id)]));
let trialSettingEnabled=false, trialSettingLoaded=false;
async function trialSettingsApi(url,options={}) {
  const response=await fetch(trainingUrl(url),options);
  if(!response.ok)throw Error('Request failed ('+response.status+').');
  return response.json();
}
function renderTrialSetting() {
  const button=trialSettingRefs.trialEnabled, state=trialSettingRefs.trialSettingState;
  button.textContent=trialSettingEnabled?'Turn off trial':'Enable model trial';
  button.className=trialSettingEnabled?'btn btn-secondary':'btn btn-primary';
  button.setAttribute('aria-pressed',String(trialSettingEnabled));
  button.disabled=!trialSettingLoaded;
  state.textContent=trialSettingEnabled?'On':'Off · optional';
  state.className=trialSettingEnabled?'trial-state is-on':'trial-state';
  trialSettingRefs.trialSettingStatus.textContent=trialSettingEnabled?'Trial controls appear in your workouts. Results stay hidden until saving.':'Enable to show trial controls in your workouts.';
}
async function loadTrialSetting() {
  try {
    const data=await trialSettingsApi('/fatigue-trial/settings');
    trialSettingEnabled=data.enabled;trialSettingLoaded=true;renderTrialSetting();
  } catch(err) { trialSettingRefs.trialSettingState.textContent='Unavailable';trialSettingRefs.trialSettingStatus.textContent='Could not load the trial setting. Reload to retry. '+err.message; }
}
async function toggleTrialSetting() {
  if(trialSettingRefs.trialEnabled.disabled||!trialSettingLoaded)return;
  trialSettingRefs.trialEnabled.disabled=true;
  trialSettingRefs.trialSettingStatus.textContent='Saving trial setting…';
  try {
    const data=await trialSettingsApi('/fatigue-trial/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:!trialSettingEnabled})});
    trialSettingEnabled=data.enabled;renderTrialSetting();
  } catch(err) { renderTrialSetting();trialSettingRefs.trialSettingStatus.textContent='Could not save the trial setting: '+err.message; }
}
async function loadTrialHistory() {
  const details=trialSettingRefs.trialHistory,box=details.querySelector('div');
  const line=text=>{const p=document.createElement('p');p.textContent=text;box.append(p);};
  try {
    const data=await trialSettingsApi('/fatigue-trial/dashboard');box.replaceChildren();
    const completed=data.entries.filter(r=>r.status==='completed');
    for(const r of completed.slice(-10).reverse())line(r.workout_start.slice(0,10)+' · '+r.title+' · Expected: '+r.prediction.replaceAll('_',' ')+'; observed: '+r.observed.replaceAll('_',' '));
    if(!completed.length)line('No saved trial workouts yet.');
    const pending=data.entries.filter(r=>r.status==='recorded').length;
    if(pending)line(pending+' snapshots have no saved workout (open or discarded drafts). They do not count toward comparisons.');
    for(const c of data.cohorts)line(c.title+' · '+c.eligible_predictions+'/12 eligible predictions · '+(c.review_at?'Review '+c.review_at.slice(0,10):'Awaiting first saved trial workout')+' · '+c.status);
  } catch(err) { box.replaceChildren();line('History unavailable. Open the trial results or reload to retry.'); }
  details.hidden=false;
}
trialSettingRefs.trialEnabled.addEventListener('click',toggleTrialSetting);
loadTrialSetting();

/* Hevy backup switch (ADR 0003, Phase 3). Stored by the training app; the dashboard's Hevy import honours it too. */
const HEVY_BACKUP_MODES=[['on','On','On: copies go to Hevy in the background, and Hevy changes are imported.'],
  ['paused','Paused','Paused: nothing is sent or imported. The queue is kept and resumes when you switch back to On.'],
  ['off','Off','Off: no backup and no import. The queue is kept so turning it On again resumes it.']];
let hevyBackupMode=null;
function renderHevyBackup(data) {
  hevyBackupMode=data.mode;
  const box=document.getElementById('hevyBackupModes');
  box.replaceChildren(...HEVY_BACKUP_MODES.map(([mode,label])=>{
    const b=document.createElement('button');
    b.type='button';b.textContent=label;b.dataset.mode=mode;
    b.className=mode===data.mode?'btn btn-primary':'btn btn-secondary';
    b.style.flex='1';b.setAttribute('aria-pressed',String(mode===data.mode));
    b.addEventListener('click',()=>setHevyBackupMode(mode));
    return b;
  }));
  const state=document.getElementById('hevyBackupState');
  state.textContent=data.mode==='on'?'On':data.mode==='paused'?'Paused':'Off';
  state.className=data.mode==='on'?'trial-state is-on':'trial-state';
  const note=HEVY_BACKUP_MODES.find(m=>m[0]===data.mode)[2];
  document.getElementById('hevyBackupStatus').textContent=data.mode==='on'&&!data.writes_enabled?note+' Sending to Hevy is switched off on this server, so copies wait in the queue.':note;
  document.getElementById('hevyBackupCounts').replaceChildren(...[['queued','Waiting to send'],['needs_check','Needs a check'],['rejected','Rejected']].map(([key,label])=>{
    const cell=document.createElement('div');
    cell.style.cssText='flex:1;background:var(--surface2,rgba(127,127,127,.12));border-radius:8px;padding:8px 10px;font-size:12px;color:var(--muted);';
    const n=document.createElement('b');
    n.textContent=String(data[key]);n.style.cssText='display:block;font-size:20px;font-weight:600;color:var(--text,inherit);';
    cell.append(n,label);return cell;
  }));
}
async function loadHevyBackup() {
  try {
    const response=await fetch(trainingUrl('/hevy-backup'));
    if(!response.ok)throw Error('Request failed ('+response.status+').');
    renderHevyBackup(await response.json());
  } catch(err) {
    document.getElementById('hevyBackupState').textContent='Unavailable';
    document.getElementById('hevyBackupStatus').textContent='Could not load Hevy backup. Reload to retry. '+err.message;
  }
}
async function setHevyBackupMode(mode) {
  if(mode===hevyBackupMode)return;
  const status=document.getElementById('hevyBackupStatus');
  status.textContent='Saving…';
  try {
    const response=await fetch(trainingUrl('/hevy-backup'),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode})});
    if(!response.ok)throw Error('Request failed ('+response.status+').');
    renderHevyBackup(await response.json());
  } catch(err) {
    status.textContent='Could not save Hevy backup: '+err.message;
  }
}
loadHevyBackup();
loadTrialHistory();
