"""Choose daily checks from tracked paths. The release suite never uses a diff."""
import os,re,subprocess

# Same named Linux and Windows regression cases for every release candidate.
PORTABLE="""
test_prompt_policy test_prompt_audit test_partial_capture test_mask_tool
test_background test_sources test_health test_task_index test_bound_archive test_sent_reviews
test_scope_update test_publication test_collaboration_graph test_table_theme
test_opencode.OpenCode.test_v1_automatic_input_preserves_pending_turn_child_and_checks
test_opencode.OpenCode.test_v2_automatic_inbox_items_do_not_replace_delivered_turn
test_opencode.OpenCode.test_v2_actual_rows_and_synthetic_background_are_distinct
test_trace_sources.Kimi.test_kimi_hidden_parts_do_not_reappear_on_original_read
test_trace_sources.ZCode.test_ignored_message_or_reply_cannot_become_visible
test_milestones.Collaboration.test_copies_only_generic_project_instructions
test_install_recovery test_quota test_updates
test_installer.Installer.test_full_bundle_repairs_individual_vault_components_with_rollback
test_projects.Projects.test_adding_a_project_after_interrupted_registration_is_scoped_and_idempotent
test_projects.Projects.test_archive_and_restore_retry_preserve_manual_pause_and_hooks
test_watch.Watch.test_windows_status_sharing_races_are_bounded
test_review_batch test_model_review test_capture_export test_evidence.Signals
test_model_evidence test_draft_models test_associations test_discussion test_discussion_clients test_vault test_vault_jobs test_reader_turns
test_segments.Segments.test_discussion_pointers_follow_kept_steps_and_expire_on_clear
test_projects.Projects.test_parallel_names_and_identical_turns_use_distinct_project_codes
test_segments.Segments.test_trim_downgrades_session_preference_to_step_without_resurrecting_it
test_segments.Segments.test_kept_model_steps_follow_rewritten_shas_only
test_segments.Segments.test_removed_receipt_is_not_still_the_model_of_an_unlabelled_step
test_invocations.Invocations.test_receipts_preserve_raw_edges_and_follow_prompt_removal
test_file_guard.Protection.test_filtered_edit_does_not_inherit_previous_public_model
test_versions.Analysis test_versions.Archive.test_recorded_tool_errors_are_not_version_passes_or_sandbox_corrections
""".split()

DOCS={'README.md','CONTRIBUTING.md','AGENT_GUIDE.md','SECURITY.md'}
UI={'artwork.py','languages.py','dashboard.py','tests/test_languages.py','tests/test_table_theme.py'}
SAFETY=['test_privacy','test_sent_reviews','test_recovery','test_vault','test_scope_update',
        'test_vault_jobs.Auto.test_revocation_during_read_prevents_commit',
        'test_safety.Share.test_project_must_still_be_active_after_confirmation',
        'test_projects.Projects.test_parallel_names_and_identical_turns_use_distinct_project_codes']
DISPLAY=['test_table_theme','test_languages','test_redaction_panel']

def changed(root,base):
    if not re.fullmatch('[0-9a-f]{40}',base) or base=='0'*40:return None
    # No path count limit. Deletions and both sides of a rename must participate.
    result=subprocess.run(['git','diff','--no-ext-diff','--no-renames','--name-only','-z',base,'HEAD','--'],
                          cwd=root,capture_output=True)
    if result.returncode:return None
    return {os.fsdecode(p) for p in result.stdout.split(b'\0') if p}

def daily(paths,quick):
    cases=[*quick,*SAFETY]
    if paths and paths<=DOCS:
        level='docs'
    elif paths and paths<=DOCS|UI:
        level='ui'
        cases.extend(DISPLAY)
        if 'dashboard.py' in paths:
            cases.extend(['test_client_options','test_associations','test_health'])
    else:
        level='extended'
        cases.extend([*DISPLAY,'test_client_options',*PORTABLE])
    # A module or class already covers its individual cases.
    unique=dict.fromkeys(cases)
    return level,[c for c in unique if not any(c.startswith(parent+'.') for parent in unique)]
