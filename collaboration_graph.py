"""Project verified public turns into an export-local graph. No dialogue or source reads."""
import collections,re

FORMAT='trailhistory.collaboration/1'
TRACE=r'[a-zA-Z0-9]{1,40}'
HARNESSES=('codex','claude','gemini','antigravity','opencode','kimi','zcode','deepseek')
OUTCOMES={'success':'worked','partial':'partly','failed':'failed'}
EDGES=('native','call','declared')

def _visible(r,events,links,verified):
    """A short key or a shared model is insufficient to join two records."""
    visible={}
    owners=collections.defaultdict(set)
    for key,trace in verified.items():
        link=links.get(key,{})
        if (not isinstance(trace,str) or not re.fullmatch(TRACE,trace) or not re.fullmatch('[a-f0-9]{10}',key)
                or link.get('round',key)!=key or link.get('agent') not in HARNESSES or not link.get('session')
                or link.get('share_blocked') or link.get('retrospective')):continue
        owners[trace].add((link['agent'],link['session']))
        visible[key]=link
    conflicts=set()
    calls=collections.Counter(v.get('call_id') for v in links.values() if v.get('edge')=='call')
    for e in events:
        key=e['round']
        if key not in visible:continue
        link=visible[key]
        if (e.get('unconfirmed') or e.get('retrospective') or e['source']!=link['agent']
                or e.get('session')!=r.fingerprint(link['session']) or len(owners[verified[key]])!=1
                or e.get('task','')!=link.get('group','')
                or any((e.get(k) or None)!=(link.get(k) or None) for k in
                       ('edge','confidence','trace','parent_round','parent_agent','call_id',
                        'candidate_parent_round','candidate_parent_session'))):
            conflicts.add(key)
        parent=link.get('parent_round')
        if parent in visible:
            owner=visible[parent]
            if (link.get('parent')!=owner['session'] or link.get('parent_agent')!=owner['agent']
                    or (e.get('parent_session') and e['parent_session']!=r.fingerprint(owner['session']))
                    or verified[key]==verified[parent]
                    or (link.get('edge')=='call' and calls[link.get('call_id')]!=1)):
                conflicts.add(key)
    # A private ancestor cuts the edge. A contradictory or cyclic chain is unusable.
    result={}
    for key,link in visible.items():
        ancestor=key
        for _ in range(65):
            if ancestor in conflicts:break
            ancestor=visible[ancestor].get('parent_round')
            if ancestor not in visible:
                result[key]=link
                break
    return result

def _receipts(r,links):
    """Keep invocations.project's matching rules and reject ambiguous attempt keys."""
    inv=r.extension('invocations')
    rows={}
    for key,link in links.items():
        items=link.get('attempts')
        if isinstance(items,list) and link['agent']=='deepseek':
            rows[key]=[v for v in items[:inv.LIMIT] if inv.valid(v) and 'exit_code' in v]
    counts=collections.Counter(v['key'] for items in rows.values() for v in items)
    result={}
    for key,link in links.items():
        attempts=[]
        for item in rows.get(key,[]):
            if counts[item['key']]!=1:continue
            code=item['exit_code']
            if (item.get('conflict') or (item['state']=='ok' and code!=0) or (item['state']=='failed' and not code)):
                item=dict(item,state='unknown',exit_code=None,retry=None)
            attempts.append(item)
        result[key]=dict(link,attempts=attempts)
    return result

def _model(catalog,steps):
    """Only a single consistent public model name may describe a whole turn."""
    values=set()
    for e in steps:
        name=e.get('step_model') or e.get('reported_model')
        if name:
            values.add((catalog.model(name),'client'))
        else:
            note=e.get('model_note') or {}
            if name:=note.get('value') or note.get('inherited'):
                values.add((catalog.model(name),'user'))
    if len(values)==1:
        name,source=values.pop()
        if name:return name,source
    return None,'unknown'

def _tasks(view,ids):
    tasks=[];membership={}
    for task in view['tasks']:
        nodes=[ids[k] for k in task['rounds'] if k in ids]
        if not nodes:continue
        verdict=OUTCOMES.get(task['outcome'])
        key='T'+str(len(tasks)+1)
        tasks.append(dict(id=key,nodes=nodes,grouping=task['kind'],outcome=verdict or 'unsure',
                          basis='user' if verdict else 'unverified'))
        for n in task['steps']:membership[n]=key
    return tasks,membership

def _checks(r,events,analysis,view,ids,membership):
    last=max((n for n,e in enumerate(events,1) if e['files']),default=0)
    labels=r.extension('events').check_labels
    checks=[]
    tested=(v for v in analysis['versions'] if v['tests'])
    for number,version in enumerate(tested,1):
        for test in version['tests']:
            n=test['step']
            key=events[n-1]['round']
            if key not in ids:continue
            names=labels(test['command'])
            category=('unknown' if not names else 'mixed' if len(names)>1 else
                      {'node --check':'syntax','build':'build'}.get(names[0],'test'))
            checks.append(dict(node=ids[key],task=membership.get(n),category=category,version='V'+str(number),
                               result=view['checks'][n],exit_code=test['exit_code'],
                               evidence=test['evidence'],changed_after=n<last))
    return checks

