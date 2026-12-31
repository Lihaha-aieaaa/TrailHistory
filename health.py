"""On-demand, project-local coverage. No transcript reads, decryptions or source scans."""
import collections,os,time

FORMAT='trailhistory.health/1'
# Only fixed labels enter the summary. Never echo exception text, session IDs,
# check arguments, contents of the prompt or privacy exceptions.
ISSUES=('watch','hook','capture','storage','association','bound','backup','report','sources','redactions',
        'push','launches','projects','guard-hook','guard-watch','guard-notify')
CATEGORIES={
    'history':('history.git',),
    'vault':('discussion-backups',),
    'guard':('file-guard',),
    'reports':('reports','share'),
    'index':('publication.json','inventory-scope.json','links','current','milestones','calls.json','files.json','discussion.json','association.json',
             'candidates.json','bound-archive.json','task-index.json','sources.json','model-notes.json'),
    'cache':('__pycache__','latest.html','usage.json'),
}

def usage(r,cancel):
    """Measure allocated bytes, just like the project budget. No quota writes."""
    store=r.extension('storage')
    try:
        totals=store.usage(r.HOME,split_files=True,cancel=cancel)
        amounts={key:sum(totals.pop(name,0) for name in names) for key,names in CATEGORIES.items()}
        amounts['other']=sum(totals.values())
        return dict(bytes=sum(amounts.values()),categories=amounts,limit=store.threshold(r),at=int(time.time()))
    except InterruptedError:raise
    except (ValueError,OSError):return None

def binding(r):
    """Stat only the exact pinned file, under the reader barrier. Never search for moved originals."""
    a=r.extension('associations')
    if not os.path.lexists(r.HOME/a.BINDING):return 'off'
    try:
        with r.host.locked(r.HOME/'readers.lock',timeout=.5):
            data=a.local(r,a.BINDING)
            if not data:return 'off'
            access=r.extension('client_access')
            if not a.current(r,data) or not r.scope.active(r) or r.CFG.get('demo'):return 'unchecked'
            cfg=access.project_settings(r)[2]
            if not access.same_scope(r,cfg) or not r.extension('adapters').enabled('codex',cfg):return 'unchecked'
            rel=r.extension('originals').relative_path(data.get('file'))
            if (not rel or not rel.name.startswith(('rollout-','chat-')) or rel.suffix!='.jsonl'
                    or not a.ID.fullmatch(data.get('alias',''))):return 'invalid'
            parent=r.SESSIONS
            if r.host.linked(parent):return 'invalid'
            for part in rel.parts[:-1]:
                parent=parent/part
                if r.host.linked(parent):return 'invalid'
            try:info=r.host.regular_file(r.SESSIONS/rel)
            except FileNotFoundError:return 'missing'
            if [info.st_dev,info.st_ino]!=data['identity']:return 'replaced'
            if info.st_size<max(data['size'],data['offset']):return 'truncated'
            return 'present'
    except TimeoutError:return 'unchecked'
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,RecursionError):return 'invalid'

def status(r,clients):
    home=r.HOME
    beat=r.diagnostic(home/'heartbeat.json')
    last=r.diagnostic(home/'last.json')
    state=r.worker_state(beat,r.package_build())
    if os.path.lexists(home/'paused'):state='paused'
    if r.CFG.get('archived'):state='archived'
    issues=[]
    seen=[]
    for client in clients.CLIENTS:
        for name,_ in clients.surfaces(client):
            event=r.diagnostic(home/(name+'.seen'))
            if event:seen.append(event['time'])
            if (home/(name+'.issue')).exists():issues.append(name)
    issues.extend(k for k in ISSUES if os.path.lexists(home/(k+'.issue')))
    if beat is None or last is None:issues.append('metadata')
    if (home/'reset.json').exists():issues.append('reset')
    held=(r.diagnostic(home/'capture.issue') or {}).get('isolated')
    monitored=(beat or {}).get('monitored')
    return dict(state=state,heartbeat=(beat or {}).get('time'),last=(last or {}).get('time'),
                partial=(last or {}).get('partial') is True,activity=max(seen,default=None),
                monitored=monitored if type(monitored)==int and monitored>=0 else None,issues=issues,
                isolated=held if type(held)==int and held>0 else 0)

