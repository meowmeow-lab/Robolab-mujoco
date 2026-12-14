;(()=>{
  const search=$('#assetSearch'), issues=$('#assetIssues'), list=$('#assetList')
  const summary=$('#assetSummary'), refresh=$('#assetRefresh'), download=$('#assetDownload')
  let data
  const aliases={红:'cube_red',绿:'cube_green',蓝:'cube_blue',黄:'cube_yellow',海绵:'sponge',料箱:'bin_scene',夹爪:'finger',方块:'cube_',机械臂:'link'}
  const fmt=x=>x==null?'—':String(+x.toPrecision(5))
  function render(){
    if(!data)return
    list.replaceChildren()
    const query=search.value.trim().toLowerCase()
    let shown=0
    for(const r of data.reports){
      if(issues.checked&&r.status==='通过')continue
      const match=(r.file+' '+r.title).toLowerCase().includes(query)
      const rows=r.rows.filter(x=>(match||x.name.toLowerCase().includes(query))&&
        (!issues.checked||r.issues.length||x.issues.length))
      if(!match&&!rows.length)continue
      const box=element('details')
      box.open=!!query||shown===0
      shown++
      box.append(element('summary',r.title+'  ·  '+r.status+'  ·  '+rows.length+' 个对象',
        r.status==='失败'?'fail':r.status==='通过'?'':'review'))
      box.append(element('p',r.file+' · XML '+(r.raw?'可编译':'编译失败')+
        (r.meshes==null?'':' · 网格 '+r.meshes+' · 关节 '+r.joints+' · 执行器 '+r.actuators),'subtle'))
      for(const note of r.issues)box.append(element('p',note,'review'))
      if(rows.length){
        const wrap=element('div',undefined,'scroll'), table=element('table')
        const header=table.createTHead().insertRow()
        for(const name of ['对象','类型','质量 kg','估算密度 kg/m³','主惯量 kg·m²','碰撞掩码 类型/亲和','滑动摩擦','检查建议'])header.append(element('th',name))
        const body=table.createTBody()
        for(const x of rows){
          const row=body.insertRow()
          for(const val of [x.name,x.kind,fmt(x.mass),fmt(x.density),x.inertia.map(fmt).join(' / '),
            x.masks.map(pair=>pair.join('/')).join(', '),x.friction.map(fmt).join(', '),x.issues.join(' · ')||'通过']){
            row.insertCell().textContent=val||'—'
          }
          if(x.issues.length)row.lastChild.className='review'
        }
        wrap.append(table)
        box.append(wrap)
      }
      list.append(box)
    }
    if(!shown)list.append(element('p','当前筛选条件下没有匹配项'))
    const count=s=>data.reports.filter(r=>r.status===s).length
    summary.textContent='MuJoCo '+data.version+' · 全部 '+data.reports.length+' · 通过 '+count('通过')+' · 需复核 '+count('需复核')+' · 失败 '+count('失败')+' · 显示 '+shown
  }
  async function scan(){
    if(refresh.disabled)return
    data=null
    list.replaceChildren()
    refresh.disabled=download.disabled=true
    summary.textContent='正在编译本地模型并检查物理参数…'
    try{
      const response=await post('/simready',{})
      const result=await response.json()
      if(!response.ok)throw Error(result.error)
      data=result
      render()
      download.disabled=false
    }catch(e){summary.textContent='检查失败 · '+e.message}
    finally{refresh.disabled=false}
  }
  refresh.onclick=scan
  search.oninput=issues.onchange=render
  download.onclick=()=>{
    const a=element('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
    a.download='SimReady.json'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  globalThis.simReady={
    accept:t=>/simready|物理资产|资产管理|资产检查/i.test(t)||
      (/检查|查看|扫描|查询|检测|哪些|多少|是否|核对|适合/.test(t)&&/资产|碰撞体|碰撞掩码|质量|密度|摩擦|惯量|物理参数|适合.*仿真|海绵.*碰撞/.test(t)),
    open(t=''){
      showPage('assetsPanel')
      if(t){
        search.value=aliases[Object.keys(aliases).find(k=>t.includes(k))]||t.match(/[a-z0-9_]+\.xml|cube_\w+|link\d+/i)?.[0]||''
        issues.checked=/只看异常|只看问题|哪些.*不适合/.test(t)
      }
      if(!data||t)return scan()
      render()
    }
  }
})()
