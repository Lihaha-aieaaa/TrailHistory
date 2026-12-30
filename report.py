"""Offline project history and optional per-step patches for local review."""
import collections,functools,json,re,time,os,subprocess,sys,tempfile,platform
from pathlib import Path

def raw_changes(raw):
    """Git --raw --no-renames -z. Never split a path on whitespace or newlines."""
    parts=iter(raw.lstrip('\0\n').split('\0'))
    for meta in parts:
        if not meta:continue
        old,new,before,after,kind=meta[1:].split()
        name=next(parts,None)
        if not meta.startswith(':') or not name:
            raise ValueError('Unexpected archive delta')
        if kind in ('A','M','D'):yield name,kind,(old,before),(new,after)

def matches(changes):
    """Count exact transfers once. Only unique pairs are useful as UI hints."""
    added=collections.defaultdict(list)
    deleted=collections.defaultdict(list)
    for name,kind,before,after in changes:
        if kind=='A':added[after].append(name)
        elif kind=='D':deleted[before].append(name)
    count=0
    pairs={}
    for blob,names in deleted.items():
        targets=added.get(blob,())
        count+=min(len(names),len(targets))
        if len(names)==len(targets)==1:pairs[names[0]]=targets[0]
    return count,pairs

def suggestion_turns(r,links,*,isolated=None,steps=None,complete=False):
    """Require a lone empty prompt and no related turns, including metadata-only receipts.

    Timeline callers pass the result of their existing Git walk. Link-only
    views already have the complete project index and need only Git headers.
    Never read a command, prompt body or client log for this classification.
    """
    if isolated is None:
        candidate=r.extension('adapters').suggestion_candidate
        isolated={key for key,link in links.items() if candidate(link)}
        if not isolated:return set()
        if steps is None:
            try:steps=r.extension('segments').history(r,for_removal=False)
            except (ValueError,RuntimeError,OSError,subprocess.TimeoutExpired):return set()
        base,rows=steps
        previous=base.tree if base else None
        hits=set()
        for row in rows:
            if row.turn in isolated:
                if row.turn in hits or row.source!='codex' or row.action!='prompt' or row.tree!=previous:
                    isolated.discard(row.turn)
                hits.add(row.turn)
            previous=row.tree
        isolated.intersection_update(hits)
    if isolated and not complete:
        # A stop, withheld prompt or child may have no Git commit. Read
        # only the additional link records, using the same project cache.
        for path in (r.HOME/'links').glob('*.json'):
            if path.stem not in links:r.relationship(path.stem,cache=links)
    if not isolated:return set()
    sessions=collections.Counter()
    related=set()
    possible=set()
    for link in links.values():
        sessions[link.get('session')]+=1
        related.add(link.get('parent'))
        possible.add(link.get('candidate_parent_session'))
        isolated.discard(link.get('parent_round'))
        isolated.discard(link.get('candidate_parent_round'))
    for call in r.cached(r.HOME/'calls.json',{}).values():
        if not isinstance(call,dict):continue
        for side in ('parent','child'):
            if isinstance(call.get(side),str):isolated.discard(call[side])
    return {key for key in isolated if (sid:=links[key]['session']) not in related and sessions[sid]==1
            and r.fingerprint(sid) not in possible}

def is_suggestion(r,link):
    """Recheck a direct lookup or old form before treating a turn as a user request."""
    if not r.extension('adapters').suggestion_candidate(link):return False
    return bool(suggestion_turns(r,{link['round']:link}))

