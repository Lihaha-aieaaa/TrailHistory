"""Explicit, local-only collaboration export. Cached checks are never authority."""
import argparse,collections,json,subprocess,sys,time
from pathlib import Path

README="""TrailHistory collaboration / 1

Open manifest.json with schemas/collaboration.json. Resolve each trace_id at
https://commontraces.org/item/<trace_id>. A public session can cover several nodes.
N, V and T numbers are local to this export. They are not original identifiers.
Edges require retained evidence. Candidates are unconfirmed. A passed check
does not mean that a task succeeded. User judgments are separate from checks.
This file can reveal relationships. Review before sharing. Regenerate before
use to exclude removed or changed traces. No conversation bodies are included.
"""

def _verified(r,links,records):
    """Expand only to closed rounds with the same explicit original reference."""
    index=collections.defaultdict(list)
    for key,link in links.items():
        if link:index[link.get('agent'),link.get('session')].append((key,link))
    by_session=collections.defaultdict(set)
    by_id=collections.defaultdict(set)
    for trace,snap in records:
        ref=snap['link']
        key=ref['agent'],ref['session']
        by_session[key].add(trace)
        by_id[trace].add(key)
    result={}
    for trace,snap in records:
        ref=snap['link']
        identity=ref['agent'],ref['session']
        if len(by_session[identity])!=1 or len(by_id[trace])!=1:continue
        session=index[identity]
        if (ref['round'],ref) not in session:continue
        if any(v.get('share_blocked') or v.get('prompt_reason') in ('disabled','opt_out') for _,v in session):
            continue
        for key,row in session:
            if row==ref and key==ref['round']:
                result[key]=trace
                continue
            if (not row.get('closed') or row.get('background_task') or row.get('retrospective')
                    or not 0<row.get('time',0)<=ref.get('time',0)):continue
            if ref['agent']=='codex':
                if not ref.get('rollout') or row.get('rollout')!=ref['rollout']:continue
            elif not ref.get('original') or row.get('original')!=ref['original']:continue
            if r.extension('trace_sources').available(r,row):result[key]=trace
    return result

def _destination(r,path):
    out=r.extension('replay').destination(Path(path).expanduser())
    _,managed=r.extension('report').export_parent(r,out)
    if managed:raise ValueError('Choose a folder outside the archive')
    return out

def _save(r,out,graph,bundle):
    if not graph['nodes']:raise ValueError('No verified nodes')
    destination=_destination(r,out)
    guard=r.extension('file_guard')
    def encode(obj):return (json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode()
    if bundle:
        # Exclusive creation. A partial directory never has a finished manifest.
        destination.mkdir(mode=0o700)
        schemas=destination/'schemas'
        guard.direct(destination,directory=True)
        schemas.mkdir(mode=0o700)
        guard.new_file(schemas/'collaboration.json',encode(r.extension('collaboration_graph').schema()))
        guard.new_file(destination/'README.md',README.encode())
        destination=destination/'manifest.json'
    guard.new_file(destination,encode(graph))

def _noop(*args):pass

def collect(r,*,refresh=False,out=None,bundle=False,progress=_noop,cancel=lambda:False):
    """Check each item once. Defer all writes until the current policy is rechecked."""
    if out is not None:out=_destination(r,out)
    pub=r.extension('publication')
    public=r.extension('public_trace')
    entries=pub.read(r)
    selected={k:v for k,v in entries.items() if v['remote_id'] and (v['linked'] or refresh)}
    results=collections.Counter()
    snapshots={}
    updated=entries.copy()
    links={}
    if selected:
        if cancel():raise InterruptedError()
        initial=pub.revision(r)
        blocked=pub.history_blocks(r,links)
    for index,(name,row) in enumerate(selected.items()):
        if cancel():raise InterruptedError()
        progress(index,len(selected))
        status='unavailable'
        try:
            folder=pub.select(r,name[:10],name)
            snap=pub.local(r,folder,row,blocked=blocked)
            status=public.verify(row['remote_id'],snap['harness'],snap['expected'])
            if status=='verified':snapshots[name]=snap
        except (ValueError,KeyError,TypeError,RuntimeError,OSError,subprocess.TimeoutExpired):
            status='unavailable'
        results[status]+=1
        updated[name]=dict(row,status=status,time=int(time.time()),linked=row['linked'] or status=='verified')
    progress(len(selected),len(selected))
    if cancel():raise InterruptedError()
    events=[]
    graph=r.extension('collaboration_graph')
    if snapshots:
        pub.check_rules(r,snapshots.values())
        pub.require(initial==pub.revision(r))
        events=r.extension('report').history(r,local=True,links=links)
    verified=_verified(r,links,[(entries[n]['remote_id'],s) for n,s in snapshots.items()])
    data=graph.build(r,events,links,verified) if verified else dict(format=graph.FORMAT,nodes=[],edges=[],candidates=[],tasks=[],checks=[])
    if selected:
        with r.host.locked(r.BASE/'projects.lock',timeout=5),r.lock('readers.lock'),r.lock('push.lock'),r.lock('capture.lock'):
            pub.require(pub.read(r)==entries and (not snapshots or initial==pub.revision(r)))
            for name,snap in snapshots.items():
                pub.confirm(r,r.HOME/'share'/name,snap)
            if cancel():raise InterruptedError()
            pub.write(r,updated)
            if out is not None:_save(r,out,data,bundle)
    elif out is not None:raise ValueError('No linked public traces')
    return data,dict(results)

def main(r,argv):
    p=argparse.ArgumentParser(prog='collaboration',allow_abbrev=False)
    modes=p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--status',action='store_true',help='本地上次核对状态，不联网')
    modes.add_argument('--schema',action='store_true')
    modes.add_argument('--refresh',action='store_true',help='包括已有草稿编号，匿名查询公开状态，不发布')
    modes.add_argument('--preview',action='store_true',help='在线重新核对已关联编号，只预览关系')
    modes.add_argument('--export',metavar='NEW_JSON')
    modes.add_argument('--bundle',metavar='NEW_FOLDER')
    a=p.parse_args(argv)
    if a.schema:return print(json.dumps(r.extension('collaboration_graph').schema()))
    try:
        if a.status:
            rows=r.extension('publication').read(r)
            return print(json.dumps(dict(last_checks=[dict(round=k[:10],status=v['status'],time=v['time'])
                                                      for k,v in rows.items()])))
        def progress(n,total):
            if sys.stderr.isatty():print(f'\rCommonTraces  {n}/{total}',end='\n' if n==total else '',file=sys.stderr,flush=True)
        graph,results=collect(r,refresh=a.refresh,out=a.bundle or a.export,bundle=a.bundle is not None,progress=progress)
        if a.preview:return print(json.dumps(graph))
        print(json.dumps(dict(checked=results,nodes=len(graph['nodes']),edges=len(graph['edges']),
                              candidates=len(graph['candidates']))))
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,subprocess.TimeoutExpired):
        p.error('无法完成，请检查项目权限、已关联的公开副本与输出位置。请选择项目和留档之外的新路径。')
