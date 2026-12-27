"""Resolve evidence without touching Git, command logs or prompt contents."""
import hashlib,json,re

def role(e,roots=()):
    """Classify a known turn separately from its location in a tree."""
    if e.get('mode') in ('subagent','terminal-child') or e.get('edge') in ('native','call'):return 'child'
    if e.get('edge')=='declared':return 'declared'
    if (e.get('edge')=='root' and e.get('confidence')=='independent' and
            (e.get('mode') in ('cli','desktop/IDE','harness','app-cli','kimi-cli','kimi-app') or e.get('round') in roots)):
        return 'main'
    return 'unknown'

def key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:10]

def lookup(home,task,seen=(),cache=None):
    if not re.fullmatch('[a-f0-9]{10}',task or '') or task in seen or len(seen)>64:return {}
    if cache is not None and task in cache:
        link=cache[task]
        return link if len(seen)+link.get('depth',0)<=64 else {}
    path=home/'links'/(task+'.json')
    if not path.is_file() or path.is_symlink() or path.resolve()!=path:
        if cache is not None:cache[task]={}
        return {}
    link=json.loads(path.read_text(encoding='utf-8'))
    if link.get('round',task)!=task:return {}
    link.setdefault('round',task)
    edge=link.get('edge')
    if link.get('agent')=='antigravity' and edge in ('native','unresolved') and link.get('mode')=='subagent':
        # Older hooks treated the shared root conversation as a direct parent.
        link.update(parent='',parent_agent='',parent_round='',trace=task,depth=0,
                    group='',edge='unresolved',confidence='unknown')
    elif edge in ('command','shell'):
        if edge=='shell' and link.get('parent'):
            link['candidate_parent_session']=key(link['parent'])
        elif edge=='command':
            link['candidate_parent_round']=link.get('parent_round')
        link.update(parent='',parent_agent='',parent_round='',trace=task,depth=0,mode='unknown',
                    group='',role='',edge='root',confidence='inferred')
    elif link.get('parent_round'):
        owner=lookup(home,link['parent_round'],seen+(task,),cache)
        if not owner or owner.get('session')!=link.get('parent') or owner.get('edge')=='unresolved':
            link.update(edge='unresolved',parent_round='',trace=task,depth=0,group='',confidence='unknown')
        else:
            link.update(trace=owner.get('trace') or owner['round'],group=owner.get('group',''),
                        depth=owner.get('depth',0)+1,confidence='confirmed')
    if edge=='root':link.setdefault('confidence','independent')
    if cache is not None:cache[task]=link
    return link

def resolve(home,kind,sid,task,mode,parent,manual,launcher,matched,group,inherit,upstream,native_round=None):
    def current(agent,session):
        path=home/'current'/key(agent+'|'+session)
        if not path.is_file():return {}
        entry=lookup(home,json.loads(path.read_text(encoding='utf-8')).get('round'))
        return entry if entry.get('session')==session and entry.get('agent')==agent else {}
    native=mode=='subagent'
    owner={}
    evidence={}
    if native and native_round:
        owner=lookup(home,native_round)
        if owner.get('session')!=parent or owner.get('agent')!=kind:owner={}
    elif native:
        owner=current(kind,parent) if parent else {}
        # Native headers usually prove a session, but not which of multiple turns.
        if owner and any(p.stem!=owner['round'] and row.get('agent')==kind and row.get('session')==parent
                         for p in (home/'links').glob('*.json') for row in [json.loads(p.read_text(encoding='utf-8'))]):
            owner={}
    elif manual is not None:
        owner=lookup(home,manual)
    else:
        if upstream and launcher and mode not in ('side','rewind') and current(upstream,launcher):
            evidence['candidate_parent_session']=key(launcher)
        if matched and lookup(home,matched):evidence['candidate_parent_round']=matched
    if owner.get('round')==task or (owner.get('session')==sid and owner.get('agent')==kind) or owner.get('depth',0)>=64 or owner.get('edge')=='unresolved':owner={}
    prior=current(kind,sid)
    if native or manual is not None:
        edge=('native' if native else 'declared') if owner else 'unresolved'
        if not native:mode='declared-child' if owner else 'unresolved'
        parent=owner.get('session',parent)
        group=owner.get('group','')
        trace=owner.get('trace') or owner.get('round') or task
        confidence='confirmed' if owner else 'unknown'
    else:
        edge='root'
        if not group and inherit and prior.get('edge')=='root':group=prior.get('group','')
        trace=(prior.get('trace') if prior.get('edge')=='root' and prior.get('group','')==group else None) or task
        confidence='inferred' if evidence else 'independent'
    return dict(mode=mode,group=group,parent=parent,parent_round=owner.get('round',''),
                parent_agent=owner.get('agent',''),trace=trace,edge=edge,confidence=confidence,
                depth=owner.get('depth',0)+1 if owner else 0,**evidence)
