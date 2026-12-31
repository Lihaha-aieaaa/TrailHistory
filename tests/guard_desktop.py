"""Exercise the project file guard with temporary files and fake identity checks only."""
import copy,importlib.util,os,subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch

if __name__=='__main__' and len(sys.argv)==2:
    src=Path(sys.argv[1]).resolve()
    python=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    if python.exists() and not python.samefile(sys.executable):
        raise SystemExit(subprocess.call([python,'-IB',Path(__file__).resolve(),src,'--bundled'],timeout=60))

def load(src,name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def test(src):
    import tkinter as tk
    from tkinter import filedialog
    app=load(src,'file_guard_panel')
    window=tk.Tk()
    window.attributes('-alpha',0)
    load(src,'dashboard').theme(window,load(src,'artwork'))
    errors=[]
    window.report_callback_exception=lambda *exc:errors.append(exc[1])
    window.update()
    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)
    def w(name):
        return next(widget for widget in widgets(panel) if widget.winfo_name()==name)
    def update():
        window.update()
        assert not errors,errors
    def press(name):
        w(name).invoke()
        update()
    def text(name='details'):return w(name).get('1.0','end-1c')
    def visible(name):return bool(w(name).winfo_manager())
    def pick(path):
        with patch.object(filedialog,'askopenfilename',return_value=str(path)) as dialog:
            press('add')
            assert Path(dialog.call_args.kwargs['initialdir'])==project
    def save(path,button='save'):
        with patch.object(filedialog,'asksaveasfilename',return_value=str(path)) as dialog:
            press(button)
            assert Path(dialog.call_args.kwargs['initialdir'])==project.parent
    def event(kind,evidence):
        return dict(kind=kind,at=1700000123,evidence=evidence,client='Codex' if evidence=='target' else 'Do not attribute',
                    model='sample-model',role='subagent',round='1234567abc')
    def fixture(key,name,status='unchanged'):
        return dict(id=key,name=name,size=6,created=1700000000,status=status,unread=0,revision='r1',events=[])
    def read():
        calls.append('load')
        if failed:raise RuntimeError('private diagnostic')
        return copy.deepcopy(state)
    def action(name,key,rev,dialog=None):
        assert key==item['id'] and rev==item['revision']
        assert w('refresh').instate(['disabled']) and w('add').instate(['disabled'])
        if dialog:
            assert dialog is panel and w('confirm').instate(['disabled']) and w('cancel').instate(['disabled'])
        calls.append(name)
        if reject:raise ValueError('private diagnostic')
        item['revision']+='x'
    def protect(path,dialog):
        assert dialog is panel
        assert path==source
        calls.append('protect')
        if not state['items']:
            copies['original']=source.read_bytes()
            state['items'].append(item)
        else:assert not item['watching']
        item['watching']=True
        return item['id']
    def export(key,rev,path,version='original'):
        action(version,key,rev)
        assert path.parent==project.parent
        with path.open('xb') as out:out.write(copies[version])
    def before(key,rev,path):export(key,rev,path,'previous')
    def acknowledge(key,rev):
        action('ack',key,rev)
        item['unread']=0
    def stop(key,rev,dialog):
        action('stop',key,rev,dialog)
        assert item['watching']
        item['watching']=False
    def purge(key,rev,dialog):
        action('purge',key,rev,dialog)
        assert not item['watching']
        state['items'].remove(item)
        copies.clear()
    def restore(key,rev,dialog):
        action('restore',key,rev,dialog)
        if source.exists() and source.read_bytes()==copies['original']:return False
        if source.exists():
            copies['previous']=source.read_bytes()
            item['previous']=True
        source.write_bytes(copies['original'])
        item['events'].insert(0,event('recovered','unknown'))
        item['status']='restored'
    try:
        for lang in ('zh','en','zh-Hant'):
            with tempfile.TemporaryDirectory() as temp:
                project=Path(temp)/'Project'
                source=project/'folder with spaces'/'docs'/('重点文件-'+('long-name-'*7)+'.md')
                source.parent.mkdir(parents=True)
                source.write_bytes(b'first!')
                relative=str(source.relative_to(project))
                item=fixture('key',relative)
                copies={}
                failed=reject=False
                state=dict(active=False,items=[])
                calls=[]
                scheduled=[]
                index=[1]
                def timer(interval,callback):
                    assert interval==4000
                    scheduled.append(callback)
                def tick():
                    with patch.object(panel,'after',side_effect=timer):
                        scheduled.pop(0)()
                    update()
                with patch.object(tk.Toplevel,'after',side_effect=timer):
                    panel=app.open_panel(window,'demo',project,lang,read,protect,export,acknowledge,stop,
                                         lambda:calls.append('changed'),purge,restore,before,lambda:index[0])
                panel.attributes('-alpha',0)
                panel.geometry('610x460')
                update()
                tick()
                assert calls==['load'] and '16 MiB' in text() and '64 MiB' in text()
                assert w('save').instate(['disabled']) and w('stop').instate(['disabled'])
                inactive=w('status').cget('text')
                pick('')
                pick(project.parent/'outside')
                assert calls==['load']
                pick(source)
                assert relative in text('summary') and not calls.count('protect')
                press('cancel')
                assert calls==['load']
                state['active']=True
                pick(source)
                press('confirm')
                assert calls[-2:]==['protect','load'] and copies['original']==b'first!'
                assert relative in text() and w('status').cget('text')!=inactive
                assert visible('stop') and not visible('purge') and not visible('previous')
                source.write_bytes(b'second')
                item.update(status='modified',unread=3,events=[event('modified','target'),event('permission','mixed'),
                                                            event('replaced','unknown')])
                with patch.object(w('details'),'delete',wraps=w('details').delete) as redraw:
                    index[0]+=1
                    tick()
                    tick()
                    assert redraw.call_count==1
                assert 'Codex' in text() and '1234567abc' in text() and text().count('sample-model')==1
                assert 'Do not attribute' not in text() and w('ack').instate(['!disabled'])
                reject=True
                press('ack')
                assert item['unread']==3 and 'private diagnostic' not in w('notice').cget('text')
                reject=False
                press('ack')
                assert item['unread']==0 and len(item['events'])==3 and w('ack').instate(['disabled'])
                before_count=len(calls)
                save('')
                save(source)
                assert len(calls)==before_count and source.read_bytes()==b'second'
                path=project.parent/'copy.md'
                path.write_bytes(b'existing')
                save(path)
                assert path.read_bytes()==b'existing' and source.read_bytes()==b'second'
                fresh=project.parent/'new.md'
                save(fresh)
                assert fresh.read_bytes()==b'first!' and source.read_bytes()==b'second'
                for condition in ('damaged','unsafe','unavailable'):
                    item['status']=condition
                    press('refresh')
                    assert w('restore').instate(['disabled'])
                    assert w('save').instate(['disabled'])==(condition=='damaged')
                item['status']='modified'
                press('refresh')
                press('restore')
                before_review=len(calls)
                index[0]+=1
                tick()
                assert len(calls)==before_review
                assert relative in text('summary') and w('confirm').instate(['disabled'])
                press('confirm')
                assert 'restore' not in calls
                press('consent')
                press('confirm')
                assert source.read_bytes()==b'first!' and copies['previous']==b'second' and visible('previous')
                assert item['unread']==0 and item['events'][0]['kind']=='recovered'
                press('restore')
                press('consent')
                press('confirm')
                assert copies['previous']==b'second' and len(item['events'])==4
                assert {'zh':'未写入','en':'unchanged','zh-Hant':'未寫入'}[lang] in w('notice').cget('text')
                press('stop')
                assert relative in text('summary') and not visible('consent')
                press('cancel')
                assert item['watching'] and 'stop' not in calls
                reject=True
                press('stop')
                press('confirm')
                assert item['watching'] and not visible('purge') and 'private diagnostic' not in w('notice').cget('text')
                reject=False
                press('stop')
                press('confirm')
                assert visible('purge') and not visible('stop') and len(item['events'])==4 and copies
                for name in ('ack','purge','previous','save','restore','close'):
                    assert w(name).winfo_width()>=w(name).winfo_reqwidth(),(lang,name)
                source.unlink()
                item['status']='deleted'
                press('refresh')
                press('restore')
                press('consent')
                press('confirm')
                assert source.read_bytes()==b'first!' and copies['previous']==b'second' and not item['watching']
                previous=project.parent/'previous.md'
                save(previous,'previous')
                assert previous.read_bytes()==b'second'
                source.write_bytes(b'third!')
                pick(source)
                press('confirm')
                assert item['watching'] and copies['original']==b'first!' and source.read_bytes()==b'third!'
                press('stop')
                press('confirm')
                press('purge')
                before_review=len(calls)
                index[0]+=1
                tick()
                assert len(calls)==before_review
                assert relative in text('summary') and w('confirm').instate(['disabled'])
                press('consent')
                press('cancel')
                assert copies and 'purge' not in calls
                press('purge')
                assert w('confirm').instate(['disabled'])
                press('consent')
                press('confirm')
                assert calls[-2:]==['purge','load'] and not copies and source.read_bytes()==b'third!'
                state['items']=[fixture(str(n),f'dir-{n}/example.md') for n in range(16)]
                press('refresh')
                assert w('add').instate(['disabled'])
                state['items'][-1]['watching']=False
                press('refresh')
                assert w('add').instate(['!disabled'])
                w('files').selection_set('15')
                update()
                assert 'dir-15/example.md' in text() and visible('purge')
                failed=True
                press('refresh')
                assert not w('files').get_children() and w('add').instate(['disabled']) and w('save').instate(['disabled'])
                assert w('status').cget('text') in text()
                assert 'private diagnostic' not in text() and 'private diagnostic' not in w('status').cget('text')
                press('close')
                assert calls.count('changed')==1
    finally:window.destroy()

if __name__=='__main__':
    test(Path(sys.argv[1]).resolve())
    print('Tk file guard, local copies, in-place restoration, separate identity checks and three languages passed')
