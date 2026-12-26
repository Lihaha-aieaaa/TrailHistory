"""Read only new project events. No credentials, model responses or reasoning are copied."""
import json,sqlite3,time,re,hashlib,os
from contextlib import closing
from pathlib import Path

def key(v):return hashlib.sha256(str(v).encode()).hexdigest()[:16]
def kimi(base,r,state,emit,mode,cache,classify):
    idx=base/'session_index.jsonl'
    try:stat=r.host.regular_file(idx)
    except FileNotFoundError:return
    since=state['since']
    stamp=(stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns)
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
                    entries[sid]={'workDir':row['workDir'],'sessionDir':row['sessionDir']}
        for sid in mixed:entries.pop(sid,None)
        cache.update(stamp=stamp,entries=entries)
    entries=cache['entries']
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
            if st.st_mtime*1000<since:continue
            live.add(key(path))
            aid=path.parent.name
            cursor=state.setdefault('files',{}).setdefault(key(path),{})
            if cursor.get('inode')!=st.st_ino or cursor.get('offset',0)>st.st_size:
                cursor.clear();cursor.update(inode=st.st_ino,offset=0)
            if st.st_size==cursor['offset']:continue
            session=sid if aid=='main' else 'branch-'+key(sid+aid)
            def send(turn,kind,**kwargs):
                emit('kimi',session,turn,kind,mode if aid=='main' else 'subagent',sid if aid!='main' else '',
                     original=dict(kind=mode,relative=path.relative_to(base).as_posix(),identity=[st.st_dev,st.st_ino]),**kwargs)
            with r.host.open_source(path,expected=st) as f:
                f.seek(cursor['offset'])
                for _ in range(10000):
                    line=f.readline()
                    if not line.endswith(b'\n'):break
                    try:o=json.loads(line)
                    except ValueError:break
                    cursor['offset']=f.tell()
                    if (o.get('time') or 0)<since:continue
                    if o.get('type')=='turn.prompt':
                        turn=o.get('turnId')
                        if turn in (None,''):turn=o.get('promptId') or o['time']
                        cursor['turn']=turn
                        inp=o.get('input',[])
                        if isinstance(inp,list):
                            text='\n'.join(x['text'] for x in inp if isinstance(x,dict) and x.get('type')=='text' and isinstance(x.get('text'),str))
                        else:text=inp if isinstance(inp,str) else ''
                        user=aid=='main' and (o.get('origin') or {}).get('kind')=='user'
                        send(turn,'start',prompt=text if user else '',event_ms=o.get('time'))
                    if o.get('type')!='context.append_loop_event':continue
                    e=o.get('event') or {}
                    call=e.get('toolCallId')
                    if not call:continue
                    pending=cursor.setdefault('pending',{})
                    if e.get('type')=='tool.call':
                        args=e.get('args') or {}
                        if not isinstance(args,dict):continue
                        name=e.get('name','')
                        turn=e.get('turnId')
                        if turn in (None,''):turn=cursor.get('turn')
                        if turn in (None,''):continue
                        # Store only a test category and project-relative file reference while waiting.
                        command=classify(args.get('command',''))
                        if not r.scope.accepts(r,dict(cwd=row['workDir'],tool_input=args)):continue
                        patharg=relative(r,row['workDir'],args.get('path') or args.get('file_path'))
                        if command or name in ('Edit','Write','WriteFile','StrReplaceFile','Bash','Shell','ApplyPatch'):
                            pending[call]=[turn,command,patharg]
                    elif e.get('type')=='tool.result' and call in pending:
                        turn,command,file=pending.pop(call)
                        res=e.get('result') or {}
                        if not isinstance(res,dict):res={}
                        code=r.extension('adapters').exit_value(res)
                        send(turn,'test' if command else 'activity',command=command,code=code,
                             output=res.get('output',''),file=file,tool_error=res.get('isError'))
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
        rows=db.execute('select id,directory,parent_id,task_type from session where time_updated>=? and (directory=? or substr(directory,1,?)=?)',
             (state['since'],str(root),len(str(root))+1,str(root)+os.sep)).fetchall()
        for k in state.get('seen',{}).keys()-{key(row[0]) for row in rows}:del state['seen'][k]
        for sid,cwd,parent,task in sorted(rows,key=lambda row:bool(row[2])):
            if not r.accepts_directory(cwd):continue
            mode='subagent' if task=='subagent_child' else 'app-cli'
            seen=state.setdefault('seen',{}).setdefault(key(sid),{})
            cut=max(state['since'],seen.get('time',0)-60000)
            batch=[]
            for turn,ts,text in db.execute("""select u.turn_id,u.started_at,json_extract(i.payload,'$.text')
                    from turn_usage u join session_input i on i.session_id=u.session_id and i.promoted_message_id=u.user_message_id
                    where u.session_id=? and u.started_at>=? and i.kind='sendText' and i.status='promoted'""",(sid,cut)):
                batch.append((ts,'p'+str(turn),turn,'start',dict(prompt=text if not parent else '',event_ms=ts)))
            # ZCode 0.18.4 CLI skips session_input. Select only an explicit user
            # intent bound to this exact session, message, turn and working directory.
            if direct and not parent and mode!='subagent':
                for turn,ts,text,cwd_at_turn in db.execute("""select u.turn_id,u.started_at,
                        json_extract(m.data,'$.metadata.conversationInputIntent.text'),
                        json_extract(m.data,'$.contextSnapshot.envInfo.cwd')
                    from turn_usage u join message m on m.id=u.user_message_id and m.session_id=u.session_id
                    where u.session_id=? and u.started_at>=? and json_valid(m.data)
                      and json_extract(m.data,'$.role')='user' and json_extract(m.data,'$.anchor.origin')='realUser'
                      and json_extract(m.data,'$.anchor.turnId')=u.turn_id
                      and json_extract(m.data,'$.metadata.conversationInputIntent.kind')='sendText'
                      and not exists (select 1 from session_input i where i.session_id=u.session_id
                          and i.promoted_message_id=u.user_message_id)""",(sid,cut)):
                    if isinstance(text,str) and r.accepts_directory(cwd_at_turn):
                        batch.append((ts,'p'+str(turn),turn,'start',dict(prompt=text,event_ms=ts)))
            for turn,call,ts,code,name,cmd,file in db.execute("""select u.turn_id,u.tool_call_id,u.completed_at,u.exit_code,u.tool_name,
                json_extract(p.data,'$.state.input.command'),coalesce(json_extract(p.data,'$.state.input.file_path'),json_extract(p.data,'$.state.input.path'))
                from tool_usage u left join part p on p.session_id=u.session_id and json_extract(p.data,'$.callID')=u.tool_call_id
                where u.session_id=? and u.completed_at>=? and u.tool_name in ('Bash','Edit','Write','Shell','ApplyPatch')""",(sid,cut)):
                command=classify(cmd)
                target=relative(r,cwd,file)
                if file and not target:continue
                batch.append((ts,'t'+str(call),turn,'test' if command else 'activity',dict(command=command,code=code,file=target)))
            recent=seen.setdefault('recent',{})
            for ts,ident,turn,event,kw in sorted(batch,key=lambda x:x[0]):
                if key(ident) in recent:continue
                emit('zcode',sid,turn,event,mode,parent if mode=='subagent' else '',**kw)
                recent[key(ident)]=ts;seen['time']=max(ts,seen.get('time',0))
            seen['recent']={k:v for k,v in recent.items() if v>=seen.get('time',0)-60000}

