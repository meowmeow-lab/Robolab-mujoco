"""Offline checks: no API key or renderer needed."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import sys
import tempfile
import unittest
from unittest.mock import Mock

if len(sys.argv)>1 and Path(sys.argv[1]).is_dir():
    sys.path.insert(0,sys.argv.pop(1))

import agent_rounds as q
import lab
import web_server as server

GOAL="执行3次抓取 第一次由远到近 第二次由近到远 第三次红黄绿蓝"
DISTANCES={"red":279.17,"green":228.6,"blue":387.32,"yellow":480.09}


def call(tool,**args):
    return dict(tool_calls=[dict(id="call",type="function",function=dict(name=tool,arguments=json.dumps(args)))])


class Tests(unittest.TestCase):
    def test_replan_permutation(self):
        r=lab.Run(lab.Bench(3))
        r.env.scene=DISTANCES.copy()
        provider=Mock(side_effect=[call("rank",direction="far",exclude=[],count=2),
            call("submit",order=["blue","yellow"]),call("submit",order=["yellow","blue"])])
        lab.plan_ark(r,"最远两块",provider)
        self.assertEqual(r.plan,["yellow","blue"])
        self.assertIn("repair",[e["tool"] for e in r.events])

    def test_rescan(self):
        r=lab.Run(lab.Bench(3))
        q.direct(r,{"order":["red"]})
        r.env.scan=Mock(side_effect=[{},DISTANCES])
        r.execute()
        self.assertEqual(r.done,["red"])
        self.assertEqual(sum(e["tool"]=="dispatch" for e in r.events),1)

    def test_three(self):
        outputs=[]
        for step in q.split(GOAL):
            env=lab.Bench(3)
            env.scene=DISTANCES.copy()
            r=lab.Run(env)
            q.direct(r,q.simple(step))
            self.assertEqual(r.events[0]["tool"],"observe")
            r.execute()
            outputs.append(r.done)
        self.assertEqual(outputs,[["yellow","blue","red","green"],["green","red","blue","yellow"],["red","yellow","green","blue"]])

    def test_context(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            with closing(sqlite3.connect(path/"conversations.sqlite3")) as db, db:
                db.execute("CREATE TABLE turns(id INTEGER PRIMARY KEY, session,agent,goal,summary,verified)")
                summary=json.dumps([dict(tool="reject"),dict(tool="finish",result=dict(status="未执行"))])
                for text in [GOAL,"那就三次堆叠","红黄绿蓝"]:
                    db.execute("INSERT INTO turns(session,agent,goal,summary,verified) VALUES('A',1,?,?,0)",(text,summary))
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute("SELECT 1")
            recent=q.recent(path,"A")
            self.assertEqual(q.split("那就三次堆叠",recent),q.split(GOAL))
            self.assertEqual(q.recent(path,"B"),[])
            self.assertEqual(q.recent(path,"A",True),recent[:-1])
            with self.assertRaises(ValueError):
                q.split("那就三次堆叠",recent+[dict(verified=True)])

    def test_missing_prerequisite(self):
        r=lab.Run(lab.Bench(3))
        r.dialog=[dict(goal="上轮",status="失败")]
        model=Mock(return_value=call("submit",order=["red","yellow","green","blue"]))
        lab.plan_ark(r,"红黄绿蓝",model)
        self.assertIn("上轮",model.call_args.args[0][1]["content"])
        self.assertEqual([e["tool"] for e in r.events],["ark","prerequisite","observe","submit"])

    def test_rank_first(self):
        r=lab.Run(lab.Bench(3))
        r.env.scene=DISTANCES.copy()
        model=Mock(side_effect=[call("rank",exclude=[],direction="far",count=1),call("submit",order=["yellow"])])
        lab.plan_ark(r,"最远一个",model)
        self.assertEqual(r.plan,["yellow"])

    def test_local(self):
        args=server.simulation_args("/run",dict(task="红黄绿蓝",agent=True,automatic=True))
        self.assertIn("--auto-simulation",args)
        self.assertIn("--web-confirm",args)
        self.assertNotIn("--auto-simulation",server.simulation_args("/run",dict(task="红黄绿蓝",agent=True)))

    def test_report(self):
        x=q.split("帮我做三轮实验，第一轮从远到近，第二轮从近到远，第三轮按照红黄绿蓝抓取，最后告诉我哪一种执行效率最高。")
        self.assertEqual([q.simple(s) for s in x],[q.simple(s) for s in q.split(GOAL)])

    def test_do_not_ignore_constraints(self):
        for text in ["执行3次抓取 第一次红 第二次蓝","第一轮红 第三轮黄","红红","避开红色第一轮红第二轮蓝","那就三次堆叠"]:
            with self.assertRaises(ValueError):
                q.split(text)
        self.assertIsNone(q.simple("不要红色，按距离只取两块"))

    def test_no_unsafe_retry(self):
        r=lab.Run(lab.Bench(3),["red"])
        with self.assertRaises(lab.Refuse):
            lab.plan_ark(r,"避开红色",Mock(return_value=call("submit",order=["red"])))
        self.assertFalse(r.env.done)


if __name__=="__main__":
    unittest.main()
