const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)]
const task=$('#taskInput'), run=$('#runBtn'), track=$('#scrubberTrack'), picture=$('.viewport-img'), dialog=$('dialog')
const colors={red:'红',yellow:'黄',blue:'蓝',green:'绿'}
const names=a=>a.map(c=>colors[c]).join(' → ')
const phases={DETECT:'定位',APPROACH:'接近',DESCEND:'下降',GRASP:'夹取',LIFT:'抬升',MOVE:'转移',PLACE:'放置',RELEASE:'松开',RETREAT:'撤回'}
const labels={start:'任务开始',observe:'观察',rank:'排序',submit:'确认计划',dispatch:'开始抓取',rescan:'重新观察',pick_place:'抓取放置',verify:'验收',fault:'模拟异常',finish:'任务结束'}
let rows=[],index=0,timer,filter=false,live=false
const badge=$('.replay-badge span')
const initial=task.value
const planner=$('#planner'), config=$('#credentials'), approval=$('#approval')
const agentMode=()=>planner.value==='ark'
const sessionKey='robolab.verified.v1'
let turns=[]
try{
  const saved=JSON.parse(sessionStorage.getItem(sessionKey)||'[]')
  if(Array.isArray(saved))turns=saved.filter(t=>t&&/^[a-f0-9]{32}$/.test(t.id)&&typeof t.goal==='string'&&Array.isArray(t.order)&&t.order.every(c=>Object.hasOwn(colors,c))).slice(-4)
}catch{}
function showTurns(){
  $('#conversation').hidden=!agentMode()
  $('#memoryTitle').textContent=turns.length?'已验收 · 最近 '+turns.length+' 轮':'新对话'
  $('#followups').hidden=!turns.length
  const list=$('#turns')
  list.replaceChildren()
  for(const turn of turns){
    const row=document.createElement('article'), result=document.createElement('strong')
    result.textContent='底到顶 · '+names(turn.order)
    row.append(turn.goal,result)
    list.append(row)
  }
  list.scrollTop=list.scrollHeight
  task.placeholder=agentMode()&&turns.length?'例如，按刚才的顺序，但去掉黄色':'输入抓取任务'
}
function saveTurns(next){
  turns=next.slice(-4)
  try{sessionStorage.setItem(sessionKey,JSON.stringify(turns))}catch{}
  showTurns()
}
$('#newChat').onclick=()=>{
  saveTurns([])
  task.value=''
  $('#notice').textContent='新对话已开始，任务历史仍保留。'
  task.focus()
}
all('#followups button').forEach(b=>b.onclick=()=>{task.value=b.dataset.text;task.focus()})
const runLabel=()=>agentMode()?'生成抓取计划':'运行仿真'
const post=(url,data)=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
planner.onchange=()=>{
  showTurns()
  $('#agentNote').hidden=!agentMode()
  run.querySelector('span').textContent=runLabel()
  $('#notice').textContent=''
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
    planner.value='ark'
    planner.onchange()
    $('#notice').textContent='已保存到本机，下次启动自动读取。首次规划时验证连接。'
  }catch(err){$('#configError').textContent=err.message}
}
function review(msg,events){
  // 事件进入回放记录前会移除 token，先留给按钮回调使用。
  const token=msg.token
  const goal=events[0].result.goal
  $('#goal').textContent=goal
  const memory=events.find(e=>e.tool==='memory')?.result
  $('#previousOrder').hidden=!memory?.length
  $('#previousOrder').textContent=memory?.length?'上次验收 · '+names(memory.at(-1).order):''
  $('#order').textContent='底到顶 · '+names(msg.result)
  $('#distances').textContent=describe(events.filter(x=>x.tool==='observe').at(-1))
  badge.textContent='MuJoCo · 等待确认'
  let sent=false
  async function decide(approve){
    if(sent)return
    sent=true
    approval.close()
    try{
      const response=await post('/decision',{approve,token})
      if(!response.ok)throw Error((await response.json()).error)
      if(approve)run.querySelector('span').textContent='仿真中…'
    }catch(err){$('#notice').textContent=err.message}
  }
  $('#approve').onclick=()=>decide(true)
  $('#decline').onclick=()=>decide(false)
  approval.oncancel=e=>{e.preventDefault();decide(false)}
  approval.showModal()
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
    case 'approved':return '已确认 · '+names(r)
    case 'start':return r.goal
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
  all('.filter-btn').forEach((b,i)=>b.classList.toggle('active',!!i===flag))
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
  all('.filter-btn')[0].textContent='全部 ('+rows.length+')'
  all('.filter-btn')[1].textContent='异常恢复 ('+rows.filter(recovery).length+')'
  applyFilter(false)
  $('#exportBtn').disabled=!first||live
  if(!first){
    picture.hidden=true
    $('#scrubberCaption').textContent='运行仿真后查看关键帧'
    $('#scrubberTime').textContent='0 / 0'
    $('#scrubberFill').style.width='0'
    all('.stage-item').forEach(b=>{b.className='stage-item';b.querySelector('.stage-desc').textContent='待运行'})
    return
  }
  if(!live&&!task.value.trim())task.value=first.result.goal
  $('#inject').checked=first.result.inject
  seek(rows.length-1)
}
async function busy(fn){
  if(run.disabled)return
  stop()
  $('#notice').textContent=''
  const controls=[run,$('#debugScene'),task,planner,$('#configure'),$('#inject'),$('#resetBtn'),...all('.nav-tab'),...all('#conversation button')]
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
  all('.nav-tab').forEach((b,i)=>b.classList.toggle('active',i===(history?1:0)))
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
async function simulate(path){
  const job=path==='/run', preview=path==='/preview'
  if(job&&agentMode()&&!(await arkStatus()).configured){
    $('#configError').textContent='首次使用请先配置方舟。'
    config.showModal()
    return
  }
  const response=await openSimulation(path,job?{task:task.value,agent:agentMode(),memory:agentMode()?turns.map(t=>t.id):[],inject:$('#inject').checked}:{})
  if(!response.ok)throw Error((await response.json()).error)
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
  const events=[]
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
          if(msg.tool==='approval'){
            review(msg,events)
            delete msg.token
            state('等待确认')
          }
          events.push(msg)
          load(events)
          $('#simHint').textContent=describe(msg)
          if(msg.tool==='finish'&&!msg.ok)$('#notice').textContent=msg.result.status
        }
      }
    }
    if(!last||(job&&events.at(-1)?.tool!=='finish'))throw Error('仿真连接中断')
    const end=events.at(-1)
    if(job&&agentMode()&&end.ok&&end.result.verified.length&&events.some(e=>e.tool==='approved')){
      saveTurns([...turns,{id:end.task_id,goal:events[0].result.goal,order:end.result.verified}])
      task.value=''
    }
    complete=true
  }finally{
    approval.close()
    live=false
    view?.end()
    controls(last?{...last,control:null,native:false,paused:false}:{})
    $('#exportBtn').disabled=!events.length
    state(!complete?'已中断':preview?'初始场景':job?'任务结束':'调试已停止')
    if(!complete)$('#simHint').textContent='仿真已中断，请检查启动窗口。'
    else if(!job)$('#simHint').textContent='点击「调试场景」进入暂停模式，或直接运行任务。运行中可暂停、单步和打开原生窗口。'
    await reader.cancel()
  }
}
run.onclick=()=>busy(()=>simulate('/run'))
$('#debugScene').onclick=()=>busy(()=>simulate('/debug'))
const previewScene=()=>busy(()=>simulate('/preview'))
$('#exitHistory').onclick=previewScene
$('#resetBtn').onclick=()=>{task.value=initial;$('#inject').checked=false;previewScene()}
$('#playBtn').onclick=play
$('#nextBtn').onclick=()=>{stop();seek(index+1)}
$('#prevBtn').onclick=()=>{stop();seek(index-1)}
track.tabIndex=0
track.onclick=e=>{stop();seek(Math.round((e.clientX-track.getBoundingClientRect().left)/track.clientWidth*(rows.length-1)))}
track.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){stop();seek(index+(e.key==='ArrowLeft'?-1:1))}}
all('.stage-item').forEach((b,i)=>b.onclick=()=>{stop();const n=rows.findIndex(e=>stage(e)===i);if(n>=0)seek(i===3?rows.length-1:n)})
all('.filter-btn').forEach((b,i)=>b.onclick=()=>applyFilter(!!i))
$('#exportBtn').onclick=()=>{const a=document.createElement('a');a.href='/'+rows[0].task_id+'.jsonl';a.download='RoboLab-'+rows[0].task_id+'.jsonl';a.click()}
async function historyRows(){return (await fetch('/history')).json()}
async function restore(id){
  const res=await fetch('/'+id+'.jsonl')
  if(!res.ok)throw Error('记录不可用')
  const saved=(await res.text()).trim().split(/\r?\n/).map(line=>JSON.parse(line))
  task.value=saved[0].result.goal
  displayMode(true)
  load(saved)
  window.scrollTo(0,0)
}
const scenes=[['',initial],['','避开黄色，从远到近取三个方块堆叠'],['','底到顶 蓝绿']]
all('.nav-tab').forEach((b,i)=>b.onclick=()=>busy(async()=>{
  if(!i){window.scrollTo(0,0);if(replay)await simulate("/preview");return}
  const choices=i===1?await historyRows():scenes
  $('dialog h2').textContent=b.textContent
  $('#choices').textContent=choices.length?'':'暂无仿真记录'
  for(const [id,title,status] of choices){
    const el=document.createElement('button')
    el.className='event-row'
    el.textContent=id?title+' · '+status+' #'+id.slice(0,6):title
    el.onclick=()=>{dialog.close();if(id)busy(()=>restore(id));else{$('#resetBtn').click();task.value=title;task.focus()}}
    $('#choices').append(el)
  }
  dialog.showModal()
}))
if(turns.length){planner.value='ark';task.value='';planner.onchange()}
displayMode(false)
load([])
busy(async()=>{
  await initViewport()
  if(view){
    const help=document.createElement('span')
    help.id='viewHelp'
    help.textContent='拖动旋转 · 滚轮缩放 · 单击查看坐标'
    $('#jointValues').append(help)
  }else $('#notice').textContent='三维视口不可用，已切换至相机图像。请检查浏览器 WebGL 2。'
  await simulate('/preview')
})
