"""Public v1 metadata transport, isolated projects and legacy adapter compatibility."""
import contextlib,io,json,sys,unittest
from unittest.mock import patch
import adapters,events,hooks,protocol,recorder as r,report,test_recorder,versions

class Protocol(unittest.TestCase):
    def setUp(self):
        sample=test_recorder.Pilot()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.sample=sample
        self.item=dict(format='trailhistory.event/1',adapter='editor',event='check',
                       session='untrusted-session',turn='turn-123',cwd=str(r.ROOT),
                       check='pytest',exit_code=0)
    def call(self,*args,values=None):
        output=io.StringIO()
        raw=json.dumps(values).encode() if isinstance(values,dict) else values or b''
        with contextlib.redirect_stdout(output),patch.object(sys,'stdin',io.TextIOWrapper(io.BytesIO(raw))):
            r.command(list(args))
        return json.loads(output.getvalue())
    def enable(self):
        data=self.call('adapters','--enable','editor','--json')
        self.assertEqual(data['external'],['editor'])
    def test_capabilities_consistent_no_implicit_probe(self):
        with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError),\
             patch.object(r.host,'open_source',side_effect=AssertionError):
            info=self.call('adapters','--json')
            self.assertEqual(info['format'],'trailhistory.adapters/1')
            self.assertEqual(info['external'],[])
            self.assertEqual(set(info['builtins']),set(adapters.CLIENTS)-{'external'})
            for key,entry in info['builtins'].items():
                self.assertEqual(entry['delivery'],adapters.CLIENTS[key].delivery)
                self.assertEqual(entry['events'],list(hooks.PROJECT_HOOKS.get(key,(0,()))[1]))
            schema=self.call('adapters','--schema')
            self.assertEqual(schema,protocol.schema(events,adapters.CLIENTS))
            self.assertEqual(schema['properties']['format']['const'],self.item['format'])
            self.assertNotIn(str(r.ROOT),json.dumps(info))
            self.assertNotIn(str(r.HOME),json.dumps(info))
    def test_unknown_protocol_rejected_before_any_source_lookup(self):
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError),\
             patch.object(r,'git',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.call('ingest',values=self.item)
            self.enable()
            for extra in (dict(format='trailhistory.event/2'),dict(adapter='codex'),dict(adapter='other'),
                           dict(cwd=str(r.ROOT.parent)),dict(cwd=str(r.ROOT/'excluded')),dict(turn='../a'),
                           dict(exit_code=True),dict(exit_code=10000),dict(session=''),dict(check='pytest; printenv'),
                           dict(_upstream='codex'),dict(event='checkpoint'),dict(event='publish'),dict(prompt='private'),
                           dict(transcript_path='log'),dict(parent_round='f'*10),dict(tool_response={}),dict(unknown='marker')):
                with self.subTest(fields=list(extra)),self.assertRaises(ValueError):
                    self.call('ingest',values=self.item|extra)
            for raw in (b'{',b'['+b'0,'*9000+b'1]',b'{"format":"invalid",'+json.dumps(self.item).encode()[1:]):
                with self.assertRaises(ValueError):self.call('ingest',values=raw)
            for name in ['codex','../x','deepseek','Bad','x'*26,'filesystem','external','manual']:
                with self.assertRaises(ValueError):self.call('adapters','--enable',name)
            self.call('adapters','--disable','editor','--json')
            with self.assertRaises(ValueError):self.call('ingest',values=self.item)
        self.assertEqual(self.sample.base,r.head())
        self.assertFalse((r.HOME/'links').exists())
    def test_external_observations_never_prove_test_success(self):
        self.enable()
        self.sample.f.write_text('updated')
        with patch.object(r,'inventory',side_effect=AssertionError):
            out=self.call('ingest',values=self.item)
            self.assertEqual(out['status'],'recorded')
            self.assertEqual(out['format'],'trailhistory.receipt/1')
            turn=out['round']
            self.assertEqual(r.relationship(turn)['agent'],'external')
            self.assertFalse(r.relationship(turn)['parent_round'])
        row=self.item.copy()
        row.pop('check');row.pop('exit_code')
        row['event']='checkpoint'
        self.assertEqual(self.call('ingest',values=row)['round'],turn)
        self.assertEqual(self.call('ingest',values=row)['status'],'unchanged')
        self.call('ingest',values=self.item|dict(exit_code=None))
        timeline=report.history(r)
        data=versions.analyze(timeline,adapters.CLIENTS)
        self.assertEqual(data['summary']['passed'],0)
        self.assertEqual(data['summary']['unknown'],2)
        self.assertEqual(data['versions'][0]['tests'][0]['evidence'],'reported')
        self.assertEqual(timeline[1]['attribution'],'unknown')
        path=report.build(r,None,r.HOME/'reports')
        for name in ('index.html','timeline.json','quality.json','versions.json','checks.csv'):
            text=(path/name).read_text()
            for marker in ('untrusted-session','turn-123',str(r.ROOT)):
                self.assertNotIn(marker,text)
        text=r.git('log','--format=%B','main')
        self.assertNotIn('untrusted-session',text)
        self.assertNotIn('turn-123',text)
        self.assertNotIn('untrusted-session',json.dumps(r.relationship(turn)))
        self.assertEqual(r.read(path/'quality.json')['tasks'][0]['feedback']['zero'],[])
        self.call('adapters','--enable','another','--json')
        self.assertNotEqual(self.call('ingest',values=self.item|dict(adapter='another'))['round'],turn)
    def test_pause_replacement_and_failure_receipts(self):
        self.enable()
        for marker in ('paused','maintenance','uninstalled'):
            (r.HOME/marker).touch()
            with self.assertRaises(ValueError):self.call('ingest',values=self.item)
            (r.HOME/marker).unlink()
        with patch.dict(r.CFG,identity=[1,2]),self.assertRaises(ValueError):
            self.call('ingest',values=self.item)
        with patch.object(r,'snapshot',side_effect=RuntimeError('failed')),self.assertRaises(RuntimeError):
            self.call('ingest',values=self.item)
        self.assertEqual(r.head(),self.sample.base)
    def test_inactive_store_cannot_be_opted_in(self):
        for flag in ('maintenance','uninstalled'):
            marker=r.HOME/flag
            marker.touch()
            with self.assertRaises(ValueError):self.enable()
            marker.unlink()
        with patch.dict(r.CFG,archived=True),self.assertRaises(ValueError):
            self.enable()
        self.assertFalse((r.HOME/'adapters.json').exists())
    def test_missing_or_non_directory_is_not_an_event_origin(self):
        self.enable()
        for path in (r.ROOT/'pair-lab'/'missing',self.sample.f):
            with self.assertRaises(ValueError):self.call('ingest',values=self.item|dict(cwd=str(path)))
        self.assertEqual(r.head(),self.sample.base)

class Legacy(unittest.TestCase):
    def test_hook_injection_cannot_link_sessions(self):
        for kind in ('codex','deepseek'):
            args=dict(session_id='demo',turn_id='one',hook_event_name='Stop',_native_round='f'*10,
                      _call='forged',_reply_observed=True,_original=dict(kind='codex'),_round='f'*10)
            row=adapters.hook(kind,args,{})
            self.assertFalse(row.get('_call'))
            for key in ('_round','_native_round','_reply_observed','_original'):
                self.assertNotIn(key,row)
    def test_legacy_adapters_cannot_be_replaced_by_raw_external_source(self):
        with self.assertRaises(ValueError):adapters.hook('external',{}, {})
