"""Local Agent integration tests. No credentials or external requests."""
import io
import queue
import threading
import json
import subprocess
import tempfile
from contextlib import nullcontext
from pathlib import Path
import unittest
from unittest.mock import patch

import web_server as web


def request(path, body):
    handler = object.__new__(web.Handler)
    payload = json.dumps(body).encode()
    handler.path = path
    handler.headers = {"Host": web.HOST, "Origin": "http://" + web.HOST,
                       "Content-Type": "application/json", "Content-Length": str(len(payload))}
    handler.rfile = io.BytesIO(payload)
    handler.send = lambda value, **kwargs: (kwargs.get("status", 200), value)
    return handler


WORKER = """
import lab,sys,json
from unittest.mock import Mock
def tool(name, **args):
    return dict(tool_calls=[dict(id=name,type='function',function=dict(name=name,arguments=json.dumps(args)))])
lab.ask=Mock(side_effect=[tool('observe'),tool('rank',direction='near',exclude=[],count=1),
                          tool('submit',order=['green'])])
sys.exit(lab.main())
"""


class AgentTests(unittest.TestCase):
    def setUp(self):
        ctx = patch.multiple(web, HOST="127.0.0.1:12345", ARK=("mock", "dummy-key"))
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_debug_controls(self):
        self.check_debug(False)

    def test_3d_debug(self):
        self.check_debug(True)

    def check_debug(self,web3d):
        output = queue.Queue()
        handler = request("/debug", {"web3d":web3d})
        handler.wfile = io.BytesIO()
        handler.wfile.write = output.put
        handler.send_response = handler.send_header = handler.end_headers = lambda *args: None
        worker = threading.Thread(target=handler.do_POST, daemon=True)
        worker.start()

        def receive():
            return json.loads(output.get(timeout=30))

        initial = receive()
        token = initial["control"]

        def send(cmd):
            return request("/control", {"control":token,"cmd":cmd}).do_POST()[0]

        def until(predicate):
            for _ in range(30):
                msg = receive()
                if predicate(msg):
                    return msg
            self.fail("仿真未响应调试指令")

        try:
            self.assertTrue(initial["paused"])
            self.assertEqual(send("step"), 200)
            after = until(lambda m:m["sim_s"] > initial["sim_s"])
            self.assertAlmostEqual(after["sim_s"]-initial["sim_s"], initial["dt_ms"]/1000)
            for cmd in ("overhead","contacts","axes"):
                self.assertEqual(send(cmd), 200)
            view = until(lambda m:m["axes"] and m["contacts"] and m["camera"]=="overhead")
            self.assertEqual(view["sim_s"],after["sim_s"])
            if web3d:
                from scene3d import scene_bytes
                raw=scene_bytes()
                header=json.loads(raw[4:4+int.from_bytes(raw[:4],"little")])
                self.assertEqual(len(view["pose"]),len(header["bodies"]))
                self.assertEqual(len(view["points"]),view["ncon"])
                self.assertEqual(len(view["joints"]),7)
                self.assertNotIn("jpeg",view)
                index=header["bodies"].index("cube_red")
                def push(x):
                    return request("/control",dict(control=token,cmd="push",color="red",dx=x,dy=0)).do_POST()[0]
                self.assertEqual(push(999),400)
                self.assertEqual(push(2),200)
                changed=until(lambda m:m["sim_s"]>view["sim_s"])
                self.assertTrue(changed["paused"])
                self.assertGreater(changed["pose"][index][0],view["pose"][index][0])
            else:
                self.assertNotEqual(view["jpeg"],after["jpeg"])
            self.assertEqual(send("resume"), 200)
            until(lambda m:not m["paused"] and m["sim_s"] > after["sim_s"])
            self.assertEqual(send("pause"), 200)
            paused = until(lambda m:m["paused"])
            self.assertEqual(receive()["sim_s"],paused["sim_s"])
        finally:
            send("stop")
            worker.join(15)
        self.assertFalse(worker.is_alive())
        self.assertEqual(send("resume"),409)

    def test_socket_protocol(self):
        from unittest.mock import Mock
        ws=Mock()
        ws.request.path="/simulation"
        ws.request.headers={"Host":"127.0.0.1:55555"}
        ws.recv.return_value=json.dumps({"path":"/preview","body":{"web3d":True}})
        with patch.object(web,"WS_URL","ws://127.0.0.1:55555/simulation"):
            web.socket_session(ws)
            msg=json.loads(ws.send.call_args.args[0])
            self.assertIn("pose",msg)
            self.assertNotIn("jpeg",msg)
            self.assertFalse(web.LOCK.locked())
            ws.reset_mock()
            ws.request.headers={"Host":"invalid"}
            web.socket_session(ws)
            ws.close.assert_called_once_with(1008)
            ws.recv.assert_not_called()

    def test_no_config(self):
        web.ARK = ("","")
        self.assertEqual(request("/run", {"agent":True,"task":"先绿"}).do_POST()[0],400)

    def test_expired(self):
        self.assertEqual(request("/decision", {"token":"old","approve":True}).do_POST()[0],409)

    def simulate(self, approve, goal="避开红色，选最近的一块", folder=None, memory=None, **extra):
        proc = subprocess.Popen
        events = []
        frames = []
        with (nullcontext(folder) if folder else tempfile.TemporaryDirectory()) as tmp:
            def start(cmd, **kwargs):
                return proc(cmd[:3]+["-c", WORKER]+cmd[4:]+["--out",tmp],**kwargs)

            def receive(line):
                msg = json.loads(line)
                if "jpeg" in msg:
                    frames.append(msg["sim_s"])
                    return
                events.append(msg)
                if msg.get("tool")=="approval":
                    self.assertFalse(any(e.get("tool")=="dispatch" for e in events))
                    self.assertEqual(msg["result"],["green"])
                    decision = {"token":msg["token"],"approve":approve}
                    self.assertEqual(request("/decision",decision).do_POST()[0],200)
                    self.assertEqual(request("/decision",decision).do_POST()[0],409)

            handler=request("/run",{"agent":True,"task":goal,"memory":memory or [],**extra})
            handler.wfile=io.BytesIO()
            handler.wfile.write=receive
            handler.send_response=handler.send_header=handler.end_headers=lambda *a:None
            with patch.object(web.subprocess,"Popen",start):
                handler.do_POST()
            self.assertTrue(frames)
            self.assertEqual(events[-1]["tool"],"finish")
            self.assertNotIn("dummy-key",json.dumps(events))
            return events

    def test_approve(self):
        from lab import verified_history, Refuse
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(web,"RUNS",Path(tmp)):
                sid=request("/chats",{"action":"new"}).do_POST()[1]["id"]
                events=self.simulate(True,folder=tmp,session=sid)
            uid=events[0]["task_id"]
            with patch.object(web,"RUNS",Path(tmp)):
                follow=self.simulate(False,"按刚才的顺序再来一次",folder=tmp,session=sid)
                data=request("/chats",{"action":"restore"}).do_POST()[1]
                self.assertEqual([t["verified"] for t in data["turns"]],[True,False])
            context=next(e for e in follow if e["tool"]=="memory")
            self.assertEqual(context["result"],[dict(order=["green"],excluded=["red"],direction="near")])
            self.assertLess(context["seq"],next(e["seq"] for e in follow if e["tool"]=="observe"))
            self.assertTrue(any(e["tool"]=="approval" for e in follow))
            self.assertFalse(any(e["tool"]=="dispatch" for e in follow))
            with self.assertRaises(Refuse):
                verified_history(Path(tmp),[follow[0]["task_id"]])
        self.assertEqual(events[-1]["result"]["verified"],["green"])
        tools=[e["tool"] for e in events]
        self.assertLess(tools.index("approved"),tools.index("dispatch"))

    def test_invalid_memory(self):
        for ids in [["../bad"],["a"*32]*2,[str(i)*32 for i in range(5)],"bad"]:
            self.assertEqual(request("/run",{"agent":True,"task":"再来一次","memory":ids}).do_POST()[0],400)

    def test_cancel(self):
        events=self.simulate(False)
        self.assertTrue(any(e["tool"]=="approval" for e in events))
        self.assertFalse(any(e["tool"]=="dispatch" for e in events))
        self.assertFalse(events[-1]["ok"])

    def test_unsupported(self):
        events=self.simulate(False,"把两块并排摆放")
        self.assertFalse(any(e["tool"] in ("approval","dispatch","ark") for e in events))
        self.assertFalse(events[-1]["ok"])
