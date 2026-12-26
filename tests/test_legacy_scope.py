"""Upgrades may consult existing metadata, never infer a broader selection from disk."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import recorder as r,scope,test_recorder

class Migration(unittest.TestCase):
    def test_first_tree_fast_path_and_shallow_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            old=Mock(HOME=Path(tmp))
            old.git.side_effect=['a'*40,'100644 blob '+'b'*40+'\tsample\0','a'*40,'']
            old.read.return_value={'sample':[]}
            self.assertEqual(scope.migrate({'scope':['sample']},old)['scope_types'],{'sample':'file'})
            self.assertEqual(old.git.call_count,2)
            (old.HOME/'history.git').mkdir()
            (old.HOME/'history.git/shallow').touch()
            with self.assertRaisesRegex(ValueError,'shallow'):scope.migrate({'scope':['sample']},old)
            self.assertEqual(old.git.call_count,4)

    def test_backfill_after_empty_tree_is_one_batched_metadata_lookup(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        tree=r.git('rev-parse','main^{tree}')
        empty=r.git('mktree',stdin=b'')
        base=r.git('commit-tree',empty,'-m','empty')
        backfill=r.git('commit-tree',tree,'-p',base,'-m','restored source')
        r.git('update-ref','refs/heads/main',backfill)
        cfg={'scope':['model.js','pair-lab']}
        with patch.object(r,'git',wraps=r.git) as git,patch.object(r,'inventory',side_effect=AssertionError):
            migrated=scope.migrate(cfg,r)
            self.assertEqual(migrated['scope_types'],{'model.js':'file','pair-lab':'directory'})
            self.assertLessEqual(git.call_count,3)
            self.assertIs(scope.migrate(migrated,r),migrated)
            self.assertLessEqual(git.call_count,3)
        self.assertNotIn('scope_types',cfg)

    def test_missing_contradictory_or_unsafe_evidence_aborts(self):
        for evidence in ['',':000000 100644 0000000 eeeeeee A\0sample\0:000000 100644 0000000 eeeeeee A\0sample/x.py\0',
                         ':000000 120000 0000000 eeeeeee A\0sample\0']:
            with self.subTest(meta=evidence[:16]),tempfile.TemporaryDirectory() as tmp:
                old=Mock(HOME=Path(tmp))
                old.git.side_effect=['a'*40,'',evidence]
                old.read.return_value={'sample':[]}
                with self.assertRaises(ValueError):scope.migrate({'scope':['sample']},old)

    def test_retained_first_tree_refuses_link_or_submodule(self):
        for mode in ('120000 blob','160000 commit'):
            old=Mock(HOME=Path('archive'))
            old.git.side_effect=['a'*40,mode+' '+'b'*40+'\tsample\0']
            old.read.return_value={'sample':[]}
            with self.assertRaises(ValueError):scope.migrate({'scope':['sample']},old)
