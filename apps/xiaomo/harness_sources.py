"""Read local harness evidence. Each adapter yields current session checkpoints."""
import json
import os
import re
import sqlite3
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from harness_links import remember, workspace

HOME = Path.home()
CODEX = Path(os.environ.get('XIAOMO_CODEX_DB', HOME/'.codex/state_5.sqlite'))
MINIMAX = Path(os.environ.get('XIAOMO_MINIMAX_DB', HOME/'.minimax/v2/sqlite/runtime-state.sqlite'))
OPEN_QUESTION = {'pending','open','awaiting_answer','waiting','requested','presented','unanswered','awaiting_response','active'}
CLOSED_QUESTION = {'expired','answered','dismissed','cancelled','canceled','resolved','rejected','completed'}
SECRET = re.compile(r'https?://\S+|[\w.+%-]+@[\w.-]+\.[a-zA-Z]+|(?:/Users/|/home/|/private/)\S+|(?:sk-|gh[pousr]_|github_pat_|AKIA)[A-Za-z0-9_-]{8,}|(?:token|secret|password|api[_ -]?key|密钥|密码)\s*[:=：]\s*\S+|(?<!\d)1[3-9]\d{9}(?!\d)',re.I)

def short(s, size=125):
    if not isinstance(s,str): return ''
    s=re.sub(r'\[([^\[\]]{1,90})\]\([^)]*\)',r'\1',s)
    s=SECRET.sub('〔已省略〕',s)
    return ' '.join(re.sub(r'[*`#|]+',' ',s).split())[:size].strip(' -')

def excerpt(s):
    s=re.sub(r'```.*?(?:```|$)',' ',str(s or ''),flags=re.S)
    lines=[short(v,160) for v in s.splitlines() if v.strip() and not v.lstrip().startswith(('|---','---','<','{'))]
    return short(' · '.join(v for v in lines if v)[:420],145)

def ask_from_report(s):
    # Optional offers and historical mentions do not prove a pending request.
    for raw in reversed(str(s or '').splitlines()[-6:]):
        t=short(raw,125)
        if re.search(r'^(?:现在|接下来|最后)?(?:需要你(?:确认|选择|批准)|请你(?:确认|选择|批准)|等你(?:确认|选择|批准)|等你拍板)',t):
            return t
    return ''

@contextmanager
def read_db(path):
    db=sqlite3.connect('file:'+quote(str(path))+'?mode=ro',uri=True,timeout=3)
    db.row_factory=sqlite3.Row
    try:
        db.execute('begin')
        yield db
    finally: db.close()

def timestamp(v):
    if isinstance(v,(float,int)): return int(v if v>1e11 else v*1000)
    try:return int(datetime.fromisoformat(str(v).replace('Z','+00:00')).timestamp()*1000)
    except (ValueError,OverflowError):return 0

def session(client,sid,root,title,root_title,agent,path=''):
    return dict(client=client,sid=sid,root=root,title=short(title,75) or '未命名会话',
                root_title=short(root_title,75) or '未命名事项',agent=short(agent,45) or client,
                status='unknown',detail='',question='',stamp=0,turn='',ref='',binding='')

def task_link(title):
    # A shared directory may contain several goals. Bind only an explicit work item.
    title=str(title or '')
    tag=re.search(r'(?i)(?:memorynexus|task_id|任务号)\s*[:：= ]\s*([0-9a-f-]{36})',title)
    if tag:
        import uuid
        try:return 'uuid:'+str(uuid.UUID(tag[1]))
        except ValueError:pass
    refs=set(re.findall(r'https?://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)\b',title,re.I))
    if len(refs)==1:
        repo,n=refs.pop();return 'issue:'+repo.lower()+'#'+n
    return ''

def rooted(sid,parents):
    seen=set()
    while parents.get(sid) and sid not in seen:
        seen.add(sid);sid=parents[sid]
    return sid

