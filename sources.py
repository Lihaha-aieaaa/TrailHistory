"""Read only new project events. No credentials, model responses or reasoning are copied."""
import json,sqlite3,time,re,hashlib,os
from contextlib import closing
from pathlib import Path

def key(v):return hashlib.sha256(str(v).encode()).hexdigest()[:16]
def kimi_index(base):return base/'session_index.jsonl'

def _kimi_cache(r,mode):
    # Each project has its own recorder module. Polling and local reads hold
    # readers.lock, so they can reuse the same two surface-specific dictionaries.
    return vars(r).setdefault('_kimi_indexes',{}).setdefault(mode,{})

def _kimi_entries(base,r,cache):
    idx=kimi_index(base)
    stat=r.host.regular_file(idx)
    stamp=(r.ROOT,base,stat.st_dev,r.stamp(stat))
    if cache.get('stamp')!=stamp:
        entries={};mixed=set()
        with r.host.open_source(idx,expected=stat) as f:
            for line in f:
                try:row=json.loads(line)
                except ValueError:continue
                if not isinstance(row,dict):continue
                sid=row.get('sessionId')
                if not isinstance(sid,str) or not re.fullmatch('[a-zA-Z0-9_-]{1,100}',sid):continue
                if not r.accepts_directory(row.get('workDir')):
                    mixed.add(sid)
                    continue
                if isinstance(row.get('sessionDir'),str):
                    entry={'workDir':row['workDir'],'sessionDir':row['sessionDir']}
                    if entries.setdefault(sid,entry)!=entry:mixed.add(sid)
        current=r.host.regular_file(idx)
        if not os.path.samestat(stat,current) or r.stamp(stat)!=r.stamp(current):
            raise ValueError('Kimi index changed during read')
        for sid in mixed:entries.pop(sid,None)
        cache.update(stamp=stamp,entries=entries)
    return cache['entries']

def kimi_binding(r,link,path):
    ref=link['original']
    mode=ref['kind']
    base=r.extension('originals').roots(r)[mode]
    if not ref.get('indexed') and not os.path.lexists(kimi_index(base)):return
    entry=_kimi_entries(base,r,_kimi_cache(r,mode)).get(link['session'])
    if entry!=dict(workDir=str(r.ROOT/ref['cwd']),sessionDir=str(path.parents[2])):
        raise ValueError('Kimi session no longer belongs to this project')

