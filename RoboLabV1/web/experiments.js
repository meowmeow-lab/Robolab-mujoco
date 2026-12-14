// Session-scoped MuJoCo experiments. Only static markup uses innerHTML.
;(()=>{
const panel=document.getElementById('labExp')
panel.innerHTML=`
<style>
#labExp{color:#1d1d1f}
#labExp .pagehead{margin:0 0 12px}
#labExp #xpSamples button{background:white;border:1px solid #e3e8ef}
#labExp #xpSamples button:last-child{margin-left:auto;color:#505968}
#labExp #xpReview{padding:12px 16px;border-radius:14px;background:#e6f2ff}
#labExp h2{font-size:21px;margin:0}#labExp h3{font-size:15px;margin:8px 0}
#labExp button,#labExp select{display:inline-block;border:0;padding:8px 12px;border-radius:10px;background:#f1f4f9;font:inherit;color:#265985;margin:0;cursor:pointer}
#labExp #xpRows button{margin:4px 8px 4px 0}
#labExp button:hover{filter:brightness(.96)}#labExp button:disabled{opacity:.45;cursor:default}
#labExp button.primary{background:#007aff;color:white}#labExp select{max-width:100%;width:100%;color:#343b48}
#labExp .line{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0}
#labExp .grow{flex:1}#labExp input{display:block;width:100%;min-width:0;background:white;padding:11px;border:1px solid #ccd6e4;border-radius:11px;font:inherit;color:#1d1d1f}
#labExp .split{display:grid;grid-template-columns:minmax(0, 42fr) minmax(0,58fr);gap:20px;margin-top:14px}
#labExp .info{color:#526273;font-size:13px;white-space:pre-line}
#labExp img{width:100%;border-radius:14px}#labExp progress{width:100%;accent-color:#007aff}
#labExp .row{border-top:1px solid #e5e9ef;padding:10px 0}#labExp .row button{padding:5px 9px;font-size:12px}
#labExp .bad,#labExp #xpError{color:#ad4900}#labExp .good{color:#137246}
#labExp .analysis{background:#f4f6f9;border-radius:14px;padding:14px;margin:10px 0;white-space:pre-line;line-height:1.75}
#labExp details{margin:10px 0}
#labExp summary{cursor:pointer;color:#075cb0}
#labExp .evidence{font-size:13px;padding:8px 0;max-height:200px;overflow:auto}
#labExp .metric{border-radius:12px;padding:10px 14px;background:#f3f7fd;margin:8px 0;white-space:pre-line}
#labExp [hidden]{display:none!important}#xpRows{max-height:52vh;overflow:auto}
@media(max-width:760px){#labExp .split{grid-template-columns:1fr}#labExp .grow{flex-basis:100%}}
</style>
<div class="pagehead"><h1>实验中心</h1><span class="info">本地 MuJoCo · 当前对话</span></div>
<div id="xpSamples" class="line"></div>
<div class="line"><input id="xpText" class="grow" maxlength="450" aria-label="实验要求" placeholder="例如 对比透明料箱两种策略，各 3 次，种子 5"><button id="xpPlan">生成方案</button></div>
<div class="line" id="xpReview" hidden><span class="grow" id="xpSpec"></span><button class="primary" id="xpStart">开始实验</button></div>
<div role="alert" id="xpError"></div>
<div class="split">
<section><h3>实验历史</h3><select id="xpHistory" aria-label="切换实验"></select>
<div class="line"><button id="xpRefresh">刷新</button><button id="xpExport" disabled>导出 JSON</button></div>
<img id="xpImage" alt="MuJoCo 仿真快照" hidden><div class="info" id="xpCaption">运行时按抓取尝试更新快照。切换标签后实验继续，请保留服务窗口。</div>
</section>
<section><div class="line"><strong class="grow" id="xpState">尚无实验</strong><button id="xpStop" hidden>本轮结束后停止</button></div>
<progress id="xpProgress" value="0" max="1" hidden></progress>
<div id="xpDiagnosis" aria-live="polite"></div><div id="xpMetrics"></div><div id="xpRows"></div></section>
</div>`

const q=id=>panel.querySelector('#xp'+id)
const scenes={clutter:'杂乱料箱',transparent:'透明物体',failures:'故障注入',soft:'柔性抓取'}
const methods={baseline:'基础抓取',recovery:'失败恢复',position:'位置控制',force_limited:'限力控制',low_release:'低位释放',firm:'增强初始夹持',settle:'延长稳定等待',gentle:'降低限力系数'}
const pct=(a,b)=>b?(a*100/b).toFixed(1)+'%':'—'
const sum=(rows,fn)=>rows.reduce((n,t)=>n+Number(fn(t)),0)
const spec=s=>(s.validation?"跨种子验证 · ":"")+scenes[s.scene]+(s.scene==='soft'?' '+s.kpa+' kPa':'')+' · '+s.methods.map(m=>methods[m]).join(' / ')+' · 每种 '+s.count+' 轮 · 种子 '+s.seed+(s.count>1?'–'+(s.seed+s.count-1):'')
let current='',timer,revision=0,record,sessionId,filter=false
const guard=fn=>async(...args)=>{try{await fn(...args)}catch(e){q('Error').textContent=e.message}}
async function api(action,extra={}){
 const res=await post('/experiments',{session:sessionId,id:current,action,...extra})
 const data=await res.json()
 if(!res.ok)throw Error(data.error||'请求失败')
 return data
}
function add(parent,tag,text,cls=''){
 const el=document.createElement(tag);el.className=cls;el.textContent=text;parent.append(el);return el
}
function picture(image,caption){
 q('Image').hidden=!image
 if(image)q('Image').src='data:image/jpeg;base64,'+image
 q('Caption').textContent=caption
}
function diagnosis(r){
 const box=q('Diagnosis'),d=r.diagnosis
 box.replaceChildren()
 if(!d?.total)return
 const card=add(box,'div','','analysis')
 add(card,'strong','验收诊断 · 已测 '+d.total+' 轮，未通过 '+d.failed+' 轮')
 const list=(items,unit)=>Object.entries(items).map(([k,v])=>k+' '+v+unit).join(' · ')
 if(d.failed)add(card,'div',list(d.issues,' 轮')+'（可重叠）','bad')
 if(Object.keys(d.signals).length)add(card,'div','失败轮次中的控制器信号 · '+list(d.signals,' 次')+'。这些信号可能已恢复，不能直接认定为根因。','info')
 if(r.spec.comparison){
  add(card,'div','原方案 → 候选方案 · '+r.spec.comparison)
  if(d.validation){
   const {metric,valid,counts,rows}=d.validation
   add(card,'strong',metric+' · 有效配对 '+valid+'/'+rows.length)
   add(card,'div',['改善','持平','退步'].map(k=>k+' '+(counts[k]||0)).join(' · '))
   for(const row of rows)add(card,'div','种子 '+row.seed+' · '+(row.reason||row.outcome+' · '+row.detail),row.outcome==='退步'?'bad':'info')
   add(card,'div','仅统计完整可比的配对。样本有限，不自动更改策略。','info')
   return
  }
  add(card,'strong',d.comparison||(r.status==='运行中'?'等待两个方案都完成验收':'对照未完成，不比较'))
  add(card,'div','只比较当前种子，不自动修改默认策略。','info')
 }
}
function evidence(div,t,r){
 const d=t.diagnosis
 if(!d)return
 const section=add(div,'details','')
 add(section,'summary','查看诊断与尝试记录')
 const facts=add(section,'div','','info evidence')
 for(const line of d.facts)add(facts,'div',line)
 const zones={source:'源箱',target:'目标箱',outside:'两箱外'}
 const names={collision:'接触异常',slip:'滑落信号',success:'判定成功',empty:'空抓',released:'执行释放',drop_transit:'运输中失持'}
 for(const e of t.result.trace||[]){
  const move=e.changes.map(([id,a,b])=>'ID '+id+' '+zones[a]+' → '+zones[b]).join('，')
  const injected=e.injected.length?' · 注入 '+e.injected.join(', '):''
  add(facts,'div','#'+e.attempt+' · '+e.seconds.toFixed(2)+' s · '+(names[e.outcome]||e.outcome)+injected+' · '+(move||'区域无变化'))
 }
 if(!d.option||r.status==='运行中'||r.spec.comparison)return
 add(div,'div','建议验证 · '+d.proposal,'info')
 const start=r.spec.seed+r.spec.count
 for(const [action,label] of [['compare','同种子对照 · 运行 2 轮'],['validate','跨种子验证 · 种子 '+start+'–'+(start+4)+' · 运行 10 轮']]){
  const button=add(div,'button',label,action==='compare'?'primary':'')
  button.onclick=guard(async()=>{
   if(current!==r.id||button.disabled)return
   button.disabled=true
   try{
    const next=await api(action,{idx:t.idx})
    if(current===r.id){filter=false;q('Samples').lastChild.textContent='仅看失败';await refresh(next.id)}
   }finally{button.disabled=false}
  })
 }
}
function results(r){
 diagnosis(r)
 const s=r.spec,soft=s.scene==='soft',rows=r.trials
 q('Metrics').replaceChildren();q('Rows').replaceChildren()
 for(const m of s.methods){
  const group=rows.filter(t=>t.method===m)
  if(!group.length)continue
  const ok=group.filter(t=>t.ok)
  let line=methods[m]+' · '+(soft?'抬起':'整箱交付')+' '+ok.length+'/'+group.length+'  ('+pct(ok.length,group.length)+')'
  if(soft){
   line+='\n成功时平均压缩率 '+pct(sum(ok,t=>t.result.compression),ok.length)+' · 平均峰值力 '+(sum(group,t=>t.result.peak_force)/group.length).toFixed(1)+' N'
  }else{
   const valid=group.filter(t=>!t.result.diverged)
   const total=sum(valid,t=>t.result.start_ids.length),delivered=sum(valid,t=>t.result.delivered_ids.length)
   line+='\n按 ID 到箱 '+delivered+'/'+total+'  ('+pct(delivered,total)+') · 清空 '+sum(valid,t=>t.result.cleared)+' 箱'
   line+='\n源箱残留 '+sum(valid,t=>t.result.remaining_ids.length)+' 件 · 两箱外 '+sum(valid,t=>t.result.outside_ids.length)+' 件'
   if(s.scene==='transparent')line+='\n透明件到箱 '+sum(valid,t=>t.result.transparent_ids.filter(x=>t.result.delivered_ids.includes(x)).length)+'/'+sum(valid,t=>t.result.transparent_ids.length)
   if(valid.length<group.length)line+=' · 件数排除发散轮次'
  }
  add(q('Metrics'),'div',line,'metric')
 }
 for(const t of [...rows].reverse()){
  if(filter&&t.ok)continue
  const x=t.result,div=add(q('Rows'),'div','','row')
  add(div,'strong','#'+t.idx+' · '+methods[t.method]+' · 种子 '+t.seed+' · '+t.reason,t.ok?'good':'bad')
  let detail=x.attempts+' 次尝试 · '+x.sim_time.toFixed(2)+' 秒仿真时间'
  if(soft)detail+=' · '+x.peak_force.toFixed(1)+' N · 压缩 '+pct(x.compression,t.ok?1:0)
  else detail+='\n到箱 ID '+(x.delivered_ids.join(', ')||'无')+'\n残留 ID '+(x.remaining_ids.join(', ')||'无')+' · 两箱外 ID '+(x.outside_ids.join(', ')||'无')+'\n滑落检测 '+x.slip_detections+' 次 · 重抓后到箱 '+x.recovered_objects+' 件'
  add(div,'div',detail,'info')
  evidence(div,t,r)
  const tools=add(div,'div','','line')
  add(tools,'button','查看终帧').onclick=guard(async()=>{const id=current,f=await api('frame',{idx:t.idx});if(id===current)picture(f.image,'第 '+t.idx+' 轮 · 终帧快照')})
  const again=add(tools,'button','同参数复测')
  again.disabled=r.status==='运行中'
  again.onclick=guard(async()=>{again.disabled=true;try{await refresh((await api('repeat',{idx:t.idx})).id)}finally{again.disabled=false}})
 }
}
async function watch(v){
 const r=await api('status')
 if(v!==revision)return
 const running=r.status==='运行中',total=r.spec.methods.length*r.spec.count
 const changed=!record||record.id!==r.id||record.trials.length!==r.trials.length||record.status!==r.status
 record=r
 q('Progress').hidden=false;q('Progress').max=total;q('Progress').value=r.trials.length
 q('State').textContent=r.status+' · '+r.trials.length+' / '+total+(r.spec.parent?(r.spec.comparison?' · 对照自 #':' · 复测自 #')+r.spec.source:'')+(r.error?' · '+r.error:'')
 q('Stop').hidden=!running;q('Export').disabled=!r.trials.length
 if(changed)results(r)
 const l=r.live
 if(l?.image)picture(l.image,'MuJoCo 快照 · 第 '+l.idx+' 轮 · '+methods[l.method]+' · '+l.seconds.toFixed(2)+' 秒 · 尝试 '+l.attempts+' 次')
 else if(changed||running)picture(r.image,running?'正在初始化本轮场景…':'最近完成轮次的终帧 · '+spec(r.spec))
 if(!running && filter && !r.trials.some(t=>!t.ok))q('Rows').textContent='本批没有验收失败的已完成轮次。'
 if(running)timer=setTimeout(guard(()=>watch(v)),1250)
}
async function select(id){
 clearTimeout(timer);revision++;current=id;record=null
 q('Stop').disabled=false;q('Stop').textContent='本轮结束后停止'
 q('Diagnosis').replaceChildren();q('History').value=id;q('Metrics').replaceChildren();q('Rows').replaceChildren()
 q('Progress').hidden=true;q('Stop').hidden=true;q('Export').disabled=true
 q('State').textContent=id?'读取中…':'尚无实验'
 picture(null,'运行时按抓取尝试更新快照。切换标签后实验继续，请保留服务窗口。')
 if(id)await watch(revision)
}
async function refresh(preferred,query=""){
 const list=await api('list')
 if(query){
  const scene=/柔性|海绵|软体/.test(query)?'soft':/透明|玻璃/.test(query)?'transparent':/故障/.test(query)?'failures':/杂乱/.test(query)?'clutter':null
  const target=list.find(b=>!scene||b.spec.scene===scene)
  if(target)preferred=target.id
  else if(scene)q('Error').textContent='最近 100 批没有符合此场景的记录，以下显示全部实验。'
 }
 q('History').replaceChildren(...list.map(r=>new Option(r.created+' · '+spec(r.spec),r.id)))
 if(!list.length)q('History').append(new Option('当前对话还没有实验',''))
 await select(list.some(r=>r.id===preferred)?preferred:list[0]?.id||'')
}
async function preview(){
 const text=q('Text').value
 q('Review').hidden=true;q('Error').textContent=''
 const plan=await api('plan',{task:text})
 if(text!==q('Text').value)return
 q('Spec').textContent=spec(plan)+'。仅执行以上参数，共 '+plan.count*plan.methods.length+' 轮。'
 q('Review').hidden=false
}
for(const [label,text] of [['杂乱料箱','杂乱料箱测试 1 次'],['透明物体','透明物体抓取 1 次'],['故障注入','料箱故障注入测试 1 次'],['柔性对照','对比海绵抓取 5 kPa 各 1 次'],['仅看失败','']]){
 const b=add(q('Samples'),'button',label)
 b.onclick=guard(async()=>{if(!text){filter=!filter;b.textContent=filter?'显示全部':'仅看失败';if(record)results(record);return}
 q('Text').value=text;await preview()})
}
q('Start').onclick=guard(async()=>{
 q('Start').disabled=true;q('Error').textContent=''
 try{const r=await api('start',{task:q('Text').value});q('Review').hidden=true;await refresh(r.id)}finally{q('Start').disabled=false}
})
q('Text').oninput=()=>q('Review').hidden=true
q('Text').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)guard(preview)()}
q('Plan').onclick=guard(preview)
q('History').onchange=guard(()=>select(q('History').value))
q('Refresh').onclick=guard(()=>refresh(current))
q('Stop').onclick=guard(async()=>{await api('stop');q('Stop').disabled=true;q('Stop').textContent='已取消后续轮次'})
q('Export').onclick=()=>{
 const {image,live,sid,...data}=record
 const a=document.createElement('a');a.download='experiment-'+current+'.json'
 a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
async function open(text=''){
 showPage('labExp')
 if(!session?.id){q('Error').textContent='正在初始化会话…';return}
 if(!text&&session.id===sessionId)return
 clearTimeout(timer);revision++
 sessionId=session.id;q('Error').textContent='';q('Text').value=text;q('Review').hidden=true

 const history=/历史|查询|上次|最近|查看|失败案例|实验结果$|诊断|为什么|失败原因|分析.*失败|失败.*原因/.test(text)
 filter=/失败案例|失败原因|分析.*失败|为什么.*失败|失败.*原因/.test(text)
 q('Samples').lastChild.textContent=filter?'显示全部':'仅看失败'
 await guard(()=>refresh(null,history?text:""))()
 if(text&&!history)await guard(preview)()
}
globalThis.labExperiments={open,accept:text=>/料箱|清箱|透明|玻璃|海绵|柔性|软体|故障注入|注入故障|实验历史|历史实验|上次实验|最近实验|实验结果|失败案例|实验诊断|诊断.*实验|为什么.*失败|失败原因|分析.*失败|失败.*原因|诊断.*抓取/.test(text)}

})()
