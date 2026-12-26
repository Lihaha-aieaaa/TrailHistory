import contextlib,io,json,os,sys,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
import recorder as r,storage,share,test_recorder

class Storage(unittest.TestCase):
    def test_guard_and_gc(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        with patch.object(r,'REPO',''),patch.dict(r.CFG,limit_mib=0):
            case.f.write_text('test')
            with self.assertRaises(RuntimeError):r.snapshot('filesystem','local','change')
            self.assertEqual(case.base,r.head())
            self.assertTrue((r.HOME/'storage.issue').exists())
            with patch.dict(r.CFG,limit_mib=256):
                storage.guard(r,True)
                self.assertFalse((r.HOME/'storage.issue').exists())
                r.snapshot('filesystem','local','change')
                r.record('codex',dict(cwd=str(r.ROOT),session_id='test',turn_id='x',hook_event_name='UserPromptSubmit',prompt='keep me'))
                head=r.head()
                keep=r.HOME/'links'/(r.fingerprint('test|x')+'.json')
                orphan=r.HOME/'links/0000000000.json'
                r.write(orphan,dict(round=orphan.stem,trace=orphan.stem))
                for p in [keep,orphan]:os.utime(p,(1,1))
                with contextlib.redirect_stdout(io.StringIO()):
                    storage.main(r,[])
                    self.assertTrue(orphan.exists())
                    storage.main(r,['--compact','--prune'])
                self.assertTrue(keep.exists())
                self.assertFalse(orphan.exists())
                self.assertEqual(head,r.head())
                self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'test')

class Share(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base=Path(t.name).resolve()
        cfg=patch.multiple(r,ROOT=base/'game',HOME=base/'store',SESSIONS=base/'sessions')
        cfg.start();self.addCleanup(cfg.stop)
        for d in (r.ROOT,r.HOME,r.SESSIONS):d.mkdir()
        self.source=r.SESSIONS/'rollout-abc.jsonl'
        self.source.write_text('sample')
        self.link=dict(agent='codex',session='abc',round='1234567890')
        self.meta=dict(title='test',notes='sample only',outcome='unsure')
        self.allowed=True
        self.sent=[]
        self.adapter=patch.object(share,'cli',self.fake)
        self.adapter.start();self.addCleanup(self.adapter.stop)
        self.folder=share.prepare(r,r.HOME/'share',self.source,self.link['round'])

    def fake(self,cmd,*args):
        if cmd=='folders':return dict(include=[str(r.ROOT)],exclude=[] if self.allowed else [str(r.ROOT)])
        if cmd=='list':return [dict(harness='codex',folder=str(r.ROOT),path=str(self.source))]
        if cmd=='check':return dict(allowed=True,path=str(self.source),folder=str(r.ROOT))
        if cmd in ('model','gitleaks'):return dict(installed=True)
        if cmd=='prep':
            self.assertIn('--model',args)
            self.assertIn('--no-images',args)
            clean=Path(args[-1])
            clean.write_text(''.join(json.dumps(dict(message=dict(role=role,content='example')))+'\n' for role in ('user','assistant')))
            data=dict(secret_lines=[],model=dict(ran=True),gitleaks=dict(ran=True))
            r.write(clean.parent/'trace.review.json',dict(session=str(self.source),cleaned=str(clean),pictures=None,unsure=[],**data))
            return dict(source=str(self.source),path=str(clean),harness='codex',images=0,image_dir=None,**data)
        self.assertEqual(cmd,'upload')
        self.sent.append(args)
        return dict(uploaded=True,images=0,anonymous=False,review_url='https://commontraces.org/draft/example')

    def attempt(self,confirm):
        with patch.object(sys.stdin,'isatty',return_value=True),patch('builtins.input',side_effect=confirm):
            share.draft(r,self.link,self.folder,self.meta)
    def test_confirmation(self):
        with self.assertRaises(ValueError):self.attempt(lambda prompt:'yes')
        self.assertFalse(self.sent)
        self.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        args,=self.sent
        self.assertEqual(args[0],str(self.folder/'trace.cleaned.jsonl'))
        self.assertIn('--no-images',args)
        self.assertFalse({'--force','--anonymous','--publish'}.intersection(args))
    def test_removal_requires_new_local_review_before_draft(self):
        original=self.source.read_bytes()
        def approve(prompt):return 'DRAFT '+prompt.split()[-2]
        r.write(r.HOME/'trimmed.json',dict(generation=71))
        with self.assertRaises(ValueError):self.attempt(lambda prompt:self.fail('outdated review'))
        self.assertTrue((self.folder/'trace.cleaned.jsonl').is_file())
        key=self.link['round']
        (r.HOME/'links').mkdir()
        r.write(r.HOME/'links'/(key+'.json'),self.link)
        self.folder=share.prepare(r,r.HOME/'share',self.source,key)
        def change(prompt):
            self.assertIn('已清理',prompt)
            r.write(r.HOME/'trimmed.json',dict(generation=72))
            return approve(prompt)
        with self.assertRaises(ValueError):self.attempt(change)
        self.assertFalse(self.sent)
        self.folder=share.prepare(r,r.HOME/'share',self.source,key)
        self.attempt(approve)
        self.assertEqual(1,len(self.sent))
        self.assertEqual(original,self.source.read_bytes())
        (r.HOME/'links'/(key+'.json')).unlink()
        with self.assertRaises(ValueError):self.attempt(approve)
        self.assertEqual(1,len(self.sent))

    def test_revoked(self):
        def revoke(prompt):
            self.allowed=False
            return 'DRAFT '+prompt.split()[-2]
        with self.assertRaises(ValueError):self.attempt(revoke)
        self.assertFalse(self.sent)
    def test_source_or_image(self):
        self.source.write_text('changed')
        with self.assertRaises(ValueError):self.attempt(lambda _:self.fail())
        self.source.write_text('sample')
        with (self.folder/'trace.cleaned.jsonl').open('a') as f:f.write('{"image_url":"ignored"}\n')
        with self.assertRaises(ValueError):share.validate(self.folder,self.source)
        self.assertFalse(self.sent)
    def test_unsupported(self):
        for agent in ['kimi','deepseek','zcode']:
            with self.assertRaises(ValueError):share.locate(r,dict(self.link,agent=agent))
        self.assertFalse(self.sent)
    def test_legacy_link_outside_selected_directory(self):
        original=self.fake
        def redirect(op,*args):
            data=original(op,*args)
            if op=='list':data[0]['folder']=str(r.ROOT/'unselected')
            if op=='check':data['folder']=str(r.ROOT/'unselected')
            return data
        with patch.object(share,'cli',redirect):
            with self.assertRaises(ValueError):self.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        self.assertFalse(self.sent)
