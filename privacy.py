"""Local privacy diagnostics. No prompt log, network client or archive writer."""
import argparse,json,os,re,subprocess

# Do not persist the location of a rejected source. A user can request a fresh
# diagnosis of the exact rejected delta, never an arbitrary path or stale tree.
LIMIT=100

def category(match):
    value=match[0]
    if '@' in value:
        if ':' in value or '=' in value:return 'secret'
        # Only label already blocked matches. Paths, queries and fragments can contain contacts.
        start=match.start()
        prefix=match.string[max(0,start-256):start]
        if re.search(r"""\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/?#@"'<>]*\Z""",prefix):
            return 'url_userinfo'
        return 'email'
    if value.startswith(('/','\\')) or value[1:3] in (':\\',':/'):return 'home'
    if value.isdecimal():return 'phone'
    if len(value)>=300 or '\x00' in value:return 'binary'
    if not value.isascii():return 'personal'
    return 'secret'

def inspect_delta(r,locate=False):
    info=dict(state='clear',pending=0,checked=0,findings=[],truncated=False,isolated=0)
    try:
        with r.host.locked(r.HOME/'capture.lock',timeout=5):
            if r.CFG.get('archived') or (r.HOME/'paused').exists():return dict(info,state='paused')
            if (r.HOME/'reset.json').exists() or (r.HOME/'maintenance').exists():return dict(info,state='unavailable')
            path=r.HOME/'capture.issue'
            if not os.path.lexists(path):return info
            with r.host.open_source(path) as f:marker=json.loads(f.read(r.extension('capture').LIMIT+1))
            if not isinstance(marker,dict) or not re.fullmatch('[0-9a-f]{64}',str(marker.get('rejected',''))):
                return dict(info,state='unavailable')
            count=marker.get('isolated')
            if type(count) is int and 0<count<2**31:info['isolated']=count
            if marker.get('problem')=='Source scanner found a sensitive pattern':return dict(info,state='scanner')
            if not locate:return dict(info,state='blocked')
            now=r.inventory()
            if r.rejection_key(now)!=marker['rejected']:return dict(info,state='changed')
            with r.host.open_source(r.HOME/'files.json') as f:prev=json.load(f)
            if not isinstance(prev,dict):raise ValueError('Invalid inventory')
            delta=sorted(name for name,st in now.items() if prev.get(name)!=st)
            info.update(state='blocked',pending=len(delta)+len(prev.keys()-now.keys()))
        # Do not hold the recorder lock for source reads. read_selected checks each stamp.
        account=r.account_rule()
        for name in delta:
            if not r.allowed(name):raise ValueError('Selection changed')
            raw=r.read_selected(name,now[name])
            info['checked']+=1
            before=len(info['findings'])
            hidden=(r.BLOCK.search(name) or not name.isprintable() or (account and account.search(name)))
            file='' if hidden else name
            if hidden:
                info['findings'].append(dict(file='',line=0,kind='filename'))
                if len(info['findings'])>=LIMIT:
                    info['truncated']=True
                    break
            try:text=raw.decode('utf-8')
            except UnicodeError:
                text=''
                info['findings'].append(dict(file=file,line=0,kind='binary'))
            offset=0
            line=1
            for match in r.source_matches(name,text):
                line+=text.count('\n',offset,match.start())
                offset=match.start()
                info['findings'].append(dict(file=file,line=line,kind=category(match)))
                if len(info['findings'])>=LIMIT:break
            if account and (match:=account.search(text)) and not any(item['file']==file for item in info['findings']):
                info['findings'].append(dict(file=file,line=text.count('\n',0,match.start())+1,kind='account'))
            if len(info['findings'])==before and info['isolated']:
                info['findings'].append(dict(file=file,line=0,kind='scanner'))
            if len(info['findings'])>=LIMIT:
                info['truncated']=True
                break
        if path.is_symlink() or not path.exists():return dict(info,state='changed',findings=[])
        with r.host.open_source(path) as f:
            if marker!=json.loads(f.read(r.extension('capture').LIMIT+1)):return dict(info,state='changed',findings=[])
        return info
    except (OSError,ValueError,TypeError,RuntimeError):
        return dict(state='unavailable',pending=0,checked=0,findings=[],truncated=False)

def main(r,argv):
    p=argparse.ArgumentParser(prog='privacy',allow_abbrev=False,
        description='Read-only. No option checks source capture status only. No automatic session review or upload.')
    p.add_argument('--json',action='store_true')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--step',type=int,help='Inspect filenames or, with --prompts, one retained prompt step')
    mode.add_argument('--task',help='Inspect filenames for one task ID')
    mode.add_argument('--review',help='Inspect one previously prepared local review by directory name')
    mode.add_argument('--plan',action='store_true',help='Check project policy and retained session coverage only')
    p.add_argument('--kind',choices=['filename','directory'])
    p.add_argument('--pick',action='append',help='Preview one or more local finding IDs')
    mode.add_argument('--locate',action='store_true',help='Check only files pending in the rejected snapshot')
    p.add_argument('--prompts',action='store_true',help='Check retained prompts locally. Select --step or --from-step and --to-step (up to 50 steps).')
    p.add_argument('--from-step',type=int,help='First step of a prompt check, inclusive')
    p.add_argument('--to-step',type=int,help='Last step of a prompt check, inclusive')
    a=p.parse_args(argv)
    bounds=a.from_step is not None or a.to_step is not None
    if a.prompts:
        if (a.task is not None or a.review is not None or a.plan or a.locate or a.pick or a.kind
                or (bounds and a.step is not None)):
            raise ValueError('Use --prompts only with a step or range and optional --json')
        lo,hi=(a.from_step,a.to_step) if bounds else (a.step,a.step)
        if lo is None or hi is None or not 0<lo<=hi<lo+50:
            raise ValueError('Select --step N or --from-step N --to-step M (up to 50 steps)')
    elif bounds:raise ValueError('Step ranges require --prompts')
    search=a.prompts or any(v is not None for v in (a.step,a.task,a.review))
    if not search and (a.kind or a.pick):raise ValueError('Select a step, task or review')
    if search or a.plan:
        try:
            view=r.extension('privacy_search')
            if a.prompts:report=view.prompt_audit(r,lo,hi)
            elif a.plan:report=r.extension('share').plan(r,view.history(r))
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
