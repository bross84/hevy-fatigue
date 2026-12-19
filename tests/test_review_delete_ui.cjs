// Coach tab: deleting a saved review (#227). Mocked DOM and fetch; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('static/index.html','utf8'),css=fs.readFileSync('static/dashboard.css','utf8');
const chat=fs.readFileSync('static/ai-chat.js','utf8');
const between=(start,end,text=html)=>{const a=text.indexOf(start),b=text.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return text.slice(a,b);};

// Markup: one trash button beside the picker, a confirm step that starts hidden.
const bar=between('<div class="ai-chat-bar">','</div>');
assert.ok(bar.indexOf('id="ai-conversation-select"')<bar.indexOf('id="ai-review-delete"'),'trash sits after the picker');
assert.ok(bar.indexOf('id="ai-review-delete"')<bar.indexOf('id="ai-training-review"'),'trash sits before Review my training');
assert.match(bar,/id="ai-review-delete"[^>]*aria-label="Delete this review"/);
assert.match(bar,/id="ai-review-delete"[^>]*aria-controls="ai-review-delete-confirm"/);
assert.match(html,/id="ai-review-delete-confirm"[^>]*hidden>/);
assert.match(html,/Delete this review\?/);
assert.match(html,/id="ai-review-delete-cancel"[^>]*>Keep it</);
assert.match(html,/id="ai-review-delete-ok"[^>]*>Delete review</);
assert.match(css,/#tab-ai \.ai-review-delete-actions \.btn \{ min-height: 44px; \}/,'phone-sized confirm buttons');
// Phones: the picker takes its own row so the date stays readable; wider screens keep one row.
const phone=between('/* Phones: the saved-review picker gets its own row','#tab-ai .ai-review-delete {',css);
assert.match(phone,/@media \(max-width: 640px\)/);
assert.match(phone,/#tab-ai \.ai-chat-bar \{ flex-wrap: wrap; \}/);
assert.match(phone,/#tab-ai \.ai-chat-bar select \{ flex: 1 0 100%; \}/);
assert.match(phone,/#tab-ai \.ai-chat-bar #ai-training-review \{ flex: 1 1 auto; \}/);
const streaming=between('function _setAIChatStreaming','function canRetryDailyInterpretation',chat);
assert.match(streaming,/deleteBtn\.disabled = aiChatStreaming \|\| aiReviewLoading \|\| !document\.getElementById\('ai-conversation-select'\)\?\.value/);

// Behaviour.
class El{constructor(id){this.id=id;this.hidden=false;this.disabled=false;this.value='';this.textContent='';this.attrs={};this.focused=0;}
  setAttribute(k,v){this.attrs[k]=v;} focus(){this.focused++;focusedId=this.id;}}
let focusedId=null;
const ids=['ai-conversation-select','ai-review-delete','ai-review-delete-confirm','ai-review-delete-cancel','ai-review-delete-ok','ai-evidence-date'];
const els=Object.fromEntries(ids.map(id=>[id,new El(id)]));
els['ai-review-delete-confirm'].hidden=true;
const calls=[],statuses=[],keydown=[];let reply={ok:true,status:200,data:{id:'r1',hidden_at:'2026-12-04T00:00:00+00:00'}};
let loads=0,placeholders=0,replaced=null;const meters=[];
const context=vm.createContext({URLSearchParams,
  location:{search:'?coaching_conversation=r1&x=1',pathname:'/',hash:'#ai'},
  history:{replaceState:(a,b,url)=>{replaced=url;}},
  document:{getElementById:id=>els[id]||null,addEventListener:(name,fn)=>{if(name==='keydown')keydown.push(fn);}},
  fetch:async(url,options)=>{calls.push({url,method:options?.method||'GET'});return {ok:reply.ok,status:reply.status,json:async()=>reply.data};},
  _extractApiErrorDetail:(detail,fallback)=>detail||fallback,
  _setAIChatStatus:(msg,isError)=>statuses.push([msg,!!isError]),
  _renderAIChatPlaceholder:()=>{placeholders++;},
  renderAIContextMeter:usage=>meters.push(usage),
  loadCoachingConversations:async()=>{loads++;els['ai-conversation-select'].value='r2';},
});
vm.runInContext('let aiChatStreaming=false,aiReviewLoading=false,aiConversation={id:"r1"},aiChatHistory=[1];'+
  between('async function coachingJSON','function renderTrainingReview',chat)+
  between('// Deleting a saved review (#227)','async function loadCoachingConversations',chat)+
  ';this.state=()=>({aiConversation,aiChatHistory});this.setBusy=v=>{aiChatStreaming=v;};',context);
const sel=els['ai-conversation-select'],panel=els['ai-review-delete-confirm'],trigger=els['ai-review-delete'];

(async()=>{
  // Nothing selected: no confirm.
  context.askDeleteTrainingReview();
  assert.equal(panel.hidden,true);
  sel.value='r1';
  // Busy (coach replying): no confirm.
  context.setBusy(true);context.askDeleteTrainingReview();assert.equal(panel.hidden,true);context.setBusy(false);

  // Open, then Keep it: nothing sent, focus returns to the trash button.
  context.askDeleteTrainingReview();
  assert.equal(panel.hidden,false);assert.equal(trigger.attrs['aria-expanded'],'true');assert.equal(focusedId,'ai-review-delete-cancel');
  context.cancelDeleteTrainingReview();
  assert.equal(panel.hidden,true);assert.equal(trigger.attrs['aria-expanded'],'false');assert.equal(focusedId,'ai-review-delete');
  assert.equal(calls.length,0,'Keep it sends nothing');

  // Escape also closes it.
  context.askDeleteTrainingReview();
  keydown.forEach(fn=>fn({key:'Escape'}));
  assert.equal(panel.hidden,true);assert.equal(calls.length,0);

  // A refused delete (reply still being written) keeps the review and shows why.
  reply={ok:false,status:409,data:{detail:'The coach is still replying in this review. Try again when it finishes.'}};
  context.askDeleteTrainingReview();
  await context.confirmDeleteTrainingReview();
  assert.deepEqual(calls.at(-1),{url:'/api/ai/conversations/r1',method:'DELETE'});
  assert.deepEqual(statuses.at(-1),['The coach is still replying in this review. Try again when it finishes.',true]);
  assert.equal(panel.hidden,false,'confirm stays open after a refusal');
  assert.equal(loads,0);assert.equal(els['ai-review-delete-ok'].disabled,false);

  // Confirmed delete: one DELETE, chat cleared, list reloaded to the next review, link cleaned.
  reply={ok:true,status:200,data:{id:'r1',hidden_at:'2026-12-04T00:00:00+00:00'}};
  calls.length=0;
  await context.confirmDeleteTrainingReview();
  assert.deepEqual(calls,[{url:'/api/ai/conversations/r1',method:'DELETE'}]);
  assert.equal(panel.hidden,true);
  assert.equal(context.state().aiConversation,null);assert.equal(context.state().aiChatHistory.length,0);
  assert.equal(placeholders,1);assert.equal(loads,1);assert.equal(sel.value,'r2');
  assert.deepEqual(meters,[null],'the conversation space meter is cleared with the deleted review');
  assert.equal(replaced,'/?x=1#ai','deleted review is removed from the link');
  assert.deepEqual(statuses.at(-1),['Review deleted.',false]);
  assert.equal(focusedId,'ai-conversation-select');
  assert.match(els['ai-evidence-date'].textContent,/Training context is shared/);
  console.log('Review delete UI: picker placement, hidden confirm, Keep it and Escape send nothing, busy and empty guards, refusal kept, confirmed delete clears, reloads and cleans the link passed.');
})().catch(error=>{console.error(error);process.exit(1);});
