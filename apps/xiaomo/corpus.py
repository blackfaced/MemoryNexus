"""Local, role-aware corpus for a Chinese desktop companion."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

STATE = Path(os.environ.get("XIAOMO_STATE", Path.home() / "Library/Application Support/XiaoMo"))
_config = STATE / "paths.json"
_paths = json.loads(_config.read_text(encoding="utf-8")) if _config.is_file() else {}

def local_path(env, key, default):
    path = Path(os.environ.get(env) or _paths.get(key) or default).expanduser()
    if not path.is_absolute():
        raise ValueError(f"{env} / {key} 需要绝对路径")
    return path

MODEL = local_path("XIAOMO_MODEL", "model", STATE / "models/Qwen3-4B-Base-MLX-4bit")
CORPUS_SPEC = local_path("XIAOMO_CORPUS_SPEC", "corpus_spec", STATE / "corpus-spec.zip")
LEDGER = local_path("XIAOMO_LEDGER", "feedback_ledger", Path.home() / ".local/share/memorynexus/xiaomo-feedback.sqlite")
CLI = local_path("XIAOMO_NEXUS", "nexus_cli", Path.home() / ".local/bin/memorynexus-feedback-cli")
TAG = "桌宠语料/v1 "
LIKE_TAG = "桌宠点赞/v1 "
REMINDER_TAG = "桌宠提醒点赞/v2 "
LIKE_BATCH = 8
# Match a whole everyday expression. Only these user-authored utterances are auto-selected.
# A neutral situation describes its conversational function, not a reconstructed dialogue.
INTENTS = [
    ("对方提出了一个主意，你觉得可以", r"(?:嗯[，, ]*)?(?:挺好(?:的)?|蛮好(?:的)?|挺不错(?:的)?|不错(?:啊|哦|嘛)?|可以(?:啊|呀|的|呢)?|也行|我觉得可以|这个可以|行(?:啊|呀|吧)?|好(?:啊|呀|哇|嘞|的|吧)?|没问题|那就这样(?:吧)?|就这么定了)"),
    ("对方把事情说明白了，接一句", r"(?:嗯[，, ]*)?(?:知道了|明白(?:了)?|懂了|原来如此|原来是这样(?:啊)?|我懂了|我明白了|了解(?:了)?|收到(?:了)?|看到了|是这样(?:啊)?|这样啊)"),
    ("对方问是不是这个意思，简短回应", r"(?:嗯[，, ]*)?(?:对(?:的|啊|呀|哦)?|是(?:的|啊|呀|哦)|没错|正是|对对(?:对)?|差不多(?:吧)?|就是这样|就是这个意思)"),
    ("事情还没定，想先缓一缓", r"(?:先等等(?:吧)?|等(?:一)?下(?:啊)?|稍等(?:一下)?|等等(?:啊|看)?|慢慢来|不急(?:不急)?|别急|先不急|再等等|我想想|让我想想|不着急)"),
    ("朋友说了件好笑的事，回应一下", r"(?:哈{2,6}|哈哈[，, ]*(?:确实|可以|好|也是)|笑死(?:我了)?|有点意思|挺有意思(?:的)?|好玩(?:儿)?|挺好玩(?:的)?)"),
    ("朋友刚帮了个忙，接一句", r"(?:好(?:的)?[，, ]*)?(?:谢谢(?:啦|啊|你)?|多谢(?:啦)?|辛苦(?:啦|了)|谢啦)"),
    ("事情没有预想的顺利，轻轻接住", r"(?:没事(?:的|儿)?|没关系(?:的)?|没啥|那也行|还好(?:吧)?|有点可惜|可惜了|算了(?:吧)?|下次再说(?:吧)?|也是|确实|我也觉得)"),
]
INTENTS += [
    ("刚看到一个做得不错的东西，随口评价", r"(?:感觉不错|挺好的|这个打印的挺好的|感觉好点了|还不错|看着挺好的)"),
    ("一段内容给人的感觉太长或太细了", r"(?:这个拖太长了|这个又太具体了|这个好像太具体了|不要太多太难)"),
    ("两个选项各有优缺点，问问朋友的想法", r"(?:你觉得哪个比较好|你觉得这样怎么样|你觉得合适么|怎么样比较好)"),
    ("眼前的结果跟预想有出入，轻轻表示怀疑", r"(?:不对吧|不太行|不对|好像又不行了|怎么回事|不知道为啥|但是不稳定)"),
    ("已经告一段落，回应一下", r"(?:好了|好的好的|嗯好的|嗯好可以的|好的可以|好的继续|嗯继续|继续吧|我觉得可以继续)"),
    ("对方正琢磨要不要再改一次，接一句", r"(?:再看下|不用了|不用理它|可以调整|那你做一个玩玩|不用|没事)"),
]
INTENTS = [(k,re.compile(v)) for k,v in INTENTS]
PRIVATE = re.compile(r"https?://|[\w.+%-]+@[\w.-]+\.[a-zA-Z]+|(?:\d[ -]?){7,}|(?:/Users/|/home/)|(?:api[_ -]?key|token\s*[:=]|密码[是：:]|sk-[a-z0-9]{8,})",re.I)

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def classify(s):
    if not isinstance(s,str) or len(s)>32 or '\n' in s: return None
    clean=s.strip()
    core=clean.rstrip("。！!？?～~….,， ")
    return next(((scene,clean) for scene,pattern in INTENTS if pattern.fullmatch(core)),None)

def nexus(action,payload=None):
    if not CLI.is_file() or (action=="observation-history" and not LEDGER.is_file()):
        raise RuntimeError("MemoryNexus 的 CLI 或账本未就绪")
    p=subprocess.run([str(CLI),"--ledger",str(LEDGER),action],input=json.dumps(payload,ensure_ascii=False) if payload else None,capture_output=True,text=True,timeout=15)
    data=json.loads(p.stdout)
    if p.returncode or data.get('status')=='rejected': raise RuntimeError(data.get('message','MemoryNexus 拒绝了请求'))
    return data

def statement(scene,line,tag=TAG):
    scene,line=scene.strip(),line.strip()
    if not 1<=len(scene)<=120 or not 1<=len(line)<=40 or any('\n' in x or PRIVATE.search(x) for x in (scene,line)):
        raise ValueError("场景须为 1–120 字，台词须为 1–40 字，请去掉换行、联系方式或密钥。")
    return tag+json.dumps({'场景':scene,'台词':line},ensure_ascii=False,separators=(',',':'))

def reminder_statement(scene,line,impression):
    # One receipt binds the approved wording to the context frozen at display time.
    statement(scene,line,LIKE_TAG)
    choices={'kind':('waiting','failed','stopped','finished','clear','partial','idle','switch'),
             'source':('Codex','MiniMax','Kimi','DeepSeek','desktop'),
             'activity':('returning','switching','pause','idle'),
             'period':('morning','afternoon','evening','night')}
    if (not isinstance(impression,dict) or set(impression)!={'id','topic',*choices}
        or not isinstance(impression['id'],str) or not isinstance(impression['topic'],str)
        or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',impression['id'])
        or not re.fullmatch('(?:[0-9a-f]{24})?',impression['topic'])
        or any(impression[k] not in options for k,options in choices.items())):
        raise ValueError('提醒现场信息无效')
    return REMINDER_TAG+json.dumps(dict(scene=scene.strip(),line=line.strip(),impression=impression),
                                   ensure_ascii=False,sort_keys=True,separators=(',',':'))

def reminder_votes(history):
    votes={}
    for item in history:
        s=item.get('statement','')
        if not item.get('is_current') or item.get('source')!='owner_report' or not s.startswith(REMINDER_TAG):continue
        try:
            data=json.loads(s[len(REMINDER_TAG):])
            if reminder_statement(**data)==s:votes[data['impression']['id']]=data
        except (ValueError,KeyError,TypeError,AttributeError):continue
    return votes

def observations(tag=TAG,history=None):
    rows=[]
    if history is None:history=nexus("observation-history")['observations']
    for item in sorted(history, key=lambda v:(v.get("confirmed_at",""),v["id"])):
        s=item.get('statement','')
        if item.get('is_current') is not True or item.get('source')!='owner_report' or not s.startswith(tag): continue
        try:
            d=json.loads(s[len(tag):]); scene,line=d['场景'],d['台词']
            if statement(scene,line,tag)!=s: continue
        except (ValueError,KeyError,TypeError,AttributeError): continue
        rows.append((item['id'],scene,line))
    if tag==LIKE_TAG:
        seen={(scene,line) for _,scene,line in rows}
        for v in reminder_votes(history).values():
            pair=v['scene'],v['line']
            if pair not in seen:
                rows.append((digest(statement(*pair,LIKE_TAG)),*pair));seen.add(pair)
    return rows

def mini():
    p=Path.home()/'.minimax/v2/sqlite/runtime-state.sqlite'
    if not p.exists(): return
    with sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True) as db:
        sql="""SELECT r.session_id,r.data_json FROM local_runtime_message_rows r
        JOIN local_runtime_sessions s ON s.session_id=r.session_id
        WHERE r.role='user' AND (r.source='api' OR r.source IS NULL)
        AND s.session_kind='conversation' AND coalesce(s.origin_cron_id,'')=''
        ORDER BY r.id DESC"""
        for sid,data in db.execute(sql):
            d=json.loads(data)
            if d.get('role')=='user' and d.get('msg_type')==1 and d.get('source') in (None,'api'):
                yield sid,d.get('msg_content')

@contextmanager
def stream(p):
    if p.suffix=='.zst':
        with subprocess.Popen([shutil.which('zstd') or '/opt/homebrew/bin/zstd','-dcq',str(p)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
            try: yield proc.stdout
            finally: proc.stdout.close()
    else:
        with p.open('rb') as f: yield f

def codex(limit):
    home=Path.home()/'.codex'
    files=sorted((*home.glob('sessions/*/*/*/rollout-*.jsonl*'),*home.glob('archived_sessions/rollout-*.jsonl*')),key=lambda p:p.name,reverse=True)
    for p in files[:limit]:
        with stream(p) as lines:
            for l in lines:
                if b'"user_message"' not in l and b'"UserMessage"' not in l and b'"session_meta"' not in l: continue
                try: d=json.loads(l)
                except (UnicodeDecodeError,ValueError): continue
                v=d.get('payload',{})
                if d.get('type')=='session_meta':
                    source=v.get('source'); parent=v.get('thread_source')
                    if isinstance(source,dict) or source in ('exec','subagent') or isinstance(parent,dict) and 'subagent' in parent: break
                if d.get('type')!='event_msg': continue
                if v.get('type')=='user_message': yield p.name.split('.jsonl')[0],v.get('message')
                elif v.get('type')=='item_completed' and v.get('item',{}).get('type')=='UserMessage':
                    parts=v['item'].get('content',[])
                    if len(parts)==1 and parts[0].get('type')=='text': yield p.name.split('.jsonl')[0],parts[0].get('text')

def row(source,sid,scene,line):
    return dict(source=source,group=digest(source+'|'+sid)[:20],scene=scene,line=line)

def collect(limit):
    data=[];seen=set()
    def add(source,sid,scene,line):
        key=(scene,line)
        if key not in seen:
            seen.add(key); data.append(row(source,sid,scene,line))
    history=nexus('observation-history')['observations']
    for uid,scene,line in observations(LIKE_TAG,history):add('冒泡点赞',uid,scene,line)
    for uid,scene,line in observations(TAG,history):add('MemoryNexus',uid,scene,line)
    # Interleave source attribution for co-occurring everyday phrases.
    sources={}
    for label,items in [('MiniMax',mini()),('Codex',codex(limit))]:
        unique={}
        for sid,s in items:
            if not isinstance(s,str): continue
            s=s.strip()
            if len(s)>140 or any(x in s for x in ("\n","<","`","http","@","/")) or PRIVATE.search(s): continue
            for clause in re.split(r"[，。！？；,!?;]",s):
                match=classify(clause)
                if match: unique.setdefault(match,sid)
        sources[label]=unique
    for pair in sorted(set().union(*sources.values())):
        eligible=[k for k in sources if pair in sources[k]]
        label=eligible[int(digest(str(pair)),16)%len(eligible)]
        add(label,sources[label][pair],*pair)
    if not CORPUS_SPEC.exists():
        return data
    with ZipFile(CORPUS_SPEC) as z:
        for raw in z.read('corpus-spec/templates/example_corpus.jsonl').splitlines():
            d=json.loads(raw)
            if d['id'] in ('react_0001','react_0002','react_0005'):
                add('交接示例',d['id'],d['scene_summary'],d['utterance_text'])
    return data

def atomic(path,value):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False,encoding='utf8') as f:
        f.write(value); temp=f.name
    os.replace(temp,path)

def refresh(limit=350):
    rows=collect(limit)
    atomic(STATE/'corpus.jsonl',''.join(json.dumps(d,ensure_ascii=False)+'\n' for d in rows))
    counts=dict(Counter(r['source'] for r in rows))
    print(json.dumps(counts,ensure_ascii=False),flush=True)
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--files',type=int,default=350)
    refresh(p.parse_args().files)
