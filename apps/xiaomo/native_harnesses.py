"""Read task-bearing Kimi and DSH NEXT events, without starting either harness."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from harness_links import remember, workspace
from harness_sources import ask_from_report, excerpt, rooted, session, short, task_link, timestamp

HOME = Path.home()
SUPPORT = HOME/'Library/Application Support'
KIMI_DESKTOP = SUPPORT/'kimi-desktop'
KIMI_RUNTIME = KIMI_DESKTOP/'daimon-share/daimon/runtime/kimi-code/home/sessions'
ZSTD = shutil.which('zstd') or '/opt/homebrew/bin/zstd'

def parts(value):
    if isinstance(value,str):return value
    if not isinstance(value,list):return ''
    return ' '.join(v['text'] for v in value if isinstance(v,dict) and v.get('type')=='text' and isinstance(v.get('text'),str))

def state():
    return dict(stamp=0,turn='',status='unknown',detail='',pending={},ref='',first='',binding='',marks={},
                name='',parent='',cwd='',agent='',question='',intent='')

def begin(s,turn):
    s.update(turn=str(turn),status='started',detail='本轮已开始',pending={},question='')

def report(s,text,ms):
    if text.strip():
        s['detail']=excerpt(text)
        s['question']=ask_from_report(text)
        remember(s['marks'],text,ms)

def requested(s,text):
    if not s['first'] and text.strip():
        s['first']=excerpt(text)[:70]
    if text.strip() and not re.fullmatch(r'(?:继续|好的?|行|嗯+|OK|是|[0-9])\s*[。！.!]?',text.strip(),re.I):
        s['intent']=excerpt(text)[:72]
        s['binding']=task_link(text) if len(text)<1200 else ''

def end(s,reason):
    s['pending'].clear()
    s['status']={'completed':'ended','stopped':'stopped','cancelled':'stopped','canceled':'stopped',
                 'aborted':'stopped','interrupted':'stopped','error':'failed','failed':'failed'}.get(reason,'unknown')
    if s['status']!='ended':
        s['question']=''
        s['detail']='本轮停止原因：'+short(reason,60)+('。上一条进展：'+s['detail'] if s['detail'] else '')

def kimi_event(s,e):
    kind=e.get('type');ms=timestamp(e.get('time'));ref=e.get('id') or e.get('promptId') or ''
    if not ms:return
    if kind=='turn.prompt':
        begin(s,e.get('turnId',''))
        prompt=re.sub(r'<system\b[^>]*>.*?</system>|<meta\b[^>]*?/?>',' ',parts(e.get('input')),flags=re.S)
        requested(s,prompt)
    elif kind=='agent.message.appended':
        msg=e.get('message',{}).get('message',{})
        if msg.get('role')!='assistant' or not parts(msg.get('content')):return
        report(s,parts(msg['content']),ms);ref=msg.get('id') or ref
    elif kind=='interaction.request' and e.get('id'):
        req=e.get('request') or {};qs=req.get('questions') or [{}]
        q=qs[0].get('question') or req.get('question') or ('请批准 '+str(req.get('toolName','这项操作')))
        s['pending'][e['id']]=short(q,110)
    elif kind=='interaction.resolved' and e.get('id') in s['pending']:
        del s['pending'][e['id']]
    elif kind=='turn.ended' and str(e.get('turnId',''))==s['turn']:
        end(s,str(e.get('reason','')))
    else:return
    s.update(stamp=ms,ref=str(ref or s['turn']))

def dsh_event(s,e):
    k=e.get('type');d=e.get('data') or {};ms=timestamp(e.get('time'))
    if k=='session':
        s.update(cwd=e.get('cwd',''),parent=e.get('parentSession',''),agent=e.get('agentPreset',''));return
    if k=='session/title':
        title=d.get('title','');s['name']=short(title,75);s['title_binding']=task_link(title);return
    if k=='subagent/descriptor':s['agent']=short(d.get('label',''),50);return
    if not ms:return
    if k=='turn/start':begin(s,d.get('turn',''))
    elif k=='user/message' and (d.get('source') or {}).get('kind')=='user':
        requested(s,parts(d.get('content')))
    elif k=='assistant/message':
        msg=d.get('message',{})
        if msg.get('role')!='assistant' or not parts(msg.get('content')):return
        report(s,parts(msg['content']),ms)
    elif k=='approval/asked' and d.get('id'):
        s['pending'][str(d['id'])]=short(d.get('reason') or d.get('description') or '有一项操作需要批准',100)
    elif k=='approval/decided' and str(d.get('id')) in s['pending']:
        del s['pending'][str(d['id'])]
    elif k=='tool/call' and d.get('name') in ('ask_user_question','AskUserQuestion') and d.get('callId'):
        args=d.get('arguments') or {}
        if isinstance(args,str):
            try:args=json.loads(args)
            except ValueError:args={}
        qs=args.get('questions') or [{}]
        s['pending'][str(d['callId'])]=short(qs[0].get('question') or args.get('question') or '有个问题等你答复',110)
    elif k=='tool/result':
        key=str((d.get('message') or {}).get('toolCallId'))
        if key not in s['pending']:return
        del s['pending'][key]
    elif k=='turn/end' and str(d.get('turn',''))==s['turn']:
        reason=d.get('reason') or {}
        end(s,reason.get('kind','') if isinstance(reason,dict) else str(reason))
        if isinstance(reason,dict) and s['status']=='failed':
            code=re.search(r'\b([45]\d\d)\b',str(reason.get('error','')))
            if code:s['detail']='本轮调用失败（HTTP '+code[1]+'）'
    else:return
    s.update(ref=str(e.get('seq') or s['turn']),stamp=ms)

def read_events(path,cache,reducer):
    stat=path.stat();key=str(path)
    signature=[3,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns]
    old=cache.get(key,{})
    if old.get('signature')==signature:return old['state']
    s=state()
    def consume(lines):
        for line in lines:
            if not line.endswith(b'\n'):break
            obj=json.loads(line)
            if isinstance(obj,dict):reducer(s,obj)
    if path.suffix in ('.zstd','.zst'):
        with subprocess.Popen([ZSTD,'-dcq',str(path)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
            try:consume(p.stdout)
            finally:p.stdout.close()
            if p.wait():raise ValueError('DeepSeek 会话压缩日志未完整读出')
    else:
        with path.open('rb') as f:consume(f)
    cache[key]=dict(signature=signature,state=s)
    return s

def checkpoint(client,s,sid,root,title,root_title,agent,cwd,binding):
    r=session(client,sid,root,title,root_title,agent)
    r.update({k:s[k] for k in ('turn','status','ref','detail','stamp')})
    r.update(binding=binding,intent=s['intent'],_evidence=[workspace(cwd),s['marks']])
    if s['pending']:r.update(status='needs_user',question='；'.join(s['pending'].values())[:150])
    elif s['question'] and s['status']=='ended':r.update(status='reported_ask',question=s['question'])
    return r

def session_dirs(base):
    # pathlib.glob silently skips directories it cannot enumerate.
    for project in base.iterdir():
        if project.is_dir():
            for folder in project.iterdir():
                if folder.is_dir():
                    yield folder

def prune_logs(cache,seen):
    missing=set(cache)-seen
    if any(cache[key]['state']['pending'] for key in missing):
        raise FileNotFoundError('上次有待答请求的会话日志暂不可读')
    for key in missing:
        del cache[key]

def kimi(since,cache):
    roots=[('cli',Path(os.environ.get('XIAOMO_KIMI_CLI',HOME/'.kimi-code/sessions'))),
           ('desktop',Path(os.environ.get('XIAOMO_KIMI_DESKTOP',KIMI_RUNTIME)))]
    if not any(root.is_dir() for _,root in roots):raise FileNotFoundError('未找到 Kimi 会话目录')
    titles_path=Path(os.environ.get('XIAOMO_KIMI_TITLES',KIMI_DESKTOP/'kimi-agent/conversation-titles.json'))
    titles=json.loads(titles_path.read_text()) if titles_path.is_file() else {}
    rows={};seen=set();archived=set()
    for source,root in roots:
        if not root.exists():
            if any(k.startswith(str(root)+'/') for k in cache):
                raise FileNotFoundError('Kimi 上次可读的 '+source+' 会话目录暂不可用')
            continue
        for folder in session_dirs(root):
            meta=folder/'state.json'
            if meta.parent.name.startswith('ctitle-'):continue
            if not meta.exists():continue
            m=json.loads(meta.read_text());custom=m.get('custom') or {}
            if m.get('archived') or custom.get('sessionKind','conversation')!='conversation':
                archived.add(folder)
                continue
            native=custom.get('conversationKey') or m.get('id') or meta.parent.name
            main=source+':'+native; title=titles.get(native) or m.get('title') or ''
            agents=folder/'agents'
            wires=sorted((p/'wire.jsonl' for p in agents.iterdir() if p.is_dir() and (p/'wire.jsonl').is_file()),
                         key=lambda p:p.parent.name!='main') if agents.exists() else []
            root_title=title;binding=task_link(title)
            for wire in wires:
                seen.add(str(wire));s=read_events(wire,cache,kimi_event)
                if not s['stamp']:continue
                agent=wire.parent.name;sid=main if agent=='main' else main+'/'+agent
                if agent=='main':root_title=title or s['first'];binding=binding or s['binding']
                r=checkpoint('Kimi',s,sid,main,title or s['first'],root_title or s['first'],
                             agent,m.get('cwd',''),binding)
                if sid not in rows or rows[sid]['stamp']<r['stamp']:rows[sid]=r
    for key in list(cache):
        if Path(key).parents[2] in archived:del cache[key]
    prune_logs(cache,seen)
    return list(rows.values())

def deepseek(since,cache):
    setting=SUPPORT/'DSH NEXT/home/desktop-next-last-home.json'
    if 'XIAOMO_DEEPSEEK_SESSIONS' in os.environ:base=Path(os.environ['XIAOMO_DEEPSEEK_SESSIONS'])
    else:
        home=Path(json.loads(setting.read_text())['home']) if setting.exists() else HOME/'.dsh'
        base=home/'sessions'
    if not base.is_dir():raise FileNotFoundError('未找到 DSH NEXT 会话目录')
    states={};seen=set()
    for folder in session_dirs(base):
        for filename in ('session.v4.jsonl','session.v4.jsonl.zstd','session.v4.jsonl.zst'):
            path=folder/filename
            if not path.is_file():continue
            seen.add(str(path));s=read_events(path,cache,dsh_event)
            if s['stamp']:states[folder.name]=s
            break
    # A compressed and an uncompressed log in the same folder represent one session.
    present={Path(key).parent for key in seen}
    for key in set(cache)-seen:
        if Path(key).parent in present:del cache[key]
    prune_logs(cache,seen)
    parents={sid:s['parent'] for sid,s in states.items() if s['parent'] in states}
    rows=[]
    for sid,s in states.items():
        root=rooted(sid,parents);p=states[root];title=s['name'] or s['first']
        rows.append(checkpoint('DeepSeek',s,sid,root,title,p['name'] or p['first'],s['agent'] or '主 agent',
                               s['cwd'],p.get('title_binding') or p['binding']))
    return rows
