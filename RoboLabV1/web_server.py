"""Loopback MuJoCo UI. Only explicit Agent requests use Ark."""
import os
import queue
import math
import chat_store
import sqlite3
import secrets
import agent_rounds
import experiments
import json
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from ark_config import read_config, save_config

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
HOST = None
WS_URL = None
LOCK = threading.Lock()
SESSION_LOCK = threading.Lock()
ARK = read_config()
if not all(ARK):
    ARK = (os.getenv("ARK_MODEL",""), os.getenv("ARK_API_KEY",""))
PENDING = {}
CONTROLS = {}


def arguments(task):
    task = re.sub(r"[\s，,。]", "", task)
    match = re.fullmatch(r"(?:避开|排除)([红黄蓝绿])色?(?:按距离)?从?(近到远|远到近)取([一二两三123])个?块?(?:方块)?堆叠", task)
    if match:
        color, direction, count = match.groups()
        colors = dict(zip("红黄蓝绿", ["red", "yellow", "blue", "green"]))
        return ["--avoid", colors[color], "--count", count.translate(str.maketrans("一二两三", "1223"))] + (["--far"] if direction == "远到近" else [])
    order = re.fullmatch(r"(?:底到顶|按顺序)?([红黄蓝绿]{1,4})(?:堆叠)?", task)
    if order and len(set(order[1])) == len(order[1]):
        return ["--order", order[1]]
    raise ValueError("请输入「避开红色，从近到远取两个方块堆叠」或「底到顶 蓝绿」，也可以从场景库选择。")


def simulation_args(path, body):
    if path not in ("/preview","/debug","/run") or not isinstance(body,dict):
        raise ValueError("无效的仿真请求")
    task = body.get("task")
    if path in ("/debug","/preview"):
        args = ["--debug-scene" if path == "/debug" else "--scene-preview"]
    elif not isinstance(task,str) or not task.strip() or "\x00" in task:
        raise ValueError("请输入任务指令")
    elif body.get("agent") is True:
        if not agent_rounds.simple(task) and not all(ARK):
            raise ValueError("请先配置方舟模型 ID 和 API Key")
        backend = body.get("planner_backend", "native")
        if backend not in ("native", "langgraph"):
            raise ValueError("不支持的规划器")
        args = ["--ark","--web-confirm","--command="+task.strip()]
        if backend == "langgraph":
            import importlib.util
            if importlib.util.find_spec("langgraph") is None and not agent_rounds.simple(task):
                raise ValueError("LangGraph 未安装，请查看规划对照说明")
            args.append("--planner-backend=langgraph")
        ids = (chat_store.memory(RUNS,body["session"]) if "session" in body
               else body.get("memory", []))
        if (not isinstance(ids,list) or len(ids)>4 or
                not all(isinstance(i,str) and re.fullmatch("[a-f0-9]{32}",i) for i in ids)
                or len(set(ids))!=len(ids)):
            raise ValueError("会话记录无效，请新建对话")
        if body.get("automatic") is True:
            args.append("--auto-simulation")
        if "session" in body:
            sid=body["session"]
            if not isinstance(sid,str) or not re.fullmatch("[a-f0-9]{32}",sid):
                raise ValueError("无效会话")
            args.append("--chat-id="+sid)
        if ids and not agent_rounds.simple(task):
            args.append("--memory-ids="+",".join(ids))
    else:
        args = arguments(task)
    if body.get("inject") is True:
        args.append("--inject")
    if body.get("web3d") is True:
        args.append("--web3d")
    return args