def coverage(r,events,links,analysis,groups):
    clients=r.extension('adapters')
    versions=r.extension('versions')
    lineage=r.extension('lineage')
    turns=r.extension('participants').projection(analysis,events,lineage.role)
    # The task projection has already rejected ambiguous turn IDs and their
    # descendants. Do not credit their replies, role or trigger here either.
    conflicts=set(groups.get('conflicts',()))
    by_step=collections.defaultdict(list)
    sources=collections.Counter()
    sessions=set()
    privacy=collections.Counter()
    for n,e in enumerate(events,1):
        if e.get('unconfirmed') or e['source']=='background':continue
        if e.get('capture')=='partial':by_step['partial'].append(n)
        if not e['files']:continue
        by_step['changes'].append(n)
        source=e['source']
        sources[source if source in clients.CLIENTS or source in ('filesystem','git','manual','backup') else 'other']+=1
        single=e.get('candidate_session')
        hints=[single] if single else list(e.get('candidate_files',{}).values())
        if n in conflicts or e.get('candidate_conflict') or None in hints:relation='conflict'
        elif hints:relation='candidate'
        elif source!='external' and e['round'] in turns and e.get('session'):relation='direct'
        else:relation='unknown'
        by_step[relation].append(n)
        if source=='filesystem':
            by_step['watch'].append(n)
            count=sum(1 for h in hints if h and h['evidence']=='patch')
            if count:
                by_step['patch'].append(n)
                if count<len(e['files']):by_step['some_files'].append(n)
            else:by_step['no_patch'].append(n)
    for key,turn in turns.items():
        if turn['source']=='external' or turn['steps'][0] in conflicts:continue
        n=turn['steps'][0]
        first=events[n-1]
        rows=[events[i-1] for i in turn['steps']]
        if len({e.get('session') for e in rows})>1:continue
        if first.get('session'):sessions.add((turn['source'],first['session']))
        # Each turn is represented by its first visible step, not by the
        # number of tool callbacks received in the turn.
        by_step['rounds'].append(n)
        role=turn['role']
        by_step[role if role in ('main','child','declared') else 'no_role'].append(n)
        link=links.get(key,{})
        valid=(link.get('agent')==turn['source'] and link.get('session') and
               r.fingerprint(link['session'])==first.get('session'))
        model=clients.turn_model(link) if valid else ''
        if not clients.model(model):
            by_step['no_model'].append(n)
            if role in ('main','child'):by_step['no_'+role+'_model'].append(n)
        if not any(e.get('original_indexed') for e in rows):by_step['no_reference'].append(n)
        if not any(e['action'] in ('test','shell','tool','edit') for e in rows):by_step['no_tool'].append(n)
        if role=='main':
            if not any(e.get('reply_observed') for e in rows):by_step['no_reply'].append(n)
            if not any(e['action']=='prompt' for e in rows):
                by_step['no_prompt'].append(n)
                reason=r.extension('quality').prompt_reason(first)
                privacy[reason or 'unknown']+=1
                if reason in ('private','opt_out','credential'):by_step['withheld'].append(n)
    for version in analysis['versions']:
        for test in version['tests']:
            by_step['tests'].append(test['step'])
            result=versions.version_result(test)
            by_step[result if result in ('passed','failed') else 'no_result'].append(test['step'])
    return dict(steps=len(events),sessions=len(sessions),sources=dict(sources),
                prompt_reasons=dict(privacy),buckets=dict(by_step))

def collect(r,events,groups,*,links=None,analysis=None,storage=None,cancel=None):
    """Use the same frozen event list and task projection as the drill-down."""
    clients=r.extension('adapters')
    if links is None:
        links={}
        for e in events:
            if e['source'] in clients.CLIENTS:r.relationship(e['round'],cache=links)
    if analysis is None:analysis=r.extension('versions').analyze(events,clients.CLIENTS)
    data=coverage(r,events,links,analysis,groups)
    cfg=r.CFG
    scope=dict(selected=sorted(r.SCOPE),top=bool(cfg.get('include_top')),excluded=sorted(cfg.get('excluded_files',[])),
               ignored=sorted(r.SKIP),extensions=sorted(r.EXTENSIONS),extra=sorted(r.EXTRA),
               suffixes=sorted(r.SUFFIX),special=sorted(r.SPECIAL),
               prompts=not r.extension('prompt_policy').disabled(r))
    return dict(data,format=FORMAT,status=status(r,clients),binding=binding(r),scope=scope,
                vault=r.extension('vault_store').summary(r),storage=usage(r,cancel) if storage is None else storage,
                tasks=len(groups['tasks']),membership={k:groups.get(k,[]) for k in
                ('formal','inferred','manual','conflicts','unassigned','hidden','uncertain')})
