// AI Coach: conversation space meter. Mocked DOM; no server or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('static/index.html','utf8'),css=fs.readFileSync('static/dashboard.css','utf8');
const chat=fs.readFileSync('static/ai-chat.js','utf8');
const between=(start,end)=>{const a=chat.indexOf(start),b=chat.indexOf(end,a);assert.ok(a>=0&&b>a,'missing '+start);return chat.slice(a,b);};

// Markup: hidden until a conversation reports its size, directly above the message box.
const meterAt=html.indexOf('id="ai-context-meter"'),noteAt=html.indexOf('id="ai-context-note"'),inputAt=html.indexOf('<div class="ai-chat-input-row">');
assert.ok(meterAt>0&&meterAt<noteAt&&noteAt<inputAt,'meter and note sit above the message box');
assert.match(html,/id="ai-context-meter" hidden>/);
assert.match(html,/id="ai-context-note" hidden>/);
// The flex layout must not override hidden.
assert.ok(css.includes('.ai-context-meter[hidden], .ai-context-note[hidden] { display: none; }'),'hidden wins over display: flex');
// The flex layout must not override hidden.
assert.match(css,/\.ai-context-meter\[hidden\], \.ai-context-note\[hidden\] \{ display: none; \}/);
assert.match(html,/role="progressbar" aria-label="Conversation space used"/);
assert.match(between('function renderTrainingReview','async function selectTrainingReview'),/renderAIContextMeter\(view\.context_usage\);/);

class El{constructor(){this.hidden=true;this.className='';this.textContent='';this.style={};this.attrs={};}setAttribute(k,v){this.attrs[k]=v;}}
const ids=['ai-context-meter','ai-context-note','ai-context-fill','ai-context-track','ai-context-percent'];
const els=Object.fromEntries(ids.map(id=>[id,new El()]));
const context=vm.createContext({document:{getElementById:id=>els[id]||null}});
vm.runInContext(between('// Conversation space meter:','function _setAIChatStatus'),context);
const meter=els['ai-context-meter'],note=els['ai-context-note'];
const show=usage=>context.renderAIContextMeter(usage);

show({used:174800,limit:460000,percent:38,status:'ok'});
assert.equal(meter.hidden,false);assert.equal(note.hidden,true);
assert.equal(meter.className,'ai-context-meter ok');
assert.equal(els['ai-context-fill'].style.width,'38%');
assert.equal(els['ai-context-track'].attrs['aria-valuenow'],'38');
assert.equal(els['ai-context-percent'].textContent,'38% used');

show({used:395600,limit:460000,percent:86,status:'nearly_full'});
assert.equal(meter.className,'ai-context-meter nearly_full');
assert.equal(note.hidden,false);assert.equal(note.className,'ai-context-note nearly_full');
assert.equal(note.textContent,'Nearly full. Start a new review soon for long questions.');
assert.equal(els['ai-context-percent'].textContent,'86% used');

// With the server's estimate the words say how much chat fits, not how much is reserved. Above ten it
// rounds to the nearest five so it never claims precision it does not have.
for (const [left,text] of [[40,'Room for about 40 more messages'],[23,'Room for about 25 more messages'],[10,'Room for about 10 more messages'],
  [8,'Room for about 8 more messages'],[1,'Room for about 1 more message'],[0,'Almost no room left']]) {
  show({used:92000,limit:460000,percent:20,status:'ok',room:368000,messages_left:left});
  assert.equal(els['ai-context-percent'].textContent,text);
  assert.equal(els['ai-context-fill'].style.width,'20%','the bar still shows the reserved share');
}
// Full still reads Full whatever the estimate says.
show({used:458500,limit:460000,percent:100,status:'full',room:1500,messages_left:0});
assert.equal(els['ai-context-percent'].textContent,'Full');
// A malformed estimate falls back to the percentage, never "NaN" or "undefined".
for (const bad of [null,'8',-1,NaN,Infinity]) {
  show({used:92000,limit:460000,percent:20,status:'ok',messages_left:bad});
  assert.equal(els['ai-context-percent'].textContent,'20% used');
}

// Full can arrive below 100% (no room left for a question): it always reads full.
show({used:458500,limit:460000,percent:100,status:'full'});
show({used:458100,limit:460000,percent:99,status:'full'});
assert.equal(meter.className,'ai-context-meter full');
assert.equal(els['ai-context-fill'].style.width,'100%');
assert.equal(els['ai-context-percent'].textContent,'Full');
assert.equal(note.textContent,'This conversation is full and stays saved. Tap Review my training to start a new one.');

// No size (older server, no conversation, unexpected value): hidden, never a guess.
for (const usage of [null,undefined,{},{percent:'50',status:'ok'},{percent:50,status:'unknown'}]) {
  show({used:1,limit:2,percent:50,status:'nearly_full'});
  show(usage);
  assert.equal(meter.hidden,true);assert.equal(note.hidden,true);assert.equal(note.textContent,'');
}
console.log('Context meter UI: placement, ok, nearly full, full below 100% and hidden without a size passed.');
