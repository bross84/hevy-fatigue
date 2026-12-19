/* Settings > Hevy backup (ADR 0003, Phase 3), run against the real script in static/trial-backup-settings.js. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../static/index.html'),'utf8');
const code=fs.readFileSync(path.join(__dirname,'../static/trial-backup-settings.js'),'utf8');
const start=code.indexOf('const HEVY_BACKUP_MODES='),end=code.indexOf('loadHevyBackup();',start);
assert.ok(start>0&&end>start,'the Hevy backup script is in its file');
assert.match(html,/<script src="\/static\/trial-backup-settings\.js\?v=1"><\/script>\n<\/body>/,'the page loads it last');
assert.match(html,/<div class="card-title">Hevy backup<\/div>/);
assert.ok(html.indexOf('settings-card-backup')<html.indexOf('settings-card-sync'),'the card sits before Hevy Sync');
function element(tag){return {tag,children:[],attrs:{},events:{},style:{},dataset:{},textContent:'',className:'',
  setAttribute(k,v){this.attrs[k]=v},addEventListener(k,f){this.events[k]=f},append(...n){this.children.push(...n)},
  replaceChildren(...n){this.children=n}};}
const els={};for(const id of ['hevyBackupModes','hevyBackupState','hevyBackupStatus','hevyBackupCounts'])els[id]=element('div');
const calls=[];let answer;
const context=vm.createContext({document:{createElement:element,getElementById:id=>els[id]},trainingUrl:p=>'/training'+p,
  fetch:async(url,options)=>{calls.push([options?.method||'GET',url,options?.body]);const a=typeof answer==='function'?answer():answer;
    return {ok:!(a.code>=400),status:a.code||200,json:async()=>a.body}}});
vm.runInContext(code.slice(start,end)+';this.api={render:renderHevyBackup,load:loadHevyBackup,set:setHevyBackupMode}',context);
const flush=()=>new Promise(r=>setImmediate(r));
const labels=()=>els.hevyBackupModes.children.map(b=>b.textContent),pressed=()=>els.hevyBackupModes.children.filter(b=>b.attrs['aria-pressed']==='true').map(b=>b.textContent);
const counts=()=>els.hevyBackupCounts.children.map(c=>[c.children[0].textContent,c.children[1]||c.children[0]]);
(async()=>{
  context.api.render({mode:'on',queued:2,needs_check:1,rejected:0,writes_enabled:true});
  assert.deepEqual(labels(),['On','Paused','Off']);assert.deepEqual(pressed(),['On']);
  assert.equal(els.hevyBackupState.textContent,'On');assert.match(els.hevyBackupState.className,/is-on/);
  assert.match(els.hevyBackupStatus.textContent,/copies go to Hevy in the background/);
  assert.deepEqual(els.hevyBackupCounts.children.map(c=>c.children[0].textContent),['2','1','0']);
  // Taps change nothing but the switch; the current mode is a no-op.
  answer={body:{mode:'paused',queued:2,needs_check:1,rejected:0,writes_enabled:true}};
  await els.hevyBackupModes.children[0].events.click();await flush();assert.equal(calls.length,0,'tapping the current mode sends nothing');
  await els.hevyBackupModes.children[1].events.click();await flush();
  assert.deepEqual(calls.at(-1),['PUT','/training/hevy-backup',JSON.stringify({mode:'paused'})]);
  assert.deepEqual(pressed(),['Paused']);assert.equal(els.hevyBackupState.textContent,'Paused');assert.doesNotMatch(els.hevyBackupState.className,/is-on/);
  assert.match(els.hevyBackupStatus.textContent,/nothing is sent or imported.*resumes/);
  answer={body:{mode:'off',queued:2,needs_check:1,rejected:3,writes_enabled:true}};
  await els.hevyBackupModes.children[2].events.click();await flush();
  assert.match(els.hevyBackupStatus.textContent,/no backup and no import.*queue is kept/);assert.deepEqual(els.hevyBackupCounts.children.map(c=>c.children[0].textContent),['2','1','3']);
  // A failed save says so and keeps the shown mode.
  answer={code:500,body:{}};await els.hevyBackupModes.children[0].events.click();await flush();
  assert.match(els.hevyBackupStatus.textContent,/Could not save Hevy backup/);assert.deepEqual(pressed(),['Off']);
  // On, but sending is switched off on the server: say the copies wait.
  context.api.render({mode:'on',queued:1,needs_check:0,rejected:0,writes_enabled:false});
  assert.match(els.hevyBackupStatus.textContent,/Sending to Hevy is switched off on this server/);
  // Load failure.
  answer={code:500,body:{}};await context.api.load();assert.equal(els.hevyBackupState.textContent,'Unavailable');
  console.log('ok');
})().catch(e=>{console.error(e);process.exit(1)});
