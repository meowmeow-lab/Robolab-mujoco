"""Optional real MuJoCo test on the host. Runs three local simulations."""
import sys, subprocess, json, tempfile
from pathlib import Path

root=Path(__file__).resolve().parent
if not (root/'lab.py').exists():
    root=Path(input('请粘贴 RoboLabV1 文件夹路径：').strip().strip('"')).resolve()
if not (root/'agent_rounds.py').is_file():
    sys.exit("请先完成安装")
sys.path.insert(0,str(root))
import agent_rounds as q

orders=[]
with tempfile.TemporaryDirectory() as out:
    for step in q.split("执行3次抓取 第一次由远到近 第二次由近到远 第三次红黄绿蓝"):
        print("正在仿真", step,flush=True)
        if not q.simple(step):
            sys.exit("该步骤不符合本地执行条件")
        cmd=[sys.executable,'-X','utf8','lab.py','--project',str(root.parent),'--out',out,
             '--physics','--frames','--jsonl','--live','--web3d','--ark','--web-confirm',
             '--auto-simulation','--command='+step]
        # Keep the control channel open until MuJoCo exits. EOF means stop.
        with tempfile.TemporaryFile() as output, subprocess.Popen(
                cmd,cwd=root,stdin=subprocess.PIPE,stdout=output) as proc:
            try:
                proc.wait(timeout=240)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            output.seek(0)
            rows=[json.loads(line) for line in output if line.startswith(b'{')]
        events=[r for r in rows if 'tool' in r]
        last=events[-1] if events else {}
        r=last.get('result',{})
        if (proc.returncode or last.get('tool')!='finish' or not last.get('ok')
                or not any('pose' in row for row in rows)
                or not any(e['tool']=='approved' and e['args'].get('automatic') for e in events)
                or not any(e['tool']=='verify' and e['ok'] for e in events)
                or r['verified']!=r['plan'] or len(set(r['verified']))!=4):
            sys.exit("本轮未通过，后续已停止。"+str(r))
        orders.append(r['verified'])
        print('验收通过',orders[-1],r['sim_seconds'],'s')
if orders[0]!=orders[1][::-1] or orders[2]!=['red','yellow','green','blue']:
    sys.exit("顺序不符合预期，请检查初始场景和距离")
print('全部通过')