def kimi(base,r,state,emit,mode,cache,classify):
    try:entries=_kimi_entries(base,r,cache)
    except FileNotFoundError:return
    wire=r.extension('kimi_trace')
    since=state['since']
    live=set()
    for sid,row in entries.items():
        d=Path(row['sessionDir'])
        if not d.is_relative_to(base/'sessions') or d.name!=sid or d.resolve()!=d:continue
        agents=d/'agents'
        if not r.accepts_directory(row['workDir']) or r.host.linked(agents) or not agents.is_dir():continue
        for agent in sorted(agents.iterdir(),key=lambda p:p.name!='main'):
            if r.host.linked(agent) or not agent.is_dir():continue
            path=agent/'wire.jsonl'
            try:st=r.host.regular_file(path)
            except (FileNotFoundError,ValueError):continue
            live.add(key(path))
            if st.st_mtime*1000<since:continue
            aid=path.parent.name
            cursor=state.setdefault('files',{}).setdefault(key(path),{})
            if cursor.get('inode')!=st.st_ino or cursor.get('offset',0)>st.st_size:
                cursor.clear();cursor.update(inode=st.st_ino,offset=0)
            if st.st_size==cursor['offset']:continue
            session=sid if aid=='main' else 'branch-'+key(sid+aid)
            # Keep only bounded digests. A finished helper can still send
            # late calls but it no longer makes an unnumbered call ambiguous.
            ignored=dict(cursor.get('ignored_turns',()))
            def send(turn,kind,**kwargs):
                emit('kimi',session,turn,kind,mode if aid=='main' else 'subagent',sid if aid!='main' else '',
                     original=dict(kind=mode,relative=path.relative_to(base).as_posix(),identity=[st.st_dev,st.st_ino],indexed=True,
                                   since=since,cwd=Path(row['workDir']).relative_to(r.ROOT).as_posix()),**kwargs)
            models={}
            with r.host.open_source(path,expected=st) as f:
                f.seek(cursor['offset'])
                for _ in range(10000):
                    line=f.readline()
                    if not line.endswith(b'\n'):break
                    try:o=json.loads(line)
                    except ValueError:break
                    cursor['offset']=f.tell()
                    if (o.get('time') or 0)<since or o.get('agentId') not in (None,'',aid):continue
                    if o.get('type') in ('turn.prompt','turn.ended'):
                        text=wire.main_input(o) if aid=='main' else ''
                        turn=o.get('turnId')
                        if o['type']=='turn.ended':
                            if ignored and key(turn) in ignored:
                                ignored[key(turn)]=False
                            elif text is not None and o.get('agentId')==aid and 'turn' in cursor and str(turn)==str(cursor['turn']):
                                send(cursor.pop('turn'),'stop',event_ms=o.get('time'),interrupted=o.get('reason')!='completed')
                            continue
                        if text is None:
                            # An inline fragment does not open a separate turn.
                            # Keep the user turn and its pending receipts intact.
                            if 'turn' not in cursor or str(turn)!=str(cursor['turn']):
                                token=key(turn)
                                ignored.pop(token,None)
                                ignored[token]=True
                                if len(ignored)>64:del ignored[next(iter(ignored))]
                            continue
                        generated=turn in (None,'')
                        if generated:turn=o.get('promptId') or o['time']
                        if ignored:
                            ignored.pop(key(turn),None)
                            ignored=dict.fromkeys(ignored,False)
                        cursor['turn']=turn
                        send(turn,'start',prompt=text,event_ms=o.get('time'),generated=generated)
                        continue
                    if o.get('type')!='context.append_loop_event':continue
                    e=o.get('event') or {}
                    if e.get('agentId') not in (None,'',aid):continue
                    if aid=='main' and (wire.hidden(o) or wire.hidden(e)):continue
                    if e.get('type')=='step.end':
                        # Kimi sends the turn as both an integer and a string.
                        # Ignore request bodies, aliases and events for other agents.
                        turn=e.get('turnId')
                        if (o.get('agentId')==aid and turn not in (None,'')
                                and str(turn)==str(cursor.get('turn')) and 'turn' in cursor):
                            catalog=r.extension('adapters')
                            event={}
                            catalog.model_field(event,e.get('model'))
                            if value:=catalog.observation(event):
                                catalog.merge_model(models.setdefault(str(turn),{}),value)
                        continue
                    call=e.get('toolCallId')
                    if not call:continue
                    if e.get('type')=='tool.call':
                        args=e.get('args') or {}
                        if not isinstance(args,dict):continue
                        name=e.get('name','')
                        turn=e.get('turnId')
                        # Pending results are resolved by call ID below, even
                        # if the intervening input is an automatic turn.
                        if turn in (None,''):
                            if any(ignored.values()):continue
                            turn=cursor.get('turn')
                        elif ignored and key(turn) in ignored:continue
                        if turn in (None,''):continue
                        # Store only a test category and project-relative file reference while waiting.
                        command=classify(args.get('command',''))
                        if not r.scope.accepts(r,dict(cwd=row['workDir'],tool_input=args)):continue
                        patharg=relative(r,row['workDir'],args.get('path') or args.get('file_path'))
                        if command or name in ('Edit','Write','WriteFile','StrReplaceFile','Bash','Shell','ApplyPatch'):
                            cursor.setdefault('pending',{})[call]=[turn,command,patharg if name not in ('Bash','Shell') else '']
                    elif e.get('type')=='tool.result' and call in cursor.get('pending',{}):
                        pending=cursor['pending']
                        turn,command,file=pending[call]
                        if e.get('turnId') not in (None,'') and str(e['turnId'])!=str(turn):continue
                        del pending[call]
                        res=e.get('result') or {}
                        if not isinstance(res,dict):res={}
                        code=r.extension('adapters').exit_value(res)
                        send(turn,'test' if command else 'activity',command=command,code=code,
                             output=res.get('output',''),file=file,tool_error=res.get('isError'),event_ms=o.get('time'),
                             selected=r.extension('adapters').model(models.get(str(turn),{}).get('reported_model')))
            if ignored:cursor['ignored_turns']=[[token,active] for token,active in ignored.items()]
            else:cursor.pop('ignored_turns',None)
            for turn,summary in models.items():
                task=r.turn_key('kimi',session,turn)
                if summary.get('model_filtered'):r.record_model('kimi',session,task,'filtered')
                if value:=summary.get('reported_model'):r.record_model('kimi',session,task,value)
            if len(cursor.get('pending',{}))>64:cursor['pending']={}

    for k in state.get('files',{}).keys()-live:del state['files'][k]

