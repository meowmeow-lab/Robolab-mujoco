import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chat_store
import web_server as web
from test_web_agent import request


class ChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        ctx = patch.multiple(web, HOST="127.0.0.1:4567", RUNS=self.folder, ARK=("mock","test"))
        ctx.start()
        self.addCleanup(ctx.stop)
        self.sid = self.manage("restore")["id"]

    def manage(self, action, **kwargs):
        status,body = request("/chats",dict(action=action,**kwargs)).do_POST()
        self.assertEqual(status,200,body)
        return body

    def add(self,i,agent=True,ok=True,approved=True):
        turn=chat_store.Turn(self.folder,dict(session=self.sid,task="底到顶 蓝绿",agent=agent))
        def record(tool,result,**args):
            turn.record(dict(task_id=f"{i:032x}",tool=tool,result=result,ok=ok,token="private-token",args=args))
        order=["blue","green"]
        record("start",{"model":"private-id"})
        record("approval",order)
        if approved:
            record("approved",order)
        record("verify",True,expected=order)
        record("finish",dict(verified=order,plan=order,status="完成",exit_code=0 if ok else 1))

    def test_restore_and_delete(self):
        self.add(1)
        restored=self.manage("restore")
        self.assertEqual(restored["sessions"][0]["title"],"底到顶 蓝绿")
        self.assertNotIn("private",json.dumps(restored))
        self.assertEqual(restored["turns"][0]["events"][-1]["tool"],"finish")
        self.manage("rename",id=self.sid,title="会话 A")
        self.assertEqual(self.manage("restore")["sessions"][0]["title"],"会话 A")
        new=self.manage("new")
        self.assertEqual(new["turns"],[])
        self.assertEqual(chat_store.memory(self.folder,new["id"]),[])
        self.assertEqual(self.manage("open",id=self.sid)["id"],self.sid)
        self.assertEqual(self.manage("restore")["id"],self.sid)
        log=self.folder/"history.jsonl"
        log.write_text("keep")
        self.assertEqual(self.manage("delete",id=self.sid)["id"],new["id"])
        self.assertTrue(log.exists())
        self.assertEqual(request("/chats",dict(action="open",id=self.sid)).do_POST()[0],400)
        with chat_store.database(self.folder) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM turns").fetchone()[0],0)

    def test_verified_memory(self):
        for i in range(6):
            self.add(i)
        self.add(7,ok=False)
        self.add(8,agent=False)
        self.add(9,approved=False)
        chat_store.Turn(self.folder,dict(session=self.sid,task="未完成",agent=True))
        self.assertEqual(len(self.manage("restore")["turns"]),10)
        args=web.simulation_args("/run",dict(session=self.sid,agent=True,task="再来一次",memory=["bad"]))
        self.assertIn("--memory-ids="+",".join(f"{i:032x}" for i in range(2,6)),args)

    def test_invalid_title(self):
        for title in (" ", "x"*61, None):
            self.assertEqual(request("/chats",dict(action="rename",id=self.sid,title=title)).do_POST()[0],400)
