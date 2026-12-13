import json
import unittest
from unittest.mock import Mock
from lab import Bench, Run, Refuse, plan_ark, DEFAULT, Physics

def prepared(env):
    r=Run(env)
    r.call("observe",{})
    r.call("submit",{"order":["blue","red"]})
    return r

def response(name,**args):
    fn=dict(name=name,arguments=json.dumps(args))
    return dict(role="assistant",tool_calls=[dict(id="tc_"+name,type="function",function=fn)])

class Checks(unittest.TestCase):
    def test_follow_up(self):
        for goal,order in [("还是按照刚才的顺序抓取，但是这次不要黄色。",["blue","red"]),
                           ("把上次的顺序倒过来",["red","blue","yellow"]),
                           ("按刚才的顺序，但去掉蓝色",["yellow","red"]),
                           ("这次只取绿块",["green"])]:
            r=Run(Bench(3))
            r.memory=[dict(order=["yellow","blue","red"],excluded=[],direction=None)]
            provider=Mock(side_effect=[response("observe"),response("submit",order=order)])
            plan_ark(r,goal,provider)
            self.assertEqual(r.plan,order)
            self.assertIn("yellow",provider.call_args.args[0][0]["content"])
            self.assertEqual(r.events[1]["tool"],"observe")
            self.assertFalse(r.done)

    def test_followup_reject(self):
        for prior,goal in [([],"再来一次"),([],"倒过来"),(["yellow"],"按上次顺序去掉黄色"),
                           (["blue","red"],"把上次的顺序倒过来")]:
            r=Run(Bench(3))
            if prior:
                r.memory=[dict(order=prior)]
            provider=Mock(side_effect=[response("observe"),response("submit",order=prior)])
            with self.assertRaises(Refuse):
                plan_ark(r,goal,provider)
            self.assertIsNone(r.plan)
            self.assertFalse(r.done)

    def test_repair_rank_before_execution(self):
        r=Run(Bench(3),["red"])
        def corrected(messages):
            feedback=json.loads(messages[-1]["content"])
            self.assertIn("count",feedback["error"])
            self.assertEqual(messages[-1]["tool_call_id"],"tc_rank")
            return response("rank",exclude=[],direction="near",count=2)
        replies=iter([response("observe"),response("rank",exclude=[],direction="near",count="2"),
                      corrected,response("submit",order=["blue","green"])])
        def provider(messages):
            reply=next(replies)
            return reply(messages) if callable(reply) else reply
        plan_ark(r,DEFAULT,provider)
        self.assertEqual(r.plan,["blue","green"])
        self.assertEqual([e["tool"] for e in r.events if e["tool"].startswith("repair")],["repair","repaired"])
        self.assertFalse(r.env.done)

    def test_repair_only_once_same_tool(self):
        malformed=response("observe")
        malformed["tool_calls"][0]["function"]["arguments"]="{"
        for second in [malformed,response("submit",order=["red"])]:
            r=Run(Bench(3))
            provider=Mock(side_effect=[malformed,second])
            with self.assertRaises(Refuse):
                plan_ark(r,DEFAULT,provider)
            self.assertEqual(provider.call_count,2)
            self.assertIsNone(r.plan)
            self.assertFalse(r.env.done)

    def test_no_repair_of_forbidden_or_impossible_plan(self):
        for invalid in [response("submit",order=["red"]),response("decline",reason="无法执行"),
                        response("rank",count=4,direction="near",exclude=[]),response("unknown")]:
            r=Run(Bench(3),["red"])
            with self.assertRaises(Refuse):
                plan_ark(r,DEFAULT,Mock(side_effect=[response("observe"),invalid]))
            self.assertNotIn("repair",[e["tool"] for e in r.events])
            self.assertFalse(r.env.done)

    def test_ark_loop(self):
        r=Run(Bench(3),["red"])
        provider=Mock(side_effect=[response("observe"),response("rank",exclude=[],direction="near",count=2),
                                   response("submit",order=["blue","green"])])
        plan_ark(r,DEFAULT,provider)
        history=provider.call_args.args[0]
        self.assertEqual(history[-1]["tool_call_id"],"tc_rank")
        self.assertEqual(json.loads(history[-1]["content"]),["blue","green"])
        r.execute()
        self.assertEqual(r.done,["blue","green"])

    def test_no_recursion(self):
        provider=Mock(return_value=response("observe"))
        with self.assertRaises(Refuse):
            plan_ark(Run(Bench(3)),DEFAULT,provider)
        self.assertEqual(provider.call_count,6)

    def test_forbidden(self):
        for name,args in [("submit",{"order":["red"]}),("submit",{"order":["blue","blue"]}),
            ("submit",{"order":["pink"]}),("submit",{"order":[]}),("submit",{"order":[{}]}),
            ("observe",{"hack":0}),("exec",{}),("decline",{"reason":"不支持"})]:
            r=Run(Bench(3),["red"])
            r.call("observe",{})
            with self.assertRaises(Refuse):
                r.call(name,args)
            self.assertFalse(r.env.done)

    def test_bad_plan(self):
        r=Run(Bench(3))
        r.call("observe",{})
        r.call("rank",dict(count=2,exclude=["red"],direction="near"))
        with self.assertRaises(Refuse):
            r.call("submit",dict(order=["green","blue"]))

    def test_partial_obs(self):
        e=Bench(2)
        e.scan=Mock(side_effect=[{},e.scene])
        self.assertEqual(Run(e).call("observe",{}),e.scene)
        e.scan=Mock(return_value={})
        with self.assertRaises(Refuse):
            Run(e).call("observe",{})
        self.assertEqual(e.scan.call_count,2)

    def test_dedupe(self):
        r=prepared(Bench(2))
        r.execute()
        with self.assertRaises(Refuse):
            r.execute()
        self.assertEqual(r.env.done,["blue","red"])

    def test_timeout(self):
        for seed in range(10):
            r=prepared(Bench(seed))
            r.execute(True)
            self.assertEqual(r.env.done,["blue","red"])
            self.assertEqual(sum(e["tool"]=="rescan" for e in r.events),3)

    def test_unknown(self):
        e=Bench(3)
        def lost(c):
            e.done.append(c)
            raise TimeoutError()
        e.place=lost
        r=prepared(e)
        with self.assertRaises(Refuse):
            r.execute()
        self.assertEqual(e.done,["blue"])
        self.assertTrue(r.events[-1]["result"]["matched"])
        with self.assertRaises(Refuse):
            r.execute()

    def test_failed_verify(self):
        e=Bench(3)
        e.verify=lambda expected:False
        r=prepared(e)
        with self.assertRaises(Refuse):
            r.execute()
        self.assertEqual(e.done,["blue"])
        self.assertFalse(r.done)

    def test_retry_limit(self):
        e=Bench(3)
        e.place=Mock(return_value=False)
        with self.assertRaises(Refuse):
            prepared(e).execute()
        self.assertEqual(e.place.call_count,2)

    def test_missing(self):
        e=Bench(1)
        r=prepared(e)
        del e.scene["blue"]
        with self.assertRaises(Refuse):
            r.execute()
        self.assertFalse(e.done)

    def test_tie(self):
        e=Bench(3)
        e.scene=dict.fromkeys(e.scene,100)
        r=Run(e)
        r.call("observe",{})
        self.assertEqual(r.call("rank",dict(count=2,exclude=[],direction="far")),["blue","green"])

if __name__=="__main__":
    unittest.main()
