"""RoboLab | MuJoCo only, Python 3.10+. No SDK required."""
import argparse
import agent_rounds
import uuid
import re
import json
import math
import os
import random
import sys
import time
from contextlib import ExitStack
from getpass import getpass
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent
CN = dict(zip(("red","green","blue","yellow"), "红绿蓝黄"))
DEFAULT = "避开红色，选离目标台最近的两块，近的在下，远的在上"
URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
TOOLS = {}

def tool(name, description, **fields):
    def register(fn):
        schema = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
        TOOLS[name] = (fn, dict(type="function", function=dict(name=name, description=description, parameters=schema)))
        return fn
    return register

class Refuse(ValueError):
    pass

def check(ok, message):
    if not ok:
        raise Refuse(message)

def colors(seq):
    check(type(seq) is list and all(type(c) is str and c in CN for c in seq) and len(seq)==len(set(seq)), "颜色不存在或重复")
    return seq

class Bench:
    """Deterministic test double. No physics or model."""
    label = "离线逻辑演练"
    def __init__(self, seed):
        rng = random.Random(seed)
        self.scene = {c:round(rng.uniform(80,430),2) for c in CN}
        self.done = []
    def scan(self):
        return {c:d for c,d in self.scene.items() if c not in self.done}
    def place(self,c):
        self.done.append(c)
        return True
    def verify(self, expected):
        return self.done == expected

class Physics:
    label = "MuJoCo · RGB-D"
    def __init__(self, seed, viewer, stack, project):
        check((project/"src/pickplace/task.py").is_file(), "找不到原项目，请通过 --project 指定 franka-pick-place-main 路径")
        sys.path.insert(0, str(project / "src"))
        import mujoco
        import numpy as np
        from pickplace.scene import SceneHandles, load_model, reset_episode
        from pickplace.perception import OverheadCamera
        from pickplace.task import PickPlaceTask
        model = load_model()
        self.model = model
        self.data = mujoco.MjData(model)
        self.h = SceneHandles.from_model(model)
        reset_episode(model,self.data,self.h,np.random.default_rng(seed))
        cam = OverheadCamera(model)
        stack.callback(cam.close)
        self.on_phase = None
        def phase(stage, color, data):
            if self.on_phase:
                self.on_phase(stage.name, color, float(data.time))
        self.task = PickPlaceTask(model,self.data,self.h,cam,on_phase=phase)
        self.viewer = None
        if viewer:
            import mujoco.viewer
            self.viewer = stack.enter_context(mujoco.viewer.launch_passive(model,self.data))
            self.start = time.perf_counter()-self.data.time
            self.task.arm.callbacks.append(self.sync)
        self.task.arm.move_joints(self.task.q_observe,self.task.cfg.observe_move_time)

    def sync(self, model, data):
        check(self.viewer.is_running(),"窗口已关闭")
        self.viewer.sync()
        time.sleep(max(0,self.start+data.time-time.perf_counter()))

    def scan(self):
        # 原项目的 RGB-D 检测器过滤目标台，距离单位 mm。
        det = self.task._detect(list(CN))
        return {c:round(math.dist(d.position[:2],self.h.target_xy)*1000,2) for c,d in det.items()}

    def place(self,c):
        # 共享同一个 task 保留 stack_height，底层仍有原有重试。
        if self.viewer:
            self.start = time.perf_counter()-self.data.time
        entry = self.task.run((c,)).cubes[c]
        self.task.arm.step(0.5)
        self.attempts = int(entry.attempts)
        return bool(entry.placed)

    def verify(self, expected):
        from pickplace.scene import CUBE_HALF_SIZE, TARGET_PAD_TOP, TARGET_HALF_SIZE
        # 真值只用于独立验收，绝不用于选块。
        self.measurements = []
        for i,c in enumerate(expected):
            p = self.data.xpos[self.h.cube_bodies[c]]
            z = TARGET_PAD_TOP + (2*i+1)*CUBE_HALF_SIZE
            inside = bool(max(abs(p[:2]-self.h.target_xy)) <= TARGET_HALF_SIZE)
            passed = inside and bool(abs(p[2]-z)<0.01)
            self.measurements.append(dict(color=c,level=i+1,inside=inside,ok=passed,
                target_mm=round(float(z)*1000,2),actual_mm=round(float(p[2])*1000,2)))
        return all(x["ok"] for x in self.measurements)

