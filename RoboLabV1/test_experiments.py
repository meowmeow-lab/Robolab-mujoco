import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import experiments as xp
import web_server
from test_web_agent import request


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.lock=threading.Lock()
        self.sid='c'*32

    def call(self,action,**kw):
        return xp.handle(self.root,dict(action=action,session=self.sid,**kw),self.lock)

    def test_plan(self):
        p=self.call('plan',task='对比透明料箱两种策略，各十次，种子 5')
        self.assertEqual((p['scene'],p['count'],p['seed']),('transparent',10,5))
        self.assertEqual(p['methods'],['baseline','recovery'])
        self.assertEqual(xp.plan('注入故障，测试料箱三轮')['scene'],'failures')
        self.assertEqual(xp.plan('对比海绵 30kPa 各 2次')['kpa'],30)

    def test_invalid(self):
        for text in ['料箱测试101次','透明海绵','空指令','柔性100kPa','透明件0次']:
            with self.assertRaises(ValueError):
                xp.plan(text)

    def test_delivery(self):
        r=dict(start_ids=[1,2],delivered_ids=[1],remaining_ids=[],outside_ids=[2],
               stop_reason='bin reported empty',diverged=False,n_in_tote=2,cleared=True)
        self.assertFalse(xp.score('transparent',r)['ok'])
        r.update(remaining_ids=[2],outside_ids=[])
        self.assertIn('误报空箱',xp.score('clutter',r)['reason'])
        r.update(remaining_ids=[],delivered_ids=[1,2])
        self.assertTrue(xp.score('clutter',r)['ok'])
        r.update(diverged=True)
        self.assertFalse(xp.score('clutter',r)['ok'])

    def test_isolation_and_recovery(self):
        with xp.database(self.root) as db:
            db.execute("INSERT INTO batches(id,sid,spec,status) VALUES(?,?,?,?)",('a',self.sid,'{}','运行中'))
        self.assertEqual(self.call('list')[0]['status'],'中断')
        self.sid='d'*32
        self.assertEqual(self.call('list'),[])
        with self.assertRaises(ValueError):
            self.call('status',id='a')

    def test_busy(self):
        with self.lock,self.assertRaises(ValueError):
            self.call('start',task='透明料箱')
        self.assertFalse(self.call('list'))

    def test_http(self):
        with patch.multiple(web_server,HOST="127.0.0.1:4567",RUNS=self.root):
            status,body=request('/experiments',dict(session=self.sid,action='plan',task='杂乱料箱测试5次')).do_POST()
            self.assertEqual((status,body['count']),(200,5))
