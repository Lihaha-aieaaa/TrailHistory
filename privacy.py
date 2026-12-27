"""Local privacy diagnostics. No prompt log, network client or archive writer."""
import argparse,json,os,re,subprocess
from pathlib import Path

# Do not persist the location of a rejected source. A user can request a fresh
# diagnosis of the exact rejected delta, never an arbitrary path or stale tree.
LIMIT=100

def category(value):
    if '@' in value:return 'email'
    if value.startswith(('/','\\')) or value[1:3] in (':\\',':/'):return 'home'
    if value.isdecimal():return 'phone'
    if len(value)>=300 or '\x00' in value:return 'binary'
    if not value.isascii():return 'personal'
    return 'secret'

def inspect_delta(r,locate=False):
    info=dict(state='clear',pending=0,checked=0,findings=[],truncated=False)
    try:
        with r.host.locked(r.HOME/'capture.lock',timeout=5):
            if r.CFG.get('archived') or (r.HOME/'paused').exists():return dict(info,state='paused')
            if (r.HOME/'reset.json').exists() or (r.HOME/'maintenance').exists():return dict(info,state='unavailable')
            path=r.HOME/'capture.issue'
            if not os.path.lexists(path):return info
            with r.host.open_source(path) as f:marker=json.loads(f.read(4097))
            if not isinstance(marker,dict) or not re.fullmatch('[0-9a-f]{64}',str(marker.get('rejected',''))):
                return dict(info,state='unavailable')
            if marker.get('problem')=='Source scanner found a sensitive pattern':return dict(info,state='scanner')
            if not locate:return dict(info,state='blocked')
            now=r.inventory()
            if r.rejection_key(now)!=marker['rejected']:return dict(info,state='changed')
            with r.host.open_source(r.HOME/'files.json') as f:prev=json.load(f)
            if not isinstance(prev,dict):raise ValueError('Invalid inventory')
            delta=sorted(name for name,st in now.items() if prev.get(name)!=st)
            info.update(state='blocked',pending=len(delta)+len(prev.keys()-now.keys()))
        # Do not hold the recorder lock for source reads. read_selected checks each stamp.
        handle=Path.home().name.lower()
        for name in delta:
            if not r.allowed(name):raise ValueError('Selection changed')
            text=r.read_selected(name,now[name]).decode('utf-8')
            info['checked']+=1
            hidden=(r.BLOCK.search(name) or not name.isprintable() or (handle and handle in name.lower()))
            file='' if hidden else name
            if hidden:
                info['findings'].append(dict(file='',line=0,kind='filename'))
                if len(info['findings'])>=LIMIT:
                    info['truncated']=True
                    break
            offset=0
            line=1
            for match in r.source_matches(name,text):
                line+=text.count('\n',offset,match.start())
                offset=match.start()
                info['findings'].append(dict(file=file,line=line,kind=category(match[0])))
                if len(info['findings'])>=LIMIT:break
            if handle and handle in text.lower() and not any(item['file']==file for item in info['findings']):
                num=next((n for n,s in enumerate(text.split('\n'),1) if handle in s.lower()),0)
                info['findings'].append(dict(file=file,line=num,kind='account'))
            if len(info['findings'])>=LIMIT:
                info['truncated']=True
                break
        if path.is_symlink() or not path.exists():return dict(info,state='changed',findings=[])
        with r.host.open_source(path) as f:
            if marker!=json.loads(f.read(4097)):return dict(info,state='changed',findings=[])
        return info
    except (OSError,ValueError,TypeError,RuntimeError):
        return dict(state='unavailable',pending=0,checked=0,findings=[],truncated=False)

def main(r,argv):
    p=argparse.ArgumentParser(prog='privacy',allow_abbrev=False,
        description='Read-only. No option checks source capture status only. No automatic session review or upload.')
    p.add_argument('--json',action='store_true')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--step',type=int,help='Inspect filenames at one retained step')
    mode.add_argument('--task',help='Inspect filenames for one task ID')
    mode.add_argument('--review',help='Inspect one previously prepared local review by directory name')
    mode.add_argument('--plan',action='store_true',help='Check project policy and retained session coverage only')
    p.add_argument('--kind',choices=['filename','directory'])
    p.add_argument('--pick',action='append',help='Preview one or more local finding IDs')
    mode.add_argument('--locate',action='store_true',help='Check only files pending in the rejected snapshot')
    a=p.parse_args(argv)
    search=any(v is not None for v in (a.step,a.task,a.review))
    if not search and (a.kind or a.pick):raise ValueError('Select a step, task or review')
    if search or a.plan:
        try:
            view=r.extension('privacy_search')
            if a.plan:report=r.extension('share').plan(r,view.history(r))
            else:report=view.search(r,a)
        except (OSError,TypeError,KeyError,IndexError,RuntimeError,ValueError,AttributeError,subprocess.TimeoutExpired):
            raise ValueError('Cannot verify this local selection. Check the project, policy and current review.') from None
        return print(json.dumps(report)) if a.json else view.describe(r,report)
    info=inspect_delta(r,a.locate)
    info.update(basis='capture_status',session_reviewed=False)
    if a.json:return print(json.dumps(info))
    print('仅查看源码留档状态，未检查会话。用 privacy --plan 查看分享范围，privacy --review 复核目录短名 --json 检查无图副本。')
    if info['state']=='clear':print('当前没有源码拦截记录。')
    else:print(info['state'],'pending',info['pending'],'checked',info['checked'])
    for x in info['findings']:print(x['kind'],x['file'] or '[hidden]',x['line'] or '-')
    if info['truncated']:print('More findings may exist.')
