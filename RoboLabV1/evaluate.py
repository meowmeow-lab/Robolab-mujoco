"""10 个布局 × 3 类任务，规则规划，无方舟费用。"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--physics",action="store_true")
    p.add_argument("--project")
    a=p.parse_args()
    root=Path(__file__).resolve().parent
    folder=root/"runs"/datetime.now().strftime("eval-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    results=[]
    for seed in range(1,11):
        for case,options in [("fixed",["--order","蓝红"]),("near",[]),("far",["--far"])]:
            cmd=[sys.executable,"-X","utf8",str(root/"lab.py"),"--seed",str(seed),"--jsonl","--out",str(folder)]+options
            if a.physics:
                cmd.append("--physics")
            if a.project:
                cmd+=["--project",a.project]
            out=subprocess.run(cmd,capture_output=True,encoding="utf8")
            events=[json.loads(x) for x in out.stdout.splitlines() if x.startswith("{")]
            if not events:
                sys.exit(out.stderr or "无任务事件")
            last=events[-1]["result"]
            dist=next((e["result"] for e in events if e["tool"]=="observe"),{})
            order=sorted(["green","yellow","blue"],key=lambda c:dist.get(c,0),reverse=case=="far")
            # 同距按英文名升序
            order=sorted(order,key=lambda c:(dist.get(c,0)*(-1 if case=="far" else 1),c))
            expected=["blue","red"] if case=="fixed" else order[:2]
            ok=out.returncode==0 and last["verified"]==expected and last["plan"]==expected
            results.append(dict(seed=seed,case=case,expected=expected,passed=ok,id=events[0]["task_id"],result=last))
            print(seed,case,ok,flush=True)
    counts={c:sum(x["passed"] for x in results if x["case"]==c) for c in ("fixed","near","far")}
    summary=dict(mode="MuJoCo" if a.physics else "synthetic",planner="rules",counts=counts,cases=results)
    (folder/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
    print(folder,counts)
    return int(sum(counts.values())<27 or min(counts.values())<8)

if __name__=="__main__":
    sys.exit(main())
