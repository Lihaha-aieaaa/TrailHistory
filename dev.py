"""Run quick checks, or name specific unittest modules or cases (e.g. test_quality.Signals)."""
import argparse,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import host,test_suite

QUICK=['test_updates','test_release','test_prompt_policy','test_partial_capture','test_quality',
       'test_milestones.Collaboration.test_copies_only_generic_project_instructions',
       'test_evidence.Signals','test_versions.Analysis','test_model_evidence','test_draft_models',
       'test_invocations.Invocations.test_receipts_preserve_raw_edges_and_follow_prompt_removal',
       'test_associations.AssociationTests.test_interrupted_opt_out_cannot_restore_old_model_on_future_only_enable',
       'test_mask_tool','test_review_batch','test_model_review','test_prompt_audit',
       'test_capture_options.CaptureOptions.test_validated_extensions',
       'test_privacy.Diagnose.test_selective_no_dump_or_writes',
       'test_recorder.Pilot.test_local_reviewed_lines']

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tests',nargs='*',metavar='test_name')
    tests=parser.parse_args(argv).tests
    if sys.version_info<(3,10):raise SystemExit('Use Python 3.10 or newer.')
    try:
        host.find_tool('git')
        scanner=host.find_tool('gitleaks')
    except RuntimeError as err:
        raise SystemExit(str(err)+'. See CONTRIBUTING.md for prerequisites.') from None
    if not tests:
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            tools=subprocess.run([sys.executable,'-IB',ROOT/'tests/development.py'],
                                 cwd=home,env=test_suite.environment(home))
        if tools.returncode:return tools.returncode
    result=test_suite.run(ROOT,scanner,tests or QUICK)
    sys.stdout.buffer.write(result.stdout)
    return result.returncode

if __name__=='__main__':sys.exit(main())
