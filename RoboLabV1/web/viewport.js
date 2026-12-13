import * as T from 'three'
import {OrbitControls} from './vendor/OrbitControls.js'

// 保持 MuJoCo 的 Z 轴朝上。二进制网格只读一次，之后更新各刚体的世界位姿。
export function unpack(buffer){
  const headerSize=new DataView(buffer).getUint32(0,true)
  const header=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,headerSize)))
  let offset=4+headerSize
  for(const g of header.geoms){
    if(g.kind!=='mesh')continue
    g.vertices=new Float32Array(buffer,offset,g.count)
    offset+=g.count*4
    g.normals=new Float32Array(buffer,offset,g.count)
    offset+=g.count*4
  }
  if(offset!==buffer.byteLength)throw Error('三维模型数据不完整')
  return header
}

export function buildModel(model){
  const bodies=model.bodies.map(name=>Object.assign(new T.Group(),{name}))
  const pickable=[]
  for(const g of model.geoms){
    const body=bodies[g.body]
    let geometry
    if(g.kind==='mesh'){
      geometry=new T.BufferGeometry()
      geometry.setAttribute('position',new T.BufferAttribute(g.vertices,3))
      geometry.setAttribute('normal',new T.BufferAttribute(g.normals,3))
    }else if(g.kind==='box'){
      geometry=new T.BoxGeometry(...g.size.map(x=>x*2))
    }else{
      geometry=new T.PlaneGeometry(80,80)
    }
    const color=new T.Color().setRGB(...g.color.slice(0,3),T.SRGBColorSpace)
    if(body.name==='table')color.set(g.size[0]>.5?0xb4c1cd:0x566476)
    if(g.kind==='plane')color.set(0xd6dfea)
    const mesh=new T.Mesh(geometry,new T.MeshStandardMaterial({color,roughness:.64,metalness:.05}))
    mesh.position.fromArray(g.position)
    const [w,x,y,z]=g.rotation
    mesh.quaternion.set(x,y,z,w)
    mesh.castShadow=g.kind!=='plane'
    mesh.receiveShadow=true
    body.add(mesh)
    if(g.kind!=='plane')pickable.push(mesh)
  }
  function apply(pose){
    if(pose.length!==bodies.length)throw Error('仿真场景与模型不匹配，请刷新')
    pose.forEach(([x,y,z,w,qx,qy,qz],i)=>{
      bodies[i].position.set(x,y,z)
      bodies[i].quaternion.set(qx,qy,qz,w).normalize()
    })
  }
  return {bodies,pickable,apply}
}

