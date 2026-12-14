import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import diagnostics as dx
import experiments as xp


def fixture():
    return dict(idx=1,method="recovery",seed=3,version="4.1.0",ok=False,
                reason="误报空箱、物体在两箱外",result=dict(start_ids=[0,1,2],delivered_ids=[0],
                remaining_ids=[1],outside_ids=[2],diverged=False,stop_reason="bin reported empty",
                outcomes=dict(slip=2,success=3),trace=[dict(attempt=2,changes=[[2,"source","outside"]])]))


class TestDiagnosis(unittest.TestCase):
    def test_issues(self):
        t=fixture()
        summary=dx.analyze({},[t])
        self.assertEqual(summary['failed'],1)
        self.assertEqual(len(summary['issues']),2)
        self.assertEqual(summary['signals'],{'滑落信号':2})
        info=dx.explain(t)
        self.assertEqual(info['option'],'low_release')
        self.assertIn("ID 2 最后一次区域变化在第 2 次",str(info))
        t['result'].pop('trace')
        self.assertIn("没有逐次记录",str(dx.explain(t)))

    def test_paired(self):
        a,b=fixture(),fixture()
        b['result'].update(delivered_ids=[0,2],outside_ids=[])
        self.assertIn('增加 1 件',dx.compare(a,b))
        b['result'].update(delivered_ids=[1])
        self.assertIn('不再到箱',dx.compare(a,b))
        b['seed']=9
        self.assertIn('无法比较',dx.compare(a,b))
        b['result']['diverged']=True
        self.assertIsNone(dx.candidate(b))

    def test_soft(self):
        a=dict(method='position',seed=0,result=dict(lifted=True,compression=.8,peak_force=100,attempts=1))
        b=dict(method='force_limited',seed=0,result=dict(lifted=False,compression=None,peak_force=0,attempts=1))
        self.assertEqual(dx.candidate(a),'force_limited')
        self.assertIsNone(dx.candidate(b))
        self.assertIn('不比较压缩率',dx.compare(a,b))

    def test_compare_api(self):
        sid='b'*32
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with xp.database(folder) as db:
                db.execute("INSERT INTO batches(id,sid,spec,status) VALUES(?,?,?,?)",
                           ('x',sid,json.dumps(dict(scene='clutter',kpa=5,methods=['recovery'],count=1,seed=3)),'完成'))
                db.execute("INSERT INTO trials VALUES(?,?,?,?)",('x',1,json.dumps(fixture()),None))
            lock=threading.Lock()
            def call(action,session=sid):
                return xp.handle(folder,dict(action=action,session=session,id='x',idx=1,methods=['bad']),lock)
            with self.assertRaises(ValueError):
                call('compare','c'*32)
            self.assertEqual(call('status')['diagnosis']['failed'],1)
            with patch.object(threading.Thread,'start'):
                uid=call('compare')['id']
                with xp.database(folder) as db:
                    spec=json.loads(db.execute("SELECT spec FROM batches WHERE id=?",(uid,)).fetchone()[0])
                self.assertEqual(spec['methods'],['recovery','low_release'])
                self.assertEqual(spec['seed'],3)
                self.assertEqual(spec['count'],1)
                xp.ACTIVE.pop(uid)
                lock.release()
                uid=call('validate')['id']
                batch=xp.handle(folder,dict(action='status',id=uid,session=sid),lock)
                self.assertEqual(batch['spec']['methods'],['recovery','low_release'])
                self.assertEqual((batch['spec']['seed'],batch['spec']['count']),(4,5))
                self.assertEqual(batch['diagnosis']['validation']['valid'],0)
                xp.ACTIVE.pop(uid)
                lock.release()



    def test_paired_validation(self):
        spec=dict(scene='clutter',seed=3,count=7,methods=['recovery','low_release'],
                  validation=True,comparison='test')
        trials=[]
        for seed in range(3,10):
            a,b=fixture(),fixture()
            a['seed']=b['seed']=seed
            b['method']='low_release'
            if seed==3: b['result'].update(delivered_ids=[0,1],remaining_ids=[])
            if seed==4: b['result'].update(delivered_ids=[],remaining_ids=[0,1])
            if seed==6: b['result']['diverged']=True
            if seed==7: b['result']['start_ids']=[1]
            if seed==8: b['version']='other'
            trials.extend([b,a] if seed!=9 else [a])
        d=dx.analyze(spec,trials)
        self.assertEqual(d['validation']['counts'],dict(改善=1,退步=1,持平=1))
        self.assertEqual(d['validation']['valid'],3)
        self.assertIsNone(dx.analyze(spec,trials[:2])['comparison'])
        self.assertEqual(dx.validate_pairs(spec,trials+[trials[0]])['valid'],2)
