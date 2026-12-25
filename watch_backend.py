"""OS event delivery only. Inventory, batching and retry stay in the monitor."""
import contextlib,os,time,select

@contextlib.contextmanager
def open_watcher(r):
    if not hasattr(select,'kqueue') or not hasattr(os,'O_EVTONLY'):
        yield (lambda items:False, time.sleep, {})
        return
    import resource
    soft,hard=resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft<1024:
        with contextlib.suppress(OSError,ValueError):
            resource.setrlimit(resource.RLIMIT_NOFILE,(min(hard,1024) if hard>=0 else 1024,hard))
    limit=resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    budget=min(1024,max(0,limit-64)) if limit>=0 else 1024
    files={}
    def release():
        for fd,_ in files.values():
            with contextlib.suppress(OSError):os.close(fd)
        files.clear()
    with contextlib.closing(select.kqueue()) as q,contextlib.ExitStack() as stack:
        stack.callback(release)
        def register(items):
            if len(items)+1>budget:
                release()
                return False
            # The project root is needed to catch creation/rename of scoped entries.
            targets={r.ROOT}
            for rel in items:
                p=r.ROOT/rel
                while p!=r.ROOT:
                    targets.add(p)
                    p=p.parent
            for name in r.SCOPE:
                d=r.ROOT/name
                if not r.host.linked(d) and d.is_dir():targets.add(d)
            if len(targets)>budget:
                release()
                return False
            try:
                for p in list(files):
                    if p not in targets or p.stat().st_ino!=files[p][1]:
                        os.close(files.pop(p)[0])
                changes=[]
                for p in targets-files.keys():
                    fd=os.open(p,os.O_EVTONLY|os.O_NOFOLLOW)
                    files[p]=(fd,0)
                    files[p]=(fd,os.fstat(fd).st_ino)
                    flags=select.KQ_NOTE_WRITE|select.KQ_NOTE_RENAME|select.KQ_NOTE_DELETE|select.KQ_NOTE_ATTRIB
                    changes.append(select.kevent(fd,filter=select.KQ_FILTER_VNODE,flags=select.KQ_EV_ADD|select.KQ_EV_CLEAR,fflags=flags))
                if changes:q.control(changes,0,0)
                return True
            except OSError:
                release()
                return False

        yield register,lambda timeout:q.control(None,1024,timeout),files
