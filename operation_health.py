"""Offline checks of persisted run reports; no external connections or messages."""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


def inspect(report_path, *, now=None, stale_hours=48, min_free_bytes=100_000_000):
    if type(stale_hours) not in (int, float) or stale_hours <= 0 or type(min_free_bytes) is not int or min_free_bytes < 0:
        raise ValueError('Invalid monitoring thresholds')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Aware time required')
    path = Path(report_path)
    findings = []
    free = shutil.disk_usage(path.parent).free
    if free < min_free_bytes:
        findings.append('low_disk_space')
    if not path.is_file():
        findings.append('missing_run_report')
    elif path.stat().st_size > 5_000_000:
        findings.append('oversized_run_report')
    else:
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(report, dict) or not isinstance(report.get('results'), list):
                raise ValueError('Invalid report schema')
            age = now.timestamp() - path.stat().st_mtime
            if age < -300 or age > stale_hours * 3600:
                findings.append('stale_or_future_report')
            if report.get('batch_status') == 'stopped' or report.get('stop_reason'):
                findings.append('batch_stopped')
            remaining = report.get('unhandled_tasks')
            if type(remaining) is not int or remaining < 0:
                findings.append('unknown_unhandled_tasks')
            elif remaining:
                findings.append('unhandled_tasks')
            for row in report['results']:
                if not isinstance(row, dict) or not isinstance(row.get('status'), str):
                    raise ValueError('Invalid result')
            if any(row['status'] in ('error', 'held_wp_draft') for row in report['results']):
                findings.append('failed_or_held_draft')
        except (ValueError, UnicodeError, OSError):
            findings.append('invalid_run_report')
    return {'status': 'attention' if findings else 'ok', 'findings': findings,
            'free_bytes': free, 'measured_at': now.isoformat(),
            'limitations': 'Local report and disk only. No schedule verification or notification delivery.'}
