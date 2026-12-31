"""Cleanup is a separate, owner-verified desktop action. It never contacts a server."""
import contextlib,hashlib,json,os,re,time

NAME=re.compile('[0-9a-f]{10}-[A-Za-z0-9_-]{6,40}')
FILES=('trace.cleaned.jsonl','trace.review.json','checks.json','draft.attempt','draft.sent')
LIMITS=(10*1024**2,16*1024**2,4096,0,1024)

def require(ok):
    if not ok:raise ValueError('送达回执或文件已改变，请重新核对。')

def delivered(r,folder,hashes):
    """Only after the site has positively acknowledged this exact private draft."""
    require(folder.parent==r.HOME/'share' and folder.resolve()==folder and NAME.fullmatch(folder.name))
    require(not os.path.lexists(folder/'draft.sent'))
    require(r.extension('share').receipt(r,folder)['hashes']==hashes)
    r.write(folder/'draft.sent',dict(time=int(time.time()),hashes=hashes[1:],folder=folder.name))
    with r.extension('redactions').edit(r) as state:
        for row in state['results']:
            if row.get('folder')==folder.name:row['state']='sent'

def snapshot(r,name,*,verify=False):
    require(isinstance(name,str) and NAME.fullmatch(name))
    folder=r.HOME/'share'/name
    require(folder.resolve()==folder and folder.is_dir() and not r.host.linked(folder))
    require({p.name for p in folder.iterdir()}==set(FILES))
    stamps=[r.stamp(folder.lstat())]
    for label,limit in zip(FILES,LIMITS):
        info=r.host.regular_file(folder/label)
        require(info.st_size<=limit)
        stamps.append(r.stamp(info))
    with r.host.open_source(folder/'draft.sent') as f:
        item=json.loads(f.read(1025),object_pairs_hook=r.extension('trace_review').unique)
    share=r.extension('share')
    hashes=share.receipt(r,folder)['hashes'][1:]
    require(isinstance(item,dict) and item.get('folder')==name and item.get('hashes')==hashes and
            type(item.get('time'))==int and 0<item['time']<32503680000)
    if verify:
        require([share.digest(folder/n) for n in FILES[:2]]==hashes)
    return dict(folder=name,time=item['time'],bytes=sum(row[0] for row in stamps[1:]),
                revision=hashlib.sha256(json.dumps(stamps).encode()).hexdigest())

def list_sent(r):
    """Only the explicit preview lists this project's review folders. No session reads."""
    root=r.HOME/'share'
    if not root.is_dir() or root.resolve()!=root or r.host.linked(root):return []
    records=[]
    for folder in root.iterdir():
        if not NAME.fullmatch(folder.name) or r.host.linked(folder) or not folder.is_dir():continue
        if not (folder/'draft.sent').is_file():continue
        try:records.append(snapshot(r,folder.name))
        except (OSError,ValueError,KeyError,TypeError):continue
    return sorted(records,key=lambda r:-r['time'])

def remove(r,selected,window,language):
    require(window is not None and selected and all(isinstance(s,dict) for s in selected))
    names=[s.get('folder') for s in selected]
    require(len(set(names))==len(names))
    share=r.extension('share')
    share.require_project(r)
    before=[snapshot(r,name) for name in names]
    require(selected==before)
    started=time.monotonic()
    if r.extension('owner_check').verify('review-purge',window=window,language=language) is not True:
        raise ValueError('未通过本人验证，已取消。')
    with contextlib.ExitStack() as locks:
        for path in (r.BASE/'setup.lock',r.BASE/'projects.lock',r.HOME/'push.lock'):
            require(not r.host.linked(path))
            locks.enter_context(r.host.locked(path,timeout=2))
        share.require_project(r)
        require(time.monotonic()-started<60)
        try:require(before==[snapshot(r,name,verify=True) for name in names])
        except OSError:raise ValueError('送达回执或文件已改变，请重新核对。') from None
        jobs=r.extension('redactions')
        with jobs.edit(r) as state:
            for name,preview in zip(names,before):
                folder=r.HOME/'share'/name
                require(snapshot(r,name)==preview)
                r.extension('publication').disconnect(r,[name])
                # Never walk recursively or delete unknown attachments or user notes.
                for label in FILES:
                    r.host.regular_file(folder/label)
                    (folder/label).unlink()
                folder.rmdir()
            state['results']=[x for x in state['results'] if x.get('folder') not in names]
    return sum(item['bytes'] for item in before)
