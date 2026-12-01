"""One offline JSON-lines worker per running pet. No sockets or screen capture."""
import json
import os
import math
import random
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

os.environ.update(HF_HUB_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false')
from corpus import LIKE_TAG, MODEL, STATE, nexus, observations, statement

IDLE_LINES=['我去桌角趴会儿','伸个懒腰……','我在这儿呢','这一会儿挺安静','眯一会儿好了','哥们儿，我也歇会儿。']

def idle_remark(line):
    return (len(line)<=26 and re.search(r'歇|伸懒腰|伸个懒腰|眯|打盹|安静|桌角|趴|晒太阳|发呆|打个盹|陪你|我在这',line)
            and not re.search(r'[A-Za-z0-9]|文件|导出|进度|提交|任务|完成|失败|报错|审批|重启|安装|下载|屏幕',line))

class Pet:
    def __init__(self):
        self.model=None; self.version=None; self.last=''; self.pending=None
        self.memory_error=None; self.known=[]
        self.read_memory()

    def read_memory(self):
        try: self.known=observations();self.memory_error=None
        except Exception as e: self.memory_error=str(e); self.known=[]

    def load(self, use_adapter):
        import mlx.core as mx
        from mlx_lm import load
        version=None
        if use_adapter and (STATE/'active.json').exists():
            version=json.loads((STATE/'active.json').read_text())['version']
        if self.model is None or self.version!=version:
            self.model=None;mx.clear_cache()
            self.model,self.tok=load(MODEL,adapter_path=str(STATE/'adapters'/version) if version else None)
            if version:
                # Full strength over-repeated short agreement phrases in the first corpus.
                for _,module in self.model.named_modules():
                    if hasattr(module,'lora_a') and hasattr(module,'scale'):
                        module.scale *= .35
            self.version=version

    def has_learned_likes(self, adapt):
        manifest=STATE/'active.json'
        return adapt and manifest.exists() and bool(json.loads(manifest.read_text()).get('liked_ids'))

    def notice(self, scene, lines, favorites, adapt):
        # The harness determines the facts. The personal model scores ways to say them.
        options=[s for s in lines if s!=self.last] or lines
        weights=[2.0 if s in favorites and adapt else 1.0 for s in options]
        trained=self.has_learned_likes(adapt)
        if trained:
            import mlx.core as mx
            self.load(True)
            prefix=self.tok.encode('### 角色：小魔\n### 场景：'+scene+'\n小魔：')
            scores=[]
            for option in options:
                tokens=self.tok.encode(option,add_special_tokens=False)+[self.tok.eos_token_id]
                logits=self.model(mx.array([prefix+tokens[:-1]]))[0,len(prefix)-1:].astype(mx.float32)
                chosen=mx.take_along_axis(logits,mx.array(tokens)[:,None],axis=-1)[:,0]
                scores.append(float(mx.mean(chosen-mx.logsumexp(logits,axis=-1)).item()))
            best=max(scores)
            weights=[w*math.exp((s-best)/0.7) for w,s in zip(weights,scores)]
        self.last=random.choices(options,weights=weights,k=1)[0]
        return dict(text=self.last,origin='个人口吻' if trained else '进度冒泡')

    def reply(self,scene,mode,adapt,previous):
        scene=' '.join(scene.split())[:160]
        if not scene: raise ValueError('写一句话吧')
        # The formal ledger is authoritative after teaching, correction and retraction.
        self.read_memory()
        for _,known,line in reversed(self.known):
            if known==scene: return dict(text=line,origin='你教的')
        if mode=='idle' and not self.has_learned_likes(adapt):
            line=random.choice([s for s in IDLE_LINES if s!=self.last]);self.last=line
            return dict(text=line,origin='闲时台词')
        self.load(adapt)
        from mlx_lm import stream_generate
        from mlx_lm.sample_utils import make_sampler
        anchors='### 角色：小魔\n跟熟人说一句中文短话。只接眼前这件事。\n### 场景：导出进度还在走，编码器很忙\n小魔：这导出得等一会儿吧，别急\n### 场景：朋友说今天面试感觉不太好\n小魔：怎么个不好法\n'
        if mode=='idle':
            anchors='### 角色：小魔\n你是桌角的猫。安静时，随口说一句自己想怎么歇会儿。\n### 场景：桌面静了一会儿\n小魔：伸个懒腰，我陪你歇会儿。\n'
        if mode=='chat' and previous:
            anchors+='上次聊天：'+str(previous.get('user',''))[:80]+'\n小魔：'+str(previous.get('pet',''))[:40]+'\n'
        label='朋友说：' if mode=='chat' else ''
        prompt=anchors+'### 场景：'+label+scene+'\n小魔：'
        buf=''
        for r in stream_generate(self.model,self.tok,prompt=prompt,max_tokens=48,sampler=make_sampler(temp=.65,top_p=.9)):
            buf+=r.text
            if '\n' in buf or re.search('[。！？!?]',buf): break
        line=re.split(r'[\r\n]|###|小魔：|用户：|朋友说：|<\|',buf,maxsplit=1)[0].strip(' 「」“”"')
        if mode=='idle' and not idle_remark(line):
            liked=[l for _,s,l in observations(LIKE_TAG) if s==scene and idle_remark(l)]
            choices=list(dict.fromkeys(liked+IDLE_LINES))
            return self.notice(scene,choices,liked,adapt)
        if (not line or len(line)>40 or not re.search('[\u3400-\u9fff]',line)
            or re.search(r'(你妹|傻[逼比]|蠢货|他妈|去死|妈的|废物|作为一个|建议一|首先|\*\*|https?://|[{}]|[\w.+-]+@[\w.-]+)',line)
            or re.search(r'(.{1,6})(?:[，、, ]*\1){2,}',line) or line==self.last):
            line='我听着呢' if mode=='chat' else '我先在旁边待会儿'
            origin='兜底台词'
        else: origin='本机微调' if self.version else '原始底座'
        self.last=line
        return dict(text=line,origin=origin)

    def request(self,d):
        op=d['op']
        if op=='notice':return self.notice(d['scene'],d['lines'],d.get('favorites',[]),d.get('adapt',True))
        if op=='reply': return self.reply(d['scene'],d.get('mode','chat'),d.get('adapt',True),d.get('previous'))
        if op=='status':
            meta=json.loads((STATE/'active.json').read_text()) if (STATE/'active.json').exists() else {}
            return dict(meta=meta,known=len(self.known),memory_error=self.memory_error)
        if op=='draft':
            s=statement(d['scene'],d['line']); key=uuid.uuid4().hex
            self.pending=(key,dict(statement=s,kind='initial',occurred_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),source='owner_report',confirmation='confirmed',idempotency_key='xiaomo-'+key))
            return dict(key=key,statement=s)
        if op=='confirm':
            if not self.pending or d['key']!=self.pending[0]: raise ValueError('预览已失效，请重新打开')
            payload=self.pending[1];self.read_memory()
            if self.memory_error: raise RuntimeError(self.memory_error)
            if not any(statement(scene,line)==payload['statement'] for _,scene,line in self.known): nexus('observe',payload)
            self.read_memory()
            if not any(statement(scene,line)==payload['statement'] for _,scene,line in self.known): raise RuntimeError('账本未读回这条记录，可重试')
            self.pending=None
            return dict(saved=True)
        raise ValueError('未知操作')

if __name__=='__main__':
    pet=Pet()
    for line in sys.stdin:
        d={}
        try:
            d=json.loads(line); reply=pet.request(d)
            print(json.dumps(dict(id=d.get('id'),ok=True,**reply),ensure_ascii=False),flush=True)
        except Exception as e:
            print(json.dumps(dict(id=d.get('id'),ok=False,error=str(e)[:220]),ensure_ascii=False),flush=True)
