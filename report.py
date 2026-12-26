"""Offline project history and optional per-step patches for local review."""
import json,re,time,os,subprocess,tempfile,platform
from pathlib import Path

def history(r,*,local=False,timeline=False):
    signals=r.extension('events')
    originals=r.extension('originals')
    legacy={}
    corrections=r.read(r.HOME/'verified-results.json',{})
    # The desktop view needs the initial tree and exact per-file identity, in the same log pass.
    names=('--raw','--no-abbrev') if timeline else ('--name-status',)
    rows=r.git('-c','core.quotepath=false','log','--reverse','--format=%x1e%H %P%x09%T%x09%at%x09%s%x1d',*names,'--no-renames','main').split('\x1e')
    events=[];links={}
    for row in rows:
        if not row.strip():continue
        header,_,changes=row.strip().partition('\x1d')
        files=changes.splitlines()
        ids,tree,ts,subject=header.split('\t',3)
        sha,*parent=ids.split()
        match=signals.TITLE.match(subject)
        if not match:continue
        if match[1]=="baseline" and not timeline:continue
        source,turn,action=match.groups()
        details=subject[match.end():]
        blobs={}
        if timeline:
            selected=[]
            for line in files:
                meta,sep,name=line.partition('\t')
                if not sep or not meta.startswith(':') or not r.allowed(name):continue
                old,new,before,after,change=meta[1:].split()
                if change not in ('A','M','D') or {old,new}-{'000000','100644','100755'}:continue
                blobs[name]=(new,after)
                selected.append(change+'\t'+name)
            files=selected
        link=r.relationship(turn,cache=links)
        label=link.get('group','')
        metadata=dict(commit=sha,parent=parent[0] if parent else None,tree=tree,
                utc=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(int(ts))),
                source=source,trigger=source,timestamp=int(ts),round=turn,session=r.fingerprint(link['session']) if link.get('session') else None,
                mode=link.get('mode','unknown'),parent_session=r.fingerprint(link['parent']) if link.get('parent') else None,
                call_id=link.get('call_id'),confidence=link.get('confidence'),candidate_parent_round=link.get('candidate_parent_round'),
                candidate_parent_session=link.get('candidate_parent_session'),task=label,trace=link.get('trace'),edge=link.get('edge'),depth=link.get('depth',0),
                parent_agent=link.get('parent_agent') or None,parent_round=link.get('parent_round') or None,action=action,files=[f for f in files if re.match(r"^[AMD]\t",f)] if parent else [])
        if timeline:metadata['blobs']=blobs
        if local and timeline and link.get('agent')==source and link.get('reported_model'):
            value=link['reported_model']
            if value=='multiple' or r.extension('adapters').model(value):metadata['reported_model']=value
        if local and source=='codex' and link.get('agent')=='codex':
            if link.get('mode') in ('cli','subagent'):metadata['local_role']=link['mode']
            if link.get('mode')=='cli' and link.get('local_launcher')=='antigravity':
                metadata['local_launcher']='antigravity'
        if link.get('reply_observed') is True:metadata['reply_observed']=True
        if originals.indexed(link):metadata['original_indexed']=True
        if link.get('retrospective'):metadata['retrospective']=True
        if action=='test':
            detail=details.split(' | ')[0].strip()
            if 'exit=' not in detail:legacy[sha]=metadata
            else:result_fields(r,signals,metadata,detail,corrections.get(sha))
        metadata['attribution']='unknown' if metadata['files'] else 'not_applicable'
        events.append(metadata)
    if legacy:
        # Only old test commits which lack a status in their subject need a body.
        # Use stdin to keep long histories below the Windows command-line limit.
        bodies=r.git('log','--no-walk','--format=%H%x00%b%x00','--stdin',
                     stdin=('\n'.join(legacy)+'\n').encode()).split('\0')
        by_sha={sha.strip():body for sha,body in zip(bodies[::2],bodies[1::2])}
        for sha,event in legacy.items():
            lines=[line for line in by_sha.get(sha,'').splitlines() if signals.EXIT.search(line) and '\t' not in line]
            result_fields(r,signals,event,lines[0] if len(lines)==1 else '',corrections.get(sha))
    return events

def result_fields(r,signals,event,detail,correction):
    result=signals.safe_result(detail,lambda name:r.allowed(name) and not r.BLOCK.search(name))
    if correction=='sandbox_unavailable':
        event['recorded_result']=result
        result=result.split(' exit=')[0]+' · 沙箱启动或授权受阻，未执行测试'
        event['verification']='sandbox_unavailable'
    elif 'tool_error=1' in result:
        event['verification']='tool_error'
        result+=' · 工具错误，未确认测试执行'
    event['result']=result

