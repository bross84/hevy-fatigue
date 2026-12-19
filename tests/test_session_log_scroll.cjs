// Workouts tab: older sessions load as the list nears its end, with no Load More button (#234).
// Mocked DOM, IntersectionObserver and fetch; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
// The Workouts tab code lives in static/workouts.js (#315); read it with the page.
const html=fs.readFileSync('static/index.html','utf8')+'\n'+fs.readFileSync('static/workouts.js','utf8');
const between=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return html.slice(a,b);};

const helpers=between('// Session Log filters (#200)','function setSessionLogFilter');
// The session text helpers run from their own file (#146); loaded with the page's names.
const sessionText=fs.readFileSync('static/session-log-text.js','utf8')+';const {backupChip:_sessionBackupChip,scoringChip:_sessionScoringChip,statusNote:_sessionStatusNote,detailMetric:_sessionDetailMetric,exerciseList:_sessionDetailExerciseList,lb:_lb,statCell:_statCell,setList:_sessionSetList,sorenessButton:_sessionSorenessButton}=SessionLogText.create({escHtml:s=>escHtml(s),fmt1:n=>_fmt1(n)});';
const scroll=between('// Older sessions load as the list nears its end (#234)','function _resetSessionLogDetail');
const render=between('function sessionRpeOptions(','\nasync function loadSessionLog');
// The loaders close static/workouts.js, which is read last.
const loaders=html.slice(html.indexOf('async function loadSessionLog()'));assert.ok(loaders.startsWith('async function loadSessionLog()'));
assert.ok(!html.includes('<button class="btn btn-secondary" onclick="loadMoreSessionLog()">Load More</button></div>` : \'\'}'),'old Load More block still present');

function setup({observer=true}={}){
  const page={html:'',innerSets:0};
  const wrap={set innerHTML(v){page.html=v;page.innerSets++;},get innerHTML(){return page.html;},
    querySelector(sel){
      if(sel==='.session-log-list'&&page.html.includes('session-log-list')) return {insertAdjacentHTML(where,x){
        if(where==='beforeend') page.html=page.html.replace(/(<\/div>\s*)(<div class="session-log-load-more"|\s*$)/,(m,a,b)=>x+a+b);
        else page.html+=x;}};
      if(sel==='.session-log-count'){const m=page.html.match(/<div class="session-log-count">(.*?)<\/div>/);
        return m?{set textContent(v){page.html=page.html.replace(m[0],`<div class="session-log-count">${v}</div>`);}}:null;}
      return null;}};
  const observers=[];
  class FakeObserver{constructor(cb){this.cb=cb;this.watching=false;observers.push(this);}
    observe(){this.watching=true;}disconnect(){this.watching=false;}}
  const fetches=[];const context=vm.createContext({fetch:null,observers,fetches});
  context.document={getElementById:id=>id==='session-log-wrap'?wrap:
    id==='session-log-end'&&page.html.includes('id="session-log-end"')?{remove(){page.html=page.html.replace(/<div class="session-log-load-more" id="session-log-end">.*?<\/div>/s,'');},
      set innerHTML(v){page.html=page.html.replace(/(id="session-log-end">).*?(<\/div>)/s,`$1${v}$2`);}}:null};
  if(observer) context.IntersectionObserver=FakeObserver;
  context.escHtml=v=>String(v);context.ensureTrainingLoadPayload=()=>Promise.resolve(null);context.loadArchivedWorkouts=()=>{};
  vm.runInContext('const SESSION_LOG_PAGE_SIZE=50;let sessionLogRows=[],sessionLogOffset=0,sessionLogHasMore=false,sessionLogFilter="all",sessionLogFatiguePayload=null;'+
    'let sessionLogObserver=null,sessionLogLoading=false,sessionLogLoadFailed=false,sessionLogGen=0;function _fmt1(v){return Number(v).toFixed(1);}'+
    sessionText+helpers+scroll+render+'\n'+loaders+';this.state=()=>({rows:sessionLogRows.length,more:sessionLogHasMore,offset:sessionLogOffset});'+
    ';this.setFilter=f=>{sessionLogFilter=f;};this.load=loadSessionLog;this.more=loadMoreSessionLog;this.draw=renderSessionLog;',context);
  const rows=(n,from)=>Array.from({length:n},(_,i)=>({hevy_workout_id:'w'+(from+i),workout_title:'S'+(from+i),workout_date:'2026-01-01',lifting_sets:5,verification_status:'verified'}));
  const reply=(list,ok=true)=>()=>Promise.resolve({ok,json:()=>Promise.resolve(ok?list:{detail:'boom'})});
  return {page,wrap,observers,fetches,context,rows,reply,
    queue(...responses){context.fetch=url=>{fetches.push(url);return responses.shift()();};},
    cards:()=>(page.html.match(/class="session-log-item"/g)||[]).length};
}

