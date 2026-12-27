"""Single-file installation. Keep the actual displaced file until its contents are checked.

POSIX needs a filesystem with exchange support. Windows uses ReplaceFileW
with a backup. Never degrade to an unchecked replace on an unsupported volume.
"""
import contextlib,ctypes,os,secrets,stat,sys
from pathlib import Path

def exchange(directory,staged,final,saved):
    """Exchange an existing target, retaining it at saved. Both names are local."""
    if os.name=='nt':
        from ctypes import wintypes
        fn=ctypes.WinDLL('kernel32',use_last_error=True).ReplaceFileW
        fn.argtypes=[wintypes.LPCWSTR]*3+[wintypes.DWORD,ctypes.c_void_p,ctypes.c_void_p]
        fn.restype=wintypes.BOOL
        if not fn(str(final),str(staged),str(saved),0,None,None):
            raise ctypes.WinError(ctypes.get_last_error())
        return
    # RENAME_SWAP (Darwin) and RENAME_EXCHANGE (Linux) both use flag 2.
    name='renameatx_np' if sys.platform=='darwin' else 'renameat2'
    fn=getattr(ctypes.CDLL(None,use_errno=True),name,None)
    if not fn:raise OSError('File exchange unavailable')
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype=ctypes.c_int
    if fn(directory,os.fsencode(staged),directory,os.fsencode(final),2):
        code=ctypes.get_errno()
        raise OSError(code,os.strerror(code))

def same_file(name,info,where):
    try:return os.path.samestat(info,os.stat(name,follow_symlinks=False,**where))
    except FileNotFoundError:return False

def matches(name,expected,where):
    """Read only a known regular file. Rename may have updated its ctime."""
    info=os.stat(name,follow_symlinks=False,**where)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=len(expected):return False
    if getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:return False
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    with os.fdopen(os.open(name,flags,**where),'rb') as source:
        now=os.fstat(source.fileno())
        if not os.path.samestat(now,info) or now.st_nlink!=1:return False
        return (source.read(len(expected)+1)==expected and os.fstat(source.fileno()).st_mtime_ns==now.st_mtime_ns
                and same_file(name,info,where))

def install(path,body,mode,old,still_current):
    """Recreate without overwrite, or verify the actual file captured by exchange."""
    token='.trail-restore-'+secrets.token_hex(16)
    with contextlib.ExitStack() as stack:
        if os.name=='nt':
            fd=None
            staged,final,saved=path.parent/token,path,path.parent/(token+'-saved')
            where={}
        else:
            fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            stack.callback(os.close,fd)
            if not os.path.samestat(os.fstat(fd),path.parent.lstat()):raise ValueError('Changed folder')
            staged,final,saved=token,path.name,token
            where=dict(dir_fd=fd)
        flags=os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)
        stage=os.open(staged,flags,0o600,**where)
        info=os.fstat(stage)
        try:
            with os.fdopen(stage,'wb') as f:
                f.write(body)
                f.flush()
                if fd is not None:os.fchmod(f.fileno(),mode&0o777)
                os.fsync(f.fileno())
            if not still_current() or not same_file(staged,info,where) or not matches(staged,body,where):
                raise ValueError('File changed')
            if old is None:
                if fd is None:os.rename(staged,final)
                else:
                    os.link(staged,final,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                    os.unlink(staged,dir_fd=fd)
            else:
                before=os.stat(final,follow_symlinks=False,**where)
                exchange(fd,staged,final,saved)
                if not same_file(saved,before,where) or not matches(saved,old,where):
                    # A late save won the race. Give that file its path back.
                    # If the restored path has also changed, retain both files.
                    if same_file(final,info,where) and matches(final,body,where):
                        exchange(fd,saved,final,staged)
                    raise ValueError('Concurrent save')
                if not same_file(final,info,where):raise ValueError('Concurrent save')
                if fd is not None:os.fsync(fd)
                os.unlink(saved,**where)
            if fd is not None:os.fsync(fd)
            if not same_file(final,info,where):raise ValueError('File changed')
        except (ValueError,OSError):
            # In an ambiguous failure, never silently discard the displaced file.
            if (Path(path.parent)/saved).exists() and not same_file(saved,info,where):
                raise ValueError('Displaced file retained') from None
            raise
        finally:
            if same_file(staged,info,where) and matches(staged,body,where):
                os.unlink(staged,**where)
