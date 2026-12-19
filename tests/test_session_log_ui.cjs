// Workouts tab: Session Log without session-type labels or the Verification Queue (#200).
// Mocked DOM and fetch; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
// The Workouts tab code lives in static/workouts.js (#315); read it with the page.
const html=fs.readFileSync('static/index.html','utf8')+'\n'+fs.readFileSync('static/workouts.js','utf8');
const between=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return html.slice(a,b);};
// The session text helpers run from their own file (#146); load it as the page does, with its names.
const sessionText=fs.readFileSync('static/session-log-text.js','utf8');
const sessionHook='const {backupChip:_sessionBackupChip,scoringChip:_sessionScoringChip,statusNote:_sessionStatusNote,detailMetric:_sessionDetailMetric,exerciseList:_sessionDetailExerciseList,lb:_lb,statCell:_statCell,setList:_sessionSetList,sorenessButton:_sessionSorenessButton}=SessionLogText.create({escHtml:s=>escHtml(s),fmt1:n=>_fmt1(n)});';

// The queue and the label picker are gone everywhere.
for(const gone of ['Session Verification Queue','loadSessionVerificationQueue','verifySessionFromCard','sv-modality',
  '_modalityOption','_toggleSessionSrpe','Imported Modality','Confidence ${','session-badge','modality=${'])
  assert.ok(!html.includes(gone),'still present: '+gone);