export async function createView(canvas,push){
  const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:false})
  const response=await fetch('/scene.bin')
  if(!response.ok)throw Error('无法载入三维模型')
  const {bodies,pickable,apply}=buildModel(unpack(await response.arrayBuffer()))
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(42,1,.015,55)
  scene.background=new T.Color(0xe4ebf3)
  scene.fog=new T.Fog(0xe4ebf3,2.5,7)
  scene.add(...bodies)
  camera.up.set(0,0,1)
  const orbit=new OrbitControls(camera,canvas)
  orbit.minDistance=.13
  orbit.maxDistance=4.5
  orbit.maxPolarAngle=Math.PI*.495
  orbit.zoomToCursor=true
  renderer.setPixelRatio(Math.min(devicePixelRatio,2))
  renderer.shadowMap.enabled=true
  renderer.shadowMap.type=T.PCFShadowMap
  const sun=new T.DirectionalLight(0xfff6ec,2.05)
  sun.position.set(.9,-1.6,3.2)
  sun.target.position.set(.32,0,0)
  sun.castShadow=true
  Object.assign(sun.shadow.camera,{left:-1,right:1,top:1,bottom:-1,near:.1,far:6})
  sun.shadow.camera.updateProjectionMatrix()
  sun.shadow.mapSize.set(1536,1536)
  sun.shadow.normalBias=.001
  sun.shadow.bias=-.00015
  const fill=new T.HemisphereLight(0xf4faff,0xbacadd,1.58)
  fill.position.set(0,0,1)
  scene.add(sun,sun.target,fill)
  const grid=new T.GridHelper(1.2,24,0x607899,0x7790a8)
  grid.rotation.x=Math.PI/2
  grid.position.z=.0003
  grid.material.transparent=true
  grid.material.opacity=.24
  grid.material.depthWrite=false
  bodies.find(b=>b.name==='table').add(grid)
  const axes=bodies.map(b=>{
    const axis=new T.AxesHelper(.077)
    axis.visible=false
    b.add(axis)
    return axis
  })
  const marks=new T.Group()
  scene.add(marks)
  const dot=new T.SphereGeometry(.004,10,8)
  const hot=new T.MeshBasicMaterial({color:0xff4a00,depthTest:false})
  const info=document.querySelector('#selection')
  const joints=document.querySelector('#jointValues')
  const angles=Array.from({length:7},(_,i)=>{
    const item=document.createElement('span')
    const value=document.createElement('b')
    item.append('J'+(i+1)+' ',value)
    joints.append(item)
    return value
  })
  const labels={cube_red:'红色方块',cube_blue:'蓝色方块',cube_yellow:'黄色方块',cube_green:'绿色方块',
    hand:'夹爪',left_finger:'左指',right_finger:'右指',target_zone:'目标台',table:'工作台',link0:'基座'}
  let selected=null,frame=null,scheduled=false
  function render(){
    if(!frame||scheduled||canvas.hidden)return
    scheduled=true
    requestAnimationFrame(()=>{
      scheduled=false
      if(!canvas.hidden)renderer.render(scene,camera)
    })
  }
  function resize(){
    const {clientWidth:w,clientHeight:h}=canvas
    if(!w||!h)return
    renderer.setSize(w,h,false)
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    render()
  }
  new ResizeObserver(resize).observe(canvas)
  orbit.addEventListener('change',render)
  function reset(mode='showcase'){
    if(mode==='overhead'){
      orbit.target.set(.42,0,0)
      camera.position.set(.42,-.0001,1.55)
    }else{
      orbit.target.set(.32,-.03,.30)
      camera.position.set(1.5,.73,1.15)
    }
    orbit.update()
    render()
  }
  function select(body){
    selected=body
    for(const mesh of pickable)mesh.material.emissive.set(mesh.parent===body?0x104174:0)
    describe()
    render()
  }
  function describe(){
    info.hidden=!selected
    if(!selected)return
    const name=labels[selected.name]||selected.name.replace('link','连杆 ')
    info.textContent=name+' · XYZ '+selected.position.toArray().map(n=>Math.round(n*1000)).join(' / ')+' mm'
  }
  let down,drag=null
  const arrow=new T.ArrowHelper(new T.Vector3(1,0,0),new T.Vector3(),.1,0xff7e21)
  arrow.visible=false
  scene.add(arrow)
  function pointerRay(e){
    const rect=canvas.getBoundingClientRect(),ray=new T.Raycaster()
    ray.setFromCamera(new T.Vector2(2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height),camera)
    return ray
  }
  function endDrag(){
    drag=null
    orbit.enabled=true
    arrow.visible=false
    render()
  }
  canvas.addEventListener('pointerdown',e=>{
    down=[e.clientX,e.clientY]
    if(!frame?.debug||!e.shiftKey||e.button!==0)return
    const hit=pointerRay(e).intersectObjects(pickable,false)[0]
    const body=hit?.object.parent
    if(!body?.name.startsWith('cube_'))return
    select(body)
    drag={body,origin:hit.point,plane:new T.Plane(new T.Vector3(0,0,1),-hit.point.z)}
    orbit.enabled=false
    canvas.setPointerCapture(e.pointerId)
    e.stopImmediatePropagation()
  },true)
  canvas.addEventListener('pointermove',e=>{
    if(!drag)return
    const point=pointerRay(e).ray.intersectPlane(drag.plane,new T.Vector3())
    if(!point)return
    const delta=point.sub(drag.origin).clampLength(0,.2)
    arrow.visible=delta.length()>.005
    if(arrow.visible){
      arrow.position.copy(drag.origin)
      arrow.setDirection(delta.clone().normalize())
      arrow.setLength(delta.length())
    }
    drag.delta=delta
    render()
  })
  canvas.addEventListener('pointercancel',endDrag)
  canvas.addEventListener('pointerup',e=>{
    if(drag){
      const d=drag.delta
      if(d&&d.length()>.005)push({color:drag.body.name.slice(5),dx:d.x*10,dy:d.y*10})
      endDrag()
      return
    }
    if(e.button!==0||!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>4)return
    select(pointerRay(e).intersectObjects(pickable,false)[0]?.object.parent||null)
  })
  canvas.addEventListener('dblclick',()=>reset(document.querySelector('#camera').value))
  function update(msg){
    apply(msg.pose)
    if(!frame||msg.camera!==frame.camera)reset(msg.camera)
    frame=msg
    axes.forEach((axis,i)=>axis.visible=msg.axes&&bodies[i].name!=='showcase_target')
    marks.visible=msg.contacts
    if(msg.contacts){
      while(marks.children.length<msg.points.length)marks.add(new T.Mesh(dot,hot))
      marks.children.forEach((m,i)=>{
        m.visible=i<msg.points.length
        if(m.visible)m.position.fromArray(msg.points[i])
      })
    }
    angles.forEach((el,i)=>el.textContent=msg.joints[i].toFixed(1)+'°')
    describe()
    render()
  }
  resize()
  reset()
  return {update,reset,resize,end(){endDrag();if(frame)frame.debug=false}}
}
