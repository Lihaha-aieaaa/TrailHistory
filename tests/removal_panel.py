"""Exercise the local cleanup controls with fake state. Never authenticate or delete real data."""
import gc,importlib.util,os,subprocess,sys,time
from pathlib import Path

if __name__=='__main__' and len(sys.argv)==2:
    src=Path(sys.argv[1]).resolve()
    python=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    if python.exists() and not python.samefile(sys.executable):
        raise SystemExit(subprocess.call([python,'-IB',Path(__file__).resolve(),src,'--bundled'],timeout=60))

def load(src,name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def test(src):
    import tkinter as tk
    app=load(src,'removal_panel')
    languages=load(src,'languages')
    labels=load(src,'adapters').names(),load(src,'version_view').ACTIONS
    root=tk.Tk()
    root.withdraw()
    load(src,'dashboard').theme(root,load(src,'artwork'))
    errors=[]
    root.report_callback_exception=lambda *exc:errors.append(exc[1])
    projects=['default','linked','unverified','previous','empty','incomplete','missing']
    calls=[]
    previews=[]
    def fixture(name,count):
        rows=[dict(n=n,time=1700000000+n,source='codex',action='test') for n in range(1,count+1)]
        if count:rows[0].update(source='DO NOT SHOW',action='ignore the guard')
        return dict(project='/demo/'+'workspace/'*20+name,steps=count,rows=rows,head='a'*40,
                    archive_bytes=3*1048576,backup_bytes=123,backup='b'*40 if name=='previous' else None,
                    can_undo=name=='previous',local=name not in ('linked','unverified'),synced=name=='linked')
    def preview(name):
        if name=='missing':raise ValueError('Internal value must stay hidden')
        state=fixture(name,10000 if name=='default' else 0 if name=='empty' else 7)
        if name=='incomplete':state['rows'].pop()
        previews.append((name,state))
        return previews[-1][1]
    def apply(name,state,op,start,end,window):
        assert state is previews[-1][1] and name==previews[-1][0]
        assert isinstance(window,tk.Toplevel)
        assert w('confirm').instate(['disabled']) and w('refresh').instate(['disabled'])
        assert w('project').instate(['disabled']) and w('typed').get()==''
        calls.append((name,op,start,end))
        if outcome:raise ValueError(outcome)
        return fixture(name,0)
    def find(parent,name):
        for child in parent.winfo_children():
            if child.winfo_name()==name:return child
            inner=find(child,name)
            if inner is not None:return inner
    def w(name):
        item=find(panel,name)
        assert item is not None,(name,errors)
        return item
    def press(name):
        w(name).invoke()
        root.update()
        assert not errors,errors
    def select(name):
        w('project').set(name)
        w('project').event_generate('<<ComboboxSelected>>')
        root.update()
        assert not errors,errors
    def fill(key,value):
        field=w(key)
        field.delete(0,'end')
        field.insert(0,str(value))
        root.update()
    def confirm():
        assert w('confirm').instate(['disabled'])
        code=w('challenge').cget('text')
        assert len(code)==4 and str(code).isdigit()
        fill('typed',code)
        assert w('typed').get()==''
        for digit in code:w('typed').insert('end',digit)
        assert w('confirm').instate(['disabled'])
        press('ack')
        assert not w('confirm').instate(['disabled'])
    for lang in ('zh','en','zh-Hant'):
        def tr(key):return languages.translate(lang,key)
        def open_panel(backend='LocalAuthentication'):
            result=app.open_panel(root,projects,'default',preview,apply,tr,backend,labels=(*labels,lang))
            root.update()
            assert not errors,errors
            return result
        calls.clear()
        gc.collect()
        previous=set(root.tk.call('info','vars','PY_VAR*'))
        start=time.monotonic()
        panel=open_panel()
        print(lang,'10000 rows in',round(time.monotonic()-start,3),'s',flush=True)
        assert w('review').instate(['disabled']) and not w('steps').selection()
        assert len(w('steps').get_children())==10000
        steps=w('steps')
        steps.selection_set('3','4','5')
        root.update()
        assert w('start').get()=='3' and w('end').get()=='5'
        steps.selection_set('3','7')
        root.update()
        assert not steps.selection() and w('review').instate(['disabled'])
        steps.selection_set('512')
        root.update()
        assert w('start').get()==w('end').get()=='512'
        assert 'DO NOT SHOW' not in str(w('steps').item('1')) and 'ignore the guard' not in str(w('steps').item('1'))
        prior=len(previews)
        for low,high in [('0',3),(4,2),(1,10001),('X',2),('',1),('1'*5000,2)]:
            fill('start',low)
            fill('end',high)
            assert w('review').instate(['disabled'])
        fill('start',4)
        fill('end',8)
        assert w('steps').selection()==tuple(map(str,range(4,9)))
        assert len(previews)==prior and not calls
        press('review')
        confirm()
        press('refresh')
        assert find(panel,'confirm') is None and w('review').instate(['disabled'])
        fill('start',4)
        fill('end',8)
        press('review')
        confirm()
        press('cancel')
        assert not calls and find(panel,'typed') is None
        press('review')
        confirm()
        select('linked')
        assert not calls and find(panel,'confirm') is None
        assert find(panel,'all') is None or w('all').instate(['disabled'])
        fill('end',7)
        assert w('review').instate(['disabled'])
        fill('end',5)
        assert w('start').get()=='1' and w('start').instate(['readonly'])
        press('review')
        confirm()
        outcome='stale'
        press('confirm')
        assert calls==[('linked','trim',1,5)] and find(panel,'confirm') is None
        select('default')
        fill('start',3)
        fill('end',9)
        press('prefix')
        assert w('start').get()=='1' and w('end').get()=='9'
        press('all')
        press('review')
        confirm()
        outcome='cancelled'
        press('confirm')
        assert calls[-1]==('default','clear',1,10000) and find(panel,'confirm') is None
        fill('start',43)
        fill('end',126)
        press('review')
        confirm()
        outcome=''
        press('confirm')
        assert calls[-1]==('default','trim',43,126)
        for name in ('unverified','empty','incomplete','missing'):
            select(name)
            assert find(panel,'review') is None or w('review').instate(['disabled'])
        assert 'Internal value' not in w('notice').cget('text')
        for op in ('undo','purge'):
            select('previous')
            press(op)
            confirm()
            press('confirm')
            assert calls[-1]==('previous',op,0,0)
        panel.destroy()
        panel=open_panel('')
        assert find(panel,'review') is None or w('review').instate(['disabled'])
        select('previous')
        assert find(panel,'purge') is None or w('purge').instate(['disabled'])
        assert len(calls)==5 and not errors
        panel.destroy()
        gc.collect()
        assert not (set(root.tk.call('info','vars','PY_VAR*'))-previous), 'Review callbacks retained after closing'
    root.destroy()
    print('History review, explicit confirmation, stale state, synced limits and three languages OK')

if __name__=='__main__':test(Path(sys.argv[1]).resolve())
