/* The Hevy backup line on the Log done screen (ADR 0003), run against the real save-recovery.js. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
function element(tag){return {tag,children:[],events:{},attrs:{},hidden:false,textContent:'',disabled:false,className:'',isConnected:true,
  append(...n){for(const c of n)c.isConnected=true;this.children.push(...n)},remove(){this.isConnected=false;done.children=done.children.filter(c=>c!==this)},
  setAttribute(k,v){this.attrs[k]=v},removeAttribute(k){delete this.attrs[k]},addEventListener(k,f){this.events[k]=f}};}
const done=element('section'),calls=[];let answers=[],confirmAnswer=true,asked=[];
const context=vm.createContext({
  document:{createElement:element,getElementById:id=>id==='done'?done:done.children.find(c=>c.id===id)||null,querySelector:()=>element('main')},
  trainingUrl:p=>'/training'+p,trainingUUID:()=>'x',localStorage:{setItem(){}},location:{},setTimeout:(fn)=>{Promise.resolve().then(fn)},
  confirm:q=>{asked.push(q);return confirmAnswer},
  fetch:async(url,options)=>{calls.push([options?.method||'GET',url]);const a=answers.shift()||{body:{}};return {ok:!(a.code>=400),status:a.code||200,json:async()=>a.body}}
});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../rackbook/static/save-recovery.js'),'utf8')+';this.ws=WorkoutSave',context);
const flush=()=>new Promise(r=>setImmediate(r));
const box=()=>done.children.find(c=>c.id==='backupStatus');
const kids=()=>box().children,text=()=>kids()[0].textContent,btn=t=>kids().find(k=>k.tag==='button'&&k.textContent===t);
(async()=>{
  // Just saved: backing up, no buttons; it updates by itself once Hevy has its copy.
  answers=[{body:{backup_state:'queued',status:'Saved · backing up to Hevy'}},{body:{backup_state:'backed_up',status:'Saved · backed up to Hevy'}}];
  context.ws.backup({client_workout_id:'w1',backup_state:'queued',status:'Saved · backing up to Hevy'},{delay:0});
  assert.equal(text(),'Saved · backing up to Hevy');assert.equal(btn('Check Hevy').hidden,true);assert.equal(btn('Send again').hidden,true);
  await flush();await flush();await flush();
  assert.equal(text(),'Saved · backed up to Hevy');assert.deepEqual(calls.map(c=>c[0]),['GET','GET']);
  assert.equal(calls.some(c=>c[0]==='POST'),false,'Showing status must never post');
  // Backup off: says so, no taps offered, no polling.
  calls.length=0;
  context.ws.backup({client_workout_id:'w2',backup_state:'off',status:'Saved · Hevy backup is off'},{delay:0});await flush();
  assert.equal(text(),'Saved · Hevy backup is off');assert.equal(calls.length,0);assert.equal(btn('Send again').hidden,true);
  // Needs a check: both taps; Check Hevy is read-only and links; Send again asks first.
  context.ws.backup({client_workout_id:'w3',backup_state:'needs_check',status:'Saved here. Hevy backup needs a check'});
  assert.equal(text(),'Saved here. Hevy backup needs a check');assert.equal(btn('Check Hevy').hidden,false);assert.equal(btn('Send again').hidden,false);
  assert.match(kids()[1].textContent,/safe/);
  answers=[{body:{backup_state:'needs_check',status:'Saved here. Hevy backup needs a check'}}];
  await btn('Check Hevy').events.click();
  assert.deepEqual(calls.at(-1),['POST','/training/workout-saves/w3/backup/check']);assert.equal(asked.length,0);
  confirmAnswer=false;await btn('Send again').events.click();
  assert.equal(calls.some(c=>c[1].endsWith('/send-again')),false,'Declining the question must not send');
  assert.match(asked[0],/Only if this workout isn't already in Hevy/);
  confirmAnswer=true;answers=[{body:{backup_state:'backed_up',status:'Saved · backed up to Hevy'}}];
  await btn('Send again').events.click();
  assert.deepEqual(calls.at(-1),['POST','/training/workout-saves/w3/backup/send-again']);
  assert.equal(text(),'Saved · backed up to Hevy');assert.equal(btn('Check Hevy').hidden,true);assert.equal(btn('Send again').hidden,true);
  // Rejected: Hevy's reason and Send again only, with no question (Hevy has no copy).
  asked=[];context.ws.backup({client_workout_id:'w4',backup_state:'rejected',backup_error:'Invalid exercise_template_id',status:'Saved here. Hevy rejected the backup'});
  assert.equal(text(),'Saved here. Hevy said: Invalid exercise_template_id');assert.equal(btn('Check Hevy').hidden,true);assert.equal(btn('Send again').hidden,false);
  answers=[{code:409,body:{detail:'Only a backup that needs a check or was rejected can be sent again.'}}];
  await btn('Send again').events.click();
  assert.equal(asked.length,0);assert.match(kids()[1].textContent,/Only a backup/);
  // Offline: a connection failure is explained and the buttons come back.
  const offline=vm.runInContext("new TypeError('offline')",context);context.fetch=async()=>{throw offline};
  await btn('Send again').events.click();
  assert.match(kids()[1].textContent,/Connection unavailable/);assert.equal(btn('Send again').disabled,false);
  console.log('Backup status UI: backing up, backed up, off, needs a check (read-only check, confirmed resend), rejected reason and offline passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
