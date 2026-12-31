"""Local task projection. Corrections pin archive commits, never file authors or client threads."""
import hashlib,json,re,secrets

FILE='task-index.json'
LIMIT=2*1024*1024
OUTCOMES=('unverified','paused','success','partial','failed','abandoned','reverted')
SHA=re.compile('[0-9a-f]{40}')

def _project(r):
    return r.extension('projects').project_key(r.extension('projects').project_name(r),r.ROOT)

def _read(r):
    path=r.HOME/FILE
    try:info=r.host.regular_file(path)
    except FileNotFoundError:return [],''
    if info.st_size>LIMIT:raise ValueError('Task index too large')
    data=r.host.read_stable(path,info,LIMIT)
    doc=json.loads(data)
    if (not isinstance(doc,dict) or set(doc)!={'project','edits','format'} or doc['format']!=1
            or doc['project']!=_project(r) or not isinstance(doc['edits'],list)):
        raise ValueError('Invalid task index')
    ids=set()
    for row in doc['edits']:
        if (not isinstance(row,dict) or set(row)!={'id','name','outcome','commits'}
                or not isinstance(row['id'],str) or not re.fullmatch('[a-f0-9]{16}',row['id']) or row['id'] in ids
                or not isinstance(row['name'],str) or len(row['name'])>64 or not row['name'].isprintable()
                or row['outcome'] not in (*OUTCOMES,'restore','exclude')
                or not isinstance(row['commits'],list) or not row['commits']
                or any(not isinstance(sha,str) or not SHA.fullmatch(sha) for sha in row['commits'])):
            raise ValueError('Invalid task correction')
        ids.add(row['id'])
    return doc['edits'],hashlib.sha256(data).hexdigest()

def _write(r,home,edits):
    doc=dict(project=_project(r),edits=edits,format=1)
    if len(json.dumps(doc,ensure_ascii=False).encode())>LIMIT:raise ValueError('Task correction limit reached')
    r.write(home/FILE,doc)

def retain(r,stage,mapping):
    """Called during a user-approved segment rebuild. Undo cannot resurrect removed steps."""
    edits,_=_read(r)
    kept=[]
    for row in edits:
        commits=[mapping[c] for c in row['commits'] if c in mapping]
        if commits:
            outcome=row['outcome']
            if len(commits)!=len(row['commits']) and outcome in OUTCOMES:outcome='unverified'
            kept.append(dict(row,commits=commits,outcome=outcome))
    if kept:_write(r,stage,kept)

def _patch(event,match):
    refs=list(event.get('candidate_files',{}).values())
    if event.get('candidate_session'):refs.append(event['candidate_session'])
    if event.get('candidate_conflict') or None in refs or len({(v['client'],v['session']) for v in refs})>1:
        return 'conflict',0
    matched=sum(ref.get('bound') is True and ref.get('evidence')=='patch' for ref in refs)
    if matched and match=='conflict':return 'conflict',0
    if (matched and event['source']=='filesystem' and event.get('round')=='local' and event['files']
            and isinstance(match,str) and re.fullmatch('[a-f0-9]{12}',match)):
        return 'discussion-'+match,matched
    return '',0

def _conflicts(events,graph):
    # Old stores may contain conflicting receipts for the same short turn key.
    # Neither the first observation nor descendants depending on it can win.
    conflicts=set()
    children={}
    for node in graph['rounds']:
        key=node['round']
        if node['parent']:children.setdefault(node['parent'],[]).append(key)
        signatures={tuple(events[n-1].get(k) for k in ('source','session','trace','task','edge','parent_round',
                                                        'call_id','confidence')) for n in node['steps']}
        if len(signatures)>1:conflicts.add(key)
    pending=list(conflicts)
    while pending:
        for child in children.get(pending.pop(),[]):
            if child not in conflicts:
                conflicts.add(child)
                pending.append(child)
    return conflicts