def locations(home):
    return {'kimi-cli':home/'.kimi-code','kimi-app':home/'Library/Application Support/kimi-desktop/daimon-share/daimon/runtime/kimi-code/home',
                    'zcode':home/'.zcode/cli/db/db.sqlite'}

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
        for name in self.paths:self.state.setdefault(name,{'since':int(time.time()*1000)})
        self.save()

    def poll(self):
        with self.r.lock('readers.lock'):
            if self.stamp()!=self.saved_stamp or (self.r.HOME/'reset.json').exists():self.reload()
            return self._poll()

    def _poll(self):
        r=self.r
        if (r.HOME/'paused').exists():return
        dirty=False
        since=r.read(r.HOME/'resumed.json',{}).get('since',0)
        for source in self.state.values():
            if source['since']<since:
                source.clear();source.update(since=since)
                self.active.clear();self.stamps.clear()
                dirty=True
        def classify(command):
            return r.extension('events').classify(command,r.valid_test_path)
        for label,path in self.paths.items():
            def emit(agent,sid,turn,kind,mode,parent,prompt='',command='',code=None,output='',file='',event_ms=None,tool_error=None,original=None):
                nonlocal dirty
                if not re.fullmatch('[A-Za-z0-9_-]{1,100}',str(sid)):return
                data=r.extension('adapters').pulled(r.ROOT,sid,turn,kind,mode,parent,prompt,
                    command if isinstance(command,list) else classify(command),code,output,event_ms,tool_error)
                if original:data['_original']=original
                if kind=='activity' and file and r.allowed(file):
                    hint=r.record(agent,data,metadata_only=True)
                    now=time.monotonic()
                    previous=self.active.get(file)
                    if previous and now-previous[0]<12 and previous[1]!=hint:hint=None
                    self.active[file]=(now,hint)
                if kind in ('start','test'):r.record(agent,data,metadata_only=True)
                r.write(r.HOME/(label+'.seen'),{'time':int(time.time()),'action':kind})
                dirty=True
            try:
                state=self.state[label]
                if label=='zcode':
                    stamps=database_stamp(r,path)
                    if self.stamps.get(label)==stamps:continue
                    if stamps:zcode(path,r,state,emit,classify)
                    self.stamps[label]=stamps
                else:kimi(path,r,state,emit,label,self.stamps.setdefault(label,{}),classify)
                r.notice(label)
            except Exception as exc:r.notice(label,exc)
        self.save()
        self.active={k:v for k,v in self.active.items() if time.monotonic()-v[0]<12}

        return dirty

    def capture(self):
        with self.r.lock('readers.lock'):
            if self.stamp()!=self.saved_stamp or (self.r.HOME/'reset.json').exists():self.reload()
            return self.r.snapshot('filesystem','local','change',trigger=self.trigger if self.active else None)

    def trigger(self,paths):
        # Consume hints only for the verified Git delta, including mixed batches.
        for path in paths:
            hint=self.active.pop(path,None)
            if len(paths)==1 and hint and time.monotonic()-hint[0]<12:return hint[1]
