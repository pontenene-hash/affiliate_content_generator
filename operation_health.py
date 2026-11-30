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
    try:
        free = shutil.disk_usage(path.parent).free
    except OSError:
        free = None
        findings.append('disk_space_unavailable')
    if free is not None and free < min_free_bytes:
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
            if report.get('batch_status') in ('no_enabled_products', 'topics_exhausted'):
                findings.append('no_generation_targets')
            remaining = report.get('unhandled_tasks')
            if type(remaining) is not int or remaining < 0:
                findings.append('unknown_unhandled_tasks')
            elif remaining:
                findings.append('unhandled_tasks')
            for row in report['results']:
                if not isinstance(row, dict) or not isinstance(row.get('status'), str):
                    raise ValueError('Invalid result')
            if any(row['status'] in ('error', 'held_wp_draft', 'manual_link_required') for row in report['results']):
                findings.append('failed_or_held_draft')
            if any(row['status'] in ('quality_review_required', 'research_required') for row in report['results']):
                findings.append('human_review_pending')
        except (ValueError, UnicodeError, OSError):
            findings.append('invalid_run_report')
    return {'status': 'attention' if findings else 'ok', 'findings': findings,
            'free_bytes': free, 'measured_at': now.isoformat(),
            'limitations': 'Local report and disk only. No schedule verification or notification delivery.'}


def render_summary(health):
    """Only known issue codes; never include report text or arbitrary paths."""
    labels = {
        'low_disk_space': '作業領域の空き容量不足',
        'disk_space_unavailable': '空き容量を確認できません',
        'missing_run_report': '実行レポートなし',
        'oversized_run_report': 'レポートが上限を超過',
        'stale_or_future_report': 'レポート日時に異常',
        'batch_stopped': 'バッチが停止',
        'unknown_unhandled_tasks': '未処理件数が不明',
        'unhandled_tasks': '未処理の作業あり',
        'failed_or_held_draft': '失敗または保留の記事あり',
        'human_review_pending': '公開前に確認が必要な記事あり',
        'no_generation_targets': '生成対象がありません',
        'invalid_run_report': 'レポートの形式に異常',
    }
    issues = [labels[code] for code in health.get('findings', []) if code in labels]
    return ('\n## 運用確認\n\n' + ('\n'.join('- ' + issue for issue in issues)
                                      if issues else '確認した範囲で異常なし') +
            '\n\n> この実行のローカル結果です。定期監視・通知や公開承認は行っていません。\n')