def history(r,*,local=False,timeline=False,links=None,baseline=None):
    signals=r.extension('events')
    originals=r.extension('originals')
    partial=r.extension('capture').partial
    partial_commits=set()
    legacy={}
    corrections=r.cached(r.HOME/'verified-results.json',{})
    # Scope policy is fixed during a single projection. Repeated edits to the
    # same path need one policy check, never a cache across projects or views.
    allowed=functools.lru_cache(maxsize=4096)(r.allowed) if timeline else None
    rows=r.git('log','--reverse','--format=%x1e%H %P%x09%T%x09%at%x09%s%x1d',
               '--raw','--no-abbrev','-z','--no-renames','main').split('\x1e')
    events=[]
    candidates={}
    catalog=r.extension('adapters')
    if links is None:links={}
    for row in rows:
        if not row:continue
        header,_,changes=row.partition('\x1d')
        ids,tree,ts,subject=header.split('\t',3)
        sha,*parent=ids.split()
        # Even a baseline omitted from the step list can be the first patch's parent.
        capture='partial' if partial(subject) else 'complete'
        if capture=='partial':partial_commits.add(sha)
        match=signals.TITLE.match(subject)
        if not match:continue
        if match[1]=='baseline' and not timeline:
            if baseline is not None:baseline.update(commit=sha,capture=capture)
            continue
        source,turn,action=match.groups()
        details=subject[match.end():]
        blobs={};files=[]
        # With -z and renames off, every change is one status and one literal
        # path. Never split a filename on Unicode line boundaries or Git quotes.
        delta=[]
        for name,change,before,after in raw_changes(changes):
            if timeline:
                if not allowed(name) or {before[0],after[0]}-{'000000','100644','100755'}:continue
                blobs[name]=after
            if parent:
                files.append(change+'\t'+name)
                if change!='M':delta.append((name,change,before,after))
        link=r.relationship(turn,cache=links)
        if (source=='codex' and action=='prompt' and len(parent)==1 and not changes.strip('\0\n')
                and catalog.suggestion_candidate(link)):
            candidates[turn]=len(events)
        label=link.get('group','')
        metadata=dict(commit=sha,parent=parent[0] if parent else None,tree=tree,capture=capture,
                parent_capture=('partial' if parent[0] in partial_commits else 'complete') if parent else None,
                utc=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(int(ts))),
                source=source,trigger=source,timestamp=int(ts),round=turn,session=r.fingerprint(link['session']) if link.get('session') else None,
                mode=link.get('mode','unknown'),parent_session=r.fingerprint(link['parent']) if link.get('parent') else None,
                call_id=link.get('call_id'),confidence=link.get('confidence'),candidate_parent_round=link.get('candidate_parent_round'),
                candidate_parent_session=link.get('candidate_parent_session'),task=label,trace=link.get('trace'),edge=link.get('edge'),depth=link.get('depth',0),
                parent_agent=link.get('parent_agent') or None,parent_round=link.get('parent_round') or None,action=action,files=files)
        if local and isinstance(reason:=link.get('prompt_reason'),str) and reason in r.extension('prompt_policy').REASONS:
            metadata['prompt_reason']=reason
        if timeline:metadata['blobs']=blobs
        if delta and action!='boundary':
            transferred,pairs=matches(delta)
            # Duplicate content can reduce the removal count, never identify a path.
            removed=sum(change=='D' for _,change,_,_ in delta)-transferred
            if removed>=6:metadata['bulk_removed']=removed
            if pairs:
                metadata['moved_count']=len(pairs)
                if timeline:metadata['moves']=pairs
        if local and timeline and link.get('agent')==source:
            if link.get('edge')=='call' and link.get('client_mode') in ('cli','desktop/IDE','kimi-cli','kimi-app'):
                metadata['client_mode']=link['client_mode']
            if value:=catalog.turn_model(link):metadata['reported_model']=value
            if value:=catalog.step_model(link,sha):metadata['step_model']=value
        if local and timeline and source=='deepseek' and link.get('agent')==source:
            profile=r.extension('adapters').harness_profile(source,link.get('local_launcher'))
            if profile:metadata['local_launcher']=profile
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
    if candidates:
        # One link can cover several steps. Only an isolated, empty prompt
        # qualifies. Do not mutate the links used for capture or renumber Git.
        counts=collections.Counter(e['round'] for e in events)
        for turn in suggestion_turns(r,links,isolated={key for key in candidates if counts[key]==1}):
            e=events[candidates[turn]]
            for field in ('reported_model','step_model','prompt_reason'):e.pop(field,None)
            e.update(source='background',trigger='background',action='suggestion',round='local',
                     trace=None,session=None,edge=None,confidence=None)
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
              capture=obj['capture'],base_capture=obj['base_capture'],partial_steps=obj['partial_steps'],
              baseline_locks=lockfiles('baseline'),final_locks=lockfiles('final'),
              omitted=['Untracked assets, private settings, installed dependencies and external services'],
              notice='Export host only. Runtime and test reproducibility are unverified.')
    if obj['capture']=='partial':info['omitted'].append(replay.PARTIAL_WARNING)
    (path/'environment.json').write_text(json.dumps(info,indent=2)+'\n')
    (path/'replay.py').write_bytes(Path(__file__).with_name('replay.py').read_bytes())
    license_file=Path(__file__).with_name('LICENSE')
    if license_file.exists():(path/'LICENSE-TrailHistory').write_bytes(license_file.read_bytes())
    obj.update(source_replay=True,notice='Contains the archived baseline and patches. No full conversations or runtime environment.')

