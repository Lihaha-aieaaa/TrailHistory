"""Stable v1 interface for local tools. No project plugins are imported or executed."""
import argparse,hashlib,json,re,sys
from pathlib import Path

FORMAT='trailhistory.event/1'
LIMIT=16384
NAME='[a-z][a-z0-9_-]{0,23}'
TOKEN='[a-zA-Z0-9_-]{1,100}'
RESERVED=('baseline','manual','filesystem','request','other','note','backup','git')
COMMON=('format','adapter','event','session','turn','cwd')

def schema(events,builtins):
    token=dict(type='string',pattern='^'+TOKEN+'$')
    fields=dict(format=dict(const=FORMAT),adapter=dict(type='string',pattern='^'+NAME+'$',**{'not':dict(enum=[*RESERVED,*builtins])}),
                event=dict(enum=['check','checkpoint']),session=token,turn=token,
                cwd=dict(type='string',minLength=1,maxLength=4096,pattern=r'^(?:/|[A-Za-z]:[\\/])[^\u0000-\u001f]*$'),
                check=dict(enum=list(events.LABELS)),
                exit_code=dict(type=['integer','null'],minimum=-9999,maximum=9999))
    return {'$schema':'https://json-schema.org/draft/2020-12/schema','type':'object','properties':fields,
            'required':list(COMMON),'additionalProperties':False,
            'if':{'properties':{'event':{'const':'check'}}},'then':{'required':['check','exit_code']},
            'else':{'properties':{'check':False,'exit_code':False}}}

def allowed(name,builtins):
    return isinstance(name,str) and bool(re.fullmatch(NAME,name)) and name not in RESERVED and name not in builtins

def configured(r):
    path=r.HOME/'adapters.json'
    if path.is_symlink() or path.resolve()!=path:raise ValueError('Linked adapter settings')
    names=r.read(path,[])
    builtins=r.extension('adapters').CLIENTS
    if not isinstance(names,list) or len(names)>32 or not all(allowed(s,builtins) for s in names):
        raise ValueError('Invalid adapter settings')
    return set(names)

def require_active(r):
    if r.CFG.get('archived') or any((home/flag).exists() for home in {r.BASE,r.HOME}
                                   for flag in ('maintenance','uninstalled')):
        raise ValueError('Recording unavailable')

def catalog(r,argv):
    p=argparse.ArgumentParser(prog='adapters',allow_abbrev=False)
    p.add_argument('--json',action='store_true')
    options=p.add_mutually_exclusive_group()
    options.add_argument('--schema',action='store_true')
    options.add_argument('--enable',metavar='NAME')
    options.add_argument('--disable',metavar='NAME')
    args=p.parse_args(argv)
    clients=r.extension('adapters').CLIENTS
    if args.schema:return print(json.dumps(schema(r.extension('events'),clients),indent=2))
    name=args.enable if args.enable is not None else args.disable
    if name is not None:
        if not allowed(name,clients):raise ValueError('Choose a non-reserved adapter ID')
        with r.lock('adapters.lock'):
            require_active(r)
            settings=configured(r)
            if args.enable:settings.add(name)
            else:settings.discard(name)
            if len(settings)>32:raise ValueError('Too many adapters')
            r.write(r.HOME/'adapters.json',sorted(settings))
    names=sorted(settings if name is not None else configured(r))
    hooks=r.extension('hooks').PROJECT_HOOKS
    builtins={key:dict(delivery=spec.delivery,events=list(hooks.get(key,(None,()))[1]),
                       input=spec.input,
                       original=key in r.extension('originals').SUPPORTED)
              for key,spec in clients.items() if spec.delivery!='external'}
    if args.json:return print(json.dumps(dict(format='trailhistory.adapters/1',accepts=FORMAT,max_bytes=LIMIT,
                                               builtins=builtins,external=names)))
    for key,item in builtins.items():print(key,item['input'],','.join(item['events']) or '-')
    print(FORMAT,'enabled',', '.join(names) or '-')

def parse(events,stream,builtins):
    def unique(pairs):
        row=dict(pairs)
        if len(row)!=len(pairs):raise ValueError('Duplicate fields')
        return row
    raw=stream.read(LIMIT+1)
    if len(raw)>LIMIT:raise ValueError('Event too large')
    try:row=json.loads(raw.decode('utf-8'),object_pairs_hook=unique)
    except (ValueError,RecursionError):raise ValueError('Invalid event JSON') from None
    if not isinstance(row,dict) or row.get('format')!=FORMAT:raise ValueError('Unsupported event version')
    if not allowed(row.get('adapter'),builtins):raise ValueError('Invalid adapter')
    kind=row.get('event')
    fields=set(COMMON)
    if kind=='check':fields.update(('check','exit_code'))
    if kind not in ('check','checkpoint') or set(row)!=fields:raise ValueError('Invalid event fields')
    if any(not isinstance(row[k],str) or not re.fullmatch(TOKEN,row[k]) for k in ('turn','session')):
        raise ValueError('Invalid session or turn')
    folder=row['cwd']
    if (not isinstance(folder,str) or len(folder)>4096 or not Path(folder).is_absolute()
            or re.search(r'[\x00-\x1f\ud800-\udfff]',folder) or '..' in Path(folder).parts):
        raise ValueError('Invalid working directory')
    if kind=='check':
        code=row['exit_code']
        if row['check'] not in events.LABELS or (code is not None and (type(code)!=int or not -9999<=code<=9999)):
            raise ValueError('Invalid check')
    return row

def ingest(r,argv):
    if argv:raise ValueError('Pass a single v1 event on standard input')
    row=parse(r.extension('events'),sys.stdin.buffer,r.extension('adapters').CLIENTS)
    with r.lock('readers.lock'):
        return _record(r,row)

def _record(r,row):
    r.scope.require_current(r)
    require_active(r)
    if (r.HOME/'paused').exists():raise ValueError('Recording unavailable')
    if row['adapter'] not in configured(r):raise ValueError('Adapter not enabled here')
    if not r.accepts_directory(row['cwd']) or not Path(row['cwd']).is_dir():raise ValueError('Outside selected scope')
    if 'identity' in r.CFG:
        st=r.ROOT.stat()
        if r.CFG['identity']!=[st.st_dev,st.st_ino]:raise ValueError('Project identity changed')
    # Names, raw IDs, input text and adapter claims never become Git metadata.
    def private_id(*values):return hashlib.sha256('|'.join(('external',*values)).encode()).hexdigest()
    sid=private_id(row['adapter'],row['session'])
    data=dict(session_id=sid,turn_id=private_id(sid,row['turn']),cwd=row['cwd'])
    task=r.fingerprint(sid+'|'+data['turn_id'])
    prior=r.relationship(task)
    if prior and (prior.get('agent')!='external' or prior.get('session')!=sid):raise ValueError('Round conflict')
    link=r.round_link('external',task,data,False)
    check=row['event']=='check'
    details=''
    if check:
        code=row['exit_code']
        details=row['check']+' exit='+('?' if code is None else str(code))
    commit=r.snapshot('external',task,'test' if check else 'checkpoint',details,
                      label=r.link_label(link),metadata_only=check)
    print(json.dumps(dict(format='trailhistory.receipt/1',round=task,status='recorded' if commit else 'unchanged')))

def main(r,argv):
    if argv[0]=='adapters':return catalog(r,argv[1:])
    return ingest(r,argv[1:])
