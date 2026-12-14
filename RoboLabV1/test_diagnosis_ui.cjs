// Offline DOM test for the experiment tab. No HTTP service or renderer required.
const assert=require('node:assert/strict'),fs=require('node:fs')
const nodes={}
function el(){
 return {children:[],append(x){this.children.push(x);this.lastChild=x},replaceChildren(...xs){this.children=xs},
 querySelector(key){return nodes[key]??=el()}}
}
const document={createElement:el,getElementById:el},session={id:'test'},showPage=()=>{}
function Option(label,id){return {label,id}}
const spec={scene:'clutter',methods:['recovery'],count:1,seed:0}
const trial={idx:1,seed:0,ok:false,reason:'误报空箱',method:'recovery',
 diagnosis:{facts:['存在残留'],option:'settle',proposal:'延长等待'},
 result:{trace:[{attempt:1,seconds:2,outcome:'empty',changes:[],injected:[]}],attempts:1,
 sim_time:4,remaining_ids:[1],outside_ids:[],start_ids:[1],delivered_ids:[],recovered_objects:0,slip_detections:0}}
const requests=[]
const post=async(url,body)=>{
 requests.push(body)
 const data={list:[{id:'x',spec}],compare:{id:'x'},validate:{id:'x'},status:{id:'x',status:'完成',spec,trials:[trial],
 diagnosis:{total:1,failed:1,issues:{误报空箱:1},signals:{空抓:1}}}}
 if(body.action==='status'&&requests.some(b=>b.action==='validate')){
  data.status.spec={...spec,comparison:'延长等待',validation:true,methods:['recovery','settle'],count:5}
  data.status.diagnosis.validation={metric:'到箱件数',valid:1,counts:{退步:1},
    rows:[{seed:1,outcome:'退步',detail:'减少 1 件'},{seed:2,reason:'配对未完成'}]}
 }
 assert(body.action in data)
 return {ok:true,json:async()=>data[body.action]}
}
eval(fs.readFileSync(__dirname+'/web/experiments.js','utf8'))
;(async()=>{
 const prompt='分析上次实验失败的原因'
 assert(labExperiments.accept(prompt))
 await labExperiments.open(prompt)
 assert.equal(nodes['#xpError'].textContent,'')
 assert.match(nodes['#xpDiagnosis'].children[0].children[0].textContent,/未通过 1 轮/)
 const btn=nodes['#xpRows'].children[0].children.find(b=>b.textContent.includes('同种子对照'))
 assert(!requests.some(b=>b.action==='compare'))
 await btn.onclick()
 assert.deepEqual(requests.find(b=>b.action==='compare'),{action:'compare',id:'x',session:'test',idx:1})
 const validate=nodes['#xpRows'].children[0].children.find(b=>b.textContent.includes('跨种子验证'))
 assert.match(validate.textContent,/1–5.*10 轮/)
 assert(!requests.some(b=>b.action==='validate'))
 await validate.onclick()
 assert.deepEqual(requests.find(b=>b.action==='validate'),{action:'validate',id:'x',session:'test',idx:1})
 const report=nodes['#xpDiagnosis'].children[0].children.map(n=>n.textContent).join(' ')
 assert.match(report,/退步 1.*种子 1 · 退步.*种子 2 · 配对未完成/)
 console.log('Diagnosis UI passed')
})().catch(e=>{console.error(e);process.exitCode=1})
