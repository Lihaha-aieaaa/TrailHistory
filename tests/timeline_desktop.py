"""Drive the app's Tk timeline on a synthetic project. No browser, Git or client data."""
import importlib.util,os,subprocess,sys,threading,time
from pathlib import Path
# Use the actual shipped Tk and Python even when the build host lacks tkinter.
if __name__=='__main__' and len(sys.argv)==2:
    src=Path(sys.argv[1]).resolve()
    python=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    if python.exists() and not python.samefile(sys.executable):
        raise SystemExit(subprocess.call([python,'-IB',Path(__file__).resolve(),src,'--bundled'],timeout=60))
import tkinter as tk

def load(src,name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def fixture(n):
    return dict(id=f'{n:040x}',short=f'{n:07x}',label=f'V{n:02}',title=f'Edit file{n}.py',
                summary='2 files',group='T01',state='current' if n==1500 else 'continued',state_text='Continue',
                time='12-26 15:20',lane=0,lines=[[0,0,0]] if n>1 else [],boundary=False,
                refs=[],parents=[f'{n-1:040x}'] if n>1 else [],files=[f'M\tfile{n}.py','A\t目录/例子.py'],
                files_truncated=False,steps=[dict(n=n,source='Codex',action='Test',info='Author unconfirmed',
                result='pytest exit=1',tone='bad',id=f'{n:040x}')],detail='Details',hints={'目录/例子.py':'Possible session'})

def test(src):
    desktop=load(src,'desktop_timeline')
    root=tk.Tk()
    root.withdraw()
    load(src,'dashboard').theme(root,load(src,'artwork'))
    errors=[]
    root.report_callback_exception=lambda *exc:errors.append(exc[1])
    calls=[]
    def loader(*args):
        assert threading.current_thread() is not threading.main_thread()
        calls.append(args)
        if args[0]=='patch':
            return dict(text='--- a/file\n+++ b/file\n@@ -1 +1 @@\n-old\n+new\n',notice='',truncated=False)
        if args[0]=='compare':
            return dict(files=['D\told.py'],files_truncated=False,notice='Compare files')
        rows=[fixture(i) for i in range(1500,0,-1)] if args[0]=='archive' else []
        if args==('git','--ref=-topic'):
            rows=[dict(fixture(1),files=['M\t--name.py'])]
        elif rows:
            rows[0].update(lines=[[0,0,0],[0,1,1]],refs=['main'])
            rows[1].update(lane=1,lines=[[0,0,0],[1,0,1]],refs=['fix-branch'])
        return dict(rows=rows,refs=['main','fix-branch','-topic'],current='main',available=True,truncated=False)
    def wait(view):
        deadline=time.monotonic()+8
        while True:
            root.update()
            if errors:raise errors[0]
            if not view.busy:return
            if time.monotonic()>deadline:raise TimeoutError(calls[-1])
            time.sleep(.01)
    try:
        for language in ('zh','en','zh-Hant'):
            calls.clear()
            view=desktop.open_window(root,'Example project',language,loader,lambda:calls.append(('report',)))
            view.attributes('-alpha',0)
            view.geometry('860x580')
            wait(view)
            assert calls==[('archive',)],calls
            assert len(view.rows)==1500 and view.selected==0
            assert 2<=len(view.graph.find_withtag('node'))<35
            assert len(view.graph.find_withtag('edge'))>2
            view.graph.event_generate('<Button-1>',x=18,y=int(view.height*1.5))
            root.update()
            assert view.selected==1
            assert 'pytest exit=1' in view.info.get('1.0','end')
            view.query.set('file17.py')
            root.update()
            assert view.rows[view.selected]['label']=='V17'
            assert view.graph.yview()[0]>.9
            assert calls==[('archive',)]
            view.query.set('unmatched-9999')
            root.update()
            assert view.selected is None and view.patch_button.instate(['disabled'])
            view.query.set('file17.py')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1]==('patch','--source','archive','--id',f'{17:040x}','--file','file17.py'),calls
            assert view.diff.tag_ranges('plus') and view.diff.tag_ranges('minus')
            view.back.invoke()
            assert not view.diff.get('1.0','end-1c')
            view.pin.invoke()
            view.select(1482)
            assert view.compare_button.instate(['!disabled'])
            view.compare_button.invoke()
            wait(view)
            assert calls[-1]==('compare','--source','archive','--id',f'{18:040x}','--base',f'{17:040x}')
            assert view.files.get(0).endswith('old.py')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1][-4:]==('--file','old.py','--base',f'{17:040x}')
            view.back.invoke()
            view.pin.invoke()
            assert view.files.get(0).endswith('file18.py')
            view.select(1483)
            view.refresh.invoke()
            wait(view)
            assert view.selected==1483 and view.query.get()=='file17.py'
            view.query.set('')
            view.git_button.invoke()
            wait(view)
            assert calls[-1]==('git',) and not view.rows and view.selected is None
            assert view.patch_button.instate(['disabled'])
            view.branch.current(2)
            view.branch.event_generate('<<ComboboxSelected>>')
            wait(view)
            assert calls[-1]==('git','--ref','fix-branch')
            view.branch.current(3)
            view.branch.event_generate('<<ComboboxSelected>>')
            wait(view)
            assert calls[-1]==('git','--ref=-topic')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1][-2:]==('--file=--name.py','--ref=-topic')
            view.report.invoke()
            assert calls[-1]==('report',)
            view.destroy()
        def unavailable(*args):
            raise RuntimeError('internal diagnostics')
        failed=desktop.open_window(root,'Empty','en',unavailable,lambda:None)
        failed.attributes('-alpha',0)
        wait(failed)
        assert failed.refresh.instate(['!disabled']) and 'internal diagnostics' not in failed.status.get()
        failed.refresh.invoke()
        failed.destroy()
        root.update()
        assert not errors,errors
    finally:root.destroy()

if __name__=='__main__':
    test(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1])
    print('Tk timeline, branches, search and on-demand patches passed')