def relative(r,cwd,name):
    if not isinstance(name,str) or not name:return ''
    try:
        path=Path(cwd)/name
        rel=path.relative_to(r.ROOT).as_posix()
        return rel if r.allowed(rel) and path.resolve()==path else ''
    except (ValueError,OSError):return ''

def database_stamp(r,path):
    """Check SQLite's related files before opening a changed client database."""
    result=[]
    for suffix in ('','-wal','-journal','-shm'):
        try:st=r.host.regular_file(path.with_name(path.name+suffix))
        except FileNotFoundError:
            if not suffix:return ()
            if suffix!='-shm':result.append(None)
        else:
            if suffix!='-shm':result.append((st.st_dev,st.st_ino,st.st_mtime_ns,st.st_size))
    return tuple(result)

def zcode(path,r,state,emit,classify):
    root=r.ROOT
    # Live WAL databases must be read via SQLite; never query API headers or model_io.
    uri=path.as_uri()+'?mode=ro'
    if not Path(str(path)+'-wal').exists() and not Path(str(path)+'-journal').exists():uri+='&immutable=1'
    with closing(sqlite3.connect(uri,uri=True,timeout=.15)) as db:
        db.execute('pragma query_only=on')
        db.execute('pragma trusted_schema=off')
        direct=db.execute("select 1 from sqlite_master where type='table' and name='message'").fetchone()
        # Older schemas have no terminal event. Continue recording, without offering an original.
        terminal=direct and {'completed_at','status'}<={row[1] for row in db.execute('pragma table_info(turn_usage)')}
        finish='u.completed_at,u.status' if terminal else 'NULL,NULL'
        info=r.host.regular_file(path) if terminal else None
        rows=db.execute('select id,directory,parent_id,task_type from session where time_updated>=? and (directory=? or substr(directory,1,?)=?)',
             (state['since'],str(root),len(str(root))+1,str(root)+os.sep)).fetchall()
        for k in state.get('seen',{}).keys()-{key(row[0]) for row in rows}:del state['seen'][k]
        for sid,cwd,parent,task in sorted(rows,key=lambda row:bool(row[2])):
            if not r.accepts_directory(cwd):continue
            mode='subagent' if task=='subagent_child' else 'app-cli'
            seen=state.setdefault('seen',{}).setdefault(key(sid),{})
            # ZCode may only insert turn_usage when a long turn ends. A live
            # tool completion must not move the cutoff for its earlier prompt.
            # Seed both streams from an existing shared cursor on upgrade.
            if 'turns' not in seen:
                seen['turns']=dict(time=seen.get('time',0),recent=seen.get('recent',{}).copy())
            turns=seen['turns']
            turn_cut=max(state['since'],turns['time']-60000)
            tool_cut=max(state['since'],seen.get('time',0)-60000)
            batch=[]
            tool_folder,tool_filter='NULL',''
            tool_join='left join turn_usage t on t.session_id=u.session_id and t.turn_id=u.turn_id'
            # Join the same user message once for both direct CLI and promoted
            # inputs. An optional selection never replaces the promoted text.
            if direct and not parent and mode!='subagent':
                author="""json_extract(m.data,'$.role')='user' and json_extract(m.data,'$.anchor.origin')='realUser'
                          and json_extract(m.data,'$.anchor.turnId')=u.turn_id"""
                visible="not coalesce(json_extract(m.data,'$.synthetic'),0) and not coalesce(json_extract(m.data,'$.ignored'),0)"
                # A missing field yields NULL, which permits legacy promotion.
                # An explicit mismatch yields false even if other fields are absent.
                rows_to_read=db.execute(f"""select u.turn_id,u.started_at,
                        i.kind='sendText' and i.status='promoted' as is_promoted_input,
                        {author} and json_extract(m.data,'$.metadata.conversationInputIntent.kind')='sendText' as is_user_message,
                        case when i.kind='sendText' and i.status='promoted' then json_extract(i.payload,'$.text')
                             when i.session_id is null then json_extract(m.data,'$.metadata.conversationInputIntent.text') end,
                        json_extract(m.data,'$.contextSnapshot.envInfo.cwd'),json_extract(m.data,'$.modelSelection.modelId'),{finish}
                    from turn_usage u
                    left join session_input i on i.session_id=u.session_id and i.promoted_message_id=u.user_message_id
                    left join message m on m.id=u.user_message_id and m.session_id=u.session_id and json_valid(m.data)
                    where u.session_id=? and u.started_at>=? and {visible}
                      and coalesce(is_user_message,is_promoted_input)""",(sid,turn_cut))
                for turn,ts,promoted,verified,text,folder,selected,end,outcome in rows_to_read:
                    if folder is not None and folder!=cwd and not r.accepts_directory(folder):continue
                    scoped=verified and folder is not None
                    if isinstance(text,str) and (scoped or promoted):
                        start=dict(prompt=text,event_ms=ts,selected=selected if scoped else None)
                        batch.append((ts,'p'+str(turn),turn,'start',start))
                        if terminal and task=='interactive' and folder==cwd and scoped:
                            start['original']=dict(kind='zcode',cwd=Path(cwd).relative_to(root).as_posix(),
                                                   identity=[info.st_dev,info.st_ino],since=state['since'])
                            if outcome=='completed' and type(end) is int and end>=ts:
                                batch.append((end,'e'+str(turn),turn,'stop',dict(event_ms=end,original=start['original'])))
                # A tool may arrive before turn_usage, or long after the prompt
                # cutoff. Check only its own turn, preserving live tool receipts.
                tool_folder="json_extract(m.data,'$.contextSnapshot.envInfo.cwd')"
                tool_join+=""" left join message m on t.started_at>=:since and m.id=t.user_message_id and m.session_id=t.session_id and json_valid(m.data)"""
                tool_filter=f"and {visible} and coalesce({author},1)"
            else:
                for turn,ts,text in db.execute("""select u.turn_id,u.started_at,json_extract(i.payload,'$.text')
                        from turn_usage u join session_input i on i.session_id=u.session_id and i.promoted_message_id=u.user_message_id
                        where u.session_id=? and u.started_at>=? and i.kind='sendText' and i.status='promoted'""",(sid,turn_cut)):
                    batch.append((ts,'p'+str(turn),turn,'start',dict(prompt=text if not parent else '',event_ms=ts)))
            for turn,call,ts,code,name,cmd,file,folder in db.execute(f"""select u.turn_id,u.tool_call_id,u.completed_at,u.exit_code,u.tool_name,
                json_extract(p.data,'$.state.input.command'),coalesce(json_extract(p.data,'$.state.input.file_path'),json_extract(p.data,'$.state.input.path')),
                {tool_folder}
                from tool_usage u left join part p on p.session_id=u.session_id and json_extract(p.data,'$.callID')=u.tool_call_id
                {tool_join}
                where u.session_id=:sid and u.completed_at>=:cut and (t.turn_id is null or t.started_at>=:since)
                  and u.tool_name in ('Bash','Edit','Write','Shell','ApplyPatch')
                  and not coalesce(json_extract(p.data,'$.synthetic'),0)
                  and not coalesce(json_extract(p.data,'$.ignored'),0) {tool_filter}""",dict(sid=sid,cut=tool_cut,since=state['since'])):
                if folder is not None and folder!=cwd and not r.accepts_directory(folder):continue
                command=classify(cmd)
                target=relative(r,cwd,file)
                if file and not target:continue
                batch.append((ts,'t'+str(call),turn,'test' if command else 'activity',dict(command=command,code=code,file=target if name not in ('Bash','Shell') else '',event_ms=ts)))
            for ts,ident,turn,event,kw in sorted(batch,key=lambda x:x[0]):
                cursor=turns if event in ('start','stop') else seen
                digest=key(ident)
                if digest in cursor.setdefault('recent',{}):continue
                emit('zcode',sid,turn,event,mode,parent if mode=='subagent' else '',**kw)
                cursor['recent'][digest]=ts
                cursor['time']=max(ts,cursor.get('time',0))
            for cursor in (turns,seen):
                cursor['recent']={k:v for k,v in cursor.get('recent',{}).items() if v>=cursor.get('time',0)-60000}