(async()=>{
  // 1. A full first page shows a "Loading more" end marker, watched for scrolling, and no Load More button.
  let t=setup();t.queue(t.reply(t.rows(50,0)),t.reply(t.rows(13,50)));
  await t.context.load();
  assert.equal(t.cards(),50);assert.match(t.page.html,/id="session-log-end"/);assert.match(t.page.html,/Loading more/);
  assert.ok(!/Load More/.test(t.page.html));assert.match(t.page.html,/\(more available\)/);
  assert.equal(t.observers.at(-1).watching,true);assert.match(t.fetches[0],/limit=50&offset=0/);
  const sets=t.page.innerSets;

  // 2. Reaching the end loads the next page once; two quick signals do not fetch twice.
  const obs=t.observers.at(-1);obs.cb([{isIntersecting:true}]);obs.cb([{isIntersecting:true}]);
  await new Promise(r=>setTimeout(r,0));await new Promise(r=>setTimeout(r,0));
  assert.equal(t.fetches.length,2);assert.match(t.fetches[1],/offset=50/);
  assert.equal(t.cards(),63);assert.match(t.page.html,/Showing 63 loaded sessions/);

  // 3. A short page ends it: marker gone, nothing watched, no more fetches. Old cards were not redrawn.
  assert.ok(!/session-log-end/.test(t.page.html));assert.equal(t.observers.at(-1).watching,false);
  assert.equal(t.page.innerSets,sets);assert.equal(t.context.state().more,false);
  await t.context.more();assert.equal(t.fetches.length,2);

  // 4. A failed load stops the loop and offers a retry button.
  t=setup();t.queue(t.reply(t.rows(50,0)),t.reply(null,false),t.reply(t.rows(5,50)));
  await t.context.load();t.observers.at(-1).cb([{isIntersecting:true}]);
  await new Promise(r=>setTimeout(r,0));await new Promise(r=>setTimeout(r,0));
  assert.match(t.page.html,/Couldn't load more\. Try again/);assert.equal(t.fetches.length,2);assert.equal(t.cards(),50);
  assert.equal(t.observers.at(-1).watching,false);
  await t.context.more();
  assert.equal(t.cards(),55);assert.ok(!/Try again/.test(t.page.html));

  // 5. Without scroll watching the Load More button stays available.
  t=setup({observer:false});t.queue(t.reply(t.rows(50,0)));
  await t.context.load();assert.match(t.page.html,/>Load More</);

  // 6. A filter that matches nothing loaded so far keeps the end marker so older pages still load.
  t=setup();t.queue(t.reply(t.rows(50,0)));await t.context.load();
  t.context.setFilter('cardio');t.context.draw();
  assert.match(t.page.html,/No sessions match/);assert.match(t.page.html,/id="session-log-end"/);assert.equal(t.observers.at(-1).watching,true);

  // 7. A page that arrives after the log was reloaded is dropped.
  t=setup();let release;t.queue(t.reply(t.rows(50,0)),()=>new Promise(r=>{release=()=>r({ok:true,json:()=>Promise.resolve(t.rows(50,50))});}),t.reply(t.rows(3,0)));
  await t.context.load();const pending=t.context.more();
  await t.context.load();release();await pending;
  assert.equal(t.context.state().rows,3);assert.equal(t.cards(),3);
  console.log('session log scroll loading: ok');
})().catch(e=>{console.error(e);process.exit(1);});
