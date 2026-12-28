"""Local, optional evidence for changes captured without a client round.

A candidate never owns a commit. Only the local page and the association
inspector consume this index. No candidate is a source for sharing or replay.
"""
import argparse,hashlib,json,re,time
from pathlib import Path

INDEX='candidates.json'
BINDING='association.json'
LIMIT=4096
SHA=re.compile('[0-9a-f]{40}')
ID=re.compile('[0-9a-f]{12}')
TOOLS=('edit','write','str_replace_editor','write_file','apply_patch','fileedit','multiedit')
EVIDENCE=('patch','file','directory')
def local(r,name):
    p=r.HOME/name
    if r.host.linked(p) or p.resolve()!=p:raise ValueError('Linked association state')
    if not p.exists():return {}
    if r.host.regular_file(p).st_size>2*1024*1024:raise ValueError('Oversized association state')
    obj=r.read(p)
    if not isinstance(obj,dict):raise ValueError('Invalid association state')
    return obj

def token(r,agent,sid):
    if not isinstance(sid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',sid):return None
    return hashlib.sha256(json.dumps([str(r.ROOT),agent,sid]).encode()).hexdigest()[:12]

def file_key(sha,name):
    return sha+':'+hashlib.sha256(name.encode()).hexdigest()[:16]

def record(r,changes,turn=None):
    """Caller holds capture.lock. A competing hint invalidates only the same file."""
    if not changes:return
    links=local(r,INDEX)
    before=links.copy()
    for sha,agent,sid,why,name,role,origin in changes:
        if not sid or not SHA.fullmatch(sha) or not r.allowed(name):continue
        key=file_key(sha,name)
        candidate=dict(client=agent,session=sid,evidence=why)
        if agent=='codex' and role in ('cli','subagent','desktop/IDE'):
            candidate['role']=role
            if role=='cli' and origin=='antigravity':candidate['launcher']=origin
        if turn and re.fullmatch('[0-9a-f]{10}',turn):candidate['turn']=turn
        if key not in links:links[key]=candidate
        elif links[key] and (links[key]['session']!=sid or links[key]['client']!=agent):links[key]=None
        elif links[key] and EVIDENCE.index(why)<EVIDENCE.index(links[key]['evidence']):links[key]=candidate
        elif links[key] and turn and links[key].get('turn') and links[key]['turn']!=turn:
            links[key]={k:v for k,v in links[key].items() if k!='turn'}
    if before!=links:
        r.write(r.HOME/INDEX,dict(list(links.items())[-LIMIT:]))
        r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))

def decorate(r,events,*,desktop=False):
    if not (r.HOME/INDEX).exists():return
    links=local(r,INDEX)
    turns={}
    binding={}
    if desktop:
        try:binding=local(r,BINDING)
        except (OSError,ValueError):pass
    for e in events:
        if e.get('round')!='local' or e.get('unconfirmed'):continue
        hints={}
        for change in e['files']:
            name=change.partition('\t')[2]
            key=file_key(e['commit'],name)
            if key not in links or not r.allowed(name):continue
            ref=links[key]
            if ref is None:
                hints[name]=None
                continue
            if not (isinstance(ref,dict) and isinstance(ref.get('client'),str) and ref['client'] in r.extension('adapters').CLIENTS
                    and isinstance(ref.get('session'),str) and ID.fullmatch(ref['session'])
                    and ref.get('evidence') in EVIDENCE):continue
            info={k:ref[k] for k in ('client','session','evidence')}
            if info['client']=='codex' and ref.get('role') in ('cli','subagent','desktop/IDE'):
                info['role']=ref['role']
                if ref['role']=='cli' and ref.get('launcher')=='antigravity':info['launcher']='antigravity'
            if info['client']=='codex' and binding.get('alias')==info['session']:
                info['bound']=True
                if binding.get('role') in ('cli','subagent','desktop/IDE'):
                    info.setdefault('role',binding['role'])
                if binding.get('user_thread') is True and info.get('role')=='desktop/IDE':
                    info['user_thread']=True
            if desktop and isinstance(ref.get('turn'),str) and re.fullmatch('[0-9a-f]{10}',ref['turn']):
                link=r.relationship(ref['turn'],cache=turns)
                if link.get('agent')==info['client'] and token(r,info['client'],link.get('session'))==info['session']:
                    info['role']=link.get('mode')
                    choice=link.get('reported_model')
                    if choice=='multiple' or r.extension('adapters').model(choice):info['model']=choice
            hints[name]=info
        if not hints:continue
        if len(e['files'])>1:e['candidate_files']=hints
        elif info:=next(iter(hints.values())):
            e['candidate_session']=info
            if 'role' in info:e['local_role']=info['role']
            if 'launcher' in info:e['local_launcher']=info['launcher']
        else:e['candidate_conflict']=True