ARRAY = dict(type="array",items=dict(type="string",enum=list(CN)),uniqueItems=True,maxItems=4)
@tool("observe","观察台外方块，返回颜色及到目标台中心的水平距离，单位毫米。")
def observe(run):
    run.selection = run.scene = None
    for attempt in (1,2):
        scene = run.env.scan()
        if set(scene)==set(CN) and all(math.isfinite(v) and v>=0 for v in scene.values()):
            run.scene = scene
            return scene
        run.log("incomplete",{"attempt":attempt},list(scene),time.perf_counter(),False)
    raise Refuse("连续两次未完整识别四块，停止规划")

@tool("rank","排除禁用色，按距离选前 count 个，从下到上返回。",exclude=ARRAY,
      direction=dict(type="string",enum=["near","far"]),count=dict(type="integer",minimum=1,maximum=4))
def rank(run,exclude,direction,count):
    check(run.scene is not None,"先观察")
    blocked = set(colors(exclude)) | run.forbidden
    candidates = [c for c in run.scene if c not in blocked]
    check(type(count) is int and count>0,"数量必须是正整数")
    check(count<=len(candidates), f"仅剩 {len(candidates)} 块可选，无法选取 {count} 块")
    check(type(count) is int and 1<=count<=len(candidates) and direction in ("near","far"),"数量不足或排序无效")
    run.selection = sorted(candidates,key=lambda c:(run.scene[c] * (1 if direction=="near" else -1),c))[:count]
    return run.selection

@tool("submit","提交固定台堆叠顺序，底到顶；调用过 rank 必须保持其选择。",order=ARRAY)
def submit(run,order):
    check(run.scene and colors(order) and set(order)<=set(run.scene),"须先观察并选择有效方块")
    check(run.selection is None or order==run.selection,"与距离工具结果冲突")
    check(not set(order).intersection(run.forbidden),"包含本地禁用色")
    run.plan = order.copy()
    return order

@tool("decline","不支持、缺失或有歧义时终止。",reason=dict(type="string"))
def decline(run,reason):
    check(type(reason) is str and bool(reason.strip()),"拒绝原因不能为空")
    raise Refuse(reason[:150])