KIMI_HOMES={
    'kimi-cli':'.kimi-code',
    'kimi-app':'Library/Application Support/kimi-desktop/daimon-share/daimon/runtime/kimi-code/home',
}

def locations(home):
    return {key:home/path for key,path in KIMI_HOMES.items()}|{'zcode':home/'.zcode/cli/db/db.sqlite'}

def index_files(home):
    # The verifier only needs the index path, not the storage format.
    return {key:kimi_index(path) if key in KIMI_HOMES else path for key,path in locations(home).items()}

class Reader:
    def __init__(self,r,home=None):
        self.r=r
        home=home or Path.home()
        self.paths=locations(home)
        self.path=r.HOME/'sources.json'
        with r.lock('readers.lock'):self.reload()

    def stamp(self):
        try:info=self.path.stat()
        except FileNotFoundError:return None
        return info.st_ino,info.st_mtime_ns,info.st_size

    def save(self):
        if self.state!=self.saved:
            self.r.write(self.path,self.state)
            self.saved=json.loads(json.dumps(self.state))
            self.saved_stamp=self.stamp()

    def reload(self):
        # A reset or undo may replace the cursor file while this watcher stays alive.
        r=self.r
        if (r.HOME/'reset.json').exists():
            with r.lock('capture.lock'):pass
        self.saved_stamp=self.stamp()
        self.state=r.read(self.path,{})
        self.saved=json.loads(json.dumps(self.state))
        self.active={}
        self.stamps={}
        self.access={}
        self.authorize()
        self.save()

    def authorize(self):
        """The project lock on readers makes a completed opt-out effective before the next read."""
        adapters=self.r.extension('adapters')
        options=self.r.extension('client_access').readers(self.r)
        access={label:since for key,since in options.items() for label,_ in adapters.surfaces(key)}
        if self.access==access:return
        # Keep an existing edit hint if only the other reader was toggled.
        revoked={key for key in adapters.readers() for label,_ in adapters.surfaces(key)
                 if label in self.access and self.access[label]!=access.get(label)}
        if revoked:
            self.active={k:v for k,v in self.active.items() if v[1] and v[1][0] not in revoked}
        for label in self.paths:
            if label not in access:
                self.stamps.pop(label,None)
                if label in KIMI_HOMES:vars(self.r).get('_kimi_indexes',{}).pop(label,None)
                continue
            since=access[label]
            source=self.state.setdefault(label,{'since':since or int(time.time()*1000)})
            if source['since']<since:
                # Preserve byte offsets, but never complete a call from before this opt-in.
                source['since']=since
                for cursor in source.get('files',{}).values():
                    cursor.pop('pending',None)
                    cursor.pop('turn',None)
                    cursor.pop('ignored_turns',None)
                self.stamps.pop(label,None)
        self.access=access

    def refresh(self):
        self.r.scope.require_current(self.r)
        if self.stamp()!=self.saved_stamp or (self.r.HOME/'reset.json').exists():self.reload()
        else:self.authorize()

    def poll(self):
        with self.r.lock('readers.lock'):
            self.refresh()
            return self._poll()

    def _poll(self):
        r=self.r
        if (r.HOME/'paused').exists():return
        dirty=False
        since=max(r.read(r.HOME/'resumed.json',{}).get('since',0),r.CFG.get('scope_since',0))
        for source in self.state.values():
            if source['since']<since:
                source.clear();source.update(since=since)
                self.active.clear();self.stamps.clear()
                dirty=True
        def classify(command):
            return r.extension('events').classify(command,r.valid_test_path)
        for label,path in self.paths.items():
            if label not in self.access:continue
            latest=None
            def emit(agent,sid,turn,kind,mode,parent,prompt='',command='',code=None,output='',file='',event_ms=None,tool_error=None,original=None,selected=None,generated=False,interrupted=False):
                nonlocal dirty,latest
                if not re.fullmatch('[A-Za-z0-9_-]{1,100}',str(sid)):return
                data=r.extension('adapters').pulled(r.ROOT,sid,turn,kind,mode,parent,prompt,
                    command if isinstance(command,list) else classify(command),code,output,event_ms,tool_error)
                r.extension('adapters').model_field(data,selected)
                if interrupted:data['hook_event_name']='Interrupt'
                if generated:data['_generated_turn']=True
                if original:data['_original']=original
                if kind=='activity' and file and r.allowed(file):
                    if (not tool_error and (code is None or type(code) is int and code==0)
                            and type(event_ms) in (float,int) and 0<=time.time()-event_ms/1000<5
                            and (r.HOME/'file-guard').is_dir()):
                        r.extension('file_guard').check_tool(r,agent,dict(data,hook_event_name='PostToolUse',
                            tool_input={'file_path':file}))
                    hint=r.record(agent,data,metadata_only=True)
                    now=time.monotonic()
                    previous=self.active.get(file)
                    if previous and now-previous[0]<12 and previous[1]!=hint:hint=None
                    self.active[file]=(now,hint)
                if kind in ('start','test','stop'):r.record(agent,data,metadata_only=True)
                # A delayed read of an old message must not count as a fresh client action.
                occurred=event_ms/1000 if type(event_ms) in (int,float) and 0<event_ms<32503680000000 else None
                now=time.time()
                if occurred and occurred>now+1:occurred=None
                if latest is None or (occurred or 0)>=(latest['occurred'] or 0):
                    latest=dict(time=now,action=kind,occurred=occurred,mode=mode)
                dirty=True
            try:
                state=self.state[label]
                if label=='zcode':
                    stamps=database_stamp(r,path)
                    if self.stamps.get(label)==stamps:continue
                    if stamps:zcode(path,r,state,emit,classify)
                    self.stamps[label]=stamps
                elif label in KIMI_HOMES:
                    kimi(path,r,state,emit,label,self.stamps.setdefault(label,_kimi_cache(r,label)),classify)
                else:raise ValueError('Unsupported reader')
                if latest:
                    path=r.HOME/(label+'.seen')
                    prior=r.cached(path,{}).get('occurred')
                    if not (type(prior) in (float,int) and (latest['occurred'] or 0)<prior<=latest['time']+1):
                        r.write(path,latest)
                r.notice(label)
            except Exception as exc:r.notice(label,exc)
        self.save()
        self.active={k:v for k,v in self.active.items() if time.monotonic()-v[0]<12}

        return dirty

    def capture(self,*,on_partial=None):
        with self.r.lock('readers.lock'):
            self.refresh()
            return self.r.snapshot('filesystem','local','change',trigger=self.trigger if self.active else None,on_partial=on_partial)

    def trigger(self,paths):
        # Consume hints only for the verified Git delta, including mixed batches.
        for path in paths:
            hint=self.active.pop(path,None)
            if len(paths)==1 and hint and time.monotonic()-hint[0]<12:return hint[1]
