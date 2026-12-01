"""Checkpoint local harness evidence to a dedicated MemoryNexus task ledger."""
import copy
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from corpus import CLI, STATE, atomic, local_path
from harness_sources import codex, minimax, short
from harness_links import relations
from native_harnesses import deepseek, kimi

ADAPTERS={'Codex':codex,'MiniMax':minimax,'Kimi':kimi,'DeepSeek':deepseek}

BASE = STATE/'harness'
LEDGER = local_path('XIAOMO_TASK_LEDGER', 'task_ledger', Path.home()/'.local/share/memorynexus/tasks/xiaomo-harness.sqlite')
WINDOW = 48*3600*1000
HISTORY = 14*86400*1000
OPEN = {'needs_user','asked_async','question_unknown','async_unconfirmed'}
LABEL={'started':'本轮已启动','accepted':'已受理','ended':'本轮结束','failed':'本轮失败','stopped':'本轮中断',
       'needs_user':'等你答复','asked_async':'问过你，可继续工作','reported_ask':'回复中请你确认',
       'async_unconfirmed':'本轮已收尾，异步问题的答复待核',
       'question_unknown':'请求状态待核实','unverified':'运行状态待核实','unknown':'进度待核实'}
PREFIX='小魔进度/v1 '
def packed(data):return json.dumps(data,ensure_ascii=False,separators=(',',':'),sort_keys=True)
def hashkey(s):return hashlib.sha256(s.encode()).hexdigest()
def nowms():return int(time.time()*1000)
def default_state():return dict(sources={},cursor={},groups={},aliases={},last_ok={},pending={})
def uid(r):return r['client']+':'+r['sid']
def source_group(r):return ('task:'+r['binding']) if r['binding'] else r['client']+':'+r['root']
def resolve(group,aliases):
    seen=set()
    while group in aliases:
        if group in seen:raise ValueError('事项关联形成循环')
        seen.add(group);group=aliases[group]
    return group

def nexus(args,body):
    p=subprocess.run([str(CLI),'task',*map(str,args)],input=packed(body),text=True,capture_output=True,
                     env={**os.environ,'MEMORYNEXUS_TASK_LEDGER':str(LEDGER)},timeout=20)
    if p.returncode:
        try:message=json.loads(p.stdout)['message']
        except (KeyError,ValueError):message=p.stderr[:140]
        raise RuntimeError('MemoryNexus：'+message)
    return json.loads(p.stdout)

def read_ledger():
    if not LEDGER.exists():return {}
    out=nexus(['--ledger',LEDGER,'export'],{})['result']
    names={t['id']:t['display_name'] for t in out['tasks']}
    latest={}
    for rec in sorted(out['records'],key=lambda v:v['commit_sequence']):
        if rec.get('state')!='current' or not (rec.get('text') or '').startswith(PREFIX):continue
        r=json.loads(rec['text'][len(PREFIX):]);r.update(task_id=rec['task_id'],name=names[rec['task_id']],record_id=rec['id'])
        latest[uid(r)]=r
    return latest

def config(group):return BASE/'bindings'/hashkey(group)/'.memorynexus.json'

MAX_TEXT=1000

class CheckpointTooLong(ValueError):
    pass

def bounded_event(r,group):
    event={k:v for k,v in r.items() if k not in ('binding','root_title')}
    event['group']=hashkey(group)[:24]
    if len(PREFIX+packed(event))<=MAX_TEXT:return event
    # Budget the actual JSON representation, including quoting and escapes.
    def shorten(container,key):
        original=container[key]
        container[key]=''
        spare=MAX_TEXT-len(PREFIX+packed(event))
        if spare<0:return False
        lo,hi=0,min(len(original),spare)
        while lo<hi:
            mid=(lo+hi+1)//2
            if len(packed(original[:mid]))-2<=spare:lo=mid
            else:hi=mid-1
        container[key]=original[:lo]
        return True
    for field in ('detail','intent','title','question','agent'):
        if field in event and shorten(event,field):return event
    if 'requests' in event:
        event['requests']=[list(q) for q in event['requests']]
        for request in event['requests']:
            if shorten(request,2):return event
    raise CheckpointTooLong('会话或请求标识超出账本上限，来源进度待核')

def write_checkpoint(state,r,group,last):
    event=bounded_event(r,group)
    token=uid(r)
    if last and all(last.get(k)==v for k,v in event.items()):
        state['pending'].pop(token,None)
        return None
    cfg=config(group);cfg.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if group not in state['groups']:
        state['groups'][group]=r['root_title']
    if not cfg.exists():
        nexus(['--config',cfg,'init'],dict(idempotency_key='group-'+hashkey(group),display_name=state['groups'][group],
              confirmation='confirmed',automatic_capture=['execution']))
    text=PREFIX+packed(event)
    run=str(uuid.uuid5(uuid.NAMESPACE_URL,uid(r)+'/'+(r['turn'] or r['sid'])))
    before=last['record_id'] if last else 'first'
    body=dict(idempotency_key='cp-'+hashkey(packed([group,before,text])),client=r['client'].lower(),run_id=run,
              kind='execution',text=text,occurred_at=datetime.fromtimestamp(r['stamp']/1000,timezone.utc).isoformat(timespec='milliseconds'))
    state['pending'][token]=dict(group=group,body=body)
    persist(state)
    nexus(['--config',cfg,'record'],body)
    del state['pending'][token]
    return event

