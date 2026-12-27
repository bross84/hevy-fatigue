// weekly-summary-v1 block must never show as raw JSON in the AI Coach chat bubble (Step 3.4).
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/weekly-summary.js'),'utf8');
assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(source),'This file renders nothing; it only strips text');

function load(){
  const ctx=vm.createContext({});
  vm.runInContext(source+';this.WeeklySummary=WeeklySummary;',ctx);
  return ctx.WeeklySummary;
}
const WeeklySummary=load();
const block='Intro\n```weekly-summary-v1\n{"version":"weekly-summary-v1","verdict":"keep","take":"Solid week.","watch":"","reasons":[]}\n```\nOutro';

// Stripping removes the machine block but leaves the discussion, including while it streams.
assert.deepEqual({...WeeklySummary.strip(block)},{text:'Intro\n\nOutro',found:true});
assert.equal(WeeklySummary.strip('Hold the plan as it is.').found,false);
assert.equal(WeeklySummary.strip('```plan-proposal-v1\n{}\n```').found,false);
const streaming=WeeklySummary.strip('Hello\n```weekly-summary-v1\n{"ver');
assert.equal(streaming.found,true);
assert.ok(!streaming.text.includes('{"ver'));
assert.ok(!WeeklySummary.strip(block).text.includes('"verdict"'));

// The Log page's plain-text weekly call card and the AI Coach chat bubble both hide it, not just one.
const logHtml=fs.readFileSync(path.join(__dirname,'../log.html'),'utf8');
assert.match(logHtml,/weekly-summary\.js/,'The Log page must load the stripper, not only plan-proposal/plan-change');
const planProposalSource=fs.readFileSync(path.join(__dirname,'../static/plan-proposal.js'),'utf8');
assert.match(planProposalSource,/WeeklySummary\.strip/,'PlanProposal.plain() must also hide the weekly-summary-v1 block');

const dashboardHtml=fs.readFileSync(path.join(__dirname,'../../static/index.html'),'utf8');
assert.match(dashboardHtml,/weekly-summary\.js/,'The Dashboard/AI Coach page must load the stripper');
const dashboardChat=fs.readFileSync(path.join(__dirname,'../../static/ai-chat.js'),'utf8');
assert.match(dashboardChat,/WeeklySummary\.strip\(PlanChange\.strip\(PlanProposal\.strip\(content\)\.text\)\.text\)\.text/,
  '_aiMarkdown must strip the weekly-summary-v1 block before handing the reply to marked.parse, so it never renders as raw JSON');

console.log('Weekly summary block: stripped from chat, streaming-safe, wired into the Dashboard chat renderer and the Log page plain-text card.');
