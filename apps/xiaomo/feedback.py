"""Persist approved bubbles and schedule a single local training job when due."""
import fcntl
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from corpus import LIKE_BATCH, LIKE_TAG, LEDGER, STATE, nexus, observations, reminder_statement, reminder_votes, statement
from train import active_likes, pair_id


class Feedback:
    def __init__(self):
        self.trainer = None

    def handle(self, request):
        op = request['op']
        if op not in ('like', 'status'):
            raise ValueError('未知点赞操作')
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (STATE/'feedback.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            history = nexus('observation-history')['observations'] if LEDGER.is_file() else []
            likes = {(s,l) for _,s,l in observations(LIKE_TAG,history)}
            votes = reminder_votes(history)
            if op == 'like':
                scene, line = request['scene'].strip(), request['line'].strip()
                event=request.get('impression')
                if event is not None:
                    value=reminder_statement(scene,line,event)
                    key='xiaomo-reminder-'+event['id']
                    previous=votes.get(event['id'])
                    if previous and previous!=dict(scene=scene,line=line,impression=event):
                        raise ValueError('这次冒泡已记录了不同的反馈')
                    missing=previous is None
                else:
                    value=statement(scene,line,LIKE_TAG)
                    key='xiaomo-like-'+pair_id(scene,line)
                    missing=(scene,line) not in likes
                if missing:
                    nexus('observe', dict(statement=value, kind='initial', source='owner_report',
                          confirmation='confirmed', occurred_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                          idempotency_key=key))
                    history=nexus('observation-history')['observations']
                    likes={(s,l) for _,s,l in observations(LIKE_TAG,history)}
                    votes=reminder_votes(history)
                    if (scene,line) not in likes or (event is not None and event['id'] not in votes):
                        raise RuntimeError('点赞尚未从账本读回，请再点一次')
            pending = len({pair_id(s,l) for s,l in likes} - active_likes())
            training = self.trainer is not None and self.trainer.poll() is None
            retry = STATE/'auto-train-retry.json'
            delayed = retry.exists() and json.loads(retry.read_text())['after'] > time.time()
            if pending >= LIKE_BATCH and not training:
                with (STATE/'train.lock').open('a') as gate:
                    try: fcntl.flock(gate,fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError: training = True
                if not training and not delayed:
                    with (STATE/'auto-train.log').open('w') as log:
                        self.trainer = subprocess.Popen([sys.executable,'-u',str(Path(__file__).with_name('train.py')),'--if-due'],
                            stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                    training = True
            catalog = {}
            for s,l in sorted(likes): catalog.setdefault(s,[]).append(l)
            counts=Counter()
            for vote in votes.values():
                x=vote['impression']; kind=x['kind']; a=x['activity']
                counts.update((kind,kind+'|'+x['source'],'moment|'+a,kind+'|'+a,kind+'|'+a+'|'+x['period']))
                if x['topic']:counts['topic|'+x['topic']]+=1
            return dict(likes=catalog,pending=pending,threshold=LIKE_BATCH,training=training,
                        timingCounts=dict(counts),timingTotal=len(votes),
                        retrying=pending>=LIKE_BATCH and delayed and not training)

if __name__=='__main__':
    os.umask(0o077)
    worker=Feedback()
    for line in sys.stdin:
        try:result=dict(ok=True,**worker.handle(json.loads(line)))
        except Exception as exc:result=dict(ok=False,error=str(exc)[:160])
        print(json.dumps(result,ensure_ascii=False),flush=True)