def persist(state):atomic(BASE/'progress.json',packed(state))

def apply_alias(state,latest,src,dst):
    available={r['group'] for r in latest.values()}
    keys={hashkey(g)[:24]:g for g in state['groups']}
    if src==dst or not {src,dst}<=available or src not in keys or dst not in keys:
        raise ValueError('事项列表已变化，请刷新后再归组')
    a,b=keys[src],keys[dst]
    if resolve(b,state['aliases'])==a:raise ValueError('不能把事情并到自己')
    state['last_merge']=[a,state['aliases'].get(a)]
    state['aliases'][a]=b

def overview(rows,now,errors,evidence=None,stale=None):
    def verified(r):
        return uid(r) not in stale if stale is not None else r['client'] not in errors
    def who(r):
        return r['client'] if r['agent']=='主 agent' else r['client']+' 的 '+r['agent'].split('/')[-1]
    def subject(r):
        return short(re.sub(r'[（(]隔离工作区[）)]$', '', r['name']),23)
    groups=defaultdict(list)
    links=relations(rows,evidence or {},now-HISTORY)
    for r in rows:
        groups[r['group']].append(r)
    items=[]
    for key,rs in groups.items():
        rs.sort(key=lambda r:(verified(r) and r['status']=='needs_user',r['stamp']),reverse=True)
        actors=[]
        for r in rs:
            status=r['status'];label=LABEL.get(status,'进度待核实')
            if status in ('started','accepted') and now-r['stamp']>15*60000:label+=' · 后续待核'
            if not verified(r):label='上次记录 · '+label
            tm=datetime.fromtimestamp(r['stamp']/1000).astimezone().strftime('%m-%d %H:%M')
            actors.append(dict(id=uid(r),client=r['client'],actor=r['agent'],status=label,
                               intent=r.get('intent',''),verified=verified(r),
                               detail=r['detail'] or '暂时没有这轮的文字回报',question=r.get('question',''),
                               at=tm,reference=r['client']+' / '+r['sid']+' / '+(r['ref'] or r['turn'] or '会话'),
                               url='codex://threads/'+r['sid'] if r['client']=='Codex' else ''))
        shared=len({r['client'] for r in rs})>1
        items.append(dict(id=key,title=rs[0]['name'],taskID=rs[0]['task_id'],agents=actors,
                          shared=shared,links=links.get(key,[]),
                          historical=all(r['stamp']<now-WINDOW and r['status'] not in OPEN for r in rs),
                          urgent=any(r['status']=='needs_user' and verified(r) for r in rs),sort=max(r['stamp'] for r in rs)))
    items.sort(key=lambda g:(g['urgent'],g['sort']),reverse=True)
    fresh=sorted((r for r in rows if verified(r)),key=lambda r:r['stamp'],reverse=True)
    waits=[r for r in fresh if r['status']=='needs_user']
    asks=[r for r in fresh if r['status'] in ('asked_async','async_unconfirmed','reported_ask','question_unknown')]
    if waits:
        r=waits[0]
        brief=f"哥们儿，{who(r)} 在「{subject(r)}」里等你：{short(r['question'],40)}"
        if len(waits)>1:brief+=f'。另外还有 {len(waits)-1} 个在等。'
    elif errors:
        brief='这次有一路没看全，先给你摆上最近留的进度。'
    elif any(not item['historical'] for item in items):
        active=next((r for r in fresh if r['status'] in ('started','accepted') and now-r['stamp']<=15*60000),None)
        ended=next((r for r in fresh if r['status']=='ended' and r['root']==r['sid'] and r['stamp']>=now-WINDOW),None)
        if asks:
            r=asks[0]
            brief=f"{who(r)} 在「{subject(r)}」提过问题，没看到卡住等你的请求。"
        else:
            parts=['哥们儿']
            if active:parts.append(f"{who(active)} 刚在忙「{subject(active)}」")
            if ended:parts.append(f"{who(ended)} 交了「{subject(ended)}」这轮的回报")
            brief='，'.join(parts)+'。眼下没看到谁在等你。'
    else:brief='这两天没看到接入的 agent 有新动静。'
    sources=[]
    for client in ADAPTERS:
        last=next((r for r in fresh if r['client']==client),None)
        label='读取失败' if client in errors else '近两周无任务回报'
        if client in errors:label=errors[client]
        elif last:label=datetime.fromtimestamp(last['stamp']/1000).astimezone().strftime('%m-%d %H:%M')
        sources.append(dict(client=client,latest=label))
    pairs={tuple(sorted([g,link['peer']])) for g,notes in links.items() for link in notes}
    shared_count=sum(g['shared'] for g in items)
    lines=[]
    if shared_count:lines.append(f"{shared_count} 件事在多个工具里都有明确归属")
    if pairs:lines.append(f"顺着提交和交付文件，找到了 {len(pairs)} 组跨工具的协作线索")
    cross_brief=('哥们儿，'+'，'.join(lines)+'。') if lines else '这两周还没找到能对得上的跨工具事项。'
    if waits:cross_brief+=' '+brief
    elif errors:cross_brief+=' 部分来源还没读全。'
    else:cross_brief+=' 眼下没看到谁卡着等你。'
    requests=[dict(session=r['sid'],request=key,created=ms,question=question or '有一项待答请求',
                   title=r['name'],url='codex://threads/'+r['sid'])
              for r in waits if r['client']=='Codex' for key,ms,question in r.get('requests',[])]
    return dict(groups=items,brief=brief,crossBrief=cross_brief,waiting=len(waits),asked=len(asks),
                sources=sources,requests=requests)

