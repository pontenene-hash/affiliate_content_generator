import json
import os
from datetime import datetime, timezone, timedelta
import pytest
from operation_health import inspect


def test_monitor_detects_stopped_and_low_space(monkeypatch, tmp_path):
    p = tmp_path / 'run.json'
    p.write_text(json.dumps({'results': [{'status': 'error'}], 'batch_status': 'stopped',
                             'stop_reason': 'history_write_failed', 'unhandled_tasks': 3}))
    import operation_health as health
    monkeypatch.setattr(health.shutil, 'disk_usage', lambda _: type('Usage', (), {'free': 2})())
    r = inspect(p, min_free_bytes=3)
    assert {'low_disk_space', 'batch_stopped', 'unhandled_tasks', 'failed_or_held_draft'} <= set(r['findings'])


def test_monitor_missing_corrupt_and_stale(tmp_path):
    p = tmp_path / 'run.json'
    assert 'missing_run_report' in inspect(p, min_free_bytes=0)['findings']
    p.write_text('{')
    assert 'invalid_run_report' in inspect(p, min_free_bytes=0)['findings']
    p.write_text(json.dumps({'results': [], 'batch_status': 'processed', 'unhandled_tasks': 0}))
    old = (datetime.now(timezone.utc) - timedelta(days=3)).timestamp()
    os.utime(p, (old, old))
    assert 'stale_or_future_report' in inspect(p, min_free_bytes=0)['findings']


def test_monitor_clean_and_unknown_not_zero(tmp_path):
    p = tmp_path / 'run.json'
    p.write_text(json.dumps({'results': [{'status': 'draft'}], 'batch_status': 'processed', 'unhandled_tasks': 0}))
    assert inspect(p, min_free_bytes=0)['status'] == 'ok'
    p.write_text(json.dumps({'results': [], 'batch_status': 'processed'}))
    assert 'unknown_unhandled_tasks' in inspect(p, min_free_bytes=0)['findings']


def test_health_summary_omits_unknown_codes_and_user_data():
    from operation_health import render_summary
    result = render_summary({'findings': ['batch_stopped', '<script>secret</script>']})
    assert 'バッチが停止' in result
    assert '<script>' not in result and 'secret' not in result


def test_disk_check_failure_is_reported_without_crash(monkeypatch, tmp_path):
    import operation_health
    def fail(_): raise OSError('disk not available')
    monkeypatch.setattr(operation_health.shutil, 'disk_usage', fail)
    result = inspect(tmp_path / 'missing.json')
    assert {'disk_space_unavailable', 'missing_run_report'} <= set(result['findings'])
    assert result['free_bytes'] is None


def test_actions_summary_shows_health_without_leaking_article_content(monkeypatch, tmp_path):
    import yaml
    from pathlib import Path
    source = Path(__file__).parent / '.github/workflows/affiliate_auto.yml'
    workflow = yaml.load(source.read_text(), Loader=yaml.BaseLoader)
    step = next(x for x in workflow['jobs']['generate']['steps'] if x['name'] == 'Add privacy-safe run summary')
    script = step['run'].split("python - <<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('JOB_STATUS', 'failure')
    target = tmp_path / 'summary.txt'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(target))
    (tmp_path / 'affiliate_run_report.json').write_text(json.dumps({
        'processed': 0, 'results': [{'title': '秘密の商品名', 'status': 'error'}],
        'batch_status': 'stopped', 'stop_reason': 'history_write_failed',
        'unhandled_tasks': 4}), encoding='utf-8')
    exec(compile(script, str(source), 'exec'), {})
    summary = target.read_text()
    assert 'バッチが停止' in summary and '未処理の作業あり' in summary
    assert '秘密の商品名' not in summary
    health_report = json.loads((tmp_path / 'affiliate_health_report.json').read_text())
    assert 'batch_stopped' in health_report['findings']
    assert '秘密の商品名' not in json.dumps(health_report, ensure_ascii=False)


def test_pending_review_and_exhausted_inventory_are_visible(tmp_path):
    p = tmp_path / 'run.json'
    p.write_text(json.dumps({'results': [{'status': 'quality_review_required'}],
                             'batch_status': 'processed', 'unhandled_tasks': 0}))
    r = inspect(p, min_free_bytes=0)
    assert r['findings'] == ['human_review_pending']
    p.write_text(json.dumps({'results': [], 'batch_status': 'topics_exhausted', 'unhandled_tasks': 0}))
    assert 'no_generation_targets' in inspect(p, min_free_bytes=0)['findings']
