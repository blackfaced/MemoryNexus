"""Run the real worker and MemoryNexus CLI on isolated, replayable harness sources."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class HarnessRestart(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        d=Path(self.tmp.name);self.cx=d/'codex.sqlite';self.mm=d/'minimax.sqlite';self.log=d/'turn.jsonl'
        self.kimi_cli=d/'kimi-cli';self.kimi_desktop=d/'kimi-desktop';self.dsh=d/'deepseek'
        for source in (self.kimi_cli,self.kimi_desktop,self.dsh):source.mkdir()
        self.env={**os.environ,'XIAOMO_STATE':str(d/'app'),'XIAOMO_TASK_LEDGER':str(d/'task.sqlite'),
                  'XIAOMO_KIMI_CLI':str(self.kimi_cli),'XIAOMO_KIMI_DESKTOP':str(self.kimi_desktop),
                  'XIAOMO_KIMI_TITLES':str(d/'titles.json'),'XIAOMO_DEEPSEEK_SESSIONS':str(self.dsh),
                  'XIAOMO_CODEX_DB':str(self.cx),'XIAOMO_MINIMAX_DB':str(self.mm)}
        self.ts=int(time.time()*1000)-120000
        self.common='验证工单 https://github.com/test/sample/issues/123'
        with sqlite3.connect(self.cx) as db:
            db.executescript('create table threads(id,rollout_path,cwd,title,name,agent_path,agent_nickname,agent_role,thread_source,updated_at_ms,created_at_ms,archived,source);create table thread_spawn_edges(child_thread_id,parent_thread_id,status);')
            db.execute('insert into threads values(?,?,?,?,?,?,?,?,?,?,?,?,?)',('c',str(self.log),'/',self.common,None,None,None,None,'user',self.ts,self.ts,0,'vscode'))
        self.event('task_started',turn_id='c-turn')
        with sqlite3.connect(self.mm) as db:
            db.executescript('create table local_runtime_sessions(session_id,agent_name,status,archived,session_kind,parent_session_id,workspace_dir,project_workspace_dir,title,updated_at_ms);create table local_runtime_turn_ingress(session_id,turn_id,status,accepted_at_ms,completed_at_ms);create table local_runtime_message_rows(id integer primary key, session_id,msg_id,created_at_ms,data_json,role,turn_id);create table questionnaire_requests(request_id,session_id,status,request_json,created_at,answered_at,dismissed_at,response_mode);')
            for sid,title in [('m',self.common),('another','另一件事')]:
                db.execute('insert into local_runtime_sessions values(?,?,?,?,?,?,?,?,?,?)',(sid,'核验员','idle',0,'conversation',None,'/','/',title,self.ts))
                db.execute('insert into local_runtime_turn_ingress values(?,?,?,?,?)',(sid,'turn-'+sid,'completed',self.ts-10,self.ts))
            db.execute('insert into questionnaire_requests values(?,?,?,?,?,?,?,?)',('q','m','pending',json.dumps({'steps':[{'question':'请选一项'}]}),self.ts+1,None,None,'sync'))
    def event(self,kind,**kw):
        self.log_item('event_msg',kind,**kw)
    def log_item(self,category,kind,**kw):
        self.ts+=1000
        with self.log.open('a') as f:f.write(json.dumps(dict(timestamp=datetime.fromtimestamp(self.ts/1000,timezone.utc).isoformat(),type=category,payload=dict(type=kind,**kw)))+'\n')
    def scan(self,**req):
        # Each call is a fresh process, including the first scan after a source changes.
        r=subprocess.run([sys.executable,str(ROOT/'workboard.py')],input=json.dumps(req)+'\n',text=True,capture_output=True,env=self.env,check=True)
        d=json.loads(r.stdout);self.assertTrue(d['ok'],d);return d
    def test_restart_clear_merge_retry_and_missing_source(self):
        a=self.scan(); self.assertEqual((len(a['groups']),a['waiting'],a['updates']),(2,1,3))
        issue=next(g for g in a['groups'] if len(g['agents'])==2);other=next(g for g in a['groups'] if g!=issue)
        self.assertEqual({v['client'] for v in issue['agents']},{'Codex','MiniMax'})
        self.assertEqual(self.scan()['updates'],0)
        self.event('task_complete',turn_id='c-turn',last_agent_message='输出已生成，测试通过。')
        with sqlite3.connect(self.mm) as db:db.execute("update questionnaire_requests set status='answered',answered_at=?",(self.ts+1,))
        b=self.scan();self.assertEqual((b['waiting'],b['updates']),(0,2))
        self.assertTrue(any('输出已生成' in agent['detail'] for g in b['groups'] for agent in g['agents']))
        self.assertEqual(self.scan()['updates'],0)
        merged=self.scan(action='merge',source=other['id'],target=issue['id']);self.assertEqual(len(merged['groups']),1)
        self.assertEqual(len(self.scan(action='undo')['groups']),2)
        self.mm.rename(self.mm.with_suffix('.offline'))
        degraded=self.scan();self.assertIn('MiniMax',degraded['errors']);self.assertIn('没看全',degraded['brief'])
    def test_open_question_survives_and_does_not_claim_all_agents_blocked(self):
        with sqlite3.connect(self.mm) as db:db.execute("update questionnaire_requests set response_mode='async'")
        a=self.scan();self.assertEqual((a['waiting'],a['asked']),(0,1))
        b=self.scan();self.assertEqual((b['asked'],b['updates']),(1,0))
        with sqlite3.connect(self.mm) as db:db.execute("update questionnaire_requests set status='expired'")
        self.assertEqual(self.scan()['asked'],0)
    def test_codex_approval_and_async_question(self):
        with sqlite3.connect(self.mm) as db:db.execute("update questionnaire_requests set status='answered'")
        self.event('exec_approval_request',call_id='one',reason='请批准输出文件')
        self.assertEqual(self.scan()['waiting'],1)
        self.event('exec_approval_response',call_id='one')
        self.assertEqual(self.scan()['waiting'],0)
        self.log_item('response_item','function_call',name='request_user_input_async',call_id='two',
                      arguments=json.dumps({'questions':[{'title':'用哪个名字？'}]}))
        self.event('task_complete',turn_id='c-turn',last_agent_message='这轮已整理完毕。')
        report=self.scan()
        self.assertEqual((report['waiting'],report['asked']),(0,1))
        self.event('item_completed',item={'type':'UserMessage'})
        self.assertEqual(self.scan()['asked'],0)

    def test_four_harnesses_shared_issue_pending_and_reopen(self):
        from shutil import which
        k=self.kimi_desktop/'project'/'conv-one'
        wire=k/'agents/main/wire.jsonl';wire.parent.mkdir(parents=True)
        (k/'state.json').write_text(json.dumps({'id':'k1','cwd':self.tmp.name,'custom':{'sessionKind':'conversation'}}))
        events=[{'type':'turn.prompt','turnId':4,'input':[{'type':'text','text':self.common}]},
                {'type':'interaction.request','id':'kq','kind':'question','request':{'questions':[{'question':'选哪个尺寸？'}]}}]
        def save_kimi():
            wire.write_text(''.join(json.dumps(dict(e,time=self.ts+i))+'\n' for i,e in enumerate(events)))
        save_kimi()
        # A profile refresh in a title-generation or empty CLI session must not count as work.
        stub=self.kimi_cli/'project'/'empty';(stub/'agents/main').mkdir(parents=True)
        (stub/'state.json').write_text('{"id":"empty"}')
        (stub/'agents/main/wire.jsonl').write_text(json.dumps({'type':'profile.bind','time':self.ts})+'\n')
        d=self.dsh/'project'/'d1';d.mkdir(parents=True);zfile=d/'session.v4.jsonl.zstd'
        ds=[{'type':'session','id':'d1','cwd':self.tmp.name},
            {'type':'session/title','data':{'title':self.common}},
            {'type':'turn/start','data':{'turn':1}},
            {'type':'approval/asked','data':{'id':'d-ap','reason':'批准本次执行？'}}]
        def save_dsh():
            lines=''.join(json.dumps(dict(e,time=self.ts+i,seq=i))+'\n' for i,e in enumerate(ds))
            zfile.write_bytes(subprocess.check_output([which('zstd') or '/opt/homebrew/bin/zstd','-qc'],input=lines.encode()))
        save_dsh();a=self.scan()
        group=next(g for g in a['groups'] if g['shared'])
        self.assertEqual({r['client'] for r in group['agents']},{'Kimi','DeepSeek','Codex','MiniMax'})
        self.assertEqual((len(a['groups']),a['waiting'],len(group['agents'])),(2,3,4))
        events.extend([{'type':'interaction.resolved','id':'kq'},{'type':'turn.ended','turnId':4,'reason':'completed'}])
        ds.extend([{'type':'approval/decided','data':{'id':'d-ap'}},
                   {'type':'turn/end','data':{'turn':1,'reason':{'kind':'error','error':{'message':'HTTP 503'}}}}])
        save_kimi();save_dsh();b=self.scan();self.assertEqual(b['waiting'],1)
        agents={a['client']:a for g in b['groups'] if g['shared'] for a in g['agents']}
        self.assertEqual(agents['Kimi']['status'],'本轮结束');self.assertIn('503',agents['DeepSeek']['detail'])
        self.assertEqual(self.scan()['updates'],0)

    def test_handoff_evidence_keeps_distinct_tasks(self):
        from harness_links import remember,relations
        made={};cited={};unrelated={}
        remember(made,'已本地提交：`aabb123`。',self.ts)
        remember(cited,'并行会话 `aabb123` 的修改已经核对。',self.ts)
        remember(unrelated,'仓库相同，但没有提到这个提交。',self.ts)
        rows=[dict(group=g,sid=g,name=g,agent=g,client=c,detail='进展',stamp=self.ts) for g,c in [('a','DeepSeek'),('b','MiniMax'),('c','Kimi')]]
        records={'DeepSeek:a':['same',made],'MiniMax:b':['same',cited],'Kimi:c':['same',unrelated]}
        links=relations(rows,records,self.ts-1)
        self.assertEqual(set(links),{'a','b'});self.assertIn('aabb123',links['a'][0]['reason'])
        records['MiniMax:b'][0]='another-repo';self.assertFalse(relations(rows,records,self.ts-1))
        remember(made,'[预览](designs/example-figurine/v2/previews/front.png)',self.ts)
        remember(unrelated,'[切片](designs/example-figurine/v2/model/example-beam.3mf)',self.ts)
        self.assertIn('同一作品版本',relations(rows,records,self.ts-1)['a'][0]['reason'])

if __name__=='__main__':unittest.main()
