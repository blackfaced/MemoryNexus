"""Small source-backed clues for cross-harness handoffs."""
import hashlib
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

HASH = r'(?P<sha>[0-9a-f]{7,40})(?![0-9a-f])'
WRITTEN = re.compile(r'(?:已(?:在本地|本地)?提交|本地提交|committed|created commit)[：:\s`*]*'+HASH,re.I)
CITED = re.compile(r'(?:并行会话|另一个会话|接手(?:提交)?|基于(?:提交)?|接续(?:提交)?|follow.up to|following commit)[：:\s`*]*'+HASH,re.I)
OUTPUT = re.compile(r'(?<![A-Za-z0-9_.-])([A-Za-z0-9_][A-Za-z0-9_.-]{9,78}\.(?:3mf|stl|gcode|blend|step))\b',re.I)
VERSIONED = re.compile(r'\]\(<?(?!https?://)[^\n)]*?\b((?:designs|deliverables|artifacts)/[a-z0-9][a-z0-9_-]{5,64}/v\d+(?:\.\d+)*)/[^\n)]+\.(?:png|jpg|webp|pdf|3mf|stl|gcode|blend|step)>?\)',re.I)

@lru_cache(maxsize=256)
def workspace(raw):
    if not raw or not os.path.isabs(raw):return ''
    p=Path(raw).resolve()
    if p in (Path('/'),Path.home()):return ''
    if p.is_dir():
        try:
            proc=subprocess.run(['git','-C',str(p),'rev-parse','--path-format=absolute','--git-common-dir'],
                                capture_output=True,text=True,timeout=2)
            if proc.returncode==0:p=Path(proc.stdout.strip()).resolve()
        except (OSError,subprocess.TimeoutExpired):pass
    return hashlib.sha256(str(p).encode()).hexdigest()[:20]

def remember(marks,text,stamp):
    if not isinstance(text,str) or not stamp:return
    for kind,pattern in [('made',WRITTEN),('cited',CITED),('file',OUTPUT),('version',VERSIONED)]:
        for match in pattern.finditer(text):
            key=kind+':'+match[1].lower()
            marks.pop(key,None);marks[key]=stamp
    while len(marks)>120:del marks[next(iter(marks))]

def relations(rows,evidence,since):
    from collections import defaultdict
    from datetime import datetime
    buckets=defaultdict(list)
    for r in rows:
        key=r['client']+':'+r['sid']
        place,marks=evidence.get(key,['',{}])
        if not place:continue
        for mark,when in marks.items():
            if when<since:continue
            kind,value=mark.split(':',1)
            buckets[(place,value)].append((r,kind,when))
    result=defaultdict(dict)
    for (_,value),entries in buckets.items():
        for r,left,when in entries:
            for peer,right,other in entries:
                if peer['client']==r['client'] or peer['group']==r['group']:continue
                if left==right=='version':
                    reason='两边的交付链接指向同一作品版本 '+value
                elif left==right=='file':
                    reason='两边都提到交付文件 '+value
                elif {left,right}=={'made','cited'}:
                    owner,reader=(r,peer) if left=='made' else (peer,r)
                    reason=f"{owner['client']} 报告提交 {value}，{reader['client']} 在后续回报中明确引用"
                else:continue
                token=(peer['group'],value)
                date=datetime.fromtimestamp(other/1000).astimezone().strftime('%m-%d')
                latest=datetime.fromtimestamp(peer['stamp']/1000).astimezone().strftime('%m-%d %H:%M')
                result[r['group']][token]=dict(peer=peer['group'],title=peer['name'],actor=peer['client']+' · '+peer['agent'],reason=reason,at=date,latest=latest,detail=peer['detail'])
    return {g:sorted(items.values(),key=lambda x:(x['at'],x['reason']),reverse=True)[:12] for g,items in result.items()}
