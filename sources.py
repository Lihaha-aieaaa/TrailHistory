"""Read only new project events. No credentials, model responses or reasoning are copied."""
import json,sqlite3,time,re,hashlib
from contextlib import closing
from pathlib import Path

def key(v):return hashlib.sha256(str(v).encode()).hexdigest()[:16]
def inside(root,folder):
    return isinstance(folder,str) and Path(folder).is_absolute() and Path(folder).resolve().is_relative_to(root)

def kimi(base,root,state,emit,mode,cache,classify):
    idx=base/'session_index.jsonl'
    if not idx.is_file():return
    since=state['since']
    stat=idx.stat()
    stamp=(stat.st_ino,stat.st_size,stat.st_mtime_ns)
    if cache.get('stamp')!=stamp:
        entries={}
        with idx.open(encoding='utf-8') as f:
            for line in f:
                try:row=json.loads(line)
                except ValueError:continue
                sid=row.get('sessionId')
                if sid and inside(root,row.get('workDir')):
                    entries[sid]={'workDir':row['workDir'],'sessionDir':row['sessionDir']}
        cache.update(stamp=stamp,entries=entries)
    entries=cache['entries']
    live=set()
    for sid,row in entries.items():
        d=Path(row['sessionDir']).resolve()
        if not d.is_relative_to((base/'sessions').resolve()) or d.name!=sid:continue
        for path in sorted(d.glob('agents/*/wire.jsonl'),key=lambda p:p.parent.name!='main'):
            if not path.resolve().is_relative_to(d) or not path.is_file():continue
            st=path.stat()
            if st.st_mtime*1000<since:continue
            live.add(key(path))
            aid=path.parent.name
            cursor=state.setdefault('files',{}).setdefault(key(path),{})
            if cursor.get('inode')!=st.st_ino or cursor.get('offset',0)>st.st_size:
                cursor.clear();cursor.update(inode=st.st_ino,offset=0)
            if st.st_size==cursor['offset']:continue
            session=sid if aid=='main' else 'branch-'+key(sid+aid)
            def send(turn,kind,**kwargs):
                emit('kimi',session,turn,kind,mode if aid=='main' else 'subagent',sid if aid!='main' else '',**kwargs)
            with path.open('rb') as f:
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
                        patharg=relative(root,row['workDir'],args.get('path') or args.get('file_path'))
                        if command or name in ('Edit','Write','WriteFile','StrReplaceFile','Bash','Shell','ApplyPatch'):
                            pending[call]=[turn,command,patharg]
                    elif e.get('type')=='tool.result' and call in pending:
                        turn,command,file=pending.pop(call)
                        res=e.get('result') or {}
                        code=res.get('exitCode',res.get('exit_code'))
                        send(turn,'test' if command else 'activity',command=command,code=code,
                             output=res.get('output',''),file=file,tool_error=res.get('isError'))
            if len(cursor.get('pending',{}))>64:cursor['pending']={}

    for k in state.get('files',{}).keys()-live:del state['files'][k]

def relative(root,cwd,name):
    if not isinstance(name,str) or not name:return ''
    try:return (Path(cwd)/name).resolve().relative_to(root).as_posix()
    except (ValueError,OSError):return ''

