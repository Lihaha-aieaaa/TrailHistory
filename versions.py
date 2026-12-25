"""Group adjacent observations by tracked source tree. No inference of authors or delegation."""
import argparse,collections,csv,json,re

RESULTS=('passed','failed','unknown','sandbox_unavailable','tool_error')
def outcome(e):
    if e.get('verification') in RESULTS:return e['verification']
    m=re.search(r'\bexit=(-?\d+)\b',e.get('result',''))
    return ('passed' if int(m[1])==0 else 'failed') if m else 'unknown'

def analyze(events,clients):
    versions=[]
    for i,e in enumerate(events,1):
        if not versions or versions[-1]['tree']!=e['tree']:
            versions.append(dict(first=i,last=i,commit=e['commit'],tree=e['tree'],clients=[],files=[],
                                 tests=[],uncertain_steps=[],reconstructed=False))
        v=versions[-1]
        v['last']=i
        if e.get('unconfirmed'):
            v['uncertain_steps'].append(i)
            continue
        if e['source'] in clients and e['source'] not in v['clients']:v['clients'].append(e['source'])
        if e['source'] in ('request','backup','git','note'):v['reconstructed']=True
        v['files'].extend(f.split('\t',1)[-1] for f in e['files'])
        if e['action']=='test':
            v['tests'].append(dict(step=i,source=e['source'],result=outcome(e),
                                   evidence='concurrent_change' if e['files'] else 'observed'))
    counts=collections.Counter(t['result'] for v in versions for t in v['tests'])
    stats=dict(steps=len(events),versions=len(versions),multiple_clients=sum(len(v['clients'])>1 for v in versions),
               changes_without_result=sum(bool(v['files']) and not any(t['result'] in ('passed','failed')
                   and t['evidence']=='observed' for t in v['tests']) for v in versions),
               **{key:counts[key] for key in RESULTS})
    return dict(format='trailhistory.versions/1',summary=stats,versions=versions)

def schema():
    def obj(**props):
        return dict(type='object',properties=props,required=list(props),additionalProperties=False)
    def array(item):return dict(type='array',items=item)
    string=dict(type='string')
    sha=dict(type='string',pattern='^[0-9a-f]{40}$')
    num=dict(type='integer',minimum=1)
    test=obj(step=num,source=string,result=dict(enum=list(RESULTS)),evidence=dict(enum=['concurrent_change','observed']))
    version=obj(first=num,last=num,commit=sha,tree=sha,clients=array(string),files=array(string),
                tests=array(test),uncertain_steps=array(num),reconstructed=dict(type='boolean'))
    fields=('steps','versions','multiple_clients','changes_without_result',*RESULTS)
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const='trailhistory.versions/1'),
                  summary=obj(**{k:dict(type='integer',minimum=0) for k in fields}),versions=array(version))}

def export(path,data):
    for name,doc in [('versions.json',data),('versions.schema.json',schema())]:
        (path/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with (path/'versions.csv').open('w',encoding='utf-8',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(['first','last','commit','tree','clients','file_count','uncertain_steps','reconstructed','concurrent_tests',*RESULTS])
        for v in data['versions']:
            counts=collections.Counter(t['result'] for t in v['tests'])
            out.writerow([v['first'],v['last'],v['commit'],v['tree'],' '.join(v['clients']),len(v['files']),
                          len(v['uncertain_steps']),v['reconstructed'],sum(t['evidence']=='concurrent_change' for t in v['tests']),
                          *(counts[k] for k in RESULTS)])

def main(r,argv):
    p=argparse.ArgumentParser(prog='analyze')
    p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    with r.lock('capture.lock'):
        events=r.extension('report').history(r)
    data=analyze(events,r.extension('adapters').CLIENTS)
    if a.json:return print(json.dumps(data,ensure_ascii=False))
    print('  '.join(f'{k}={n}' for k,n in data['summary'].items()))
    for v in data['versions']:
        print(f"{v['first']:04d}-{v['last']:04d}",v['tree'][:12],','.join(v['clients']) or '-',
              ' '.join(t['result']+('?' if t['evidence']!='observed' else '') for t in v['tests']))