const fns=between('// Session Log filters (#200)','function setSessionLogFilter');
const render=between('function renderSessionLog(','\nasync function loadSessionLog()');
const save=between('async function saveSessionLogEdit','async function _sorenessRequest');
const context=vm.createContext({});
vm.runInContext(sessionText+';let sessionLogFilter="all";function _fmt1(v){return Number(v).toFixed(1);}function escHtml(s){return String(s);}let sessionLogFatiguePayload=null;'+sessionHook+fns+
  ';this.setFilter=f=>{sessionLogFilter=f;};this._sessionScoringChip=_sessionScoringChip;this._sessionStatusNote=_sessionStatusNote;',context);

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
assert.match(render,/sessionRpeOptions\(session.srpe/);
vm.runInContext(between('function sessionRpeOptions(', 'function renderSessionLog('),context);
const options=context.sessionRpeOptions(null,true);
assert.match(options,/>optional</);
assert.match(context.sessionRpeOptions(null,false),/>needed to count it</);
assert.match(context.sessionRpeOptions(6.5,true),/value="6.5" selected>Saved 6.5</);
const logger=fs.readFileSync('rackbook/log.html','utf8');
const choices=JSON.parse(logger.match(/const SESSION_RPES = (.*);/)[1]);
assert.deepEqual(choices,[[4,'Easy'],[6,'Normal'],[8,'Moderate'],[9,'Hard']]);
for(const [value,label] of choices)
  assert.ok(context.sessionRpeOptions(value,true).includes(`value="${value}" selected>${label}</option>`));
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

// #198: Show Details absorbs the old Recent page. Sets in the order done; this app's own record when it has one.
assert.ok(!html.includes('/training/recent'),'no link to the retired Recent page');
assert.ok(!fs.readFileSync('rackbook/static/app-menu.js','utf8').includes('/training/recent'),'Recent left the shared menu');
assert.match(fs.readFileSync('rackbook/log.html','utf8'),/<a [^>]*href="\/#workouts">See it in Workouts<\/a>/);
assert.ok(!fs.existsSync('rackbook/recent.html'),'Recent page retired');
assert.match(between('async function toggleSessionDetail','\nfunction '),/trainingUrl\('\/workout-record\/'\)/);
const detailCtx=vm.createContext({});
vm.runInContext('function escHtml(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}'+
  'function _fmt1(n){return (Math.round(Number(n)*10)/10).toFixed(1);}'+
  sessionText+';'+sessionHook+'this._sessionSetList=_sessionSetList;this._sessionSorenessButton=_sessionSorenessButton;',detailCtx);
const hostDetail={exercises:[{exercise_title:'Squat (Barbell)',exercise_id:'sq',notes:'Belt on top set',top_e1rm:361.2,total_volume:2260,total_reps:8,
                               stress:{rated_sets:1,central:3.5,peripheral:4.25,total:7.75}},
                             {exercise_title:'Bench Press (Barbell)',exercise_id:'bp',notes:null,top_e1rm:null,total_volume:925,total_reps:5,
                               stress:{rated_sets:0,central:null,peripheral:null,total:null}}],
  sets:[{exercise_title:'Squat (Barbell)',weight_lbs:314.99,reps:3,rpe:8},{exercise_title:'Squat (Barbell)',weight_lbs:275,reps:5,rpe:null},
        {exercise_title:'Bench Press (Barbell)',weight_lbs:185,reps:5,rpe:null,rir:2}]};
// Logged only in Hevy: imported working sets, numbered in order, notes kept.
let out=detailCtx._sessionSetList({...hostDetail,record:{recorded:false,soreness_editable:false,exercises:[]}});
assert.ok(out.indexOf('1. Squat')<out.indexOf('2. Bench'),'order done');
assert.match(out,/Belt on top set/);assert.match(out,/<span>315 × 3<\/span><span class="set-rpe">8<\/span>/);
assert.match(out,/<span>275 × 5<\/span><span class="set-rpe"><span class="unrated">—<\/span>/);
assert.match(out,/<span>185 × 5<\/span><span class="set-rpe">8<\/span>/,'RIR 2 reads as RPE 8');
assert.match(out,/E1RM<\/div><div class="stat-value">361.2/,'exercise stats strip');
assert.match(out,/VOL\.<\/div><div class="stat-value">2,260/);assert.match(out,/NL<\/div><div class="stat-value">8</);
assert.match(out,/TS<\/div><div class="stat-value">7.75/);assert.match(out,/PS<\/div><div class="stat-value">4.25/);assert.match(out,/CS<\/div><div class="stat-value">3.50/);
assert.match(out,/TS<\/div><div class="stat-value">—/,'an exercise with no rated sets shows a dash for stress');
assert.ok(!out.includes('warmup'),'no warm-ups without the app record');
assert.equal(detailCtx._sessionSorenessButton({record:{soreness_editable:false}}),'');
assert.equal(detailCtx._sessionSorenessButton({}),'');
// Saved in this app: warm-ups, planned vs exact RPE (including below what Hevy keeps), notes matched by exercise.
const record={recorded:true,soreness_editable:true,exercises:[
  {exercise_template_id:'sq',title:'Squat (Barbell)',sets:[{set_type:'warmup',weight_kg:60,reps:5,rpe:null,target_rpe:null},
    {set_type:'normal',weight_kg:142.88,reps:3,rpe:8,target_rpe:8},{set_type:'normal',weight_kg:124.74,reps:5,rpe:5.5,target_rpe:7}]},
  {exercise_template_id:'bp',title:'Bench Press (Barbell)',sets:[{set_type:'normal',weight_kg:83.91,reps:5,rpe:null,target_rpe:7}]}]};
out=detailCtx._sessionSetList({...hostDetail,record});
assert.ok(out.indexOf('1. Squat')<out.indexOf('2. Bench'));
assert.match(out,/<span class="set-no warmup">W<\/span><span>132.3 × 5<\/span>/);
assert.match(out,/<span class="set-no">1<\/span><span>315 × 3<\/span><span class="set-rpe">8<\/span>/);
assert.match(out,/<span class="set-no">2<\/span><span>275 × 5<\/span><span class="set-rpe">5.5<\/span>/,'low exact RPEs show');
assert.match(out,/<span>185 × 5<\/span><span class="set-rpe"><span class="unrated">—<\/span>/);
assert.ok(!out.includes('Rx RPE'),'targets are left off');
assert.match(out,/Belt on top set/);
assert.match(detailCtx._sessionSorenessButton({record}),/Edit soreness/);
console.log('session log details: ok');
const recovery=fs.readFileSync('rackbook/static/save-recovery.js','utf8');
assert.match(recovery,/recent\.href = '\/#workouts'/,'save recovery points to Workouts');
assert.ok(!recovery.includes("trainingUrl('/recent')"));