def build(r,events,links,verified):
    """Use retained archive metadata only. The caller verifies the public IDs."""
    catalog=r.extension('adapters')
    visible=_receipts(r,_visible(r,events,links,verified))
    # Mask nonparticipating steps before grouping. Preserve version boundaries,
    # partial captures and exact manual membership without emitting local indices.
    scoped=[]
    for event in events:
        link=visible.get(event['round'])
        if not link:
            scoped.append(dict(event,unconfirmed=True))
            continue
        scoped.append(dict(event,model_note=None,reported_model=catalog.turn_model(link),
                           step_model=catalog.step_model(link,event['commit'])))
    r.extension('model_notes').decorate(r,scoped,visible)
    analysis=r.extension('versions').analyze(scoped,catalog.CLIENTS)
    view=r.extension('task_index').collect(r,scoped,{},links=visible,analysis=analysis)
    agents=view['agents']
    ids={k:'N'+str(i) for i,k in enumerate(agents,1)}
    labels={a['label']:ids[k] for k,a in agents.items()}
    refs={a['label']+' · '+str(v['number']):ids[k]+'.'+str(v['number'])
          for k,a in agents.items() for v in a['attempts']}
    nodes=[];edges=[];candidates=[]
    role=r.extension('lineage').role
    parents={row['parent'] for row in analysis['collaboration']['rounds'] if row['edge'] in ('call','native')}
    for row in analysis['collaboration']['rounds']:
        key=row['round']
        if key not in agents:continue
        agent=agents[key]
        node=ids[key]
        link=visible[key]
        steps=[scoped[n-1] for n in row['steps']]
        model,source=_model(catalog,steps)
        attempts=[dict(id=node+'.'+str(v['number']),target=v['target'],state=v['state'],exit_code=v['exit_code'],
                       child=labels.get(v['child']),retry_of=refs.get(v['retry_of'])) for v in agent['attempts']]
        nodes.append(dict(id=node,trace_id=verified[key],harness=row['source'],environment=catalog.environment(row['source'],link),
                          model=model,model_source=source,role=role(dict(steps[0],edge=row['edge']),parents),
                          state=agent['state'],attempts=attempts,attempts_truncated=agent['truncated']))
        parent=row['parent']
        if row['edge'] in EDGES and parent in ids:
            edges.append(dict(parent=ids[parent],child=node,kind=row['edge']))
        elif row['edge']=='candidate':
            candidate=link.get('candidate_parent_round')
            hint=link.get('candidate_parent_session')
            if (candidate in ids and verified[candidate]!=verified[key]
                    and (not hint or hint==r.fingerprint(visible[candidate]['session']))):
                candidates.append(dict(parent=ids[candidate],child=node,kind='hint'))
    tasks,membership=_tasks(view,ids)
    return dict(format=FORMAT,nodes=nodes,edges=edges,candidates=candidates,tasks=tasks,
                checks=_checks(r,scoped,analysis,view,ids,membership))

def schema():
    def obj(**fields):
        return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    def array(item):return dict(type='array',items=item)
    def choices(*values):return dict(enum=list(values))
    def nullable(item):return dict(anyOf=[item,dict(type='null')])
    def token(pattern):return dict(type='string',pattern='^'+pattern+'$')
    node=token('N[1-9][0-9]*')
    task=token('T[1-9][0-9]*')
    attempt=token(r'N[1-9][0-9]*\.[1-9][0-9]*')
    code=nullable(dict(type='integer',minimum=-9999,maximum=9999))
    boolean=dict(type='boolean')
    receipt=obj(id=attempt,target=dict(const='codex'),child=nullable(node),retry_of=nullable(attempt),
                state=choices('unknown','pending','ok','denied','failed','error','timeout','interrupted'),exit_code=code)
    model=dict(type='string',maxLength=48,pattern=r'^(?:gpt-|o[1-9]|deepseek-|claude-|gemini-|kimi-|glm-)[a-z0-9.\[\]-]*$')
    turn=obj(id=node,trace_id=token(TRACE),harness=choices(*HARNESSES),
             environment=choices('cli','desktop','desktop/IDE','kimi-cli','kimi-app','unknown'),
             role=choices('main','child','declared','unknown'),state=choices('interrupted','open','closed','unknown'),
             model=nullable(model),model_source=choices('client','user','unknown'),
             attempts=array(receipt),attempts_truncated=boolean)
    group=obj(id=task,nodes=array(node),grouping=choices('session','round','manual','label'),
              outcome=choices('worked','partly','failed','unsure'),basis=choices('user','unverified'))
    check=obj(node=node,task=nullable(task),version=token('V[1-9][0-9]*'),category=choices('test','build','syntax','mixed','unknown'),
              result=choices('passed','failed','unknown','sandbox_unavailable','tool_error'),exit_code=code,
              evidence=choices('observed','concurrent_change','delayed','compound','reported'),changed_after=boolean)
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const=FORMAT),nodes=array(turn),edges=array(obj(parent=node,child=node,kind=choices(*EDGES))),
                  candidates=array(obj(parent=node,child=node,kind=dict(const='hint'))),tasks=array(group),checks=array(check))}
