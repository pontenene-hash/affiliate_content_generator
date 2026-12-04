import copy
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from execution_policy import require_free_api_declaration
from prelaunch_check import inspect_workflows, runtime_fingerprint, build_report

ROOT = Path(__file__).parent


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Network forbidden'))


@pytest.mark.parametrize('value',[None,False,True,'','false','TRUE','yes','1','password=DO_NOT_EXPORT'])
def test_missing_or_ambiguous_free_declaration_blocks_without_echo(value):
    with pytest.raises(RuntimeError) as error:
        require_free_api_declaration(value)
    assert 'DO_NOT_EXPORT' not in str(error.value)


def test_declaration_does_not_claim_billing_was_verified():
    report=require_free_api_declaration('true')
    assert report['declaration_present'] and not report['billing_verified_automatically']
    assert report['network_calls']==0 and not report['publication_approved']


def test_real_workflow_defaults_require_explicit_activation_and_free_declaration():
    rows=inspect_workflows(ROOT)
    assert rows and all(row['passed'] for row in rows)


@pytest.mark.parametrize('mutation,code',[
    ('durable_journal_missing','durable_draft_journal_on_executed_branch'),
    ('automatic_schedule','schedule_requires_separate_activation'),
    ('extra_test','extra_gemini_test_default_off'),
    ('main_ci_missing','offline_ci_covers_main_and_v2'),
    ('guard_after_generation','batch_free_declaration_before_connections'),
    ('guard_disabled','batch_free_declaration_before_connections'),
    ('preview_guard_missing','preview_free_declaration_before_connections')])
def test_unsafe_release_preparation_is_detected(tmp_path,mutation,code):
    dest=tmp_path/'.github/workflows';dest.mkdir(parents=True)
    docs={name:yaml.load((ROOT/'.github/workflows'/name).read_text(),Loader=yaml.BaseLoader)
          for name in ('affiliate_auto.yml','affiliate_v5_test.yml','offline-tests.yml')}
    auto=docs['affiliate_auto.yml'];steps=auto['jobs']['generate']['steps']
    if mutation=='durable_journal_missing':
        next(s for s in steps if s.get('name')=='Generate affiliate drafts and creative prompts')['env'].pop('PONTE_DRAFT_JOURNAL_BACKEND')
    if mutation=='automatic_schedule': auto['jobs']['generate']['if']='true'
    if mutation=='extra_test': auto['on']['workflow_dispatch']['inputs']['test_gemini']['default']='true'
    if mutation=='main_ci_missing': docs['offline-tests.yml']['on']['pull_request']['branches']=['feature-affiliate-v2-validation']
    if mutation=='guard_after_generation':
        guard=next(s for s in steps if s.get('run')=='python execution_policy.py')
        steps.remove(guard);steps.append(guard)
    if mutation=='guard_disabled':
        next(s for s in steps if s.get('run')=='python execution_policy.py')['if']='false'
    if mutation=='preview_guard_missing':
        live=docs['affiliate_v5_test.yml']['jobs']['live-preview']['steps']
        live[:]=[s for s in live if s.get('run')!='python execution_policy.py']
    for name,doc in docs.items():(dest/name).write_text(yaml.safe_dump(doc))
    row=next(r for r in inspect_workflows(tmp_path) if r['code']==code)
    assert row['passed'] is False


def test_registry_does_not_silently_stay_on_v2_after_main_migration():
    data=yaml.load((ROOT/'.github/workflows/affiliate_auto.yml').read_text(),Loader=yaml.BaseLoader)
    steps=[s for s in data['jobs']['generate']['steps'] if 'GITHUB_BRANCH' in s.get('env',{})]
    assert steps and all(s['env']['PONTE_REGISTRY_BRANCH']=='${{ github.ref_name }}' for s in steps)


def test_fingerprint_tracks_runtime_change_but_excludes_generated_reports(tmp_path):
    subprocess.run(['git','init','-q',str(tmp_path)],check=True)
    (tmp_path/'runtime.py').write_text('value=1\n')
    subprocess.run(['git','-C',str(tmp_path),'add','runtime.py'],check=True)
    old=runtime_fingerprint(tmp_path)
    (tmp_path/'prelaunch_report.json').write_text('not an input')
    assert runtime_fingerprint(tmp_path)==old
    (tmp_path/'runtime.py').write_text('value=2\n')
    assert runtime_fingerprint(tmp_path)!=old


def test_fingerprint_includes_installable_wordpress_plugin(tmp_path):
    subprocess.run(['git','init','-q',str(tmp_path)],check=True)
    path=tmp_path/'wordpress/ponte-affiliate-review/plugin.php'
    path.parent.mkdir(parents=True)
    path.write_text('<?php // first version')
    subprocess.run(['git','-C',str(tmp_path),'add','.'],check=True)
    before=runtime_fingerprint(tmp_path)
    path.write_text('<?php // changed approval behavior')
    assert runtime_fingerprint(tmp_path)!=before


def test_report_never_approves_deployment_even_with_passing_offline_checks():
    report=build_report(ROOT)
    assert all(r['passed'] for r in report['checks'])
    assert report['external_checks_not_performed']
    assert report['network_calls']==0
    assert not report['production_deployment_approved'] and not report['publication_approved']
    if report['uncommitted_input_paths']:
        assert report['source_commit'] is None
    else:
        assert report['source_commit']==report['base_commit']
