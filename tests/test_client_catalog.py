"""A new surface must not silently expand old grants or require GUI branches."""
import argparse,contextlib,io,json,unittest
from unittest.mock import patch
import recorder as r,test_client_options

class ClientCatalog(unittest.TestCase):
    def setUp(self):
        self.case=test_client_options.Options()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.registry=r.extension('adapters')

    def test_install_and_hook_keys_cover_every_builtin_once(self):
        registry=self.registry
        self.assertEqual(set(registry.hooks()),set(r.extension('hooks').PROJECT_HOOKS))
        self.assertTrue(set(registry.LEGACY_READERS)<=set(registry.readers()))
        surfaces=[k for key in registry.hooks()+registry.optional() for k,_ in registry.surfaces(key)]
        self.assertEqual(len(surfaces),len(set(surfaces)))
        for key in surfaces:self.assertRegex(key,'^[a-z][a-z0-9_-]+$')
        sources=r.extension('sources')
        labels={k for key in registry.readers() for k,_ in registry.surfaces(key)}
        self.assertEqual(set(sources.locations(self.case.base)),labels)
        self.assertEqual(set(sources.index_files(self.case.base)),labels)
        self.assertEqual(set(registry.hooks())|set(registry.optional()),set(registry.CLIENTS)-{'external'})
        parser=argparse.ArgumentParser()
        registry.add_flags(parser)
        for key in registry.hooks()+registry.optional():
            args=parser.parse_args(['--'+key])
            activated=[k for k,v in registry.grants(args).items() if v]+registry.requested_readers(args)
            self.assertEqual(activated,[key])
        self.assertFalse(any(registry.grants(parser.parse_args([])).values()))
        self.assertNotIn('external',vars(parser.parse_args([])))

    def test_new_reader_legacy_scope_and_multiple_entrypoints(self):
        registry=self.registry
        sample=registry.Adapter('cli','reader',title='Example',surfaces=(('example-lab','Lab'),('second-entry','CLI')))
        with patch.dict(registry.CLIENTS,example=sample):
            parser=argparse.ArgumentParser()
            registry.add_flags(parser)
            self.assertEqual(registry.requested_readers(parser.parse_args(['--sources'])),['kimi','zcode'])
            self.assertEqual(registry.requested_readers(parser.parse_args(['--example'])),['example'])
            self.case.marker.touch()
            self.assertNotIn('example',self.case.overview()['optionalClients'])
            self.case.change('--enable','example')
            for key,when in [('example-lab',10),('second-entry',12)]:
                r.write(r.HOME/(key+'.seen'),dict(time=when,action='test',occurred=when,prompt='hidden'))
            with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError), \
                 patch.object(self.case.sources,'index_files',return_value={}) as indexes:
                row=self.case.overview()
                self.assertFalse(indexes.called)
                current=json.loads(self.case.change('--check'))
                indexes.assert_called_once()
            self.assertEqual(row['clientSummary'][-1],{'id':'example','title':'Example','received':12})
            self.assertEqual(row['clientEvents'],{'example-lab':10,'second-entry':12})
            self.assertEqual(current['clients']['second-entry']['surface'],'CLI')
            self.assertEqual(current['clients']['example-lab']['title'],'Example')
            self.assertEqual(current['clients']['example-lab']['setup'],'no-index')
            self.assertNotIn('hidden',str(current))
            self.case.change('--disable','example')
            self.assertNotIn('second-entry',self.case.overview()['clientEvents'])

    def test_an_unknown_optional_client_never_matches_a_kimi_reader(self):
        registry=self.registry
        demo=registry.Adapter('cli','reader',title='Example')
        with patch.dict(registry.CLIENTS,example=demo):
            self.case.change('--enable','example')
            with patch.object(self.case.sources,'kimi',side_effect=AssertionError) as reader:
                instance=self.case.sources.Reader(r,self.case.base/'fake')
                instance.paths={'example':self.case.base/'example'}
                instance.reload()
                instance.poll()
                reader.assert_not_called()
                self.assertTrue((r.HOME/'example.issue').exists())

    def test_optional_hook_bridge_is_opt_in_and_not_a_project_hook(self):
        registry=self.registry
        bridge=registry.Adapter('cli','hook',title='Test Bridge',bridge=True)
        with patch.dict(registry.CLIENTS,relay=bridge):
            self.assertFalse(registry.enabled('relay',{}))
            self.assertNotIn('relay',registry.hooks())
            with contextlib.redirect_stdout(io.StringIO()) as output:
                r.command(['adapters','--schema'])
            self.assertIn('relay',json.loads(output.getvalue())['properties']['adapter']['not']['enum'])
            with self.assertRaises(ValueError):r.command(['adapters','--enable','relay'])
            self.assertFalse((r.HOME/'adapters.json').exists())
            self.assertNotIn('relay',self.case.overview()['optionalClients'])
            self.case.change('--enable','relay')
            self.assertEqual(self.case.overview()['optionalClients'],['relay'])
            evidence=json.loads(self.case.change('--check'))['clients']
            self.assertEqual(evidence['relay']['setup'],'bridge')
            self.assertIsNone(evidence['relay']['received'])
            self.assertFalse(self.case.marker.exists())
            self.case.change('--disable','relay')
            self.assertFalse(r.read(r.BASE/'settings.json')['relay'])
