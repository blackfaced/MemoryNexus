import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]

class LikeFeedback(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.env={**os.environ,'XIAOMO_STATE':str(self.root/'state'),'XIAOMO_LEDGER':str(self.root/'test.sqlite')}

    def call(self,**request):
        proc=subprocess.run([sys.executable,'feedback.py'],cwd=ROOT,env=self.env,
                            input=json.dumps(request)+'\n',text=True,capture_output=True,check=True)
        return json.loads(proc.stdout)

    def test_likes_survive_restart_and_only_new_pairs_count(self):
        from corpus import LIKE_TAG,statement,digest
        scene='桌面空闲了一会儿'
        lines=['伸个懒腰','我在这儿呢','桌角挺舒服','我去眯一会儿','我陪你歇歇','我在桌角发呆','安静一下','趴会儿呗']
        self.assertEqual(self.call(op='status')['pending'],0)
        for n,line in enumerate(lines[:7],1):
            result=self.call(op='like',scene=scene,line=line)
            self.assertEqual(result['pending'],n);self.assertFalse(result['training'])
        self.assertEqual(self.call(op='like',scene=scene,line=lines[0])['pending'],7)
        # A prior failure uses backoff. Pending votes remain available for retry.
        state=self.root/'state'
        (state/'auto-train-retry.json').write_text(json.dumps({'after':time.time()+600}))
        result=self.call(op='like',scene=scene,line=lines[-1])
        self.assertEqual(result['pending'],8);self.assertTrue(result['retrying'])
        (state/'active.json').write_text(json.dumps({'liked_ids':[digest(statement(scene,l,LIKE_TAG)) for l in lines]}))
        status=self.call(op='status');self.assertEqual(status['pending'],0);self.assertFalse(status['retrying'])
        self.assertEqual(len(status['likes'][scene]),8)
        self.assertFalse(self.call(op='like',scene=scene,line='https://example.com')['ok'])
        self.assertEqual(len(self.call(op='status')['likes'][scene]),8)

    def test_idle_rejects_unobserved_progress(self):
        from companion import idle_remark
        self.assertTrue(idle_remark('我在桌角眯一会儿。'))
        self.assertFalse(idle_remark('导出的文件都压缩好了，大小在100MB以内'))
        self.assertFalse(idle_remark('我歇一歇，任务完成了。'))

    def test_one_vote_changes_timing_and_priority_after_restart(self):
        binary=self.root/'replay'
        subprocess.run(['swiftc','ReminderPolicy.swift','BoardSnapshot.swift','tests/reminder_replay.swift',
                        '-o',str(binary)],cwd=ROOT,check=True)
        def replay(counts):
            out=subprocess.check_output([str(binary)],input=json.dumps(counts),text=True)
            return json.loads(out)
        wording=dict(scene='有个搭档刚结束本轮工作',line='搭档把这件事收好啦。')
        event=dict(id=str(uuid.uuid4()),kind='finished',source='Codex',topic='1'*24,
                   activity='returning',period='evening')
        legacy=self.call(op='like',**wording)
        self.assertEqual((legacy['pending'],legacy['timingTotal']),(1,0))
        before=replay(legacy['timingCounts'])
        self.assertEqual((before['onReturn'],before['ranking']),('','a'))
        added=self.call(op='like',impression=event,**wording)
        self.assertTrue(added['ok'],added)
        self.assertEqual((added['pending'],added['timingTotal']),(1,1))
        self.assertEqual(self.call(op='like',impression=event,**wording)['timingTotal'],1)
        self.assertFalse(self.call(op='like',impression={**event,'period':'morning'},**wording)['ok'])
        self.assertFalse(self.call(op='like',impression={**event,'title':'private text'},**wording)['ok'])
        self.assertFalse(self.call(op='like',impression={**event,'topic':int('1'*24)},**wording)['ok'])
        restarted=self.call(op='status')
        self.assertEqual(restarted['timingCounts'],added['timingCounts'])
        self.assertEqual(replay(restarted['timingCounts']),dict(onReturn='z',onPause='',ranking='z',
            priority='0',cooldown='',cap='',expired='',confirmedWait=True,answered=False,
            unavailable=False,changes=['0','1'],unchanged=0))
        another=self.call(op='like',impression={**event,'id':str(uuid.uuid4())},**wording)
        self.assertEqual((another['pending'],another['timingTotal']),(1,2))