class Run:
    def __init__(self,env,forbidden=(),sink=None):
        self.env,self.forbidden = env,set(forbidden)
        self.scene = self.plan = self.selection = None
        self.events,self.done = [],[]
        self.memory = []
        self.id = uuid.uuid4().hex
        self.started = time.perf_counter()
        self.sink,self.locked,self.failed = sink,False,False
        if isinstance(env,Physics):
            env.on_phase = lambda phase,c,ts:self.log("phase",{"color":c},
                {"phase":phase,"sim_s":round(ts,3)},time.perf_counter())

    def log(self,name,args,result,start,ok=True):
        now=time.perf_counter()
        item=dict(v=1,task_id=self.id,seq=len(self.events)+1,t_ms=round((now-self.started)*1000),
                  tool=name,args=args,result=result,ms=round((now-start)*1000),ok=bool(ok))
        self.events.append(item)
        if self.sink:
            self.sink(item)
        return result

    def call(self,name,args):
        t=time.perf_counter()
        try:
            check(not self.failed and self.plan is None,"任务已经提交或中止")
            check(type(name) is str and name in TOOLS,"工具不在白名单")
            fn,spec=TOOLS[name]
            check(type(args) is dict and set(args)==set(spec["function"]["parameters"]["required"]),"工具参数不匹配")
            return self.log(name,args,fn(self,**args),t)
        except Refuse as exc:
            self.failed=True
            self.log("reject",{"tool":name if isinstance(name,str) and name in TOOLS else "unknown"},str(exc),t,False)
            raise

    def execute(self,inject=False):
        check(self.plan and not self.locked and not self.failed,"无有效计划或重复执行")
        self.locked=True
        for c in self.plan:
            for attempt in (1,2):
                t=time.perf_counter()
                scene=self.env.scan()
                self.log("rescan",{"attempt":attempt},scene,t)
                if c not in scene or not math.isfinite(scene[c]):
                    self.log("fault",{"color":c},"下发前未定位目标，重新观察一次",t,False)
                    scene=self.env.scan()
                    self.log("rescan",{"attempt":attempt,"recovery":True},scene,t)
                check(c in scene and math.isfinite(scene[c]),"复查仍未定位目标，停止后续动作")
                t=time.perf_counter()
                if inject:
                    inject=False
                    self.log("fault",{"color":c},"演示注入：下发前超时，重新观察",t,False)
                    continue
                info=dict(color=c,attempt=attempt)
                self.log("dispatch",info,"开始抓取",t)
                try:
                    ok=self.env.place(c)
                except Refuse:
                    raise
                except Exception as exc:
                    self.log("unknown",info,type(exc).__name__,t,False)
                    # 下发后不可重发，核对结果仅供复盘。
                    try:
                        seen=self.env.scan()
                        matched=self.env.verify(self.done+[c])
                        self.log("reconcile",{"color":c},dict(visible=list(seen),matched=bool(matched)),t)
                    except Exception:
                        self.log("reconcile",{},"无法核对",t,False)
                    raise Refuse("动作已下发，结果需核查，禁止重发") from exc
                check(type(ok) is bool,"动作状态未知，禁止重发")
                self.log("pick_place",dict(**info,grip_attempts=getattr(self.env,"attempts",None)),ok,t,ok)
                if ok:
                    break
                check(not self.env.verify(self.done+[c]),"动作反馈冲突，需核查")
            check(ok,"重试耗尽")
            t=time.perf_counter()
            expected=self.done+[c]
            passed=self.env.verify(expected)
            self.log("verify",dict(expected=expected,measurements=getattr(self.env,"measurements",[])),bool(passed),t,passed)
            check(passed,"层高或位置异常，停止后续动作")
            self.done=expected

def ask(messages,key,model):
    payload=dict(model=model,messages=messages,tools=[spec for fn,spec in TOOLS.values()],tool_choice="auto")
    req=Request(URL,json.dumps(payload).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+key})
    with urlopen(req,timeout=60) as r:
        return json.load(r)["choices"][0]["message"]

def planning_args(name, raw):
    """只纠正调用格式。颜色、禁用项和可用数量仍由工具做最终校验。"""
    try:
        args = json.loads(raw)
    except (ValueError, TypeError):
        return None, "参数必须是合法的 JSON 对象"
    required = TOOLS[name][1]["function"]["parameters"]["required"]
    if not isinstance(args, dict) or set(args) != set(required):
        return None, "仅填写这些参数：" + (", ".join(required) or "无参数，使用 {}")
    if name == "rank":
        if type(args["count"]) is not int or args["direction"] not in ("near", "far"):
            return None, "count 使用整数，direction 使用 near 或 far，保持原数量和方向"
    return args, None


