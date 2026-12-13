<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>RoboLab · 任务回放</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#10171e;color:#eef4ef;font:15px system-ui,"Microsoft YaHei",sans-serif}main{max-width:1100px;margin:auto;padding:4vw}header,footer,.line{display:flex;align-items:center;justify-content:space-between;gap:12px}header{border-bottom:1px solid #40505b;padding:0 0 22px}b{font:600 16px monospace;color:#90ecc6}small{color:#a1b3bf}h1{font-size:clamp(22px,3vw,34px);margin:34px 0 10px}section{display:grid;grid-template-columns:1fr 1.25fr;gap:16px;margin:26px 0}article{background:#19242f;border:1px solid #32424e;border-radius:16px;padding:24px;min-width:0}h2{font-size:15px;margin:0 0 24px}button{cursor:pointer;background:#90ecc6;color:#10171e;border:0;border-radius:8px;padding:10px 18px;font-weight:bold}input{flex:1;accent-color:#90ecc6;min-width:20px}.bar{height:7px;margin:8px 0 18px;border-radius:8px}#tower{display:flex;flex-direction:column-reverse;align-items:center;border-bottom:3px solid #78919e;height:159px;margin:10px 0 12px;background:repeating-linear-gradient(0deg,#273441 0 1px,transparent 1px 39px)}#tower strong{height:35px;margin:2px;width:90px;border-radius:6px;color:#121b26;display:grid;place-items:center}#log{overflow:auto;height:403px}details{border-left:2px solid #496473;padding:10px 12px;margin-bottom:6px;background:#15202a}summary{cursor:pointer;font:14px monospace}pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#aec1d2}#state{color:#ffcb77}@media(max-width:700px){section{display:block}article{margin-bottom:12px}header{flex-wrap:wrap}}
</style><main><header><b>◈ ROBOLAB / 02</b><small id=tag></small><span id=state></span></header><h1 id=goal></h1><small id=note></small>
<section><article><h2>首次观察 · 到目标台的距离</h2><div id=bars></div><div id=tower></div><center><small>已验收层 · 底部为目标台</small></center></article>
<article><h2>工具调用记录　<small>点击展开参数和结果</small></h2><div id=log></div></article></section>
<footer><button id=play>回放</button><input id=range type=range min=0><small id=step></small></footer></main>
<script>
const d=RECORD_HERE, $=id=>document.getElementById(id), E=d.events, color={blue:'#75adff',green:'#74e0af',red:'#ff837b',yellow:'#ffd262'},cn={blue:'蓝',red:'红',green:'绿',yellow:'黄'};
$('goal').textContent=d.goal;$('tag').textContent=d.mode+' / '+d.engine+' / SEED '+d.seed;
$('note').textContent=(d.mode.includes('离线')?'合成距离，仅演练工具逻辑。':'相机用于选块，仿真真值用于验收。')+(E.some(e=>e.tool==='fault')?' 含人为注入的执行前超时。':'');
$('range').max=E.length;
function draw(n){
$('range').value=n;$('step').textContent=n+' / '+E.length;$('state').textContent=n===E.length?d.status:'回放中';
for(let id of ['log','bars','tower'])$(id).replaceChildren();
let stack=[];
E.slice(0,n).forEach((e,i)=>{
if(e.tool==='observe')for(let [c,v] of Object.entries(e.result).sort((a,b)=>a[1]-b[1])){
let row=document.createElement('div');row.className='line';row.textContent=cn[c]+'色　'+v+' mm';let bar=document.createElement('div');bar.className='bar';bar.style.background=color[c];bar.style.width=100*v/Math.max(1,...Object.values(e.result))+'%';$('bars').append(row,bar)}
if(e.tool==="verify")stack=e.ok?e.args.expected:[];
let box=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=(e.ok?'✓ ':'! ')+(i+1)+'  '+e.tool+'  · '+e.ms+' ms';s.style.color=e.ok?'#96e8c7':'#ffbb79';p.textContent=JSON.stringify([e.args,e.result],null,2);box.append(s,p);box.open=i===n-1;$('log').append(box)});
for(let c of stack){let x=document.createElement('strong');x.style.background=color[c];x.textContent=cn[c];$('tower').append(x)}
$('log').scrollTop=$('log').scrollHeight}
let timer;function stop(){clearInterval(timer);timer=null;$('play').textContent='回放'}
$('range').oninput=e=>{stop();draw(+e.target.value)};$('play').onclick=()=>{if(timer)return stop();let i=0;draw(i);$('play').textContent='暂停';timer=setInterval(()=>{draw(++i);if(i>=E.length)stop()},750)};draw(E.length)
</script></html>
