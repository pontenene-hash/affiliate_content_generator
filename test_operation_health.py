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
