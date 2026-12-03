"""Offline release preparation checks, never deployment or billing approval."""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml


def runtime_files(root):
    tracked = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z']).decode().split('\0')
    return sorted(p for p in tracked if p and (
        (p.endswith('.py') and '/' not in p and not p.startswith('test'))
        or (p.startswith('.github/workflows/') and p.endswith(('.yml', '.yaml')))
        or (p.startswith('wordpress/ponte-affiliate-review/') and p.endswith('.php'))
        or (p.startswith('requirements') and '/' not in p)))


def runtime_fingerprint(root):
    root = Path(root).resolve()
    hashes = []
    for name in runtime_files(root):
        path = root/name
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Unsafe source path')
        hashes.append([name, hashlib.sha256(path.read_bytes()).hexdigest()])
    return hashlib.sha256(json.dumps(hashes, ensure_ascii=False).encode()).hexdigest()


def inspect_workflows(root):
    root = Path(root)
    def read(name):
        return yaml.load((root/'.github/workflows'/name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    auto, preview, offline = (read(name) for name in ('affiliate_auto.yml','affiliate_v5_test.yml','offline-tests.yml'))
    generate = auto['jobs']['generate']
    steps, live_steps = generate['steps'], preview['jobs']['live-preview']['steps']
    checks = []
    def check(code, passed):
        checks.append({'code':code, 'passed':bool(passed)})
    check('schedule_requires_separate_activation', generate.get('if') ==
          "github.event_name != 'schedule' || vars.PONTE_ENABLE_V2_SCHEDULE == 'true'")
    check('extra_gemini_test_default_off', auto['on']['workflow_dispatch']['inputs']['test_gemini']['default']=='false')
    check('preview_default_off', preview['on']['workflow_dispatch']['inputs']['run_live']['default']=='false')
    check('offline_ci_covers_main_and_v2', all(set(offline['on'][event]['branches']) >=
          {'main','feature-affiliate-v2-validation'} for event in ('push','pull_request')))
    plugin_steps = offline.get('jobs',{}).get('wordpress-plugin',{}).get('steps',[])
    check('wordpress_plugin_executed_in_ci', any(
        s.get('run')=='php wordpress/tests/review_gate_test.php' and 'if' not in s
        for s in plugin_steps))
    for code, rows in [('batch_free_declaration_before_connections',steps),('preview_free_declaration_before_connections',live_steps)]:
        expected_condition = ("github.event_name == 'schedule' || (!inputs.safe_patch_check && !inputs.social_json_fix_check)"
                              if rows is steps else None)
        guards = [i for i,s in enumerate(rows) if s.get('run')=='python execution_policy.py'
                  and s.get('env',{}).get('PONTE_FREE_API_CONFIRMED')=='${{ vars.PONTE_FREE_API_CONFIRMED }}'
                  and s.get('if')==expected_condition]
        consumers = [i for i,s in enumerate(rows) if any(k in s.get('env',{}) for k in ('GEMINI_API_KEY','BRAVE_API_KEY','WP_APP_PASSWORD'))]
        check(code, len(guards)==1 and bool(consumers) and guards[0] < min(consumers))
    schedule = auto['on']['schedule']
    check('requested_eight_am_schedule_preserved', schedule==[{'cron':'0 8 5,15,25 * *','timezone':'Asia/Tokyo'}])
    batch = next(s for s in steps if s.get('name')=='Generate affiliate drafts and creative prompts')
    check('durable_draft_journal_on_executed_branch', all(batch.get('env',{}).get(k)==v for k,v in {
        'PONTE_DRAFT_JOURNAL_BACKEND':'github','GH_HISTORY_TOKEN':'${{ github.token }}',
        'GITHUB_BRANCH':'${{ github.ref_name }}'}.items()))
    check('completion_cooldown_and_generation_limits', all(batch.get('env',{}).get(k)==v for k,v in {
        'PONTE_ARTICLE_INTERVAL_SECONDS':'300','PONTE_ARTICLE_INTERVAL_MODE':'after_completion',
        'PONTE_GENERATION_MIN_INTERVAL_SECONDS':'8','PONTE_GENERATION_ATTEMPT_LIMIT':'80',
        'PONTE_REPORTED_TOKEN_LIMIT':'600000'}.items()))
    try:
        from product_registry import registry_items
        registry_items(json.loads((root/'data/affiliate_products.json').read_text(encoding='utf-8')))
        valid_registry = True
    except (OSError, ValueError, TypeError):
        valid_registry = False
    check('registry_has_unique_ids_and_boolean_states', valid_registry)
    registry_steps = [s for s in steps+live_steps if 'GITHUB_BRANCH' in s.get('env',{})]
    check('registry_branch_matches_active_workflow', bool(registry_steps) and all(
        s['env'].get('PONTE_REGISTRY_BRANCH')==s['env']['GITHUB_BRANCH']=='${{ github.ref_name }}'
        for s in registry_steps))
    return checks


def build_report(root):
    root = Path(root).resolve()
    checks = inspect_workflows(root)
    base = subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    changed = subprocess.check_output(['git','-C',str(root),'diff','--name-only','-z','HEAD','--',
                                       *runtime_files(root)]).decode().strip('\0').split('\0')
    changed = [p for p in changed if p]
    inputs = [p for p in subprocess.check_output(['git','-C',str(root),'diff','--name-only','-z','HEAD','--',
              *runtime_files(root),'data/affiliate_products.json']).decode().split('\0') if p]
    registry = root/'data/affiliate_products.json'
    return {'schema':1, 'checked_at':datetime.now(timezone.utc).isoformat(),
            'source_commit':None if inputs else base, 'base_commit':base,
            'uncommitted_runtime_paths':changed,
            'uncommitted_input_paths':inputs,
            'product_registry_sha256':hashlib.sha256(registry.read_bytes()).hexdigest() if registry.is_file() else None,
            'runtime_fingerprint':runtime_fingerprint(root), 'checks':checks,
            'status':'offline_checks_passed_external_review_required' if all(r['passed'] for r in checks) else 'offline_findings_require_fix',
            'external_checks_not_performed':['provider_free_tier','wordpress_plugin_deployment',
                'wordpress_draft_roundtrip','wordpress_final_content_reapproval',
                'source_fact_and_medical_review','real_media_and_profile_destinations',
                'journal_restore_between_runners','long_running_operation','analytics_connections','production_registry_branch'],
            'network_calls':0, 'production_deployment_approved':False, 'publication_approved':False,
            'limitations':'Static workflow settings and source fingerprint only. Repository variables, billing, credentials, deployment, server behavior and content facts were not verified.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('.'))
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    report = build_report(args.root)
    rendered = json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        with args.output.open('x',encoding='utf-8') as stream:
            stream.write(rendered)
    print(rendered,end='')
    return 0 if all(row['passed'] for row in report['checks']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
