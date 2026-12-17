const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)]
const task=$('#taskInput'), run=$('#runBtn'), track=$('#scrubberTrack'), picture=$('.viewport-img')
const colors={red:'红',yellow:'黄',blue:'蓝',green:'绿'}
const names=a=>a.map(c=>colors[c]).join(' → ')
const phases={DETECT:'定位',APPROACH:'接近',DESCEND:'下降',GRASP:'夹取',LIFT:'抬升',MOVE:'转移',PLACE:'放置',RELEASE:'松开',RETREAT:'撤回'}
const labels={start:'任务开始',observe:'观察',rank:'排序',submit:'确认计划',dispatch:'开始抓取',rescan:'重新观察',pick_place:'抓取放置',verify:'验收',fault:'模拟异常',finish:'任务结束'}
let rows=[],index=0,timer,filter=false,live=false
const badge=$('.replay-badge span')
const initial='避开红色，从近到远取两个方块堆叠'
const planner=$('#planner'), config=$('#credentials'), approval=$('#approval')
const agentMode=()=>planner.value==='ark'||planner.value==='native'
let session=null, draft='', countdown=null
const runLabel=()=>agentMode()?'发送指令':'运行仿真'
const post=(url,data)=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
function element(tag,text,cls){
  const el=document.createElement(tag)
  if(text!==undefined)el.textContent=text
  if(cls)el.className=cls
  return el
}
function switchPane(id){
  all('.side-tabs button').forEach(b=>{
    const active=b.dataset.pane===id
    b.setAttribute('aria-pressed',active)
    $('#'+b.dataset.pane).hidden=!active
  })
  if(id==='agentPane')scrollChat()
  if(id==='logsPane')$('#eventList').scrollTop=$('#eventList').scrollHeight
}
all('.side-tabs button').forEach(b=>b.onclick=()=>switchPane(b.dataset.pane))
function scrollChat(){const list=$('#turns');list.scrollTop=list.scrollHeight}
function orderLine(order){
  const line=element('div','底到顶','plan-order')
  order.forEach((c,i)=>{
    if(i)line.append('→')
    const part=element('span')
    part.append(element('i',undefined,'swatch '+c),colors[c])
    line.append(part)
  })
  return line
}
function makeTurn(goal,agent){
  const row=element('article')
  const answer=element('div',undefined,'answer')
  answer.append(element('div',agent?'RoboLab Agent':'本地规则','bot'))
  row.append(element('div',goal,'bubble'),answer)
  $('#turns').append(row)
  return answer
}
function routeText(start){
  if(!start?.planner_backend)return ''
  if(start.planner_fallback)return '实际：方舟 · 原生 ReAct（LangGraph 依赖不可用，已回退）'
  return ({langgraph:'实际：方舟 · LangGraph',native:'实际：方舟 · 原生 ReAct',local_rules:'实际：本地规则（未调用模型）'})[start.planner_backend]||''
}
function renderAnswer(answer,events,pending=false){
  const open=answer.querySelector('details')?.open
  answer.replaceChildren(answer.firstChild)
  const route=routeText(events.find(e=>e.tool==='start')?.result)
  if(route)answer.append(element('div',route,'agent-note'))
  const tools=events.filter(e=>['memory','observe','rank','repair','repaired','fault','pick_place','verify','reject'].includes(e.tool))
  if(tools.length){
    const detail=element('details',undefined,'trace')
    detail.open=!!open
    detail.append(element('summary','工具与验收 · '+tools.length+' 条'))
    for(const e of tools)detail.append(element('div',(labels[e.tool]||e.tool)+' · '+describe(e)))
    answer.append(detail)
  }
  const plan=events.find(e=>e.tool==='submit')?.result
  if(plan?.length&&!pending)answer.append(orderLine(plan))
  const end=events.at(-1)
  let text='本轮已中断，未记录完整验收结果。'
  if(end?.tool==='finish'){
    const passed=end.result.verified||[]
    text=end.ok?'已完成 '+passed.length+' 块堆叠，物理验收通过。'+(end.result.sim_seconds!=null?'用时 '+end.result.sim_seconds.toFixed(2)+' s':''):end.result.status+(passed.length?'。已验收 '+names(passed):'')
  }else if(pending){
    text=events.some(e=>e.tool==='dispatch')?'正在抓取，已验收 '+events.filter(e=>e.tool==='verify'&&e.ok).length+' 块。':
      end?.tool==='approval'?'计划已生成，请核对下方顺序。':end?.tool==='approved'?'已确认，准备执行。':
      events.some(e=>e.tool==='observe')?'已获取场景距离，正在规划。':'正在观察场景…'
  }
  answer.append(element('div',text))
}
function suggestions(){
  const past=session?.turns.some(t=>t.verified)
  const options=agentMode()&&past?['再来一次','把上次的顺序倒过来','按刚才的顺序，但去掉']:['底到顶 蓝绿','避开红色，从近到远取两个方块堆叠']
  $('#followups').replaceChildren()
  for(const text of options){
    const b=element('button',text.endsWith('去掉')?'去掉颜色…':text)
    b.onclick=()=>{if(!run.disabled){task.value=text;task.focus()}}
    $('#followups').append(b)
  }
}
planner.onchange=()=>{
  suggestions()
  $('#agentNote').hidden=!agentMode()
  $('#queueOptions').hidden=!agentMode()
  run.querySelector('span').textContent=runLabel()
  $('#notice').textContent=''
}
async function chats(action,id=session?.id,title){
  const response=await post('/chats',{action,id,title})
  const data=await response.json()
  if(!response.ok)throw Error(data.error)
  session=data
  if(!$('#labExp').hidden&&action==='restore')globalThis.labExperiments?.open()
  if(action!=='sync')$('#batchProgress').hidden=true
  $('#sessions').replaceChildren(...data.sessions.map(s=>new Option(s.title,s.id,false,s.id===data.id)))
  $('#turns').replaceChildren()
  if(!data.turns.length){
    const intro=element('div',undefined,'answer')
    intro.append(element('div','RoboLab','bot'),element('div','选择一条示例，或输入抓取指令。每轮从初始场景开始。'))
    $('#turns').append(intro)
  }
  for(const t of data.turns)renderAnswer(makeTurn(t.goal,t.agent),t.events)
  if(!['rename','sync'].includes(action)){
    task.value=''
    planner.onchange()
  }
  suggestions()
  scrollChat()
}
$('#sessions').onchange=e=>busy(()=>chats('open',e.target.value))
$('#newChat').onclick=()=>busy(async()=>{await chats('new');$('#notice').textContent='已开启独立对话。'})
$('#renameChat').onclick=()=>{
  const title=prompt('会话名称（最多 60 个字符）',$('#sessions').selectedOptions[0].text)
  if(title!==null)busy(()=>chats('rename',session.id,title))
}
$('#deleteChat').onclick=()=>{
  if(confirm('删除当前对话、实验记录和实验快照？工作台任务历史与回放会保留。'))busy(()=>chats('delete'))
}
task.onkeydown=e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();run.click()}
}
function closeReview(){
  clearInterval(countdown)
  approval.hidden=true
  for(const id of ['approve','decline','revise'])$('#'+id).onclick=null
}
function review(msg,events){
  const token=msg.token
  const memory=events.find(e=>e.tool==='memory')?.result
  $('#previousOrder').hidden=!memory?.length
  $('#previousOrder').textContent=memory?.length?'上次验收 · '+names(memory.at(-1).order):''
  $('#order').replaceChildren(orderLine(msg.result))
  const observation=events.filter(e=>e.tool==='observe').at(-1)
  $('#distances').textContent=observation?describe(observation):''
  const expires=Date.now()+60000
  const tick=()=>$('#countdown').textContent=Math.max(0,Math.ceil((expires-Date.now())/1000))+' 秒内确认，超时取消'
  tick()
  countdown=setInterval(tick,500)
  let sent=false
  async function decide(approve,edit=false){
    if(sent)return
    sent=true
    for(const id of ['approve','decline','revise'])$('#'+id).disabled=true
    try{
      const response=await post('/decision',{approve,token})
      if(!response.ok)throw Error((await response.json()).error)
      if(edit)draft=events[0].result.goal
      if(approve)run.querySelector('span').textContent='仿真中…'
      closeReview()
    }catch(err){
      $('#notice').textContent=err.message
      sent=false
      for(const id of ['approve','decline','revise'])$('#'+id).disabled=false
    }
  }
  for(const id of ['approve','decline','revise'])$('#'+id).disabled=false
  $('#approve').onclick=()=>decide(true)
  $('#decline').onclick=()=>decide(false)
  $('#revise').onclick=()=>decide(false,true)
  showPage('workbench')
  approval.hidden=false
  switchPane('agentPane')
  approval.scrollIntoView({block:'nearest'})
}
function inspect(msg){
  const fill=(selector,entries)=>$(selector).replaceChildren(...entries.map(([k,v])=>{
    const row=element('div')
    row.append(element('span',k),element('b',v))
    return row
  }))
  fill('#physicsData',msg?[['仿真时间',msg.sim_s.toFixed(3)+' s'],['接触点',msg.ncon],['相机',msg.camera==='overhead'?'俯视':'透视']]:[['当前状态',replay?'历史回放，无实时数据':'等待场景']])
  fill('#jointData',(msg?.joints||[]).map((v,i)=>['J'+(i+1),v.toFixed(2)+'°']))
  fill('#cubeData',Object.entries(msg?.cubes||{}).map(([c,pos])=>[colors[c]+'块',pos.map(n=>(n*1000).toFixed(1)).join(' / ')]))
}
async function arkStatus(){
  const response=await fetch('/agent')
  if(!response.ok)throw Error('当前服务版本不支持 AI，请关闭旧窗口并重新运行 start_web.cmd。')
  return response.json()
}
$('#configure').onclick=()=>busy(async()=>{
  const status=await arkStatus()
  $('#modelID').value=status.model||''
  $('#configError').textContent=status.configured?'已配置。密钥留空可沿用当前 API Key。':''
  config.showModal()
})
$('#closeArk').onclick=()=>config.close()
config.onclose=()=>{ $('#arkKey').value='' }
$('#saveArk').onclick=async()=>{
  try{
    const response=await post('/agent',{model:$('#modelID').value,key:$('#arkKey').value})
    if(!response.ok)throw Error((await response.json()).error)
    config.close()
    if(!agentMode())planner.value='ark'
    planner.onchange()
    $('#notice').textContent='已保存到本机，下次启动自动读取。首次规划时验证连接。'
  }catch(err){$('#configError').textContent=err.message}
}
function stop(){
  clearInterval(timer)
  timer=null
  $('#playIcon').innerHTML='<polygon points="6 4 20 12 6 20"/>'
}
Object.assign(labels,{memory:'读取对话记忆',ark:'模型调用',repair:'请求修正参数',repaired:'参数已修正',reject:'规划拒绝'})
function stage(e){
  return e.tool==='finish'||e.tool==='verify'?3:['ark','rank','submit','approval','approved','reject','repair','repaired'].includes(e.tool)?1:['start','memory','observe'].includes(e.tool)?0:2
}
function recovery(e){return !e.ok||e.tool==='repaired'||e.tool==='fault'||(e.tool==='rescan'&&e.args.attempt>1)}
function describe(e){
  const r=e.result
  switch(e.tool){
    case 'memory':return r.length+' 轮 · 上次验收 '+names(r.at(-1).order)
    case 'repair':case 'repaired':return e.args.tool+' · '+r
    case 'ark':return '方舟选择工具 · '+({observe:'观察场景',rank:'距离排序',submit:'提交顺序',decline:'无法执行'}[r]||r)
    case 'approval':return '计划待确认 · '+names(r)
    case 'approved':return (e.args.automatic?'自动执行 · ':'已确认 · ')+names(r)
    case 'start':return [r?.goal,routeText(r)].filter(Boolean).join(' · ')
    case 'finish':return r.status+' · 已验证 '+(names(r.verified)||'无')
    case 'observe':case 'rescan':return Object.entries(r).map(([c,d])=>colors[c]+' '+d+' mm').join(' · ')
    case 'submit':case 'rank':return names(r)
    case 'phase':return colors[e.args.color]+'块 · '+(phases[r.phase]||r.phase)+' · 仿真 '+r.sim_s+' s'
    case 'verify':return (r?'通过':'未通过')+' '+(e.args.measurements||[]).map(m=>colors[m.color]+' '+m.actual_mm+' mm').join(' · ')
    case 'pick_place':return colors[e.args.color]+'块 · '+(r?'成功':'失败')
    default:return String(r)
  }
}
function seek(i){
  if(!rows.length)return
  index=Math.max(0,Math.min(i,rows.length-1))
  const e=rows[index], past=rows.slice(0,index+1)
  const frame=past.filter(x=>x.frame).at(-1)||rows.find(x=>x.frame)
  if(frame&&replay){picture.src='/'+frame.frame;picture.hidden=false}
  $('#scrubberCaption').textContent=describe(e)
  $('#scrubberTime').textContent=e.seq+' / '+rows.length
  track.setAttribute('aria-valuenow',index)
  $('#scrubberFill').style.width=live?'0%':100*index/Math.max(1,rows.length-1)+'%'
  const items=all('.event-row')
  items.forEach((b,j)=>b.classList.toggle('active',j===index))
  const list=$('#eventList'), b=items[index]
  if(!b.hidden&&!b.classList.contains('hidden'))list.scrollTop+=b.getBoundingClientRect().top-list.getBoundingClientRect().top-65
  all('.stage-item').forEach((b,j)=>{
    b.classList.toggle('active',j===stage(e))
    b.classList.toggle('done',j!==stage(e)&&past.some(x=>stage(x)===j&&x.ok))
    b.querySelector('.stage-desc').textContent=([
      past.some(x=>x.tool==='observe')?'已读取 RGB-D':'等待观察',
      names(past.find(x=>x.tool==='submit')?.result||[])||'等待规划',
      names(past.filter(x=>x.tool==='pick_place'&&x.result===true).map(x=>x.args.color))||'等待抓取',
      past.at(-1).tool==='finish'?e.result.status:'等待最终验收'
    ])[j]
  })
}
function play(){
  if(!rows.length)return
  if(timer)return stop()
  if(index===rows.length-1)seek(0)
  $('#playIcon').innerHTML='<path d="M5 4h5v16H5zM14 4h5v16h-5z"/>'
  timer=setInterval(()=>{seek(index+1);if(index===rows.length-1)stop()},470)
}
function applyFilter(flag){
  filter=flag
  all('.filter-pills .filter-btn').forEach((b,i)=>b.classList.toggle('active',!!i===flag))
  all('.event-row').forEach((b,i)=>b.classList.toggle('hidden',flag&&!recovery(rows[i])))
}
function load(data){
  stop()
  rows=data
  const first=rows[0],last=rows.at(-1), plan=last?.result?.plan||rows.find(e=>e.tool==='submit'&&Array.isArray(e.result))?.result||[]
  if(!live)badge.textContent=first?'MuJoCo · 关键帧回放':'MuJoCo · 待运行'
  $('.scene-tag .muted').textContent=first?'#'+first.task_id.slice(0,6):'待运行'
  $('.pipeline-rule').textContent=plan.length?'底到顶 · '+names(plan):'等待规划'
  $('.block-legend').replaceChildren()
  for(const c of [...plan,...Object.keys(colors).filter(c=>!plan.includes(c))]){
    const el=document.createElement('span'), excluded=first?.result.forbidden.includes(c)
    el.className='legend-item'+(excluded?' excluded':'')
    const dot=document.createElement('span')
    dot.className='swatch '+c
    el.append(dot,colors[c]+(excluded?' · 排除':plan.includes(c)?' · '+(plan.indexOf(c)+1):''))
    $('.block-legend').append(el)
  }
  $('#eventList').replaceChildren()
  track.setAttribute('aria-valuemax',Math.max(0,rows.length-1))
  rows.forEach((e,i)=>{
    const b=document.createElement('button')
    b.className='event-row'+(recovery(e)?' is-recovery':'')
    b.innerHTML='<span class="event-dot"></span><div class="event-body"><div class="event-top"><span class="event-title"></span><span class="event-time"></span></div><div class="event-detail"></div></div>'
    b.querySelector('.event-dot').classList.add(recovery(e)?'orange':e.tool==='phase'?'blue':'green')
    b.querySelector('.event-title').textContent=labels[e.tool]||phases[e.result?.phase]||e.tool
    b.querySelector('.event-time').textContent=e.t_ms+' ms'
    b.querySelector('.event-detail').textContent=describe(e)
    if(replay)b.onclick=()=>{stop();seek(i)}
    else b.disabled=true
    $('#eventList').append(b)
  })
  all('.filter-pills .filter-btn')[0].textContent='全部 ('+rows.length+')'
  all('.filter-pills .filter-btn')[1].textContent='异常恢复 ('+rows.filter(recovery).length+')'
  applyFilter(live&&filter)
  $('#exportBtn').disabled=!first||live
  if(!first){
    picture.hidden=true
    $('#scrubberCaption').textContent='运行仿真后查看关键帧'
    $('#scrubberTime').textContent='0 / 0'
    $('#scrubberFill').style.width='0'
    all('.stage-item').forEach(b=>{b.className='stage-item';b.querySelector('.stage-desc').textContent='待运行'})
    return
  }

  $('#inject').checked=first.result.inject
  seek(rows.length-1)
}
async function busy(fn){
  if(run.disabled)return
  stop()
  $('#notice').textContent=''
  const controls=[run,$('#debugScene'),task,planner,$('#configure'),$('#inject'),$('#resetBtn'),...all('.session-head button'),$('#sessions'),...all('#followups button')]
  controls.forEach(b=>b.disabled=true)
  try{await fn()}catch(err){$('#notice').textContent=err.message}
  finally{controls.forEach(b=>b.disabled=false);run.querySelector('span').textContent=runLabel()}
}
let replay=false, control=null, paused=false
let view=null, socketURL=null
const canvas=$('#scene3d')
async function initViewport(){
  try{
    const module=await import('./viewport.js')
    view=await module.createView(canvas,force=>command('push',force))
    socketURL=(await (await fetch('/transport')).json()).socket
  }catch(err){
    console.warn('三维视口初始化失败',err)
  }
}
function openSimulation(path,body){
  body.web3d=!!view
  if(!socketURL||!view)return post(path,body)
  // 只有建立连接前可回退到 HTTP，避免同一任务重复下发。
  return new Promise((resolve,reject)=>{
    let ws,started=false,ended=false
    function fallback(){
      if(started||ended)return
      ended=true
      socketURL=null
      ws?.close()
      post(path,body).then(resolve,reject)
    }
    try{ws=new WebSocket(socketURL)}catch{return fallback()}
    const timeout=setTimeout(fallback,3000)
    ws.onclose=ws.onerror=fallback
    ws.onopen=()=>{
      clearTimeout(timeout)
      if(ended)return
      started=true
      const encoder=new TextEncoder()
      const stream=new ReadableStream({
        start(controller){
          ws.onmessage=e=>{if(!ended)controller.enqueue(encoder.encode(e.data))}
          ws.onclose=e=>{
            if(ended)return
            ended=true
            if(e.wasClean)controller.close()
            else controller.error(Error('三维连接已中断，请检查服务窗口'))
          }
          ws.send(JSON.stringify({path,body}))
        },
        cancel(){ended=true;ws.close()}
      })
      resolve(new Response(stream))
    }
  })
}
$('#homeView').onclick=()=>view?.reset($('#camera').value)
function displayMode(history){
  replay=history
  canvas.hidden=$('#jointValues').hidden=$('#homeView').hidden=history||!view
  if(history)$('#selection').hidden=true
  if(!canvas.hidden)view.resize()
  $('.viewport-hud-bottom').hidden=$('#exitHistory').hidden=!history
  $('#simTools').hidden=$('#simInfo').hidden=$('#simHint').hidden=history

  $('.pipeline-grid').inert=!history
}
function state(label,running=false,held=false){
  $('#simState').textContent=label
  badge.textContent='MuJoCo · '+label
  document.body.classList.toggle('running',running)
  document.body.classList.toggle('paused',held)
}
function controls(frame={}){
  control=frame.control
  paused=!!frame.paused
  $('#debugScene').hidden=!!control
  $('#pauseSim').hidden=$('#stopSim').hidden=!control
  $('#pauseSim').textContent=paused?'继续':'暂停'
  $('#stepSim').disabled=!control||!paused
  $('#stepSim').textContent=frame.dt_ms?'单步 '+frame.dt_ms+' ms':'单步'
  $('#camera').disabled=!control&&!view
  $('#camera').value=frame.camera||'showcase'
  for(const id of ['axes','contacts']){
    $('#'+id).disabled=!control
    $('#'+id).setAttribute('aria-pressed',!!frame[id])
  }
  $('#nativeViewer').disabled=!control||frame.native
  $('#nativeViewer').textContent=frame.native?'原生窗口已打开':'原生窗口 ↗'
}
async function command(cmd,extra={}){
  if(!control)return
  try{
    const res=await post('/control',{control,cmd,...extra})
    if(!res.ok)throw Error((await res.json()).error)
  }catch(err){$('#notice').textContent=err.message}
}
$('#pauseSim').onclick=()=>command(paused?'resume':'pause')
$('#stepSim').onclick=()=>command('step')
$('#stopSim').onclick=()=>command('stop')
$('#nativeViewer').onclick=()=>command('native')
$('#camera').onchange=e=>{view?.reset(e.target.value);if(control)command(e.target.value)}
for(const id of ['axes','contacts'])$('#'+id).onclick=()=>command(id)
async function simulate(path,automatic=false){
  const job=path==='/run', preview=path==='/preview'
  if(job&&!task.value.trim())throw Error('请输入任务指令或选择示例')
  if(job&&!session)throw Error('请刷新页面以载入会话')
  const response=await openSimulation(path,job?{automatic,task:task.value,agent:agentMode(),planner_backend:planner.value==='native'?'native':'auto',session:session.id,inject:$('#inject').checked}:{})
  if(!response.ok)throw Error((await response.json()).error)
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
  const events=[]
  let answer=null
  if(job){
    switchPane('agentPane')
    if(!session.turns.length)$('#turns').replaceChildren()
    answer=makeTurn(task.value.trim(),agentMode())
    renderAnswer(answer,events,true)
    scrollChat()
  }
  inspect(null)
  let pending='',last=null,complete=false
  live=true
  displayMode(false)
  controls()
  load([])
  state('初始化中')
  $('#clock').textContent='t = —'
  $('#ncon').textContent='接触点 —'
  $('#simHint').textContent='正在加载 MuJoCo 场景…'
  if(job)run.querySelector('span').textContent=agentMode()?'规划中…':'仿真中…'
  if($('#viewportCard').getBoundingClientRect().top<$('.topbar').getBoundingClientRect().bottom)window.scrollTo(0,0)
  try{
    while(true){
      const {value,done}=await reader.read()
      if(done)break
      const lines=(pending+value).split('\n')
      pending=lines.pop()
      for(const line of lines){
        if(!line.trim())continue
        const msg=JSON.parse(line)
        if(msg.error)throw Error(msg.error)
        if(msg.pose||msg.jpeg){
          last=msg
          inspect(msg)
          if(msg.pose)view.update(msg)
          else{
            picture.src='data:image/jpeg;base64,'+msg.jpeg
            picture.hidden=false
          }
          $('#clock').textContent='t = '+msg.sim_s.toFixed(3)+' s'
          $('#ncon').textContent='接触点 '+msg.ncon
          controls(msg)
          if(msg.warning)$('#notice').textContent=msg.warning
          if(control){
            state(paused?'已暂停':job?'实时仿真':'场景调试',!paused,paused)
            if(!job)$('#simHint').textContent=view?'独立调试 · Shift + 拖动方块并松开施力，暂停时推进一个控制周期。限时 10 分钟。':'独立调试 · 限时 10 分钟。'
          }else if(job)state('规划中')
        }else{
          if(msg.tool==='approved'&&msg.args?.automatic)badge.textContent='MuJoCo · 自动执行'
          if(msg.tool==='approval'){
            review(msg,events)
            delete msg.token
            state('等待确认')
          }
          events.push(msg)
          if(job&&msg.tool!=='phase'){
            renderAnswer(answer,events,true)
            scrollChat()
          }
          load(events)
          $('#simHint').textContent=describe(msg)
          if(msg.tool==='finish'&&!msg.ok)$('#notice').textContent=msg.result.status
        }
      }
    }
    if(!last||(job&&events.at(-1)?.tool!=='finish'))throw Error('仿真连接中断')
    if(job)task.value=''
    complete=true
    return events.at(-1)
  }finally{
    closeReview()
    live=false
    view?.end()
    controls(last?{...last,control:null,native:false,paused:false}:{})
    $('#exportBtn').disabled=!events.length
    state(!complete?'已中断':preview?'初始场景':job?'任务结束':'调试已停止')
    if(!complete)$('#simHint').textContent='仿真已中断，请检查启动窗口。'
    else if(!job)$('#simHint').textContent='点击「调试场景」进入暂停模式，或直接运行任务。运行中可暂停、单步和打开原生窗口。'
    await reader.cancel().catch(()=>{})
    if(job){
      await chats('sync')
      if(draft){
        task.value=draft
        draft=''
        $('#notice').textContent='已取消旧计划，请修改指令后重新发送。'
      }
    }
  }
}
// One request per independent simulation. Never replay a failed or uncertain request.
const autoRun=$('#autoRun'), batch=$('#batchProgress')
let abortBatch=false
function renderBatch(steps,results,active){
  batch.hidden=false
  batch.replaceChildren()
  const heading=document.createElement('strong')
  heading.textContent=active?'独立仿真 · 第 '+(results.length+1)+' / '+steps.length+' 轮':
    '已验收 '+results.filter(r=>r.ok).length+' / '+steps.length+' 轮'
  batch.append(heading)
  steps.forEach((step,i)=>{
    const row=document.createElement('div'),r=results[i]
    const status=r?(r.ok?names(r.order)+' · '+r.seconds.toFixed(2)+' s':r.status):
      (active&&i===results.length?'执行中':active?'等待':'未执行')
    row.textContent=(i+1)+'. '+step+'  ·  '+status
    batch.append(row)
  })
  if(active&&steps.length>results.length+1){
    const cancel=document.createElement('button')
    cancel.className='quiet'
    cancel.textContent='完成当前轮后停止'
    cancel.onclick=()=>{abortBatch=true;cancel.disabled=true;cancel.textContent='已取消后续轮次'}
    batch.append(cancel)
  }else if(!active&&results.length===steps.length&&results.every(r=>r.ok)&&results.length>1){
    const best=Math.min(...results.map(r=>r.seconds))
    const fastest=results.flatMap((r,i)=>r.seconds===best?[i+1]:[])
    const report=document.createElement('strong')
    report.textContent='仿真用时最短 · 第 '+fastest.join('、')+' 轮，'+best.toFixed(2)+' s（不含规划和等待）'
    batch.append(report)
  }
}
async function runQueue(){
  batch.hidden=true
  if(globalThis.simReady?.accept(task.value))return globalThis.simReady.open(task.value)
  if(globalThis.labExperiments?.accept(task.value))return globalThis.labExperiments.open(task.value)
  if(!agentMode())return simulate('/run')
  const text=task.value.trim()
  if(!text)throw Error('请输入任务')
  const res=await post('/rounds',{task:text,session:typeof session==='undefined'?undefined:session?.id})
  const data=await res.json()
  if(!res.ok)throw Error(data.error)
  const {steps,local}=data
  if(!local&&!(await arkStatus()).configured){
    $('#configError').textContent='自由指令需要先配置方舟。'
    config.showModal()
    return
  }
  const results=[]
  const automatic=autoRun.checked
  abortBatch=false
  autoRun.disabled=true
  try{
    for(const step of steps){
      if(abortBatch)break
      if(steps.length>1)renderBatch(steps,results,true)
      task.value=step
      const end=await simulate('/run',automatic)
      if(!end||end.tool!=='finish')throw Error('未收到完成事件，已停止后续任务')
      const r=end.result
      const ok=end.ok&&r.verified.length>0&&JSON.stringify(r.verified)===JSON.stringify(r.plan)
      results.push({ok,order:r.verified,status:r.status,seconds:r.sim_seconds||0})
      if(!ok)break
    }
  }finally{
    autoRun.disabled=false
    if(steps.length>1)renderBatch(steps,results,false)
  }
}
run.onclick=()=>busy(runQueue)

