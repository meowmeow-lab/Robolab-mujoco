"""Local experiment planner, isolated workers and persistent measurements."""
import json
import diagnostics
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCENES = {'transparent':'透明物体', 'failures':'故障注入', 'clutter':'杂乱料箱', 'soft':'柔性物体'}
METHODS = {'baseline':'基础抓取', 'recovery':'失败恢复', 'position':'位置控制', 'force_limited':'限力控制'}
ACTIVE = {}
GUARD = threading.Lock()


def plan(text):
    if not isinstance(text,str) or not 0 < len(text) <= 450:
        raise ValueError('请输入实验要求')
    s = re.sub(r'\s+', '', text.lower())
    choices = [key for key,pat in [('soft','柔性|海绵|软体|软物|压缩率'),('transparent','透明|玻璃'),
                                  ('failures','故障注入|注入故障|注入抓取|滑落测试')] if re.search(pat,s)]
    if len(choices)>1:
        raise ValueError('请一次选择一个工况，分别创建实验。')
    scene = choices[0] if choices else 'clutter' if re.search('料箱|清箱|杂乱|乱序分拣',s) else None
    if not scene:
        raise ValueError('可测试杂乱料箱、透明物体、故障注入或柔性物体')
    counts = re.findall(r'(\d+|[一二两三四五六七八九十百]+)(?:次|轮|组|个场景|个种子)',s)
    if len(counts)>1 or re.search(r'[-.]\d+(?:次|轮|组)',s):
        raise ValueError('请明确一个整数轮数')
    num = counts[0].replace('两','二') if counts else '1'
    nums = {'一百':100}
    for i in range(1,100):
        a,b = divmod(i,10)
        d=' 一二三四五六七八九'
        nums[((d[a] if a>1 else '')+('十' if a else '')+d[b]).strip()] = i
    count = int(num) if num.isdecimal() else nums.get(num,0)
    if not 1<=count<=100:
        raise ValueError('每种策略支持 1 到 100 轮')
    seed = re.search(r'(?:seed|种子)(?:从|为|=|:|：)?(\d+)',s)
    seed = int(seed[1]) if seed else 0
    if seed>1000000:
        raise ValueError('起始种子最大为 1000000')
    k = re.search(r'(\d+(?:\.\d+)?)(?:kpa|千帕)',s)
    if k and (scene!='soft' or k[1] not in ('5','10','30')):
        raise ValueError('仅柔性场景支持 5、10、30 kPa')
    pair = ['position','force_limited'] if scene=='soft' else ['baseline','recovery']
    first = bool(re.search('位置控制' if scene=='soft' else '基础|基线|baseline',s))
    second = bool(re.search('限力' if scene=='soft' else '恢复|recovery',s))
    compare = bool(re.search('对比|比较|对照|两种策略',s)) or (first and second)
    methods = pair if compare else [pair[0] if first else pair[1]]
    return dict(scene=scene,methods=methods,seed=seed,count=count,kpa=int(k[1]) if k else 5)


def score(scene,r):
    if scene=='soft':
        return dict(ok=r['lifted'],reason='已抬起' if r['lifted'] else '未抬起')
    start,done,left,out = [set(r[k]) for k in ('start_ids','delivered_ids','remaining_ids','outside_ids')]
    if start != done|left|out or len(start)!=len(done)+len(left)+len(out):
        raise ValueError('物体 ID 验收不一致')
    issues=[]
    if not start: issues.append('无有效目标')
    if r['diverged']: issues.append('仿真发散')
    if left: issues.append('误报空箱' if r['stop_reason']=='bin reported empty' else '源箱有残留')
    if out: issues.append('物体在两箱外')
    return dict(ok=not issues,reason='、'.join(issues) or '全部到箱')


