"""Bundle a local simulation trace for offline viewing."""
import base64
import json
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
run = sys.argv[1]
if not re.fullmatch("[a-f0-9]{32}", run):
    raise ValueError("Expected task ID")
trace = (root / "runs" / (run + ".jsonl")).read_text(encoding="utf8")
events = [json.loads(line) for line in trace.splitlines()]
frames = {}
for e in events:
    name = e.get("frame")
    if name and name == f'{run}-{e["seq"]}.jpg':
        frames[name] = "data:image/jpeg;base64," + base64.b64encode((root / "runs" / name).read_bytes()).decode()
page = (root / "web/index.html").read_text(encoding="utf8")
js = (root / "web/app.js").read_text(encoding="utf8").split("load([])\nbusy(async")[0]
js = js.replace("picture.src='/'+frame.frame", "picture.src=frames[frame.frame]")
js = js.replace("a.href='/'+rows[0].task_id+'.jsonl'", "a.href=URL.createObjectURL(new Blob([trace]))")
js += """
load(trace.trim().split('\\n').map(line=>JSON.parse(line)))
run.querySelector('span').textContent='重新回放'
run.onclick=()=>{stop();seek(0);play()}
$('#resetBtn').onclick=()=>{stop();applyFilter(false);seek(0)}
task.readOnly=true
$('.agent-options').style.display='none'
$('#inject').disabled=true
all('.nav-tab').slice(1).forEach(b=>b.hidden=true)
$('#notice').textContent='离线回放 · 运行新任务请打开 start_web.cmd'
"""
data = json.dumps(trace).replace("<", "\\u003c")
script = f"<script>const frames={json.dumps(frames)},trace={data};\n{js}</script>"
page = re.sub(r'<link [^>]*>', '', page)
out = root / "RoboLab-Replay.html"
out.write_text(page.replace('<script src="/app.js"></script>', script), encoding="utf8")
print(out, len(frames), out.stat().st_size)
