const fs=require('fs'),assert=require('assert')
function el(){return {children:[],append(x){this.children.push(x)},replaceChildren(){this.children=[]}}}
const dom={},$=s=>dom[s]??=el(),document={createElement:el},run={},busy=f=>f(),task={value:'test'},agentMode=()=>true,names=a=>a.join(), session={id:'a'},post=async()=>({ok:true,json:async()=>({local:true,steps:['far','near','colors']})})
let stop=0,calls=[],cancel=false
async function simulate(path,auto){
  calls.push(task.value)
  assert(auto)
  if(cancel)$('#batchProgress').children.at(-1).onclick()
  const ok=calls.length!==stop
  return {tool:'finish',ok,result:{verified:['a'],plan:['a'],sim_seconds:4-calls.length,status:'x'}}
}
const app=fs.readFileSync(__dirname+'/web/app.js','utf8')
const start=app.indexOf('const autoRun='),end=app.indexOf('run.onclick=()=>busy(runQueue)',start)
assert(start>=0&&end>start)
eval(app.slice(start,end+'run.onclick=()=>busy(runQueue)'.length))
;(async()=>{
  $('#autoRun').checked=true
  await run.onclick()
  assert.deepEqual(calls,['far','near','colors'])
  assert.match($('#batchProgress').children.at(-1).textContent,/第 3 轮/)
  calls=[];stop=2;await run.onclick();assert.equal(calls.length,2)
  calls=[];cancel=true;await run.onclick();assert.equal(calls.length,1)
  assert.equal($('#autoRun').disabled,false)
  console.log('Queue checks passed')
})().catch(e=>{console.error(e);process.exitCode=1})