def status(r):
    data=local(r,INDEX)
    return dict(linked=(r.HOME/BINDING).is_file(),checked=local(r,BINDING).get('checked',0),
                candidates=len({k[:40] for k,v in data.items() if v}),
                conflicts=len({k[:40] for k,v in data.items() if v is None}))

def forget(r):
    with r.lock('readers.lock'),r.lock('capture.lock'):
        for k in (INDEX,BINDING):
            if r.host.linked(r.HOME/k):raise ValueError('Linked association state')
        page=r.HOME/'latest.html'
        redraw=(r.HOME/INDEX).exists() and page.is_file()
        # Invalidate the local cache even if rebuilding it fails or a new
        # snapshot supersedes it. Never leave a revoked alias on disk.
        if redraw:page.unlink()
        for k in (INDEX,BINDING):(r.HOME/k).unlink(missing_ok=True)
        r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
        r.notice('association')
    # Paused and offline recorders will not rebuild a stale page on their own.
    if redraw:r.extension('report').build(r,None,r.HOME,auto=True)

def target(event):
    """One explicitly structured target. Never parse a shell command for paths."""
    if event.get('hook_event_name')!='PostToolUse':return
    args=event.get('tool_input')
    cwd=event.get('cwd')
    if not isinstance(args,dict) or not isinstance(cwd,str) or not Path(cwd).is_absolute():return
    tool=str(event.get('tool_name','')).lower()
    keys=[k for k in ('file_path','path','workdir') if k in args]
    if not keys or any(not isinstance(args[k],str) or not args[k] for k in keys):return
    if 'workdir' in keys:
        if keys!=['workdir'] or tool not in ('bash','shell','exec_command','terminal'):return
        why='directory'
    else:
        if tool not in TOOLS:return
        why='file'
    paths={Path(cwd)/args[k] for k in keys}
    if len(paths)!=1:return
    path=paths.pop()
    if '..' in path.parts or '\x00' in str(path):return
    return path,why

def edit_targets(event):
    """Yield lexical paths, never open a file named by the tool. Ignore shell scripts."""
    if event.get('hook_event_name')!='PostToolUse' or event.get('_failed'):return set()
    tool=str(event.get('tool_name','')).lower()
    args=event.get('tool_input')
    if tool=='apply_patch' and event.get('_edit_paths'):
        return {Path(event['cwd'])/p for p in event['_edit_paths']}
    if tool!='apply_patch' or isinstance(args,dict) and not ('input' in args or 'patch' in args):
        pair=target(event)
        return {pair[0]} if pair and pair[1]=='file' else set()
    if isinstance(args,dict):
        keys=[k for k in ('input','patch','workdir','path','file_path') if k in args]
        if len(keys)!=1:return set()
        args=args[keys[0]]
    cwd=event.get('cwd')
    if (not isinstance(args,str) or len(args)>2*1024**2 or '\0' in args or
            not isinstance(cwd,str) or not Path(cwd).is_absolute()):return set()
    lines=args.rstrip('\r\n').split('\n')
    if not lines or lines[0].rstrip('\r')!='*** Begin Patch' or lines[-1]!='*** End Patch':return set()
    paths=set()
    for line in lines[1:-1]:
        if not line.startswith('*** '):continue
        header=line.rstrip('\r')
        if header=='*** End of File':continue
        match=re.fullmatch(r'\*\*\* (?:(?:Update|Delete|Add) File|Move to): ([^\r\n]+)',header)
        if not match or len(paths)>=256:return set()
        path=Path(cwd)/match[1]
        if '..' in path.parts:return set()
        paths.add(path)
    return paths