class Handler(BaseHTTPRequestHandler):
    def send(self, body, mime="application/json", status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.send_error(403)
        if self.path == "/agent":
            return self.send({"configured": all(ARK), "model": ARK[0]})
        if self.path == "/planner-compare":
            return self.send((ROOT / "planner_compare.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/transport":
            return self.send({"socket": WS_URL})
        if self.path == "/scene.bin":
            from scene3d import scene_bytes
            return self.send(scene_bytes(), "application/octet-stream")
        if self.path in ("/", "/app.js", "/simready.js", "/experiments.js", "/viewport.js", "/vendor/OrbitControls.js",
                         "/vendor/three.module.min.js", "/vendor/three.core.min.js"):
            name, mime = ("index.html", "text/html") if self.path == "/" else (self.path[1:], "text/javascript")
            return self.send((ROOT / "web" / name).read_bytes(), mime + "; charset=utf-8")
        if self.path == "/history":
            history = []
            for p in sorted(RUNS.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True):
                if not re.fullmatch("[a-f0-9]{32}", p.stem):
                    continue
                try:
                    lines = p.read_text(encoding="utf8").splitlines()
                    first, last = json.loads(lines[0]), json.loads(lines[-1])
                    if last["tool"] == "finish" and last.get("frame"):
                        history.append([p.stem, first["result"]["goal"], last["result"]["status"]])
                except (IndexError, KeyError, ValueError, OSError):
                    continue
            return self.send(history)
        if re.fullmatch(r"/[a-f0-9]{32}(?:-\d+\.jpg|\.jsonl)", self.path):
            p = RUNS / self.path[1:]
            if p.is_file() and not p.is_symlink():
                return self.send(p.read_bytes(), "image/jpeg" if p.suffix == ".jpg" else "application/x-ndjson")
        self.send_error(404)

    def do_POST(self):
        global ARK
        if (self.path not in ("/simready","/experiments","/rounds","/run","/agent","/decision","/control","/debug","/preview","/chats") or self.headers.get("Host") != HOST or
                self.headers.get("Origin") != "http://" + HOST or
                self.headers.get("Content-Type") != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 2048:
                raise ValueError("指令过长")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body,dict):
                raise ValueError("请求格式不正确")
            if self.path == "/simready":
                import simready
                if not simready.LOCK.acquire(False):
                    return self.send({"error":"资产扫描进行中，请稍后重试"},status=409)
                try:
                    return self.send(simready.scan())
                except (ImportError, AttributeError, RuntimeError, ValueError, OSError):
                    return self.send({"error":"扫描未完成，请核对 MuJoCo 版本和项目依赖"},status=500)
                finally:
                    simready.LOCK.release()
            if self.path == "/experiments":
                with SESSION_LOCK:
                    if body.get("action")!="plan":
                        with chat_store.database(RUNS) as db:
                            chat_store.session(db,body.get("session"))
                    response=experiments.handle(RUNS,body,LOCK)
                return self.send(response)
            if self.path == "/chats":
                with SESSION_LOCK:
                    if body.get("action")=="delete" and LOCK.locked():
                        return self.send({"error":"请等待仿真结束后再删除对话"},status=409)
                    response=chat_store.manage(RUNS,body)
                return self.send(response)
            if self.path == "/rounds":
                return self.send(agent_rounds.prepare(RUNS,body))
            if self.path == "/control":
                token, cmd = body.get("control"), body.get("cmd")
                if cmd == "push":
                    color, dx, dy = body.get("color"), body.get("dx"), body.get("dy")
                    if (color not in ("red","green","blue","yellow") or
                            not all(type(x) in (int,float) and -2 <= x <= 2 for x in (dx,dy))
                            or math.hypot(dx,dy)>2.001):
                        raise ValueError("无效的调试力")
                    cmd=f"push:{color}:{dx}:{dy}"
                elif cmd not in ("pause","resume","step","stop","axes","contacts","overhead","showcase","native"):
                    raise ValueError("无效的仿真指令")
                if not isinstance(token,str):
                    raise ValueError("无效的仿真指令")
                pipe = CONTROLS.get(token)
                if pipe is None:
                    return self.send({"error":"仿真已经结束"},status=409)
                try:
                    pipe.write((cmd+"\n").encode("ascii"))
                    pipe.flush()
                except (OSError,ValueError):
                    return self.send({"error":"仿真进程已退出"},status=409)
                return self.send({"ok":True})
            if self.path == "/decision":
                token = body.get("token")
                if not isinstance(token,str) or type(body.get("approve")) is not bool:
                    raise ValueError("确认参数不正确")
                reply = PENDING.pop(token,None)
                if reply is None:
                    return self.send({"error":"计划已过期，请重新规划"},status=409)
                reply.put(body["approve"])
                return self.send({"ok":True})
            if self.path == "/agent":
                model,key = body.get("model"),body.get("key")
                if key == "" and all(ARK):
                    key = ARK[1]
                if not all(isinstance(v,str) and v.isascii() and v.isprintable() and v.strip() for v in (model,key)):
                    raise ValueError("请输入模型 ID 和 API Key")
                save_config(model.strip(), key.strip())
                ARK = (model.strip(),key.strip())
                return self.send({"configured":True})
            args = simulation_args(self.path,body)
        except sqlite3.Error:
            return self.send({"error":"无法读写本地对话数据库"},status=500)
        except ValueError as exc:
            return self.send({"error": str(exc)}, status=400)
        if not LOCK.acquire(False):
            return self.send({"error":"已有仿真正在运行"},status=409)
        try:
            turn=chat_store.Turn(RUNS,body) if self.path=="/run" and "session" in body else None
            self.stream_simulation(args,turn)
        except (sqlite3.Error,ValueError):
            self.send({"error":"会话不可用，请刷新页面"},status=409)
        finally:
            LOCK.release()

    def stream_simulation(self, args, turn=None):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        def write(line):
            self.wfile.write(line)
            self.wfile.flush()
        stream_simulation(args,write,turn)


def stream_simulation(args,write,turn=None):
    cmd = [sys.executable, "-X", "utf8", str(ROOT / "lab.py"),
           "--project", str(ROOT.parent), "--physics", "--frames",
           "--jsonl", "--live", *args]
    env = os.environ.copy()
    if "--ark" in args:
        env["ARK_MODEL"],env["ARK_API_KEY"] = ARK
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT, env=env) as proc:
        control = None
        timer = threading.Timer(600 if "--debug-scene" in args else 240, proc.kill)
        timer.start()
        try:
            finished = False
            for line in proc.stdout:
                if not line.startswith(b"{"):
                    continue
                if line.startswith((b'{"jpeg"', b'{"pose"')) and not control:
                    control = json.loads(line).get("control")
                    if control:
                        CONTROLS[control] = proc.stdin
                if not line.startswith((b'{"jpeg"', b'{"pose"')):
                    try:
                        event = json.loads(line)
                        finished = event.get("tool") == "finish"
                    except ValueError:
                        continue
                    if turn:
                        turn.record(event)
                    if event.get("tool") == "approval":
                        token = secrets.token_urlsafe(24)
                        reply = PENDING[token] = queue.Queue()
                        try:
                            write((json.dumps(dict(event,token=token))+"\n").encode())
                            try:
                                approved = reply.get(timeout=60)
                            except queue.Empty:
                                approved = False
                            decision = "approve:"+event["task_id"] if approved else "cancel"
                            proc.stdin.write((decision+"\n").encode())
                            proc.stdin.flush()
                        finally:
                            PENDING.pop(token,None)
                        continue
                write(line)
            proc.wait()
            if not finished and not (proc.returncode == 0 and ("--debug-scene" in args or "--scene-preview" in args)):
                write((json.dumps({"error":"仿真中断或超时，请检查启动窗口"})+"\n").encode())
        except ConnectionError:
            pass
        finally:
            if control:
                CONTROLS.pop(control,None)
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def socket_session(ws):
    from websockets.exceptions import ConnectionClosed
    try:
        if ws.request.path != "/simulation" or ws.request.headers.get("Host") != WS_URL.split("/")[2]:
            ws.close(1008)
            return
        request = json.loads(ws.recv(timeout=10))
        if not isinstance(request,dict):
            raise ValueError("无效请求")
        args = simulation_args(request.get("path"),request.get("body"))
        if not LOCK.acquire(False):
            raise ValueError("已有仿真正在运行")
        try:
            body=request["body"]
            turn=chat_store.Turn(RUNS,body) if request["path"]=="/run" and "session" in body else None
            stream_simulation(args, lambda line: ws.send(line.decode("utf8")),turn)
        finally:
            LOCK.release()
    except sqlite3.Error:
        ws.send(json.dumps({"error":"无法读写本地会话数据库"})+"\n")
    except (ConnectionClosed,TimeoutError):
        return
    except ValueError as exc:
        ws.send(json.dumps({"error":str(exc)})+"\n")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        HOST = f"127.0.0.1:{server.server_port}"
        try:
            from websockets.sync.server import serve
            socket_server=serve(socket_session,"127.0.0.1",0,origins=["http://"+HOST],
                                max_size=4096,compression=None)
            WS_URL=f"ws://127.0.0.1:{socket_server.socket.getsockname()[1]}/simulation"
            threading.Thread(target=socket_server.serve_forever,daemon=True).start()
        except (ImportError,OSError):
            print("WebSocket 不可用，改用 HTTP 位姿流。")
        print("http://" + HOST, flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open("http://" + HOST)
        server.serve_forever()