def export_parent(r,out):
    """Do not feed exported source and reports into a monitored working tree."""
    out=r.extension('replay').unlinked(out)
    registered=r.read(r.BASE/'projects.json',{})
    roots=[r.ROOT,*(Path(v['root']) for v in registered.values())]
    if r.BASE!=r.HOME:
        primary=r.read(r.BASE/'settings.json',{}).get('root')
        if primary:roots.append(Path(primary))
    inside=r.extension('file_guard').inside
    if any(inside(out,root) for root in roots):
        raise ValueError('Choose an export folder outside registered projects')
    # The current quota excludes sibling stores and installer rollback copies.
    # Neither is an external destination, even on case-insensitive volumes.
    managed=inside(out,r.HOME)
    if (inside(out,r.BASE) and not managed) or any(inside(out,r.HOME/d) for d in ('projects','rollback')):
        raise ValueError('Choose an export folder outside other project stores and rollback copies')
    return out,managed

def selection(r,events,group=None,task_id=None):
    """Use one projection for both a preview and the actual export. No patch reads."""
    tasks=r.extension('tasks')
    chosen=tasks.select(tasks.from_events(r,events),group,task_id)
    start=min(chosen)
    rows=[]
    foreign=set()
    for n in range(start,max(chosen)+1):
        e=events[n-1]
        names={p.partition('\t')[2] for p in e['files']}
        if n in chosen or (e['source']=='background' and e['action']=='suggestion' and not e['files']):
            # A later diff can disclose another task's text, even as unchanged context.
            rows.append(dict(e,patch_omitted='interleaved_file') if names & foreign else e)
        else:
            foreign.update(names)
            rows.append(dict(commit=e['commit'],tree=e['tree'],parent=e['parent'],utc=e['utc'],capture=e['capture'],
                        source='other',trigger='other',action='gap',round='local',session=None,parent_session=None,
                        task='',mode='unknown',files=[],unconfirmed=True,attribution='unknown'))
    return start,rows

def preview(r,group=None,task_id=None):
    with r.lock('capture.lock'):events=history(r)
    if not events:raise ValueError('no events yet')
    start,rows=selection(r,events,group,task_id) if group or task_id else (1,events)
    def positions(key):return [n for n,e in enumerate(rows,start) if e.get(key)]
    hidden=positions('unconfirmed')
    omitted=positions('patch_omitted')
    retained=not rows[0]['parent'] and start==1 and (r.HOME/'history.git/shallow').is_file()
    coverage=r.extension('replay').coverage(rows,first=start,retained_start=retained)
    return dict(steps=[n for n,e in enumerate(rows,start) if not e.get('unconfirmed')],
                hidden=hidden,omitted=omitted,standalone_possible=not (hidden or omitted) and
                bool(rows[0]['parent'] or retained),**coverage)