def diff(r,*args):
    return subprocess.check_output([r.GIT,'--git-dir='+str(r.HOME/'history.git'),'-c','core.hooksPath='+os.devnull,'-c','core.autocrlf=false',
            'diff','--no-ext-diff','--no-textconv','--binary','--full-index','--no-renames',*args],
            env=r.host.environment()|{'HOME':str(r.HOME),'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1','GIT_ATTR_NOSYSTEM':'1'},
            timeout=90)

def baseline(r,path,obj):
    if not obj['complete_range']:
        raise ValueError('A retained baseline and contiguous range are required. No partial package was written.')
    base=obj['base']
    obj['base_tree']=r.git('rev-parse',base+'^{tree}')
    empty=r.git('hash-object','-t','tree','--stdin',stdin=b'')
    (path/'base.patch').write_bytes(diff(r,empty,base,'--'))
    replay=r.extension('replay')
    git=replay.command(r.GIT,r.HOME/'history.git')
    source,_=replay.trees(git,dict(baseline=obj['base_tree'],final=obj['steps'][-1]['tree']))
    def lockfiles(label):
        return [p for p in source[label]['files'] if p.rsplit('/',1)[-1] in replay.LOCKS]
    info=dict(export_host=dict(system=platform.system(),system_version=platform.release(),arch=platform.machine(),
              python=platform.python_version(),git=r.execute([r.GIT,'--version'])),
              format=replay.INVENTORY,source=source,runtime_verified=False,
              baseline_locks=lockfiles('baseline'),final_locks=lockfiles('final'),
              omitted=['Untracked assets, private settings, installed dependencies and external services'],
              notice='Export host only. Runtime and test reproducibility are unverified.')
    (path/'environment.json').write_text(json.dumps(info,indent=2)+'\n')
    (path/'replay.py').write_bytes(Path(__file__).with_name('replay.py').read_bytes())
    license_file=Path(__file__).with_name('LICENSE')
    if license_file.exists():(path/'LICENSE-TrailHistory').write_bytes(license_file.read_bytes())
    obj.update(source_replay=True,notice='Contains tracked baseline sources and patches. No full conversations or runtime environment.')

def export_parent(r,out):
    """Do not feed exported source and reports into a monitored working tree."""
    out=r.extension('replay').unlinked(out)
    registered=r.read(r.BASE/'projects.json',{})
    roots=[r.ROOT,*(Path(v['root']) for v in registered.values())]
    if r.BASE!=r.HOME:
        primary=r.read(r.BASE/'settings.json',{}).get('root')
        if primary:roots.append(Path(primary))
    if any(out.is_relative_to(root) for root in roots):
        raise ValueError('Choose an export folder outside registered projects')
    return out

