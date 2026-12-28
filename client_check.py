"""On-demand delivery evidence for one project. Never run a client or open its sessions."""
import json,shlex,time
from pathlib import Path

def legacy_hook(r,hooks,path,config):
    """A previously registered main hook may use an alias of the same interpreter."""
    saved=r.BASE/'hooks.json'
    if r.HOME!=r.BASE or r.host.WINDOWS or not saved.exists():return False
    with r.host.open_source(saved) as f:trusted=json.loads(f.read(512*1024+1))
    if trusted!=config:return False
    try:cmd=trusted['hooks']['Stop'][0]['hooks'][0]['command']
    except (TypeError,IndexError,KeyError):return False
    if not isinstance(cmd,str):return False
    words=shlex.split(cmd)
    if not words or not Path(words[0]).is_absolute() or not Path(words[0]).samefile(r.CFG['python']):return False
    entries=hooks.definitions(dict(r.CFG,python=words[0]),path,'codex')
    if cmd==f'{shlex.quote(words[0])} -IB "{path}" codex' and not any(c in str(path) for c in '"$`\\'):
        for value in entries.values():value['hooks'][0]['command']=cmd
    return config=={'hooks':{name:[value] for name,value in entries.items()}}

def hook_state(r,hooks,kind):
    """Compare just the entries owned by this installation. Do not expose other settings."""
    path=r.ROOT/hooks.PROJECT_HOOKS[kind][0]
    try:
        meta=r.host.regular_file(path)
        if meta.st_size>512*1024:return 'invalid'
        with r.host.open_source(path,expected=meta) as file:
            raw=file.read(meta.st_size+1)
        expected=hooks.definitions(r.CFG,r.BASE/'recorder.py',kind)
        if kind=='opencode':
            if raw!=expected:return 'changed'
            module=r.BASE/'opencode.mjs'
            with r.host.open_source(module) as file:
                code=r.extension('opencode_plugin').BRIDGE
                return 'configured' if file.read(len(code)+1)==code else 'changed'
        cfg=json.loads(raw,object_pairs_hook=r.extension('events').unique_fields)
        if kind=='antigravity':valid=cfg.get('trail-history')==expected
        else:
            group=cfg.get('hooks',{})
            valid=all(isinstance(group.get(key),list) and group[key].count(value)==1
                      for key,value in expected.items())
        if not valid and kind=='codex':valid=legacy_hook(r,hooks,r.BASE/'recorder.py',cfg)
        return 'configured' if valid else 'changed'
    except FileNotFoundError:return 'missing'
    except (ValueError,AttributeError,OSError,RecursionError):return 'invalid'

def index_state(r,path):
    try:
        if path is None:return 'no-index'
        r.host.regular_file(path)
        return 'index'
    except FileNotFoundError:return 'no-index'
    except (OSError,ValueError):return 'invalid'

def moment(value,at):
    return value if type(value) in (int,float) and 0<value<=at else None

def receipt(r,label,setup):
    event=r.diagnostic(r.HOME/(label+'.seen'))
    stamp=event or {}
    now=time.time()
    received=moment(stamp.get('time'),now)
    occurred=moment(stamp.get('occurred'),now) if received else None
    mode=stamp.get('mode')
    action=stamp.get('action')
    profile=r.extension('adapters').harness_profile(label,stamp.get('profile')) if received else None
    return dict(setup=setup,issue=event is None or (r.HOME/(label+'.issue')).exists(),
                action=action if action in ('start','stop','test','edit','activity','shell','tool') else '',
                mode=mode if setup!='bridge' and mode in ('cli','desktop/IDE','subagent','kimi-cli','kimi-app') else '',
                surface={'desktop':'桌面','headless':'CLI'}.get(profile,''),
                received=received,occurred=occurred)

def check(r):
    """Nothing is persisted. Use the first check's end time as a conservative boundary."""
    hooks=r.extension('hooks')
    adapters=r.extension('adapters')
    rows={}
    state=r.worker_state(r.diagnostic(r.HOME/'heartbeat.json'),r.package_build())
    if (r.HOME/'paused').exists():state='paused'
    elif any((r.HOME/(name+'.issue')).exists() for name in ('hook','capture','sources','watch')):state='attention'
    st=r.ROOT.stat()
    if r.ROOT.resolve()!=r.ROOT or r.CFG.get('identity',[st.st_dev,st.st_ino])!=[st.st_dev,st.st_ino]:
        raise ValueError('Project directory changed')
    with r.lock('readers.lock'):
        grants=r.extension('client_access').readers(r)
        project,optional=adapters.selected(r.CFG,grants)
        indexes=r.extension('sources').index_files(Path.home()) if grants else {}
        for key in project+optional:
            client=adapters.CLIENTS[key]
            for label,surface in adapters.surfaces(key):
                if client.input=='project_hook':setup=hook_state(r,hooks,key)
                elif client.input=='reader':setup=index_state(r,indexes.get(label))
                else:setup='bridge'
                rows[label]=dict(receipt(r,label,setup),title=client.title)
                if surface:rows[label]['surface']=surface
    return dict(at=time.time(),clients=rows,state=state)
