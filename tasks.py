"""Task membership derived from retained evidence. Works without any client installation."""
import argparse,hashlib,json,re

FORMAT='trailhistory.tasks/1'
TOKEN=re.compile('[0-9a-f]{10}')
LABEL=re.compile('[a-zA-Z0-9_-]{1,24}')

def analyze(events,graph):
    """Join verified edges and compatible main turns. Do not fill gaps from nearby times."""
    by_round={t['round']:t for t in graph['rounds']}
    first={}
    ambiguous=set()
    for e in events:
        turn=e.get('round')
        if e.get('unconfirmed') or not TOKEN.fullmatch(turn or ''):continue
        prior=first.setdefault(turn,e)
        if prior is not e and any(e.get(k)!=prior.get(k) for k in ('source','session','trace','task')):
            ambiguous.add(turn)
    assigned={}
    def membership(turn,seen=()):
        if turn in assigned:return assigned[turn]
        if turn in ambiguous or turn not in first or turn in seen or len(seen)>64:return None
        event=first[turn]
        edge=by_round.get(turn,{})
        label=event.get('task')
        if event['source'] in ('git','request','backup','note'):
            result=('imported',turn)
        elif not edge:return None
        elif edge.get('parent'):
            result=membership(edge['parent'],seen+(turn,))
            if result is None:return None
        elif edge['edge'] in ('candidate','unresolved'):
            result=('round',turn)
        elif LABEL.fullmatch(label or ''):result=('label',label)
        elif (edge['edge']=='root' and TOKEN.fullmatch(event.get('trace') or '')
              and TOKEN.fullmatch(event.get('session') or '')):
            # A legacy or conflicting trace value alone must never group two clients or sessions.
            token='|'.join([event['source'],event['session'],event['trace']])
            result=('session',hashlib.sha256(token.encode()).hexdigest()[:16])
        else:result=('round',turn)
        assigned[turn]=result
        return result
    items={}
    hidden=[];unknown=[]
    last=None;version=0;previous=0
    for n,e in enumerate(events,1):
        if n==1 or last!=e['tree']:version+=1
        last=e['tree']
        if e['source']=='background':continue
        prior,previous=previous,n
        if e.get('unconfirmed'):
            hidden.append(n)
            continue
        turn=e.get('round')
        key=membership(turn)
        if not key:
            unknown.append(n)
            continue
        if key not in items:
            items[key]=dict(id='-'.join(key),kind=key[0],steps=[],rounds={},clients={},versions=[],
                            uncertain=[],changes=0,tests=0,interleaved=False,aliases={})
        row=items[key]
        if row['steps'] and row['steps'][-1]!=prior:row['interleaved']=True
        row['steps'].append(n)
        row['rounds'][turn]=None
        row['aliases'][turn]=None
        if key[0]=='label':row['aliases'][key[1]]=None
        if TOKEN.fullmatch(e.get('trace') or '') and by_round.get(turn,{}).get('edge')=='root':
            row['aliases'][e['trace']]=None
        if turn in by_round:row['clients'][e['source']]=None
        if not row['versions'] or row['versions'][-1]!=version:row['versions'].append(version)
        if by_round.get(turn,{}).get('edge') in ('candidate','unresolved','unknown'):row['uncertain'].append(n)
        row['changes']+=bool(e['files'])
        row['tests']+=e['action']=='test'
    for row in items.values():
        for k in ('rounds','clients','aliases'):row[k]=list(row[k])
    return dict(format=FORMAT,tasks=list(items.values()),unassigned=unknown,hidden=hidden)

def select(data,group=None,task_id=None):
    if group and task_id:raise ValueError('Choose a task ID or a legacy name')
    matches=[t for t in data['tasks'] if (t['id']==task_id if task_id else group in t['aliases'])]
    if len(matches)>1:raise ValueError('ambiguous name, use --task with the ID from tasks')
    if not matches:raise ValueError('no matching task in retained history')
    return set(matches[0]['steps'])

def schema():
    number=dict(type='integer',minimum=1)
    count=dict(type='integer',minimum=0)
    string=dict(type='string')
    def array(item):return dict(type='array',items=item)
    def obj(**fields):
        return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    row=obj(id=dict(type='string',pattern='^(label|session|round|imported)-[a-zA-Z0-9_-]{1,24}$'),
            kind=dict(enum=['label','session','round','imported']),steps=array(number),rounds=array(string),
            clients=array(string),versions=array(number),uncertain=array(number),changes=count,tests=count,
            interleaved=dict(type='boolean'),aliases=array(string))
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const=FORMAT),tasks=array(row),unassigned=array(number),hidden=array(number))}

def export(path,data):
    for name,doc in [('tasks.json',data),('tasks.schema.json',schema())]:
        (path/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def from_events(r,events):
    data=r.extension('versions').analyze(events,r.extension('adapters').CLIENTS)
    return analyze(events,data['collaboration'])

def main(r,argv):
    parser=argparse.ArgumentParser(prog='tasks',allow_abbrev=False)
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args(argv)
    with r.lock('capture.lock'):events=r.extension('report').history(r)
    data=from_events(r,events)
    if args.json:return print(json.dumps(data,ensure_ascii=False))
    for row in data['tasks']:
        print('task',row['id'],'rounds',','.join(row['rounds']),','.join(row['clients']) or '-',
              'steps',','.join('#'+str(n) for n in row['steps']),row['changes'],'changes',
              row['tests'],'checks',len(row['uncertain']),'uncertain','interleaved' if row['interleaved'] else '')
    print('Unassigned',len(data['unassigned']))
