"""Offline inspection of saved previews. Never generates content or connects to services."""
import json
from collections import Counter
from pathlib import Path

from batch_safety import atomic_json, atomic_text
from operation_dashboard import build_dashboard, render_html, stop_detail_label
from stage31_45 import preview_limit, validate_preview, validate_preview_identity
from stage44_operations import preview_manifest, verify_manifest


def finalize_preview(root, result, limit):
    """Keep a content-free diagnostic even when a partial preview is rejected."""
    limit = preview_limit(limit)
    root = Path(root)
    dest = root / 'preview_outputs'
    if dest.is_symlink():
        raise ValueError('Unsafe preview output directory')
    dest.mkdir(parents=True, exist_ok=True)
    manifest_path = dest / 'manifest.json'
    # Never leave a manifest from an earlier successful check beside a failed one.
    manifest_path.unlink(missing_ok=True)
    if not isinstance(result, dict) or not isinstance(result.get('results', []), list):
        result = {}
    checks = []
    manifest = None
    for code, validate in (
        ('artifacts_incomplete', lambda: validate_preview(result, limit, root)),
        ('identity_mismatch', lambda: validate_preview_identity(result, limit, root)),
    ):
        try:
            validate()
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
            checks.append(code)
            break
    if not checks:
        try:
            manifest = preview_manifest(root, result, limit)
            verify_manifest(root, manifest)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            checks.append('manifest_invalid')
    rows = result.get('results', []) if isinstance(result, dict) else []
    if not isinstance(rows, list):
        rows = []
    allowed = {'preview_only', 'error', 'research_required', 'manual_link_required'}
    statuses = Counter(row.get('status') if isinstance(row.get('status'), str) and row.get('status') in allowed else 'unexpected_status'
                       for row in rows if isinstance(row, dict))
    summary = {
        'schema': 1, 'requested': limit, 'attempted': len(rows),
        'artifact_complete': not checks, 'validation_codes': checks,
        'status_counts': dict(statuses),
        'stop_detail': result.get('stop_detail') if stop_detail_label(result.get('stop_detail')) else None,
        'article_reviews': [{
            'index': entry['index'], 'article_review': entry['article_review'],
            'creative_flags': entry['creative_flags'],
        } for entry in manifest['articles']] if manifest and not checks else [],
        'human_review_required': True, 'publication_approved': False,
        'actual_cost': None,
    }
    anonymous = [dict(row, title=f'記事{index}') if isinstance(row, dict)
                 else {'title': f'記事{index}', 'status': 'invalid_result'}
                 for index, row in enumerate(rows, 1)]
    board = build_dashboard({'results': anonymous, 'stop_detail': summary['stop_detail']})
    # Status codes are untrusted report fields; don't echo arbitrary text into exports.
    board['status_counts'] = summary['status_counts']
    for row in board['attention']:
        if row['status'] not in allowed:
            row['status'] = 'unexpected_status'
    atomic_json(dest / 'validation_report.json', summary)
    state = '成果物が揃いました。文章品質と根拠の確認は別途必要です。' if not checks else '成果物の検証が完了していません。保存済みデータと失敗内容を確認してください。'
    html = render_html(board).replace('<h2>処理結果</h2>', '<p>' + state + '</p><h2>処理結果</h2>')
    atomic_text(dest / 'dashboard.html', html)
    if not checks:
        atomic_json(manifest_path, manifest)
    return summary


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--limit', required=True, type=preview_limit)
    args = parser.parse_args()
    try:
        result = json.loads((args.root / 'preview_outputs/run_report.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        result = {}
    summary = finalize_preview(args.root, result, args.limit)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary['artifact_complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