@contextmanager
def database(folder):
    folder.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(folder/'experiments.sqlite3',timeout=10)) as db, db:
        db.row_factory=sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS batches(
            id TEXT PRIMARY KEY,sid TEXT,created TEXT DEFAULT (datetime('now','localtime')),
            spec TEXT,status TEXT,error TEXT DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS trials(
            batch TEXT,idx INTEGER,payload TEXT,image TEXT,PRIMARY KEY(batch,idx))""")
        yield db


def worker(folder,uid,spec,event,lock):
    status,error='完成',''
    try:
        idx=0
        for seed in range(spec['seed'],spec['seed']+spec['count']):
            for method in spec['methods']:
                if event.is_set():
                    status='已停止'
                    return
                idx+=1
                info=dict(idx=idx,seed=seed,method=method)
                with GUARD:
                    ACTIVE[uid]['live']=info
                args=[spec['scene'],method,seed,spec['kpa']]
                cmd=[sys.executable,'-X','utf8','-u',str(ROOT/'experiment_worker.py'),json.dumps(args)]
                result=None
                image=None
                with subprocess.Popen(cmd,stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,
                                      text=True,encoding='utf8',cwd=ROOT) as proc:
                    timer=threading.Timer(600,proc.kill)
                    timer.daemon=True
                    timer.start()
                    try:
                        for line in proc.stdout:
                            if not line.startswith('{'): continue
                            data=json.loads(line)
                            if 'image' in data:
                                image=data['image']
                                with GUARD:
                                    ACTIVE[uid]['live']={**info,**data}
                            if 'result' in data:
                                r=data['result']
                                result={**info,**data,**score(spec['scene'],r)}
                        if proc.wait()!=0 or result is None:
                            raise RuntimeError('仿真进程异常或超时，请查看启动窗口')
                    finally:
                        timer.cancel()
                        if proc.poll() is None: proc.kill()
                with database(folder) as db:
                    db.execute('INSERT INTO trials VALUES(?,?,?,?)',
                               (uid,idx,json.dumps(result,allow_nan=False),image))
    except Exception as exc:
        status='异常'
        error=str(exc) if isinstance(exc,(RuntimeError,ValueError)) else type(exc).__name__
    finally:
        try:
            with database(folder) as db:
                db.execute('UPDATE batches SET status=?,error=? WHERE id=?',(status,error,uid))
        finally:
            with GUARD: ACTIVE.pop(uid,None)
            lock.release()


def handle(folder,body,lock):
    action=body.get('action')
    if action=='plan': return plan(body.get('task'))
    sid=body.get('session')
    if not isinstance(sid,str) or not re.fullmatch('[a-f0-9]{32}',sid):
        raise ValueError('请先选择对话')
    uid=body.get('id','')
    if not isinstance(uid,str): raise ValueError('无效实验编号')
    with database(folder) as db:
        def row(x):
            item=dict(x)
            item['spec']=json.loads(item['spec'])
            with GUARD:
                active=ACTIVE.get(item['id'])
                if item['status']=='运行中' and not active: item['status']='中断'
                if active: item['live']=active['live']
            return item
        if action=='list':
            return [row(x) for x in db.execute('SELECT * FROM batches WHERE sid=? ORDER BY rowid DESC LIMIT 100',(sid,))]
        if action=='start':
            spec=plan(body.get('task'))
        else:
            entry=db.execute('SELECT * FROM batches WHERE id=? AND sid=?',(uid,sid)).fetchone()
            if not entry: raise ValueError('本会话中未找到实验')
            item=row(entry)
            if action=='stop':
                with GUARD:
                    if uid in ACTIVE: ACTIVE[uid]['stop'].set()
                return dict(ok=True)
            if action=='status':
                item['trials']=[json.loads(t[0]) for t in db.execute(
                    'SELECT payload FROM trials WHERE batch=? ORDER BY idx',(uid,))]
                for t in item['trials']:
                    t['diagnosis']=diagnostics.explain(t)
                item['diagnosis']=diagnostics.analyze(item['spec'],item['trials'])
                if not item.get('live'):
                    frame=db.execute('SELECT image FROM trials WHERE batch=? ORDER BY idx DESC LIMIT 1',(uid,)).fetchone()
                    if frame: item['image']=frame[0]
                return item
            idx=body.get('idx')
            if type(idx)!=int: raise ValueError('请选择实验轮次')
            trial=db.execute('SELECT * FROM trials WHERE batch=? AND idx=?',(uid,idx)).fetchone()
            if not trial: raise ValueError('未找到轮次')
            if action=='frame': return dict(image=trial['image'])
            if action not in ('repeat','compare','validate'): raise ValueError('未知操作')
            t=json.loads(trial['payload'])
            spec=dict(scene=item['spec']['scene'],kpa=item['spec']['kpa'],methods=[t['method']],
                      count=1,seed=t['seed'],parent=uid,source=idx)
            if action in ('compare','validate'):
                option=diagnostics.candidate(t)
                if not option or item['status']=='运行中':
                    raise ValueError('此轮暂无可用的对照方案')
                spec['methods'].append(option)
                spec['comparison']=diagnostics.OPTIONS[option]
                if action=='validate':
                    # 从原批次之后取样，复测同一个方案时保留可复现的种子范围。
                    spec.update(seed=item['spec']['seed']+item['spec']['count'], count=5, validation=True)
        if not lock.acquire(False): raise ValueError('已有仿真运行中，请稍后再试')
        uid=uuid.uuid4().hex
        try:
            db.execute('INSERT INTO batches(id,sid,spec,status) VALUES(?,?,?,?)',(uid,sid,json.dumps(spec),'运行中'))
            db.commit()
            event=threading.Event()
            with GUARD: ACTIVE[uid]=dict(stop=event,live=None)
            threading.Thread(target=worker,args=(folder,uid,spec,event,lock),daemon=True).start()
        except Exception:
            with GUARD: ACTIVE.pop(uid,None)
            lock.release()
            raise
        return dict(id=uid)
