// Workouts tab: backup chips, sync note, Delete workout and Archived workouts with Restore (ADR 0003).
// Mocked DOM and fetch; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
// The Workouts tab code lives in static/workouts.js (#315); read it with the page.
const html=fs.readFileSync('static/index.html','utf8')+'\n'+fs.readFileSync('static/workouts.js','utf8');
const between=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a+start.length);assert.ok(a>=0&&b>a,'missing '+start);return html.slice(a,b);};
for(const name of ['deleteSavedWorkout','loadArchivedWorkouts','restoreArchivedWorkout','_renderSessionDetailBody'])
  assert.equal(html.split('function '+name+'(').length-1,1,'defined once: '+name);

// The backup chip runs from static/session-log-text.js (#146); the page keeps its name.
const chip=fs.readFileSync('static/session-log-text.js','utf8')+';const _sessionBackupChip=SessionLogText.create({escHtml:s=>escHtml(s),fmt1:String}).backupChip;';
assert.match(html,/backupChip: _sessionBackupChip/);
const detail=between('function _renderSessionDetail(detail)','function _renderSessionDetailBody');
const actions=between('async function deleteSavedWorkout','async function toggleSessionDetail');
const wrap={innerHTML:''};
const card={getAttribute:()=>'key-1',querySelector:()=>({firstChild:{textContent:'Squat day'}})};
const note={style:{},textContent:''};
const btn={disabled:false,closest:()=>card,parentElement:{querySelector:()=>note},insertAdjacentHTML(_,h){wrap.after=h}};
const calls=[];let answers=[],confirmed=true,alerts=[],asked=[],reloads=0;
const context=vm.createContext({
  escHtml:s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;'),sessionDetailCache:{k:1},
  document:{getElementById:id=>id==='archived-workouts-wrap'?wrap:null},
  confirm:q=>{asked.push(q);return confirmed},alert:m=>alerts.push(m),loadSessionLog:async()=>{reloads++},
  fetch:async(url,o)=>{calls.push([o?.method||'GET',url]);const a=answers.shift();return {ok:!(a.code>=400),json:async()=>a.body}}
});
vm.runInContext(chip+detail.replace('_renderSessionDetailBody(detail)','"[body]"')+'\n}'.slice(0,0)+actions+';this.chip=_sessionBackupChip;this.render=_renderSessionDetail;this.del=deleteSavedWorkout;this.load=loadArchivedWorkouts;this.restore=restoreArchivedWorkout;',context);
const flush=()=>new Promise(r=>setImmediate(r));
(async()=>{
  // Chips: nothing once backed up; plain wording otherwise.
  assert.equal(context.chip({backup_state:'backed_up'}),'');assert.equal(context.chip({}),'');
  assert.match(context.chip({backup_state:'queued'}),/Backing up to Hevy/);
  assert.match(context.chip({backup_state:'sending'}),/Backing up to Hevy/);
  assert.match(context.chip({backup_state:'needs_check'}),/Hevy backup needs a check/);
  assert.match(context.chip({backup_state:'rejected'}),/Hevy backup needs a check/);
  assert.match(context.chip({source:'hevy_deleted',backup_state:'backed_up'}),/Not in Hevy/);
  // Details: sync note, Hevy's reason, and the delete button.
  const out=context.render({session:{hevy_workout_id:'k',sync_note:'Edited in Hevy on 2026-12-05',backup_state:'rejected',backup_error:'Invalid <id>'}});
  assert.match(out,/Edited in Hevy on 2026-12-05/);assert.match(out,/Invalid &lt;id>/);assert.match(out,/Delete workout/);assert.ok(out.includes('[body]'));
  assert.ok(!context.render({session:{}}).includes('Delete workout'));
  // Delete: asks first; declining changes nothing.
  confirmed=false;await context.del(btn);assert.equal(calls.length,0);assert.match(asked[0],/Archived workouts/);
  confirmed=true;answers=[{body:{message:"Hevy's API can't delete workouts. Open Hevy and delete it by hand."}}];
  await context.del(btn);
  assert.deepEqual(calls.at(-1),['POST','/api/workouts/key-1/delete']);assert.equal(reloads,1);assert.match(alerts[0],/by hand/);
  answers=[{code:404,body:{detail:'Workout not found.'}}];await context.del(btn);
  assert.equal(note.textContent,'Workout not found.');assert.equal(btn.disabled,false);
  // Archived section: hidden when empty, each reason worded, Restore posts then reloads the log.
  answers=[{body:[]}];await context.load();assert.equal(wrap.innerHTML,'');
  answers=[{body:[{key:'a',title:'Leg day',date:'2026-11-20',reason:'deleted_here',hevy_delete_pending:true},
                  {key:'b',title:'Upper',date:'2026-11-18',reason:'deleted_in_hevy'}]}];
  await context.load();
  assert.match(wrap.innerHTML,/Archived workouts/);assert.match(wrap.innerHTML,/Deleted here · delete it in Hevy by hand/);assert.match(wrap.innerHTML,/Deleted in Hevy/);
  assert.equal((wrap.innerHTML.match(/Restore/g)||[]).length,2);
  answers=[{body:{restored:true}}];reloads=0;await context.restore(btn);
  assert.deepEqual(calls.at(-1),['POST','/api/workouts/archived/key-1/restore']);assert.equal(reloads,1);
  console.log('Workouts archive UI: chips, sync note, confirmed delete, archived list and restore passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