def codex_event(state,d):
    v=d.get('payload',{});kind=d.get('type');typ=v.get('type','')
    ms=timestamp(d.get('timestamp'))
    if not ms:return
    def update(status=None,detail=None,ref=''):
        state['stamp']=ms
        if status:state['status']=status
        if detail is not None:state['detail']=detail
        state['ref']=ref or v.get('turn_id') or state['turn']
    def request(key, question):
        if key:
            prior=state['outstanding'].get(key)
            state['outstanding'][key]=[key, prior[1] if prior else ms, question]
            update(ref=key)
    if kind=='event_msg':
        if typ=='task_started':
            state.update(turn=v.get('turn_id',''),question='',outstanding={},soft='')
            update('started','本轮已开始')
        elif typ in ('task_complete','turn_aborted','turn_failed'):
            if state['turn'] and v.get('turn_id') and state['turn']!=v['turn_id']:return
            state['outstanding']={}
            report=v.get('last_agent_message') or state.get('detail','')
            state['question']=ask_from_report(report) if typ=='task_complete' else ''
            status={'task_complete':'ended','turn_aborted':'stopped','turn_failed':'failed'}[typ]
            update(status,excerpt(report) if typ=='task_complete' else ('本轮已中断' if typ=='turn_aborted' else '本轮失败'))
        elif typ in ('exec_approval_request','apply_patch_approval_request','request_permissions','request_user_input'):
            key=v.get('call_id') or v.get('id')
            request(key,short(v.get('reason') or '有一项批准或答复请求',100))
        elif typ in ('exec_approval_response','apply_patch_approval_response','request_user_input_response','request_permissions_response'):
            key=v.get('call_id') or v.get('id')
            if key in state['outstanding']:state['outstanding'].pop(key);update(ref=key)
        elif typ=='item_completed' and v.get('item',{}).get('type')=='CommandExecution':
            if state.get('status')=='started' and state.get('detail') in ('本轮已开始','正在运行本地命令'):
                item=v['item'];code=item.get('exit_code')
                if isinstance(code,int):
                    update(detail=f'本轮已有本地命令执行完毕（退出码 {code}），还没收到文字回报',ref=item.get('id',''))
        elif typ=='item_completed' and v.get('item',{}).get('type')=='UserMessage':
            if state.get('soft') or state.get('question'):
                state.update(soft='',question='');update()
    if kind=='response_item':
        if typ=='message' and v.get('role')=='user' and not state.get('first_user'):
            prompt=' '.join(c.get('text','') for c in v.get('content',[]) if c.get('type')=='input_text').strip()
            if prompt and not prompt.startswith(('<','# AGENTS.md','[agent')):
                state['first_user']=True
                if len(prompt)<1200:state['binding']=task_link(prompt)
        if typ=='message' and v.get('role')=='assistant' and v.get('phase') in ('commentary','final_answer'):
            body=' '.join(c.get('text','') for c in v.get('content',[]) if c.get('type')=='output_text')
            remember(state['marks'],body,ms)
            msg=excerpt(body)
            if msg:update(detail=msg,ref=v.get('id',''))
        elif typ=='function_call' and v.get('name','').split('.')[-1] in ('request_user_input_async','request_user_input'):
            try:
                args=json.loads(v.get('arguments','{}'));q=args['questions'][0]
                question=short(q.get('title') or q.get('question') or '有个问题想听你答复',100)
            except (ValueError,KeyError,IndexError,TypeError):question='有个问题想听你答复'
            if v.get('name','').endswith('_async'):state['soft']=question
            else:request(v.get('call_id'),question)
            update(ref=v.get('call_id',''))
        elif typ=='function_call_output' and v.get('call_id') in state['outstanding']:
            state['outstanding'].pop(v['call_id']);update(ref=v['call_id'])