def hook(r,agent,event,*,outer=False,turn=None):
    """Associate only a matching single-file delta, not the rest of a mixed batch."""
    pair=target(event)
    if not pair or not r.scope.active(r) or not r.extension('adapters').enabled(agent,r.CFG):return
    file,why=pair
    if not file.is_relative_to(r.ROOT) or file.resolve()!=file:return
    if why=='file':
        name=file.relative_to(r.ROOT).as_posix()
        if not r.allowed(name) or not file.is_file():return
        r.host.regular_file(file)
    elif not outer or not r.accepts_directory(file) or not file.is_dir():return
    sid=token(r,agent,event.get('session_id'))
    if outer and why=='file':
        # Capture with no client payload. A parent conversation is never a project session.
        r.snapshot(agent,'local','edit')
    if not sid:return
    with r.lock('capture.lock'):
        last=r.read(r.HOME/'last.json',{})
        source=last.get('tool')
        if (not r.scope.active(r) or last.get('count')!=1 or not -1<time.time()-last.get('time',0)<30
                or (source!='filesystem' and source not in r.extension('adapters').CLIENTS)):return
        sha=last['head']
        if not SHA.fullmatch(sha):return
        raw=r.git('show','--no-ext-diff','--no-textconv','--no-renames','--format=%s','--name-only','-z',sha)
        subject,_,paths=raw.partition('\n')
        if not (subject.startswith('[filesystem local] change ') or subject.startswith('['+source+' local] edit ')):return
        names=paths.strip('\n\x00').split('\x00')
        if len(names)!=1 or not r.allowed(names[0]):return
        changed=r.ROOT/names[0]
        if (why=='file' and changed!=file) or (why=='directory' and changed.parent!=file):return
        record(r,[(sha,agent,sid,why,names[0],'','')],turn=None if outer else turn)

def bind(r,path,history=False):
    if not r.scope.active(r) or not r.extension('adapters').enabled('codex',r.CFG):raise ValueError('Codex unavailable')
    session=r.extension('patch_match')
    with r.lock('capture.lock'):
        if (r.HOME/BINDING).exists() or r.host.linked(r.HOME/BINDING):raise ValueError('Disconnect the previous session first')
        if not r.scope.active(r):raise ValueError('Project inactive')
        info=session.describe(r,Path(path))
        info.update(after=None if history else r.head(),offset=0 if history else info['size'],since=0 if history else time.time())
        r.write(r.HOME/BINDING,info)
    if history:
        try:refresh(r)
        except Exception:
            with r.lock('capture.lock'):
                if local(r,BINDING)==info:(r.HOME/BINDING).unlink(missing_ok=True)
            raise
    return status(r)

def refresh(r):
    if not (r.HOME/BINDING).is_file() or not r.scope.active(r) or not r.extension('adapters').enabled('codex',r.CFG):return
    with r.lock('capture.lock'):
        cfg=local(r,BINDING)
        last=r.read(r.HOME/'last.json',{})
        if not cfg or not last:return
        head=last['head']
        if cfg.get('after')==head and 'user_thread' in cfg:return
    # No write lock while consulting a selected, possibly large local file.
    with r.lock('readers.lock'):
        if not r.scope.active(r) or local(r,BINDING)!=cfg:return
        matcher=r.extension('patch_match')
        updated=cfg
        # Older bindings lacked the desktop role. Read only the pinned header
        # once, preserving the original cutoff and incremental byte cursor.
        if 'user_thread' not in cfg:
            rel=r.extension('originals').relative_path(cfg.get('file'))
            if not rel:raise ValueError('Invalid binding')
            meta=matcher.describe(r,r.SESSIONS/rel,cfg)
            updated=dict(cfg,role=meta['role'],user_thread=meta['user_thread'])
        matches=[]
        if cfg.get('after')!=head:
            matches,offset,checked=matcher.match(r,updated,head)
            updated=dict(updated,after=head,offset=offset,checked=cfg.get('checked',0)+checked)
        with r.lock('capture.lock'):
            if not r.scope.active(r) or local(r,BINDING)!=cfg:return
            record(r,matches)
            r.write(r.HOME/BINDING,updated)

def main(r,argv):
    parser=argparse.ArgumentParser(prog='associations',allow_abbrev=False)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--link',type=Path)
    mode.add_argument('--forget',action='store_true')
    mode.add_argument('--refresh',action='store_true')
    parser.add_argument('--history',action='store_true')
    parser.add_argument('--list',action='store_true')
    args=parser.parse_args(argv)
    if args.history and not args.link:parser.error('--history requires --link')
    if args.link:bind(r,args.link,args.history)
    if args.forget:forget(r)
    if args.refresh:refresh(r)
    result=status(r)
    if args.list:
        events=r.extension('report').history(r)
        decorate(r,events)
        result['matches']=[dict(step=i,commit=e['commit'],**e['candidate_session'])
                           for i,e in enumerate(events,1) if e.get('candidate_session')]
        result['matches'].extend(dict(step=i,commit=e['commit'],file=name,**info)
            for i,e in enumerate(events,1) for name,info in e.get('candidate_files',{}).items() if info)
    print(json.dumps(result))
