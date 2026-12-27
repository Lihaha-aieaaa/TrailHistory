"""Evidence from the retained index. No scoring, session reads or sharing decisions."""
import argparse,json

FORMAT='trailhistory.quality/1'
GAPS=('request_missing','partial_request','ambiguous_request','patch_omitted','reply_unverified','reference_missing','uncertain_link','reconstructed',
      'interleaved','check_missing','check_uncertain','changed_after_check')
FLAGS=('prompt','source','original_not_reviewed','other_tasks','unassigned','reconstructed')

def assess(events,data,groups):
    checks={t['step']:t for v in data['versions'] for t in v['tests']}
    parented={row['round'] for row in data['collaboration']['rounds'] if row.get('parent')}
    rows=[]
    for task in groups['tasks']:
        requests={};replies={};references={}
        nonzero=[];zero=[];unclear=[];rechecks=[]
        failures={}
        changed=checked=previous=0
        last_exit=None
        for n in task['steps']:
            e=events[n-1]
            if n!=previous+1:failures.clear()
            previous=n
            turn=e['round']
            if e['action']=='prompt':requests[turn]=requests.get(turn,0)+1
            if e.get('reply_observed') is True:replies[turn]=None
            if e.get('original_indexed') is True:references[turn]=None
            if e['files']:changed=n
            if e.get('patch_omitted'):failures.clear()
            test=checks.get(n)
            if not test:continue
            label=test['command']
            # A command *label* may omit arguments. Only expose the pattern, not a verdict.
            if test['evidence']!='observed' or test['result'] not in ('passed','failed'):
                unclear.append(n)
                last_exit=None
                failures.clear()
                continue
            checked=n
            last_exit=test['exit_code']
            if last_exit:
                nonzero.append(n)
                if label:failures[label]=n
            else:
                zero.append(n)
                failed=failures.pop(label,None)
                if (failed and failed<changed<n and events[failed-1]['tree']!=e['tree']
                        and events[changed-1]['tree']==e['tree']):
                    rechecks.append(dict(failed=failed,changed=changed,passed=n))
        gaps=[];flags=['original_not_reviewed']
        if requests:flags.append('prompt')
        else:gaps.append('request_missing')
        if requests and any(t not in requests and t not in parented for t in task['rounds']):gaps.append('partial_request')
        if any(count>1 for count in requests.values()):gaps.append('ambiguous_request')
        if any(events[n-1].get('patch_omitted') for n in task['steps']):gaps.append('patch_omitted')
        if len(replies)!=len(task['rounds']):gaps.append('reply_unverified')
        if len(references)!=len(task['rounds']):gaps.append('reference_missing')
        if task['uncertain']:gaps.append('uncertain_link')
        if task['kind']=='imported':
            gaps.append('reconstructed')
            flags.append('reconstructed')
        if task['interleaved']:gaps.append('interleaved')
        if not checked:gaps.append('check_missing')
        if unclear:gaps.append('check_uncertain')
        if checked and changed>checked:gaps.append('changed_after_check')
        if changed:flags.append('source')
        if len(groups['tasks'])>1 or groups['hidden']:flags.append('other_tasks')
        if groups['unassigned']:flags.append('unassigned')
        rows.append(dict(id=task['id'],feedback=dict(nonzero=nonzero,zero=zero,unclear=unclear,rechecks=rechecks),
            evidence=dict(requests=list(requests),replies=list(replies),references=list(references),
                          last_exit=last_exit,gaps=gaps),
            privacy=dict(status='manual_review_required',reviewed=False,flags=flags)))
    return dict(format=FORMAT,tasks=rows,unassigned_steps=len(groups['unassigned']),hidden_steps=len(groups['hidden']))

def schema():
    def obj(**fields):
        return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    def array(item):return dict(type='array',items=item)
    number=dict(type='integer',minimum=1)
    count=dict(type='integer',minimum=0)
    turns=array(dict(type='string',pattern='^[0-9a-f]{10}$'))
    event=obj(failed=number,changed=number,passed=number)
    task=obj(id=dict(type='string',pattern='^(label|session|round|imported)-[a-zA-Z0-9_-]{1,24}$'),
             feedback=obj(nonzero=array(number),zero=array(number),unclear=array(number),rechecks=array(event)),
             evidence=obj(requests=turns,replies=turns,references=turns,last_exit=dict(type=['integer','null']),
                          gaps=array(dict(enum=list(GAPS)))),
             privacy=obj(status=dict(const='manual_review_required'),reviewed=dict(const=False),
                         flags=array(dict(enum=list(FLAGS)))))
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const=FORMAT),tasks=array(task),unassigned_steps=count,hidden_steps=count)}

def export(path,data):
    for name,doc in [('quality.json',data),('quality.schema.json',schema())]:
        (path/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main(r,argv):
    parser=argparse.ArgumentParser(prog='quality',allow_abbrev=False)
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args(argv)
    with r.lock('capture.lock'):events=r.extension('report').history(r)
    data=r.extension('versions').analyze(events,r.extension('adapters').CLIENTS)
    groups=r.extension('tasks').analyze(events,data['collaboration'])
    result=assess(events,data,groups)
    if args.json:return print(json.dumps(result,ensure_ascii=False))
    for task in result['tasks']:
        print(task['id'],'rechecks',len(task['feedback']['rechecks']),'gaps',','.join(task['evidence']['gaps']) or '-',
              'privacy',task['privacy']['status'])
    print('Unassigned',result['unassigned_steps'])