def codex(since,cache):
    with read_db(CODEX) as db:
        threads={r['id']:dict(r) for r in db.execute("""select id,rollout_path,cwd,title,name,agent_path,
            agent_nickname,agent_role,thread_source,updated_at_ms,created_at_ms,archived,source from threads""")}
        parents={r[0]:r[1] for r in db.execute('select child_thread_id,parent_thread_id from thread_spawn_edges')}
    out=[]; selected=set()
    for sid,t in threads.items():
        if t['archived'] or t['thread_source'] not in ('user','subagent','agent_created_thread',None) or (t['thread_source']=='subagent' and sid not in parents):continue
        if (t['updated_at_ms'] or 0)>=since or sid in cache:selected.add(sid)
    for sid in selected:
        t=threads[sid];root=rooted(sid,parents);parent=threads.get(root,t)
        title=t['name'] or t['title'] or t['agent_path'] or 'Codex 会话'
        r=session('Codex',sid,root,title,parent['name'] or parent['title'] or title,t['agent_path'] or t['agent_nickname'] or '主 agent')
        r['binding']=task_link(parent['name'] or parent['title'])
        path=Path(t['rollout_path'] or '/nonexistent')
        if not path.is_file() and Path(str(path)+'.zst').is_file():path=Path(str(path)+'.zst')
        old=cache.get(sid,{})
        if not path.is_file():
            r['_unavailable']='Codex 会话日志暂不可读'
            out.append(r)
            continue
        stat=path.stat();compressed=path.suffix=='.zst'
        same=old.get('inode')==stat.st_ino and old.get('file','')==str(path)
        unchanged=(old.get('size')==stat.st_size and old.get('mtime')==stat.st_mtime_ns and old.get('ctime')==stat.st_ctime_ns)
        appended=not compressed and old.get('size',0)<stat.st_size
        valid=old.get('parser')==5 and same and (unchanged or appended)
        if valid: st=old['state']
        else: st=dict(turn='',status='unknown',detail='',stamp=0,ref='',question='',outstanding={},soft='',marks={})
        offset=old.get('offset',0) if valid else 0
        if not (valid and unchanged):
            proc=None
            if compressed:
                proc=subprocess.Popen(['/opt/homebrew/bin/zstd','-dcq',str(path)],stdout=subprocess.PIPE);f=proc.stdout
            else:f=path.open('rb');f.seek(offset)
            try:
                while raw:=f.readline():
                    if not raw.endswith(b'\n'):break
                    offset+=len(raw)
                    if b'"event_msg"' not in raw and b'"response_item"' not in raw:continue
                    try:codex_event(st,json.loads(raw))
                    except (ValueError,TypeError):continue
            finally:
                f.close()
                if proc and proc.wait():raise RuntimeError('Codex 压缩日志读取失败')
        cache[sid]=dict(parser=5,inode=stat.st_ino,file=str(path),size=stat.st_size,mtime=stat.st_mtime_ns,ctime=stat.st_ctime_ns,offset=offset,state=st)
        r['_evidence']=[workspace(t['cwd']),st['marks']]
        if sid==root:r['binding']=r['binding'] or st.get('binding','')
        r.update({k:st[k] for k in ('turn','status','detail','stamp','ref','question')})
        if not r['stamp']:r.update(stamp=t['updated_at_ms'],detail='只有会话元数据')
        if st['outstanding']:
            # The cursor JSON sorts dictionary keys when saved. Project requests in
            # creation order on both fresh and resumed scans, breaking ties by ID.
            requests=sorted(st['outstanding'].values(),key=lambda request:(request[1],request[0]))
            r.update(status='needs_user',question='；'.join(q[2] for q in requests)[:150],requests=requests)
        elif st['soft']:r.update(question=st['soft'],status='async_unconfirmed' if st['status'] in ('ended','stopped','failed') else 'asked_async')
        elif r['question']:r['status']='reported_ask'
        out.append(r)
    # Drop archived sessions from the incremental file cache.
    for sid in set(cache)-selected:del cache[sid]
    roots={r['sid']:r['binding'] for r in out if r['sid']==r['root']}
    for r in out:r['binding']=roots.get(r['root'],r['binding'])
    return out