def build(r,group,out,auto=False,standalone=False,task_id=None,*,running_build=None):
    if group and not re.fullmatch('[a-zA-Z0-9_-]{1,24}',group):raise ValueError('invalid task')
    managed=auto
    if not auto:out,managed=export_parent(r,out)
    # Pin retained objects against compaction/cleanup, but never block new
    # snapshots while rendering HTML or running the privacy scanner.
    with r.lock('push.lock'):
        if managed:r.extension('storage').guard(r)
        with r.lock('capture.lock'):
            actions=r.extension('actions')
            initial={}
            links={}
            events=history(r,local=auto,baseline=initial,links=links)
            evidence=actions.evidence(r)
            revision=r.cached(r.HOME/'graph.json',{}).get('revision',0)
            if auto:head=r.reconcile()['head']
        tasks=r.extension('tasks')
        first=1
        if group or task_id is not None:
            first,events=selection(r,events,group,task_id)
            if standalone and any(e.get('unconfirmed') for e in events):
                raise ValueError('A retained baseline and contiguous range are required. No partial package was written.')
            group=task_id or group
        versions=r.extension('versions')
        data=versions.analyze(events,r.extension('adapters').CLIENTS,evidence)
        task_data=tasks.analyze(events,data['collaboration'])
        quality=r.extension('quality')
        assessment=quality.assess(events,data,task_data)
        info=dict(build=running_build if auto and running_build else r.build_id(),analysis=data['summary'],
                  history_trimmed=(r.HOME/'trimmed.json').is_file())
        replay=r.extension('replay')
        if auto:
            # Local hints are intentionally absent from the evidence model and all exports.
            try:r.extension('associations').decorate(r,events)
            except (OSError,ValueError,TypeError,RecursionError) as exc:r.notice('association',exc)
            with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
                path=Path(tmp)
                obj=dict(trailhistory_version=r.VERSION,steps=events,base=events[0]['parent'] if events else initial.get('commit'),head=head,
                         complete_range=not (r.HOME/'history.git/shallow').exists() and not any(e.get('unconfirmed') for e in events))
                obj.update(info)
                if group:obj['first_archive_step']=first
                obj.update(replay.coverage(events,initial=initial.get('capture')))
                r.extension('timeline').document(path,obj,None,True,data,r.extension('languages'),task_data,assessment,r.extension('artwork').mark())
                r.scan(path)
                # Never resurrect a forgotten association or overwrite a newer
                # timeline. The watcher will retry from the current snapshot.
                with r.lock('capture.lock'):
                    if (r.reconcile()['head']!=head or
                            r.cached(r.HOME/'graph.json',{}).get('revision',0)!=revision):return None
                    os.replace(path/'index.html',r.HOME/'latest.html')
                    if running_build:r.extension('model_notes').publish_hints(r,events,links)
                return head
        out.mkdir(mode=0o700,parents=True,exist_ok=True)
        prefix=('task-'+task_id if task_id else 'group-'+group if group else 'project')
        dest=out/(prefix+'-'+events[-1]['commit'][:10]+('-v10-'+info['build']+'-'+str(revision)+('-source' if standalone else '')))
        def finish(result):
            if result['capture']=='partial':print(replay.PARTIAL_WARNING,file=sys.stderr)
            print(dest/'index.html')
            return dest
        if dest.exists() or replay.is_link(dest):
            if standalone:return finish(replay.receipt(dest,executable=r.GIT,reuse=True))
            replay.checked_files(dest,reuse=True,standalone=False)
            return finish(replay.coverage(events))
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
            if group:obj['first_archive_step']=first
            obj.update(info)
            if standalone and not obj['base'] and (r.HOME/'history.git/shallow').is_file():
                # The first retained event has no local parent. Its own snapshot
                # is the earliest replayable state, not an inferred patch.
                start=events[0]['commit']
                roots=(r.HOME/'history.git/shallow').read_text(encoding='ascii').splitlines()
                if roots==[start] and not any(e.get('unconfirmed') for e in events):
                    obj.update(format=5,base=start,retained_start=True,complete_range=True)
            obj.update(replay.coverage(events,retained_start=obj.get('retained_start',False)))
            versions.export(path,data)
            tasks.export(path,task_data)
            quality.export(path,assessment)
            if standalone:baseline(r,path,obj)
            if obj['capture']=='partial':obj['notice']+=' '+replay.PARTIAL_WARNING
            (path/'timeline.json').write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            r.extension('timeline').document(path,obj,group,False,data,r.extension('languages'),task_data,assessment,r.extension('artwork').mark())
            checks={f.name:replay.digest(f) for f in path.iterdir()}
            (path/'SHA256.json').write_text(json.dumps(checks,sort_keys=True,indent=2)+'\n')
            if standalone:replay.verify(path,executable=r.GIT)
            r.scan(path)
            path.rename(dest)
        return finish(obj)
