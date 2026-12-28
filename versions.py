"""Group adjacent observations by tracked source tree. No inference of authors or delegation."""
import argparse,collections,csv,json,re

RESULTS=('passed','failed','unknown','sandbox_unavailable','tool_error')
FORMAT='trailhistory.versions/3'
EVIDENCE=('observed','concurrent_change','delayed','compound','reported')

def test_event(e,i):
    """The exit belongs to the observed invocation, never to an inferred author."""
    text=e.get('result','')
    codes=re.findall(r'(?:^|\s)exit=(-?[0-9]{1,4}|\?)(?=\s|$)',text)
    code=int(codes[0]) if len(codes)==1 and codes[0]!='?' else None
    compound='scope=compound' in text
    if e['source']=='external':evidence='reported'
    elif e['files']:evidence='concurrent_change'
    elif compound:evidence='compound'
    elif e['source'] in ('kimi','zcode'):evidence='delayed'
    else:evidence='observed'
    result=e.get('verification')
    if result not in ('sandbox_unavailable','tool_error'):
        result='unknown' if code is None or compound or evidence=='reported' else ('passed' if code==0 else 'failed')
    command=text.split(' · ')[0].split('exit=')[0].strip()
    return dict(step=i,source=e['source'],command=command,exit_code=code,result=result,evidence=evidence)

def version_result(test):
    """Command exits may be known even when their source version is not."""
    result=test['result']
    if result in ('passed','failed') and test['evidence']!='observed':return 'unknown'
    return result

def ci_versions(data):
    # All runs for a given tree share the same eligible version IDs.
    return {n:runs for runs in data['actions'].values() if runs for n in runs[0]['versions']}

RELATIONS=('root','candidate','unresolved','call','native','declared','unknown')
def relationship(e,parents):
    """Treat a hint, an older record without evidence, and a confirmed link differently."""
    edge=e.get('edge')
    parent=e.get('parent_round')
    if e.get('confidence')=='inferred' or edge in ('command','shell'):return 'candidate',None
    if not parent:
        if edge=='unresolved' or e.get('mode') in ('subagent','terminal-child','declared-child'):return 'unresolved',None
        return ('root' if edge=='root' else 'unknown'),None
    owner=parents.get(parent)
    if (not owner or e.get('confidence')!='confirmed' or edge not in ('call','native','declared')
            or not e.get('trace') or owner.get('trace')!=e.get('trace') or owner.get('round')==e.get('round')
            or (edge=='call' and (owner['source']==e['source'] or not re.fullmatch('[a-f0-9]{16}',e.get('call_id') or '')))
            or (edge=='native' and owner['source']!=e['source'])):
        return 'unresolved',None
    return edge,parent

def collaboration(rounds,files):
    result=[]
    parents={key:row for key,(row,_) in rounds.items()}
    for key,(e,steps) in rounds.items():
        edge,parent=relationship(e,parents)
        result.append(dict(round=key,source=e['source'],steps=steps,edge=edge,parent=parent))
    overlap=[dict(file=name,clients=list(clients),steps=steps)
             for name,(clients,steps) in files.items() if len(clients)>1]
    return dict(rounds=result,overlap=overlap)

def analyze(events,clients,actions=None):
    versions=[];rounds={};files={}
    for i,e in enumerate(events,1):
        if not versions or versions[-1]['tree']!=e['tree']:
            versions.append(dict(first=i,last=i,commit=e['commit'],tree=e['tree'],clients=[],files=[],
                                 tests=[],uncertain_steps=[],reconstructed=False))
        v=versions[-1]
        v['last']=i
        if e.get('unconfirmed'):
            v['uncertain_steps'].append(i)
            continue
        names=[f.split('\t',1)[-1] for f in e['files']]
        if e['source'] in clients:
            if e['source'] not in v['clients']:v['clients'].append(e['source'])
            key=e.get('round','local')
            if key!='local':
                rounds.setdefault(key,(e,[]))[1].append(i)
            for name in names:
                sources,steps=files.setdefault(name,({},[]))
                sources[e['source']]=None
                steps.append(i)
        if e['source'] in ('request','backup','git','note'):v['reconstructed']=True
        v['files'].extend(names)
        if e['action']=='test':v['tests'].append(test_event(e,i))
    by_tree={}
    for i,v in enumerate(versions,1):
        ci=not v['uncertain_steps'] and v['tree'] in (actions or {})
        if not v['tests'] and not ci:continue
        # A partial snapshot can share a Git tree with a complete one. Retain
        # raw exit codes but do not claim which files the command checked.
        batch=events[v['first']-1:v['last']]
        partial=any(e.get('capture')=='partial' for e in batch)
        changed=max((n for n,e in enumerate(batch,v['first']) if e['files']),default=0)
        for test in v['tests']:
            if (partial or test['step']<changed) and test['result'] in ('passed','failed'):
                test['result']='unknown'
        if ci and not partial:by_tree.setdefault(v['tree'],[]).append(i)
    counts=collections.Counter(t['result'] for v in versions for t in v['tests'])
    stats=dict(steps=len(events),versions=len(versions),multiple_clients=sum(len(v['clients'])>1 for v in versions),
               changes_without_result=sum(bool(v['files']) and not any(version_result(t) in ('passed','failed')
                   for t in v['tests']) for v in versions),
               **{key:counts[key] for key in RESULTS})
    matched={tree:[dict(run,versions=ids) for run in actions[tree]] for tree,ids in by_tree.items()}
    return dict(format=FORMAT,summary=stats,versions=versions,actions=matched,collaboration=collaboration(rounds,files))