def minimax(since,cache):
    out=[]
    with read_db(MINIMAX) as db:
        sessions={r['session_id']:dict(r) for r in db.execute("""select session_id,agent_name,status,
            archived,session_kind,parent_session_id,workspace_dir,project_workspace_dir,title,updated_at_ms
            from local_runtime_sessions""")}
        parents={s:r['parent_session_id'] for s,r in sessions.items() if r['session_kind']=='task'
                 and r['parent_session_id'] in sessions and not sessions[r['parent_session_id']]['archived']}
        requests={}
        for q in db.execute("select request_id,session_id,status,request_json,created_at,answered_at,dismissed_at,response_mode from questionnaire_requests where answered_at is null and dismissed_at is null"):
            if q['status'] not in CLOSED_QUESTION:requests.setdefault(q['session_id'],[]).append(q)
        active_turns={r[0] for r in db.execute('select distinct session_id from local_runtime_turn_ingress where accepted_at_ms>=? or completed_at_ms>=?',(since,since))}
        for sid,s in sessions.items():
            if s['archived'] or s['session_kind']=='cron':continue
            if (s['updated_at_ms'] or 0)<since and sid not in requests and sid not in cache and sid not in active_turns:continue
            root=rooted(sid,parents);parent=sessions.get(root,s)
            r=session('MiniMax',sid,root,s['title'],parent['title'],s['agent_name'])
            r['binding']=task_link(parent['title'])
            evidence=cache.get(sid)
            if not isinstance(evidence,dict):evidence={'id':0,'marks':{}}
            for message in db.execute("""select id,created_at_ms,substr(json_extract(data_json,'$.msg_content'),1,16000) from local_runtime_message_rows
                where session_id=? and id>? and role='assistant' and created_at_ms>=?
                and json_type(data_json,'$.msg_content')='text' order by id""",(sid,evidence['id'],since)):
                remember(evidence['marks'],message[2],message[1])
                evidence['id']=message[0]
            r['_evidence']=[workspace(s['project_workspace_dir'] or s['workspace_dir']),evidence['marks']]
            if sid==root and not r['binding']:
                prompt=db.execute("""select substr(json_extract(data_json,'$.msg_content'),1,1201) from local_runtime_message_rows
                    where session_id=? and role='user' order by id limit 1""",(sid,)).fetchone()
                if prompt and isinstance(prompt[0],str) and len(prompt[0])<=1200:r['binding']=task_link(prompt[0])
            t=db.execute("""select turn_id,status,accepted_at_ms,completed_at_ms from local_runtime_turn_ingress
               where session_id=? order by accepted_at_ms desc limit 1""",(sid,)).fetchone()
            if t:
                r.update(turn=t['turn_id'],ref=t['turn_id'],stamp=t['completed_at_ms'] or t['accepted_at_ms'],
                         status={'accepted':'accepted','completed':'ended','failed':'failed','aborted':'stopped'}.get(t['status'],'unknown'))
            # Restrict the report to the same turn so a previous success cannot mask a new failure.
            m=db.execute("""select msg_id,created_at_ms,substr(json_extract(data_json,'$.msg_content'),1,3500) as body
              from local_runtime_message_rows where session_id=? and role='assistant'
              and (turn_id=? or json_extract(data_json,'$.turn_id')=?)
              and json_type(data_json,'$.msg_content')='text' and length(json_extract(data_json,'$.msg_content'))>0
              order by id desc limit 1""",(sid,r['turn'],r['turn'])).fetchone() if t else None
            if m:
                r.update(detail=excerpt(m['body']),stamp=max(r['stamp'] or 0,m['created_at_ms'] or 0),ref=m['msg_id'] or r['turn'])
                if r['status']=='ended' and ask_from_report(m['body']):
                    r.update(status='reported_ask',question=ask_from_report(m['body']))
            resolved=db.execute("select max(max(coalesce(answered_at,0),coalesce(dismissed_at,0))) from questionnaire_requests where session_id=?",(sid,)).fetchone()[0]
            if resolved and timestamp(resolved)>=int(r['stamp'] or 0):
                if r['status']=='reported_ask':r.update(status='ended',question='')
                r['stamp']=timestamp(resolved)
            if not r['stamp']:r.update(stamp=s['updated_at_ms'],detail='只有会话状态 '+str(s['status']))
            if r['status']=='accepted' and s['status'] in ('aborted','interrupted','error','idle'):
                r['status']='unverified'
            qs=sorted(requests.get(sid,[]),key=lambda q:q['created_at'] or 0)
            if qs:
                parts=[]
                for q in qs:
                    obj=json.loads(q['request_json']);steps=obj.get('steps') or [{}]
                    parts.append(short(steps[0].get('question') or obj.get('title') or '有一项请求',90))
                r.update(question='；'.join(parts)[:155],ref=qs[-1]['request_id'],stamp=max(r['stamp'] or 0,timestamp(qs[-1]['created_at'])))
                if any(q['status'] not in OPEN_QUESTION for q in qs):r['status']='question_unknown'
                elif any(q['response_mode']=='sync' for q in qs):r['status']='needs_user'
                else:r['status']='asked_async'
            out.append(r)
            cache[sid]=evidence
    for sid in set(cache)-{r['sid'] for r in out}:del cache[sid]
    roots={r['sid']:r['binding'] for r in out if r['sid']==r['root']}
    for r in out:r['binding']=roots.get(r['root'],r['binding'])
    return out

ADAPTERS={'Codex':codex,'MiniMax':minimax}