def scan(action=None,**kwargs):
    BASE.mkdir(mode=0o700,parents=True,exist_ok=True)
    LEDGER.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (BASE/'sync.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        f=BASE/'progress.json'
        state=json.loads(f.read_text()) if f.exists() else default_state()
        if state['groups'] and not LEDGER.is_file():raise RuntimeError('原任务账本缺失，请恢复后重试')
        # Replay a staged envelope before examining a newer source snapshot.
        for key,p in list(state['pending'].items()):
            # Old oversized envelopes could never be accepted. Keep the original
            # until we have a writable replacement from that session.
            if len(p['body']['text'])>MAX_TEXT:continue
            nexus(['--config',config(p['group']),'record'],p['body']);del state['pending'][key]
        latest=read_ledger()
        if action=='merge':apply_alias(state,latest,kwargs['source'],kwargs['target'])
        elif action=='undo' and state.get('last_merge'):
            key,old=state.pop('last_merge')
            if old is None:state['aliases'].pop(key,None)
            else:state['aliases'][key]=old
        start=nowms(); seen=set(); stale=set(); errors={}; changed={}
        evidence=state.setdefault('evidence',{})
        for client,reader in ADAPTERS.items():
            # On reopening after a longer absence include activity since the last good scan.
            since=min(start-HISTORY,state['last_ok'].get(client,start))
            cache=copy.deepcopy(state['cursor'].get(client,{}))
            try:rows=reader(since,cache)
            except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as e:
                errors[client]=short(str(e),100)
                stale.update(key for key,r in latest.items() if r['client']==client)
                continue
            for r in sorted(rows,key=lambda r:r['stamp']):
                if '_unavailable' in r:
                    errors[client]=r['_unavailable']
                    stale.add(uid(r))
                    continue
                if not r['stamp'] or (r['stamp']<since and uid(r) not in latest and r['status'] not in OPEN):continue
                key=uid(r);seen.add(key);group=resolve(source_group(r),state['aliases'])
                if '_evidence' in r:evidence[key]=r.pop('_evidence')
                try:expected=write_checkpoint(state,r,group,latest.get(key))
                except CheckpointTooLong as e:
                    errors[client]=str(e)
                    stale.add(key)
                    continue
                if expected is not None:changed[key]=expected
            state['cursor'][client]=cache
            if client not in errors:state['last_ok'][client]=start
        for key,p in state['pending'].items():
            if len(p['body']['text'])>MAX_TEXT:
                errors.setdefault(key.partition(':')[0],'旧记录超过账本上限，来源进度待核')
                stale.add(key)
        updates=len(changed)
        if updates:latest=read_ledger()
        # Never acknowledge a new cursor unless every corresponding record can be read back.
        for key,expected in changed.items():
            if not all(latest.get(key,{}).get(k)==v for k,v in expected.items()):
                raise RuntimeError('新进度尚未从 MemoryNexus 读回')
        visible=[r for key,r in latest.items() if (key in seen or key in stale)
                 and (r['stamp']>=start-HISTORY or r['status'] in OPEN)]
        persist(state)
        result=overview(visible,start,errors,evidence,stale)
        result.update(errors=errors,updates=updates,readAt=datetime.now().astimezone().strftime('%H:%M:%S'),
                      canUndo=bool(state.get('last_merge')),ledger=str(LEDGER))
        return result

if __name__=='__main__':
    os.umask(0o077)
    for line in sys.stdin:
        try:
            req=json.loads(line); out=scan(**req); print(packed(dict(ok=True,**out)),flush=True)
        except Exception as e:print(packed(dict(ok=False,error=short(str(e),200))),flush=True)