def build(r,group,out,auto=False,standalone=False,task_id=None,*,running_build=None):
    if group and not re.fullmatch('[a-zA-Z0-9_-]{1,24}',group):raise ValueError('invalid task')
    if not auto:out=export_parent(r,out)
    # Pin the bare object store against compaction for exports. Capture only
    # needs to be locked while reading the index of commits.
    with r.lock('capture.lock' if auto else 'push.lock'):
        r.extension('storage').guard(r)
        def collect():
            actions=r.extension('actions')
            return history(r,local=auto),actions.project(actions.load(r)),r.read(r.HOME/'graph.json',{}).get('revision',0)
        if auto:events,evidence,revision=collect()
        else:
            with r.lock('capture.lock'):events,evidence,revision=collect()
        tasks=r.extension('tasks')
        if group or task_id is not None:
            selected=tasks.select(tasks.from_events(r,events),group,task_id)
            start=min(selected)
            events=events[start-1:max(selected)]
            group=task_id or group
            # A later diff can disclose lines written by another task as patch context.
            foreign=set()
            for i,e in enumerate(events):
                names={p.partition('\t')[2] for p in e['files']}
                if i+start in selected:
                    if names & foreign:e['patch_omitted']='interleaved_file'
                    continue
                foreign.update(names)
                # Keep the gap explicit but never export the concurrent task's
                # identities, paths, test information or patch.
                events[i]=dict(commit=e['commit'],tree=e['tree'],parent=e['parent'],utc=e['utc'],
                    source='other',trigger='other',action='gap',round='local',session=None,parent_session=None,
                    task='',mode='unknown',files=[],unconfirmed=True,attribution='unknown')
        if not events and not auto:raise ValueError('no events yet')
        versions=r.extension('versions')
        data=versions.analyze(events,r.extension('adapters').CLIENTS,evidence)
        task_data=tasks.analyze(events,data['collaboration'])
        quality=r.extension('quality')
        assessment=quality.assess(events,data,task_data)
        info=dict(build=running_build if auto and running_build else r.build_id(),analysis=data['summary'],
                  history_trimmed=(r.HOME/'trimmed.json').is_file())
        if auto:
            # Local hints are intentionally absent from the evidence model and all exports.
            try:r.extension('associations').decorate(r,events)
            except (OSError,ValueError,TypeError) as exc:r.notice('association',exc)
            with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
                path=Path(tmp)
                obj=dict(trailhistory_version=r.VERSION,steps=events,base=events[0]['parent'] if events else None,head=r.head(),
                         complete_range=not (r.HOME/'history.git/shallow').exists())
                obj.update(info)
                r.extension('timeline').document(path,obj,None,True,data,r.extension('languages'),task_data,assessment,r.extension('artwork').mark())
                r.scan(path)
                os.replace(path/'index.html',r.HOME/'latest.html')
                return obj['head']
        out.mkdir(mode=0o700,parents=True,exist_ok=True)
        prefix=('task-'+task_id if task_id else 'group-'+group if group else 'project')
        dest=out/(prefix+'-'+events[-1]['commit'][:10]+('-v10-'+info['build']+'-'+str(revision)+('-source' if standalone else '')))
        replay=r.extension('replay')
        if dest.exists() or replay.is_link(dest):
            if standalone:replay.receipt(dest,executable=r.GIT,reuse=True)
            else:replay.checked_files(dest,reuse=True,standalone=False)
            print(dest/'index.html')
            return dest
        with tempfile.TemporaryDirectory(dir=out) as temp:
            path=Path(temp)/'review';path.mkdir()
            for n,e in enumerate(events,1):
                if not e['parent']:continue
                args=[e['parent'],e['commit'],'--']
                if not e['files'] or e.get('unconfirmed') or e.get('patch_omitted'):continue
                # Preserve bytes and trailing whitespace for replay.
                patch_bytes=diff(r,*args)
                name=f'{n:03d}-{e["commit"][:9]}.patch'
                (path/name).write_bytes(patch_bytes)
                e['patch']=name
            obj=dict(trailhistory_version=r.VERSION,base=events[0]['parent'],head=events[-1]['commit'],steps=events,
                     complete_range=bool(events[0]['parent']) and not any(e.get('unconfirmed') for e in events),
                     notice='Project step index only. Original agent traces and source baseline are not included.')
            obj.update(format=4,source_replay=False,environment_verified=False)
            obj.update(info)
            if standalone and not obj['base'] and (r.HOME/'history.git/shallow').is_file():
                # The first retained event has no local parent. Its own snapshot
                # is the earliest replayable state, not an inferred patch.
                start=events[0]['commit']
                roots=(r.HOME/'history.git/shallow').read_text(encoding='ascii').splitlines()
                if roots==[start] and not any(e.get('unconfirmed') for e in events):
                    obj.update(format=5,base=start,retained_start=True,complete_range=True)
            versions.export(path,data)
            tasks.export(path,task_data)
            quality.export(path,assessment)
            if standalone:baseline(r,path,obj)
            (path/'timeline.json').write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            r.extension('timeline').document(path,obj,group,False,data,r.extension('languages'),task_data,assessment,r.extension('artwork').mark())
            checks={f.name:replay.digest(f) for f in path.iterdir()}
            (path/'SHA256.json').write_text(json.dumps(checks,sort_keys=True,indent=2)+'\n')
            if standalone:replay.verify(path,executable=r.GIT)
            r.scan(path)
            path.rename(dest)
        print(dest/'index.html')
        return dest

def forest(rows,trace):
    """Preserve sibling order and group children even if events interleave."""
    selected={e['round']:e for e in rows if e.get('trace')==trace}
    children={}
    for key,e in selected.items():
        p=e.get('parent_round')
        children.setdefault(p if p in selected else None,[]).append(key)
    stack=list(reversed(children.get(None,[])))
    seen=set()
    while stack:
        key=stack.pop()
        if key in seen:continue
        seen.add(key)
        e=selected[key]
        label={'call':'跨模型调用 '+(e.get('call_id') or ''),'native':'原生子代理','declared':'指定接力',
               'root':'主会话','unresolved':'上游未确认'}.get(e.get('edge'),'未确认')
        if e.get('confidence')=='inferred':
            hint='轮次 '+e['candidate_parent_round'] if e.get('candidate_parent_round') else '会话 '+(e.get('candidate_parent_session') or '?')
            label+=' · 候选上游'+hint+'（未合并）'
        yield e,label
        stack.extend(reversed(children.get(key,[])))