def verified_history(folder, ids):
    """从本地验收日志重建上下文，网页只提交任务 ID。"""
    history=[]
    error="对话记录缺失或未通过验收，请新建对话"
    check(len(ids)<=4 and len(set(ids))==len(ids),error)
    for uid in ids:
        check(re.fullmatch("[a-f0-9]{32}",uid),error)
        path=folder/(uid+".jsonl")
        check(not path.is_symlink(),error)
        try:
            events=[json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
            first,last=events[0],events[-1]
            order=colors(last["result"]["verified"])
            check(all(e["task_id"]==uid for e in events) and first["tool"]=="start"
                  and first["result"]["planner"]=="ark" and first["result"]["mode"]==Physics.label
                  and last["tool"]=="finish" and last["ok"] is True and order
                  and last["result"]["plan"]==order and last["result"]["exit_code"]==0
                  and any(e["tool"]=="approved" and e["result"]==order for e in events)
                  and any(e["tool"]=="verify" and e["ok"] and e["args"]["expected"]==order for e in events),error)
            rank_args=next((e["args"] for e in reversed(events) if e["tool"]=="rank"),None)
            excluded=set(colors(first["result"]["forbidden"]))
            direction=None
            if rank_args:
                excluded.update(colors(rank_args["exclude"]))
                direction=rank_args["direction"]
                check(direction in ("near","far"),error)
            history.append(dict(order=order,excluded=sorted(excluded),direction=direction))
        except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
            raise Refuse(error) from exc
    return history


def followup_order(run,command):
    """对明确的复用顺序、倒序、去色指令做独立校验。"""
    text=re.sub(r"[\s，。！？,！!、]","",command)
    if re.search(r"刚才|上次|上轮|上一轮|前一次|之前的|再来一次|再来一遍|照旧|^(倒过来|反过来|倒序|逆序)$",text):
        check(run.memory,"当前对话还没有成功任务，请先指定抓取顺序或排序条件")
    if not run.memory:
        return None
    match=re.fullmatch(
        r"(?:还是|再)?(?:按照|按|照着|沿用|重复|保持|照)?(?:刚才|上次|上轮|上一轮|之前)(?:的)?(?:抓取)?顺序"
        r"(?:再来一次|再来一遍|抓取|堆叠)?(?:但(?:是)?)?(?:这次)?"
        r"(?:(倒过来|反过来|倒序|逆序)|(?:去掉|排除|跳过|不要抓|不要|避开|移除)([红绿蓝黄])色?(?:方块)?)?",text)
    reverse=text in ("倒过来","反过来","倒序","逆序","把上次的顺序倒过来","把刚才的顺序反过来")
    if not match and not reverse and text not in ("再来一次","再来一遍","照旧","和上次一样","和刚才一样"):
        return None
    order=run.memory[-1]["order"].copy()
    if reverse or (match and match[1]):
        order.reverse()
    if match and match[2]:
        omit=parse_order(match[2])[0]
        order=[c for c in order if c!=omit]
    check(order,"去除指定颜色后没有剩余方块，请重新指定任务")
    return order


def plan_ark(run,command,provider):
    expected=followup_order(run,command)
    prompt="""只用工具完成固定台叠方块。每次只发一个调用。先 observe，再根据返回值判断。
距离题必须用 rank，near 近到远，far 远到近。指定颜色顺序也必须先 observe，随后跳过 rank 并调用 submit，底到顶。
只支持单塔、每色一个。并排、原地放置、未知颜色、条件矛盾或无法满足时 decline，不可替换条件。
本地额外禁止颜色 """ + str(sorted(run.forbidden))
    if run.memory:
        prompt+="\n以下是本次对话已验收任务，从旧到新。order 为底到顶，excluded 为当时排除的颜色，direction 为当时排序方向。只在追问时参考，独立新指令不继承旧限制。每轮场景重置，必须重新 observe。复用顺序时直接按颜色 submit，不要按新距离重排。"+json.dumps(run.memory)
        if expected:
            prompt+="\n本次明确要求的底到顶顺序为 "+json.dumps(expected)
    messages=[dict(role="system",content=prompt),dict(role="user",content=command)]
    agent_rounds.add_context(messages,getattr(run,'dialog',[]))
    retry_tool = None
    corrected = False
    for turn in range(6):
        t=time.perf_counter()
        msg=provider(messages)
        check(isinstance(msg,dict),"模型响应格式不正确")
        calls=msg.get("tool_calls") or []
        check(isinstance(calls,list) and len(calls)==1,"模型未返回单个工具调用，请使用支持 Function Calling 的模型")
        call=calls[0]
        check(isinstance(call,dict) and isinstance(call.get("function"),dict)
              and isinstance(call.get("id"),str) and call["id"],"模型工具调用缺少有效标识或函数")
        fn=call["function"]
        check(isinstance(fn.get("name"),str) and fn["name"] in TOOLS,"模型选择了不支持的工具")
        name=fn["name"]
        run.log("ark",{"turn":turn+1},name,t)
        check(not retry_tool or name==retry_tool,"纠错时切换了工具，停止规划")
        args,error=planning_args(name,fn.get("arguments"))
        if not error and name=="submit" and run.selection is not None and args["order"]!=run.selection:
            # Only allow repair of a permutation, never a change of membership.
            if (isinstance(args["order"],list) and all(isinstance(v,str) for v in args["order"])
                    and sorted(args["order"])==sorted(run.selection)):
                error="顺序与 rank 结果不符。按底到顶提交 "+json.dumps(run.selection)
        if error:
            if corrected or turn==5 or name=="decline" or not isinstance(fn.get("arguments"),str):
                run.log("reject",{"tool":name},error,t,False)
                raise Refuse(error)
            retry_tool=name
            corrected=True
            run.log("repair",{"tool":name},error,t,False)
            result={"error":error,"retry":"仅根据错误修正当前工具参数，保留用户的所有条件，重新调用 "+name}
        else:
            if expected and name=="submit":
                check(args["order"]==expected,"计划与要求沿用的顺序不符，已停止")
            if name in ("rank","submit") and run.scene is None:
                run.log("prerequisite",{"before":name},"自动补充场景观察",t)
                run.call("observe",{})
            result=run.call(name,args)
            if retry_tool:
                run.log("repaired",{"tool":name},"参数校验通过",t)
                retry_tool=None
        if run.plan:
            return
        messages.extend([dict(role="assistant",content=msg.get("content") or "",tool_calls=calls),dict(role="tool",tool_call_id=call["id"],content=json.dumps(result))])
    raise Refuse("达到六轮调用上限")

def report(run,args,status):
    import datetime
    path=args.out/(run.id+".html")
    record=dict(task_id=run.id,mode=run.env.label,seed=args.seed,goal=args.command,status=status,
                events=run.events,plan=run.plan or [],engine="本地工具" if run.events[0]["result"].get("route")=="local" else ("方舟" if args.ark else "本地规则"))
    raw=json.dumps(record,ensure_ascii=False).replace("<","\\u003c")
    path.write_text((ROOT/"trace.tpl").read_text(encoding="utf8").replace("RECORD_HERE",raw),encoding="utf8")
    print(path,file=sys.stderr)
    if args.open:
        import webbrowser
        webbrowser.open(path.as_uri())

def parse_order(raw):
    mapping={v:k for k,v in CN.items()}
    return colors([mapping.get(c) for c in raw.strip()])

def plan(run,a,provider=None):
    if provider:
        plan_ark(run,a.command,provider)
    else:
        run.call("observe",{})
        order=a.order or run.call("rank",dict(exclude=a.avoid,direction="far" if a.far else "near",count=a.count))
        run.call("submit",dict(order=order))
    if not provider or a.command==DEFAULT:
        direction=-1 if a.far else 1
        expected=a.order or sorted((c for c in run.scene if c not in run.forbidden),
                                    key=lambda c:(direction*run.scene[c],c))[:a.count]
        if run.plan!=expected or (not a.order and (len(expected)!=a.count or run.selection!=expected)):
            run.failed=True
            raise Refuse("计划未通过独立复核")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    default=ROOT.parent
    p.add_argument("--project",type=Path,default=default)
    p.add_argument("--out",type=Path,default=ROOT/"runs")
    p.add_argument("--seed",type=int,default=3)
    p.add_argument("--frames",action="store_true",help="Capture simulation keyframes for web replay")
    p.add_argument("--live",action="store_true",help="Stream showcase JPEGs between JSONL events")
    p.add_argument("--web3d",action="store_true",help="Stream MuJoCo body transforms")
    p.add_argument("--debug-scene",action="store_true")
    p.add_argument("--scene-preview",action="store_true")
    p.add_argument("--web-confirm",action="store_true",help="Wait for web approval of the submitted plan")
    p.add_argument("--auto-simulation",action="store_true")
    p.add_argument("--chat-id",default="")
    p.add_argument("--memory-ids",default="")
    p.add_argument("--command",help="自定义中文任务，需 --ark")
    p.add_argument("--avoid",choices=list(CN),action="append",default=[])
    p.add_argument("--count",type=int,default=2)
    p.add_argument("--order",help="从下往上，例 蓝红")
    for flag in ("far","physics","viewer","ark","inject","preview","open","jsonl"):
        p.add_argument("--"+flag,action="store_true")
    a=p.parse_args()
    a.physics=a.physics or a.viewer
    if a.web_confirm and not (a.live and a.ark and a.jsonl and not a.preview):
        p.error("Web confirmation requires live Agent mode")
    if a.live and not (a.physics and a.frames and a.jsonl):
        p.error("--live requires --physics --frames --jsonl")
    if a.order is not None:
        if a.ark or a.count!=2 or a.far or not a.order.strip():
            p.error("指定顺序不可为空或与排序及方舟参数混用")
        try:
            a.order=parse_order(a.order)
        except Refuse as exc:
            p.error(str(exc))
    if a.command is not None and (not a.ark or not a.command.strip()):
        p.error("自定义指令需 --ark 且不能为空")
    if a.ark and (a.far or a.count!=2):
        p.error("请在中文指令中指定数量与方向")
    provider=None
    model=None
    spec=None
    if a.ark:
        a.command=a.command or DEFAULT
        if a.web_confirm:
            try:
                spec=agent_rounds.simple(a.command)
            except ValueError as exc:
                p.error(str(exc))
        model=os.getenv("ARK_MODEL")
        key=os.getenv("ARK_API_KEY")
        if not model and not key:
            from ark_config import read_config
            model,key=read_config()
        if not a.jsonl:
            model=model or input("方舟模型 ID：").strip()
            key=key or getpass("API Key（隐藏）：").strip()
        if not spec and (not key or not model):
            p.error("请设置 ARK_MODEL 与 ARK_API_KEY")
        provider=lambda history:ask(history,key,model)
        if a.command==DEFAULT and "red" not in a.avoid:
            a.avoid.append("red")
        if re.search("旁边|并排|原地|移动到左|移动到右",a.command) and not a.web_confirm:
            p.error("只支持固定台堆叠")
        # 对明确的单色排除额外加锁，任意中文仍需确认。
        for char in re.findall(r"(?:避开|跳过|排除|去掉|移除|不要抓|不要|别动|不要动)([红绿蓝黄])",a.command):
            a.avoid.extend(parse_order(char))
    elif a.order:
        a.command="底到顶 "+"".join(CN[c] for c in a.order)
    else:
        a.avoid=a.avoid or ["red"]
        a.command=f"避开{''.join(CN[c] for c in a.avoid)}色，按距离从{'远到近' if a.far else '近到远'}取 {a.count} 块堆叠"
    a.avoid=sorted(set(a.avoid))
    a.out.mkdir(parents=True,exist_ok=True)
    with ExitStack() as stack:
        try:
            env=Physics(a.seed,a.viewer,stack,a.project) if a.physics else Bench(a.seed)
        except Exception as exc:
            p.error("仿真初始化失败，请检查 --project 和原 Python 环境。"+str(exc))
        renderer = None
        if a.frames and a.physics:
            import mujoco
            from PIL import Image
            renderer = mujoco.Renderer(env.model, height=480, width=768)
            stack.callback(renderer.close)
            if a.live:
                from sim_view import SimView, StopSimulation
                view = SimView(env, renderer, stack, a.web3d)
                if a.debug_scene:
                    try:
                        view.start(paused=True)
                        while True:
                            env.task.arm.step(.01)
                    except StopSimulation:
                        return 0
                view.draw()
                if a.scene_preview:
                    return 0
        def sink(item):
            if a.live and a.web3d and item["tool"]=="finish":
                view.control=None
                view.draw()
            if renderer and item["tool"] in ("observe","phase","verify","finish"):
                renderer.update_scene(env.data,camera="showcase")
                filename = f'{item["task_id"]}-{item["seq"]}.jpg'
                Image.fromarray(renderer.render()).save(a.out/filename,quality=90)
                item["frame"] = filename
            line=json.dumps(item,ensure_ascii=False,allow_nan=False)
            stream.write(line+"\n")
            stream.flush()
            print(line if a.jsonl else f'{item["seq"]:02} {item["tool"]:12} {item["result"]}',flush=True)
        run=Run(env,a.avoid,sink)
        stream=stack.enter_context((a.out/(run.id+".jsonl")).open("w",encoding="utf8"))
        start=run.started
        run.log("start",{},dict(goal=a.command,seed=a.seed,forbidden=a.avoid,mode=env.label,
                planner="ark" if a.ark else "rules",route="local" if spec else ("ark" if a.ark else "rules"),model=None if spec else model,inject=a.inject),start)
        execution_start=None
        status="中止"
        code=1
        try:
            if a.web_confirm:
                check(not re.search("旁边|并排|原地|移动到左|移动到右",a.command),"只支持固定台堆叠")
                if a.memory_ids:
                    run.memory=verified_history(a.out,a.memory_ids.split(","))
                    run.log("memory",{"ids":a.memory_ids.split(",")},run.memory,start)
            if spec:
                agent_rounds.direct(run,spec)
            else:
                if a.chat_id:
                    dialog=agent_rounds.recent(a.out.resolve(),a.chat_id,skip_current=True)
                    run.dialog=dialog
                plan(run,a,provider)
            if a.preview:
                status="仅预览"
            else:
                if a.web_confirm:
                    automatic=bool(a.auto_simulation and spec and a.physics and a.live)
                    if not automatic:
                        run.log("approval",{},run.plan,start)
                        decision=sys.stdin.readline().strip()
                        check(decision=="approve:"+run.id,"已取消或确认超时，未执行抓取")
                    run.log("approved",{"automatic":automatic},run.plan,time.perf_counter())
                elif a.ark and a.command!=DEFAULT:
                    check(not a.jsonl and sys.stdin.isatty(),"自定义指令需交互确认，可使用 --preview")
                    print("底到顶："," → ".join(CN[c] for c in run.plan))
                    check(input("核对条件后输入 y 执行：").strip().lower()=="y","已取消")
                if a.live:
                    view.start()
                execution_start=env.data.time if a.physics else None
                run.execute(a.inject)
                status="仿真验收通过" if a.physics else "离线逻辑通过"
            code=0
        except Refuse as exc:
            status=str(exc)
        except HTTPError as exc:
            status=f"方舟 HTTP {exc.code}，检查模型工具权限、额度和请求参数"
        except KeyboardInterrupt:
            status="手动中断，请核查现场"
        except Exception as exc:
            status="用户停止仿真" if a.live and isinstance(exc, StopSimulation) else "执行异常 "+type(exc).__name__
        finally:
            seconds=round(env.data.time-execution_start,4) if execution_start is not None else None
            run.log("finish",{},dict(status=status,sim_seconds=seconds,verified=run.done,plan=run.plan,exit_code=code),start,code==0)
            report(run,a,status)
        if a.viewer:
            while env.viewer.is_running():
                env.viewer.sync()
                time.sleep(.04)
        return code

if __name__=="__main__":
    sys.exit(main())
