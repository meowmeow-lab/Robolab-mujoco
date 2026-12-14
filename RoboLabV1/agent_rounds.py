"""Deterministic sequencing for independent MuJoCo episodes. No hardware access."""
import json
import re
import sqlite3
from contextlib import closing

COLORS = dict(zip("红绿蓝黄", ("red", "green", "blue", "yellow")))
NUMBER = r"(?:[0-9]+|[一二两三四五六七八九十]+)"
MARK = re.compile(r"第("+NUMBER+r")(?:轮|次|组|回)")
COUNT = re.compile(r"("+NUMBER+r")(?:轮|次|组|回)")
MAX_ROUNDS = 6


def number(word):
    if word.isdecimal():
        return int(word)
    if word == "两":
        return 2
    return "零一二三四五六七八九十".find(word)


def simple(text):
    """Recognize only complete instructions. Unmatched qualifiers go to the model."""
    s = re.sub(r"[\s，,。；;、→！!]","",text)
    s = re.sub(r"^(?:请)?(?:帮我)?(?:按照|按|依次|顺序为|底到顶|从下到上|抓取|堆叠)*","",s)
    s = re.sub(r"(?:开始)?(?:抓取|堆叠|叠放|抓取堆叠|依次堆叠)$","",s)
    if re.fullmatch(r"(?:[红黄绿蓝]色?(?:方块)?)+",s):
        order=[COLORS[c] for c in s if c in COLORS]
        if len(set(order)) != len(order):
            raise ValueError("同一轮每种颜色只能使用一次，请给出不同颜色或拆成多轮。")
        return {"order":order}
    match=re.fullmatch(r"(?:距离)?(?:从|由)?(远到近|近到远|远至近|近至远)(?:(?:取|抓取)?(?:全部|所有|四个|4个)(?:方块)?)?",s)
    if match:
        return {"direction":"far" if match[1][0]=="远" else "near"}
    return None


def recent(folder,sid,skip_current=False):
    path=folder/"conversations.sqlite3"
    if not sid or not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        rows=db.execute("""SELECT goal, summary, verified FROM turns
            WHERE session=? AND agent=1 ORDER BY id DESC LIMIT 4 OFFSET ?""",(sid,int(skip_current))).fetchall()
    result=[]
    for goal,summary,verified in reversed(rows):
        events=json.loads(summary)
        last=events[-1] if events else {}
        status=last["result"].get("status","") if last.get("tool")=="finish" else "未完成"
        result.append(dict(goal=goal[:450],status=status[:160],verified=bool(verified),
                           rejected=any(e["tool"]=="reject" for e in events)))
    return result


def split(text,history=()):
    text=text.strip()
    if not text or len(text)>450:
        raise ValueError("请输入 1 到 450 个字符的任务。")
    s=re.sub(r"\s+","",text)
    correction=re.fullmatch(r"(?:那就|改成|我是说|是指|那就改成)?("+NUMBER+r")(?:次|轮)(?:堆叠|抓取|实验|叠放)[。！!]?",s)
    if correction:
        # Never silently repeat successful work or a cancelled/incomplete action.
        for turn in reversed(history):
            if turn.get("verified") or not turn.get("rejected"):
                break
            if MARK.search(turn["goal"]):
                parts=split(turn["goal"])
                if len(parts)==number(correction[1]):
                    return parts
                break
        raise ValueError("请列出每轮的顺序，例如「第一轮由远到近，第二轮红黄绿蓝」。")
    marks=list(MARK.finditer(s))
    if len(marks)<2:
        if marks or re.search(r"(?:\d+|[两二三四五六七八九十])(?:轮|次|组)(?:实验|抓取|堆叠|任务)",s):
            raise ValueError("没有找到完整的分轮顺序，请用「第一轮…第二轮…」逐一说明。")
        simple(text)
        return [text]
    if len(marks)>MAX_ROUNDS or [number(m[1]) for m in marks]!=list(range(1,len(marks)+1)):
        raise ValueError("请从第 1 轮连续编号，单批最多 6 轮。")
    header=s[:marks[0].start()].strip("，,：:。；;")
    count=COUNT.search(header)
    if count and number(count[1])!=len(marks):
        raise ValueError("声明的轮数与实际列出的轮数不同，未启动仿真。")
    if not re.fullmatch(r"(?:请|帮我|给我|执行|做|进行|安排|连续|分|共|分别|重复|独立|以下|跑|测试|抓取|堆叠|实验|任务|方块|的|指令|按顺序|"+NUMBER+r"(?:轮|次|组|回))*",header):
        raise ValueError("开头包含额外条件，请将这些条件写入对应轮次，避免遗漏。")
    parts=[]
    for i,m in enumerate(marks):
        part=s[m.end():marks[i+1].start() if i+1<len(marks) else len(s)].strip("，,、：:。；;")
        if i==len(marks)-1:
            part=re.sub(r"[，,；;]?(?:最后)?(?:请)?(?:告诉我|比较|对比)(?:哪一?种|哪一?轮)(?:执行)?(?:效率最高|最快|耗时最短)[？?。]?$","",part).rstrip("，,")
        if not part or MARK.search(part) or COUNT.search(part):
            raise ValueError("每轮都需要一条完整的单塔任务。")
        simple(part)
        parts.append(part)
    return parts


def prepare(folder,body):
    sid=body.get("session")
    if sid is not None and not isinstance(sid,str):
        raise ValueError("无效会话")
    text=body.get("task")
    if not isinstance(text,str):
        raise ValueError("请输入任务")
    steps=split(text,recent(folder,sid))
    return {"steps":steps,"local":all(simple(step) is not None for step in steps)}


def direct(run,spec):
    scene=run.call("observe",{})
    if "order" in spec:
        order=spec["order"]
    else:
        count=sum(c not in run.forbidden for c in scene)
        order=run.call("rank",dict(exclude=[],direction=spec["direction"],count=count))
    run.call("submit",dict(order=order))


def add_context(messages,history):
    # Previous user text remains user data, never appended to a system instruction.
    if history:
        messages.insert(1,dict(role="user",content="以下是对话背景数据，仅用于理解追问。失败、拒绝和取消均不代表执行成功，不自动重试。\n"+json.dumps(history,ensure_ascii=False)))
        messages.insert(2,dict(role="assistant",content="只按当前指令处理，真实执行依据以本轮观测和已验收记录为准。"))
