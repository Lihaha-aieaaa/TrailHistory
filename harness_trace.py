"""A strict reader of one selected DeepSeek Harness v4 log, never the session index."""
import io,json,subprocess,threading
from pathlib import Path

def require(ok):
    if not ok:raise ValueError('无法确认 DeepSeek Harness 会话格式、完整性或来源。')

VISIBLE={'turn/start','turn/end','user/message','assistant/message','tool/result'}

def select(r,link,db,indexed,digest_only):
    """One root segment, never inherited or cold content."""
    require(db.execute('PRAGMA application_id').fetchone()==(1146310723,) and
            db.execute('PRAGMA user_version').fetchone()==(3,))
    sid=link['session']
    query='SELECT header,head_segment_id,inherited_count FROM sessions WHERE session_id=? LIMIT 2'
    (header,segment,inherited),=indexed(query,sid)
    meta=json.loads(header,object_pairs_hook=r.extension('trace_review').unique)
    require(inherited==0 and meta['id']==sid and meta['cwd']==str(r.ROOT/link['original']['cwd']))
    require(list(indexed('SELECT parent_id,base_seq FROM segments WHERE segment_id=?',segment))==[(None,0)])
    require(not list(indexed('SELECT 1 FROM cold_segments WHERE segment_id=? LIMIT 1',segment)))
    log=[meta]
    sql='SELECT seq,type,time,surface_op,source_seqs,ignorable,codec,data FROM events WHERE segment_id=? ORDER BY seq'
    for n,row in enumerate(indexed(sql,segment)):
        seq,kind,_,op,_,_,codec,data=row
        require(n==seq and ((codec==0 and isinstance(data,str)) or (codec==1 and isinstance(data,bytes))))
        # Validate the sequence, but do not inflate context snapshots or request metadata.
        if not digest_only:
            buf=data.encode() if not codec else data
            log.append((seq,kind,op,buf if kind in VISIBLE else b'{}',codec if kind in VISIBLE else 0))
    return log

def events(r,log,unique,limit):
    """One decompression pass over only the needed frames, independent of event count."""
    yield dict(type='session',**log[0])
    frames=b''.join(entry[3] for entry in log[1:] if entry[4])
    plain=sum(len(entry[3]) for entry in log[1:] if not entry[4])
    require(plain<limit)
    decoded=decompress(r,frames,limit-plain).decode('utf-8') if frames else ''
    decoder=json.JSONDecoder(object_pairs_hook=unique)
    offset=0
    for seq,kind,op,data,codec in log[1:]:
        if codec:
            while offset<len(decoded) and decoded[offset].isspace():offset+=1
            data,offset=decoder.raw_decode(decoded,offset)
        else:data=json.loads(data.decode('utf-8'),object_pairs_hook=unique)
        yield dict(seq=seq,type=kind,surfaceOp=op,data=data)
    require(not decoded[offset:].strip())

def decompress(r,raw,limit):
    """Read all frames. Bound both output and the decoder window on older Python."""
    try:from compression import zstd
    except ImportError:pass
    else:
        try:
            with zstd.ZstdFile(io.BytesIO(raw),options={zstd.DecompressionParameter.window_log_max:27}) as stream:
                decoded=stream.read(limit+1)
            require(len(decoded)<=limit)
            return decoded
        except (EOFError,zstd.ZstdError):raise ValueError('DeepSeek 压缩记录不完整。') from None
    def program(name):
        try:path=Path(r.host.find_tool(name)).resolve(strict=True)
        except RuntimeError:return
        if not path.is_relative_to(r.ROOT):return str(path)
    # Node 22.15+ is another option for people who only have the Harness CLI.
    zstd=program('zstd')
    if zstd:cmd=[zstd,'-q','-d','-c','-M128MB']
    else:
        node=program('node')
        if not node:raise NotImplementedError
        cmd=[node,'-e',"""const z=require('node:zlib');
const buf=z.zstdDecompressSync(require('node:fs').readFileSync(0), {
 maxOutputLength:Number(process.argv[1]), params:{[z.constants.ZSTD_d_windowLogMax]:27}});
process.stdout.write(buf)""",str(limit)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env=r.host.environment(),cwd=Path.home()) as proc:
        def feed():
            try:
                with proc.stdin:proc.stdin.write(raw)
            except OSError:pass
        feeder=threading.Thread(target=feed)
        timer=threading.Timer(60,proc.kill)
        timer.start()
        feeder.start()
        try:
            decoded=proc.stdout.read(limit+1)
            if len(decoded)>limit:proc.kill()
            require(proc.wait()==0 and len(decoded)<=limit)
        finally:
            timer.cancel()
            if proc.poll() is None:proc.kill()
            feeder.join()
    return decoded

def message(data,kind):
    if kind=='user/message':
        if data.get('source',{}).get('kind')!='user':return
        role='user'
        value=data
    else:
        role='assistant' if kind=='assistant/message' else 'tool'
        value=data['message']
        require(value['role']==role)
    text=[]
    calls=[]
    for part in value['content']:
        if part['type']=='text':
            require(isinstance(part['text'],str))
            text.append(part['text'])
        elif part['type']=='tool-call':
            require(role=='assistant' and all(isinstance(part[k],str) and part[k] for k in ('id','name','arguments')))
            calls.append(dict(id=part['id'],function=dict(name=part['name'],arguments=part['arguments'])))
        # No provider state, reasoning, attachments, file labels, or stream chunks.
    out=dict(role=role,content='\n\n'.join(text))
    if role=='tool':
        require(isinstance(value['toolCallId'],str) and value['toolCallId'])
        out['toolCallId']=value['toolCallId']
    if calls:out['toolCalls']=calls
    if out['content'].strip() or calls or role=='tool':return out

def project(rows,sid,cwd):
    """Project visible messages to CommonTraces STS. Calls occur twice in the v4 log."""
    yield dict(type='session',harness='deepseek-harness',cwd=str(cwd))
    for _,msg in messages(rows,sid,cwd):
        yield dict(type='message',message=msg)

def messages(rows,sid,cwd,*,selected=None):
    header=next(rows)
    require(header.get('type')=='session' and header.get('version')==4 and header.get('id')==sid
            and header.get('cwd')==str(cwd) and header.get('isSeeded') is False
            and not header.get('parentSession') and not header.get('delegationDepth')
            and header.get('origin') not in ('side','rewind','subagent'))
    turn=None
    count=0
    roles=set()
    for seq,row in enumerate(rows):
        require(type(row.get('seq')) is int and row['seq']==seq)
        data=row['data']
        kind=row['type']
        require(isinstance(data,dict) and isinstance(kind,str) and kind!='session')
        if kind=='turn/start':
            require(turn is None and type(data.get('turn')) is int)
            turn=data['turn']
        elif kind=='turn/end':
            require(turn is not None and data.get('turn')==turn)
            # The bridge emits Stop even on interruption. Require the native
            # terminal reason for the one turn requested by a local reader.
            if selected is not None and selected(str(turn)):
                reason=data.get('reason')
                require(isinstance(reason,dict) and reason.get('kind')=='completed')
            turn=None
            count+=1
        elif kind in ('user/message','assistant/message','tool/result'):
            require(row.get('surfaceOp')=='append')
            msg=message(data,kind)
            if msg is not None:
                require(turn is not None and data.get('turn',turn)==turn)
                roles.add(msg['role'])
                yield str(turn),msg
    require(count and turn is None and {'user','assistant'}<=roles)