$('#debugScene').onclick=()=>busy(()=>simulate('/debug'))
const previewScene=()=>busy(()=>simulate('/preview'))
$('#exitHistory').onclick=previewScene
$('#resetBtn').onclick=()=>{task.value='';$('#inject').checked=false;previewScene()}
$('#playBtn').onclick=play
$('#nextBtn').onclick=()=>{stop();seek(index+1)}
$('#prevBtn').onclick=()=>{stop();seek(index-1)}
track.tabIndex=0
track.onclick=e=>{stop();seek(Math.round((e.clientX-track.getBoundingClientRect().left)/track.clientWidth*(rows.length-1)))}
track.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){stop();seek(index+(e.key==='ArrowLeft'?-1:1))}}
all('.stage-item').forEach((b,i)=>b.onclick=()=>{stop();const n=rows.findIndex(e=>stage(e)===i);if(n>=0)seek(i===3?rows.length-1:n)})
all('.filter-pills .filter-btn').forEach((b,i)=>b.onclick=()=>applyFilter(!!i))
$('#exportBtn').onclick=()=>{const a=document.createElement('a');a.href='/'+rows[0].task_id+'.jsonl';a.download='RoboLab-'+rows[0].task_id+'.jsonl';a.click()}
async function historyRows(){return (await fetch('/history')).json()}
async function restore(id){
  const res=await fetch('/'+id+'.jsonl')
  if(!res.ok)throw Error('记录不可用')
  const saved=(await res.text()).trim().split(/\r?\n/).map(line=>JSON.parse(line))
  switchPane('logsPane')
  displayMode(true)
  inspect(null)
  load(saved)
  window.scrollTo(0,0)
}
const tabs=all('.nav-tab')
let activePage='workbench'
const scrollPositions=new Map()
function showPage(id){
  if(activePage===id)return
  scrollPositions.set(activePage,window.scrollY)
  if(activePage==='workbench'&&replay)stop()
  activePage=id
  for(const tab of tabs){
    const key=tab.getAttribute('aria-controls'),active=key===id
    $('#'+key).hidden=!active
    tab.classList.toggle('active',active)
    tab.setAttribute('aria-selected',String(active))
    tab.tabIndex=active?0:-1
  }
  $('#exportBtn').hidden=id!=='workbench'
  if(id==='workbench'&&view&&!canvas.hidden)view.resize()
  window.scrollTo(0,scrollPositions.get(id)||0)
}
function navigate(id){
  if(id==='assetsPanel')return globalThis.simReady.open()
  if(id==='labExp')return globalThis.labExperiments.open()
  showPage(id)
  if(id==='history')refreshHistory()
}
tabs.forEach((tab,i)=>{
  tab.onclick=()=>navigate(tab.getAttribute('aria-controls'))
  tab.onkeydown=e=>{
    const n=tabs.length
    const next={ArrowLeft:(i+n-1)%n,ArrowRight:(i+1)%n,Home:0,End:n-1}[e.key]
    if(next===undefined)return
    e.preventDefault()
    tabs[next].focus()
    tabs[next].click()
  }
})
$('.brand').onclick=e=>{e.preventDefault();navigate('workbench')}
const historyList=$('#historyList'),historyView=$('#historyView')
let records=[],selectedId='',historyRevision=0,previewRevision=0
async function previewRecord(id){
  const v=++previewRevision
  selectedId=id
  for(const b of historyList.children)b.setAttribute('aria-pressed',String(b.dataset.id===id))
  historyView.textContent='正在读取任务…'
  try{
    const res=await fetch('/'+id+'.jsonl')
    if(!res.ok)throw Error('记录不可用')
    const data=(await res.text()).trim().split(/\r?\n/).map(line=>JSON.parse(line))
    if(v!==previewRevision)return
    const frames=data.filter(e=>e.frame)
    const start=data[0],end=data.at(-1)
    historyView.replaceChildren(element('h2',start.result.goal),element('p',describe(end),'subtle'))
    if(frames.length){
      const img=element('img'),caption=element('p',undefined,'subtle'),slider=element('input')
      img.alt='历史仿真快照'
      slider.type='range';slider.min=0;slider.max=frames.length-1;slider.value=slider.max
      slider.setAttribute('aria-label','历史关键帧')
      slider.oninput=()=>{
        const event=frames[Number(slider.value)]
        if(/^[a-f0-9]{32}-\d+\.jpg$/.test(event.frame))img.src='/'+event.frame
        caption.textContent='快照 '+(Number(slider.value)+1)+' / '+frames.length+' · '+describe(event)
      }
      slider.oninput()
      historyView.append(img,caption,slider)
    }
    const open=element('button','在工作台回放','btn-primary')
    open.onclick=()=>{
      if(run.disabled){open.textContent='工作台正在运行，请稍后重试';return}
      showPage('workbench')
      busy(()=>restore(id))
    }
    historyView.append(open)
  }catch(err){if(v===previewRevision)historyView.textContent=err.message}
}
function renderHistory(){
  const query=$('#historySearch').value.trim().toLowerCase()
  const items=records.filter(r=>r.join(' ').toLowerCase().includes(query))
  $('#historyCount').textContent='任务记录 · '+items.length
  historyList.replaceChildren()
  if(!items.length){
    previewRevision++
    historyView.textContent=query?'没有匹配记录，请更换关键词。':'完成工作台任务后，可在这里查看快照和回放。'
    return
  }
  for(const [id,title,status] of items){
    const b=element('button',undefined,'recordBtn')
    b.dataset.id=id
    b.append(element('strong',title),element('span',status+' · #'+id.slice(0,6),'subtle'))
    b.onclick=()=>previewRecord(id)
    historyList.append(b)
  }
  if(items.some(r=>r[0]===selectedId)&&historyView.querySelector('h2')){
    for(const b of historyList.children)b.setAttribute('aria-pressed',String(b.dataset.id===selectedId))
  }else previewRecord(items[0][0])
}
async function refreshHistory(){
  const v=++historyRevision
  try{
    const latest=await historyRows()
    if(v!==historyRevision)return
    records=latest
    renderHistory()
  }catch(err){if(v===historyRevision)$('#historyCount').textContent='读取失败，请刷新'}
}
$('#historySearch').oninput=renderHistory
$('#refreshHistory').onclick=refreshHistory
for(const [title,text,experiment] of [
  ['按距离筛选',initial,false],['从远到近','避开黄色，从远到近取三个方块堆叠',false],['按颜色堆叠','底到顶 蓝绿',false],
  ['杂乱料箱','杂乱料箱测试 1 次',true],['透明物体','透明物体抓取 1 次',true],
  ['故障注入','料箱故障注入测试 1 次',true],['柔性抓取','对比海绵抓取 5 kPa 各 1 次',true]
]){
  const b=element('button',undefined,'sceneCard')
  b.append(element('strong',title),element('span',text,'subtle'),element('span',experiment?'生成实验方案 →':'填入工作台 →'))
  b.onclick=()=>{
    $('#sceneNote').textContent=''
    if(experiment)return globalThis.labExperiments.open(text)
    if(run.disabled){$('#sceneNote').textContent='工作台正在运行，请稍后再载入模板。';return}
    showPage('workbench')
    if(replay)previewScene()
    task.value=text
    $('#inject').checked=false
    switchPane('agentPane')
    task.focus()
  }
  $(experiment?'#expScenes':'#workScenes').append(b)
}

displayMode(false)
load([])
busy(async()=>{
  await chats('restore')
  await initViewport()
  if(view){
    const help=document.createElement('span')
    help.id='viewHelp'
    help.textContent='拖动旋转 · 滚轮缩放 · 单击查看坐标'
    $('#jointValues').append(help)
  }else $('#notice').textContent='三维视口不可用，已切换至相机图像。请检查浏览器 WebGL 2。'
  await simulate('/preview')
})
