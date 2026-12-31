// AI Coach: a failed send keeps the typed text and counts the turn the server saved. Mocked DOM; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const chat=fs.readFileSync('static/ai-chat.js','utf8');
const between=(start,end)=>{const a=chat.indexOf(start),b=chat.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return chat.slice(a,b);};

const element=()=>({value:'',style:{},scrollHeight:40,innerHTML:'',classList:{remove(){}},focus(){}});
const input=element(),statuses=[],posts=[];
let saved={id:'c1',turns:[{status:'complete'}],retry_pending_turn_id:null},readFails=false;
const context=vm.createContext({
  document:{getElementById:id=>id==='ai-chat-input'?input:null},
  crypto:{randomUUID:()=>'turn-uuid'},
  fetch:async(url,options)=>{
    posts.push(JSON.parse(options.body));
    saved={id:'c1',turns:[...saved.turns,{status:'failed'}],retry_pending_turn_id:null};
    return {ok:false,status:502,json:async()=>({detail:'Out of credits.'})};
  },
  coachingJSON:async()=>{if(readFails)throw Error('offline');return JSON.parse(JSON.stringify(saved));},
  _setAIChatStreaming(){},_setAIChatStatus:(text,isError)=>statuses.push([text,!!isError]),
  _getAIModelValue:()=>'gpt-test',_appendAIMessage:()=>element(),_extractApiErrorDetail:detail=>detail,_aiEscapeHtml:s=>s,
});
vm.runInContext('var aiConversation={id:"c1",turns:[{status:"complete"}]},aiChatStreaming=false,aiReviewLoading=false,aiChatConfigured=true;'
  +between('async function sendAIMessage','function _initAIChatHandlers'),context);

(async()=>{
  input.value='Is Friday still on?';
  await context.sendAIMessage();
  assert.equal(input.value,'Is Friday still on?','the typed text goes back in the box');
  assert.deepEqual(statuses.at(-1),['Out of credits. Your message is back in the box. Nothing was automatically retried.',true]);
  await context.sendAIMessage();
  assert.equal(posts[1].expected_sequence,2,'the next send counts the saved failed turn');

  // A message the app sent itself was never in the box, so it is not put there.
  input.value='';
  await context.sendAIMessage('Review my training');
  assert.equal(input.value,'');
  assert.deepEqual(statuses.at(-1),['Out of credits. Nothing was automatically retried.',true]);

  // The reread failing changes nothing else.
  readFails=true;input.value='Again';
  await context.sendAIMessage();
  assert.equal(input.value,'Again');
  console.log('AI Coach failed send: text restored, saved turn counted, app-sent messages left out passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