def schema():
    def obj(**props):
        return dict(type='object',properties=props,required=list(props),additionalProperties=False)
    def array(item):return dict(type='array',items=item)
    string=dict(type='string')
    sha=dict(type='string',pattern='^[0-9a-f]{40}$')
    num=dict(type='integer',minimum=1)
    test=obj(step=num,source=string,command=string,exit_code=dict(type=['integer','null'],minimum=-9999,maximum=9999),
             result=dict(enum=list(RESULTS)),evidence=dict(enum=list(EVIDENCE)))
    version=obj(first=num,last=num,commit=sha,tree=sha,clients=array(string),files=array(string),
                tests=array(test),uncertain_steps=array(num),reconstructed=dict(type='boolean'))
    key=dict(type='string',pattern='^[a-f0-9]{16}$')
    run=obj(run_ref=key,workflow=key,attempt=num,result=string,versions=array(num))
    actions=dict(type='object',propertyNames=sha,additionalProperties=array(run))
    token=dict(type='string',pattern='^[a-f0-9]{10}$')
    turn=obj(round=token,source=string,steps=array(num),edge=dict(enum=list(RELATIONS)),
             parent=dict(anyOf=[token,dict(type='null')]))
    graph=obj(rounds=array(turn),overlap=array(obj(file=string,clients=array(string),steps=array(num))))
    fields=('steps','versions','multiple_clients','changes_without_result',*RESULTS)
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const=FORMAT),
                  actions=actions,collaboration=graph,summary=obj(**{k:dict(type='integer',minimum=0) for k in fields}),versions=array(version))}

def export(path,data):
    for name,doc in [('versions.json',data),('versions.schema.json',schema())]:
        (path/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with (path/'versions.csv').open('w',encoding='utf-8',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(['first','last','commit','tree','clients','file_count','uncertain_steps','reconstructed','concurrent_tests','actions',*RESULTS])
        ci=ci_versions(data)
        for i,v in enumerate(data['versions'],1):
            counts=collections.Counter(version_result(t) for t in v['tests'])
            out.writerow([v['first'],v['last'],v['commit'],v['tree'],' '.join(v['clients']),len(v['files']),
                          len(v['uncertain_steps']),v['reconstructed'],sum(t['evidence']=='concurrent_change' for t in v['tests']),
                          len(ci.get(i,[])),*(counts[k] for k in RESULTS)])
    with (path/'checks.csv').open('w',encoding='utf-8',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(['first','tree','step','source','command','exit_code','result','evidence','run','attempt','versions'])
        for i,v in enumerate(data['versions'],1):
            for t in v['tests']:
                out.writerow([v['first'],v['tree'],t['step'],t['source'],t['command'],t['exit_code'],t['result'],t['evidence'],'','',i])
        for tree,rows in data['actions'].items():
            for run in rows:
                out.writerow(['',tree,'','actions','','',run['result'],'same_tree',run['run_ref'],run['attempt'],
                              ' '.join(map(str,run['versions']))])

def main(r,argv):
    p=argparse.ArgumentParser(prog='analyze')
    p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    with r.lock('capture.lock'):
        events=r.extension('report').history(r)
        actions=r.extension('actions')
        evidence=actions.evidence(r)
    data=analyze(events,r.extension('adapters').CLIENTS,evidence)
    if a.json:return print(json.dumps(data,ensure_ascii=False))
    print('  '.join(f'{k}={n}' for k,n in data['summary'].items()))
    ci=ci_versions(data)
    for i,v in enumerate(data['versions'],1):
        print(f"{v['first']:04d}-{v['last']:04d}",v['tree'][:12],','.join(v['clients']) or '-',
              ' '.join(f"{t['command']} exit={t['exit_code'] if t['exit_code'] is not None else '?'} {t['result']} ({t['evidence']})" for t in v['tests']),
              ' '.join(f"CI {run['run_ref'][:8]}#{run['attempt']} {run['result']}" for run in ci.get(i,[])))