def collect(r,events,matches,*,links=None,analysis=None):
    """Keep formal groups and their provenance separate from the editable view."""
    versions=r.extension('versions')
    data=analysis or versions.analyze(events,r.extension('adapters').CLIENTS)
    base=r.extension('tasks').analyze(events,data['collaboration'])
    blocked=_conflicts(events,data['collaboration'])
    formal={n:t['id'] for t in base['tasks'] for n in t['steps'] if events[n-1]['round'] not in blocked}
    uncertain={n for t in base['tasks'] for n in t['uncertain']}
    checks={t['step']:versions.version_result(t) for v in data['versions'] for t in v['tests']}
    nodes=r.extension('participants').projection(data,events,r.extension('lineage').role)
    for turn in blocked:nodes.pop(turn,None)
    if links is None:
        links={}
        for turn in nodes:r.relationship(turn,cache=links)
    links={k:link for k,link in links.items() if k in nodes and link.get('agent')==nodes[k]['source']
           and link.get('session') and r.fingerprint(link['session'])==events[nodes[k]['steps'][0]-1].get('session')}
    calls=r.extension('invocations').project(nodes,links)
    agents={}
    for key,node in nodes.items():
        link=links.get(key,{})
        state=('interrupted' if link.get('interrupted') else 'closed' if link.get('closed')
               else 'open' if link.get('closed') is False else 'unknown')
        agents[key]=dict(label=node['label'],edge=node['edge'],parent=nodes.get(node['parent'],{}).get('label'),
                         state=state,attempts=calls.get(key,[]),truncated=link.get('attempts_truncated') is True)
    try:edits,revision=_read(r)
    except (ValueError,OSError,RecursionError):edits,revision=[],None
    assignments={sha:row for row in edits for sha in row['commits']}
    groups={};inferred=[];conflicts=[];unknown=[];manual=[];remaining=[];partial=[]
    for n,e in enumerate(events,1):
        if e.get('unconfirmed') or e['source']=='background':continue
        key=formal.get(n)
        name='';outcome='unverified'
        if key:kind=key.split('-',1)[0]
        else:
            key,hits=_patch(e,matches.get(e['commit']))
            if key=='conflict' or e.get('round') in blocked:
                conflicts.append(n)
                key=''
            elif key:
                inferred.append(n)
                if hits<len(e['files']):partial.append(n)
            else:unknown.append(n)
            kind='discussion'
        row=assignments.get(e['commit'])
        if row and row['outcome']!='restore':
            manual.append(n)
            if row['outcome']=='exclude':key=''
            else:
                key='manual-'+row['id']
                kind='manual'
                name=row['name']
                outcome=row['outcome']
        if not key:
            remaining.append(n)
            continue
        group=groups.setdefault(key,dict(id=key,name=name,kind=kind,outcome=outcome,steps=[],rounds={},
                                         changes=0,tests=0,uncertain=[]))
        group['steps'].append(n)
        group['changes']+=bool(e['files'])
        group['tests']+=n in checks
        if e['round'] in agents:group['rounds'][e['round']]=None
        if n in uncertain:group['uncertain'].append(n)
    sizes={'manual-'+row['id']:len(row['commits']) for row in edits}
    for group in groups.values():
        group['rounds']=list(group['rounds'])
        # A verdict only applies to the exact set the user reviewed.
        if group['kind']=='manual' and len(group['steps'])!=sizes[group['id']]:
            group['outcome']='unverified'
    return dict(tasks=list(groups.values()),unassigned=remaining,formal=sorted(formal),inferred=inferred,
                partial=partial,unknown=unknown,conflicts=conflicts,manual=manual,hidden=base['hidden'],
                agents=agents,checks=checks,uncertain=sorted(uncertain-set(conflicts)),formal_count=len(set(formal.values())),
                project=_project(r),head=events[-1]['commit'] if events else '',revision=revision,edits=len(edits))

def edit(r,events,view,steps=(),*,name='',outcome='unverified'):
    """Undo pops one correction. Restore removes the overlay for the selected commits."""
    if view['project']!=_project(r) or view['revision'] is None:raise ValueError('Unavailable task index')
    if outcome not in (*OUTCOMES,'restore','exclude','undo'):raise ValueError('Invalid outcome')
    if name:
        policy=r.extension('prompt_policy')
        if (not isinstance(name,str) or len(name)>64 or not name.isprintable() or '/' in name or '\\' in name
                or policy.candidate(r,name)!=(name,'stored') or policy.screened(r,name,'stored')[0]!=name):
            raise ValueError('Choose a short non-sensitive task name')
    selected=sorted(set(steps))
    if outcome!='undo':
        if (not selected or any(type(n)!=int or not 1<=n<=len(events) or events[n-1].get('unconfirmed')
                or events[n-1]['source']=='background' for n in selected)):
            raise ValueError('Select retained steps')
        commits=[events[n-1]['commit'] for n in selected]
        if any(not SHA.fullmatch(k) for k in commits):raise ValueError('Invalid archived commit')
    with r.lock('capture.lock'):
        access=r.extension('client_access')
        if (not access.same_scope(r,access.project_settings(r)[2]) or not r.scope.active(r)
                or r.CFG.get('demo') or not events or view['head']!=events[-1]['commit'] or r.head()!=view['head']):
            raise ValueError('Refresh the project')
        edits,revision=_read(r)
        if view['revision']!=revision:raise ValueError('Task corrections changed')
        if outcome=='undo':
            if not edits:raise ValueError('No previous correction')
            edits.pop()
        else:
            r.extension('storage').guard(r)
            edits.append(dict(id=secrets.token_hex(8),name=name,outcome=outcome,commits=commits))
        _write(r,r.HOME,edits)
