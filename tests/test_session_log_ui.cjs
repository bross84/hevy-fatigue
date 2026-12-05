// Workouts tab: Session Log without session-type labels or the Verification Queue (#200).
// Mocked DOM and fetch; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('static/index.html','utf8');
const between=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return html.slice(a,b);};

// The queue and the label picker are gone everywhere.
for(const gone of ['Session Verification Queue','loadSessionVerificationQueue','verifySessionFromCard','sv-modality',
  '_modalityOption','_toggleSessionSrpe','Imported Modality','Confidence ${','session-badge','modality=${'])
  assert.ok(!html.includes(gone),'still present: '+gone);

const fns=between('// Session Log filters (#200)','function setSessionLogFilter');
const render=between('function renderSessionLog()','\nfunction ');
const save=between('async function saveSessionLogEdit','function _sessionDetailMetric');
const context=vm.createContext({});
vm.runInContext('let sessionLogFilter="all";function _fmt1(v){return Number(v).toFixed(1);}let sessionLogFatiguePayload=null;'+fns+
  ';this.setFilter=f=>{sessionLogFilter=f;};',context);

const lift={lifting_sets:18,unscored_sets:3,scored_by:'sets',srpe:null};
const fullyRated={lifting_sets:12,unscored_sets:0,scored_by:'sets',srpe:7};
const run={lifting_sets:0,unscored_sets:0,scored_by:'not_counted',srpe:null};
const circuit={lifting_sets:0,unscored_sets:0,scored_by:'srpe_minutes',srpe:8};
const old={lifting_sets:5,unscored_sets:5,scored_by:'before_change',srpe:null,verification_status:'verified'};
const all=[lift,fullyRated,run,circuit,old];

// Filters: All / Lifting / Cardio and classes / No session RPE.
assert.match(render,/\['all', 'All'\],\s*\['lifting', 'Lifting'\],\s*\['cardio', 'Cardio and classes'\],\s*\['no-srpe', 'No session RPE'\],\s*\]/);
const pick=f=>{context.setFilter(f);return all.filter(s=>context._sessionFilterMatches(s));};
assert.equal(pick('all').length,5);
assert.deepEqual(pick('lifting').map(s=>s.lifting_sets),[18,12,5]);
assert.equal(pick('cardio').length,2);
assert.equal(pick('no-srpe').length,1);assert.equal(pick('no-srpe')[0],run);

// Chips: not-scored sets, and a run waiting for its session RPE; nothing for a fully rated or older day.
assert.match(context._sessionScoringChip(lift),/3 of 18 sets not scored: no RPE/);
assert.match(context._sessionScoringChip(run),/Not counted yet: add a session RPE under Edit/);
assert.equal(context._sessionScoringChip(fullyRated),'');
assert.equal(context._sessionScoringChip(old),'');
assert.equal(context._sessionStatusNote(circuit),'Counted as session RPE × minutes.');
assert.equal(context._sessionStatusNote(lift),'');

// Edit: Duration and Session RPE only; RPE optional for lifting, needed to count a run.
assert.match(render,/<label>Duration \(min\)<\/label>/);
assert.match(render,/<label>Session RPE \(0-10\)<\/label>/);
assert.match(render,/'optional' : 'needed to count it'/);
assert.match(render,/data-pending="\$\{session\.verification_status === 'pending' \? '1' : '0'\}"/);

// Saving sends minutes, the session RPE only when entered, and confirms a pending session.
class Field{constructor(v){this.value=v;}}
function card(duration,srpe,pending){
  const status={style:{},textContent:''};
  const parts={'.sv-duration':new Field(duration),'.sv-srpe':new Field(srpe),'.session-edit-status':status};
  return {status,el:{getAttribute:k=>k==='data-session-id'?'abc':(pending?'1':'0'),querySelector:q=>parts[q]||null}};
}
const sent=[];
const saveCtx=vm.createContext({JSON,Number,Math,encodeURIComponent,
  fetch:async(url,o)=>{sent.push({url,body:JSON.parse(o.body)});return {ok:true,json:async()=>({})};},
  loadSessionLog:async()=>{}});
vm.runInContext(save,saveCtx);
(async()=>{
  const btn=c=>({closest:()=>c.el,disabled:false});
  let c=card('40','',false);await saveCtx.saveSessionLogEdit(btn(c));
  assert.deepEqual(sent.pop().body,{duration_minutes:40,verify:false});
  c=card('35','6.5',true);await saveCtx.saveSessionLogEdit(btn(c));
  const last=sent.pop();assert.equal(last.url,'/api/workout-sessions/abc/verify');
  assert.deepEqual(last.body,{duration_minutes:35,verify:true,srpe:6.5});
  c=card('35','11',false);await saveCtx.saveSessionLogEdit(btn(c));
  assert.equal(sent.length,0);assert.match(c.status.textContent,/between 0 and 10/);
  c=card('',  '6',false);await saveCtx.saveSessionLogEdit(btn(c));
  assert.equal(sent.length,0);assert.match(c.status.textContent,/valid duration/);
  assert.ok(!save.includes('modality'),'save sends no label');
  console.log('session log UI: ok');
})().catch(e=>{console.error(e);process.exit(1);});