def zcode(path,root,state,emit,classify):
    if not path.is_file():return
    # Live WAL databases must be read via SQLite; never query API headers or model_io.
    uri=path.as_uri()+'?mode=ro'
    if not Path(str(path)+'-wal').exists() and not Path(str(path)+'-journal').exists():uri+='&immutable=1'
    with closing(sqlite3.connect(uri,uri=True,timeout=.15)) as db:
        db.execute('pragma query_only=on')
        db.execute('pragma trusted_schema=off')
        direct=db.execute("select 1 from sqlite_master where type='table' and name='message'").fetchone()
        rows=db.execute('select id,directory,parent_id,task_type from session where time_updated>=? and (directory=? or substr(directory,1,?)=?)',
             (state['since'],str(root),len(str(root))+1,str(root)+'/')).fetchall()
        for k in state.get('seen',{}).keys()-{key(row[0]) for row in rows}:del state['seen'][k]
        for sid,cwd,parent,task in sorted(rows,key=lambda row:bool(row[2])):
            if not inside(root,cwd):continue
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
                    if isinstance(text,str) and inside(root,cwd_at_turn):
                        batch.append((ts,'p'+str(turn),turn,'start',dict(prompt=text,event_ms=ts)))
            for turn,call,ts,code,name,cmd,file in db.execute("""select u.turn_id,u.tool_call_id,u.completed_at,u.exit_code,u.tool_name,
                json_extract(p.data,'$.state.input.command'),coalesce(json_extract(p.data,'$.state.input.file_path'),json_extract(p.data,'$.state.input.path'))
                from tool_usage u left join part p on p.session_id=u.session_id and json_extract(p.data,'$.callID')=u.tool_call_id
                where u.session_id=? and u.completed_at>=? and u.tool_name in ('Bash','Edit','Write','Shell','ApplyPatch')""",(sid,cut)):
                command=classify(cmd)
                batch.append((ts,'t'+str(call),turn,'test' if command else 'activity',dict(command=command,code=code,file=relative(root,cwd,file))))
            recent=seen.setdefault('recent',{})
            for ts,ident,turn,event,kw in sorted(batch,key=lambda x:x[0]):
                if key(ident) in recent:continue
                emit('zcode',sid,turn,event,mode,parent if mode=='subagent' else '',**kw)
                recent[key(ident)]=ts;seen['time']=max(ts,seen.get('time',0))
            seen['recent']={k:v for k,v in recent.items() if v>=seen.get('time',0)-60000}

class Reader:
    def __init__(self,r,home=None):
        self.r=r
        home=home or Path.home()
        self.paths={'kimi-cli':home/'.kimi-code','kimi-app':home/'Library/Application Support/kimi-desktop/daimon-share/daimon/runtime/kimi-code/home',
                    'zcode':home/'.zcode/cli/db/db.sqlite'}
        self.path=r.HOME/'sources.json'
        self.state=r.read(self.path,{})
        self.active={}
        self.stamps={}
        for name in self.paths:self.state.setdefault(name,{'since':int(time.time()*1000)})
        r.write(self.path,self.state)

    def poll(self):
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
            def emit(agent,sid,turn,kind,mode,parent,prompt='',command='',code=None,output='',file='',event_ms=None,tool_error=None):
                nonlocal dirty
                if not re.fullmatch('[A-Za-z0-9_-]{1,100}',str(sid)):return
                data=r.extension('adapters').pulled(r.ROOT,sid,turn,kind,mode,parent,prompt,
                    command if isinstance(command,list) else classify(command),code,output,event_ms,tool_error)
                if kind=='activity' and file and r.allowed(file):
                    self.active[file]=(time.monotonic(),agent,data)
                if kind in ('start','test'):r.record(agent,data,metadata_only=True)
                r.write(r.HOME/(label+'.seen'),{'time':int(time.time()),'action':kind})
                dirty=True
            try:
                state=self.state[label]
                if label=='zcode':
                    stamps=tuple(x.stat().st_mtime_ns if x.exists() else 0 for x in (path,Path(str(path)+'-wal')))
                    if self.stamps.get(label)==stamps:continue
                    zcode(path,r.ROOT,state,emit,classify)
                    self.stamps[label]=stamps
                else:kimi(path,r.ROOT,state,emit,label,self.stamps.setdefault(label,{}),classify)
                r.notice(label)
            except Exception as exc:r.notice(label,exc)
        if dirty or self.state!=getattr(self,'saved',None):
            r.write(self.path,self.state)
            self.saved=json.loads(json.dumps(self.state))
        self.active={k:v for k,v in self.active.items() if time.monotonic()-v[0]<12}

        return dirty

    def capture(self):
        r=self.r
        if self.active:
            old=r.read(r.HOME/'files.json',{})
            now=r.inventory()
            delta=[p for p in set(now)|set(old) if now.get(p)!=old.get(p)]
            if len(delta)==1 and delta[0] in self.active:
                _,agent,data=self.active.pop(delta[0])
                r.record(agent,data)
                return
        r.snapshot('filesystem','local','change')
