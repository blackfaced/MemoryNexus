import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from corpus import MODEL, STATE, LIKE_TAG, LIKE_BATCH, atomic, digest, observations, refresh, statement

def active_likes():
    manifest=STATE/'active.json'
    return set(json.loads(manifest.read_text()).get('liked_ids',[])) if manifest.exists() else set()

def pair_id(scene,line):
    return digest(statement(scene,line,LIKE_TAG))

def run(if_due=False):
    os.umask(0o077)
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'train.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if if_due:return
            raise SystemExit("已有一轮训练正在进行")
        if if_due:
            available={pair_id(scene,line) for _,scene,line in observations(LIKE_TAG)}
            if len(available-active_likes())<LIKE_BATCH:return
        records=refresh()
        included=sorted({pair_id(r['scene'],r['line']) for r in records if r['source']=='冒泡点赞'})
        if if_due and len(set(included)-active_likes())<LIKE_BATCH:return
        if len(records)<8: raise SystemExit("可训练样本不足 8 条")
        groups=sorted({r['group'] for r in records if r['source'] in ('Codex','MiniMax')},key=digest)
        # Group by conversation; prefer a small holdout near 15% without emptying a source.
        held=set()
        for g in groups:
            if sum(r['group'] in held for r in records)>=max(2,round(len(records)*.15)): break
            rest=[r for r in records if r['group'] not in held|{g}]
            if all(any(r['source']==s for r in rest) for s in ('Codex','MiniMax')):
                held.add(g)
        if not held:
            fallback=next((r['group'] for r in records if r['source']!='冒泡点赞'),None)
            if fallback:held.add(fallback)
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            work=Path(tmp); data=work/'data';data.mkdir(); tm=work/'model';tm.mkdir()
            template="{% for message in messages %}{{ message['content'] }}{% if message['role'] == 'assistant' %}{{ eos_token }}{% endif %}{% endfor %}"
            for p in MODEL.iterdir():
                if p.name=='chat_template.jinja': (tm/p.name).write_text(template)
                elif p.name=='tokenizer_config.json':
                    conf=json.loads(p.read_text());conf['chat_template']=template;(tm/p.name).write_text(json.dumps(conf))
                else: (tm/p.name).symlink_to(p)
            for name, subset in [('train',[r for r in records if r['group'] not in held]),('valid',[r for r in records if r['group'] in held])]:
                (data/(name+'.jsonl')).write_text(''.join(json.dumps({'prompt':'### 角色：小魔\n### 场景：'+r['scene']+'\n小魔：','completion':r['line']},ensure_ascii=False)+'\n' for r in subset))
            cfg=work/'lora.yaml';cfg.write_text("lora_parameters:\n  rank: 8\n  scale: 8.0\n  dropout: 0.0\n")
            iters=len(records)-sum(r['group'] in held for r in records)
            cmd=[sys.executable,'-m','mlx_lm.lora','--model',str(tm),'--data',str(data),'--config',str(cfg),'--train','--num-layers','4','--batch-size','1','--iters',str(iters),'--max-seq-length','192','--learning-rate','1e-5','--mask-prompt','--steps-per-report','10','--steps-per-eval',str(iters),'--val-batches','-1','--adapter-path',str(work/'adapter'),'--seed','42']
            subprocess.run(cmd,check=True,env={**os.environ,'HF_HUB_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1'})
            import mlx.core as mx
            from mlx_lm import load
            weights=mx.load(str(work/'adapter/adapters.safetensors'))
            if not weights or not all(bool(mx.all(mx.isfinite(w)).item()) for w in weights.values()):
                raise ValueError('新口吻权重无效')
            load(MODEL,adapter_path=str(work/'adapter'))
            version=digest(json.dumps(records,sort_keys=True)+'|v1')[:16]
            dest=STATE/'adapters'/version;dest.parent.mkdir(exist_ok=True)
            if not dest.exists(): shutil.move(str(work/'adapter'),dest)
            meta=dict(version=version,liked_ids=included,train=iters,valid=len(records)-iters,sources=dict(Counter(r['source'] for r in records if r['group'] not in held)),holdout_sources=dict(Counter(r['source'] for r in records if r['group'] in held)))
            atomic(STATE/'active.json',json.dumps(meta,ensure_ascii=False))
            print(json.dumps(meta,ensure_ascii=False))
if __name__=='__main__':
    automatic='--if-due' in sys.argv
    try:run(automatic)
    except (Exception,SystemExit):
        if automatic:atomic(STATE/'auto-train-retry.json',json.dumps({'after':time.time()+600}))
        raise
