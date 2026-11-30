"""Offline summary of exported run-health files; no network or notifications."""
from collections import Counter
from datetime import datetime, timezone


def summarize(records, *, now=None):
    if not isinstance(records, list) or len(records) > 1000:
        raise ValueError('確認結果は1000件以下の配列で指定してください')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('日時にタイムゾーンが必要です')
    accepted, invalid, seen = [], 0, {}
    for record in records:
        try:
            if not isinstance(record, dict) or record.get('status') not in ('ok', 'attention'):
                raise ValueError('status')
            findings = record.get('findings')
            if not isinstance(findings, list) or any(not isinstance(code, str) or not code.isidentifier() for code in findings):
                raise ValueError('findings')
            if (record['status'] == 'ok') != (not findings):
                raise ValueError('status mismatch')
            instant = datetime.fromisoformat(record['measured_at'])
            if instant.tzinfo is None or instant.utcoffset() is None or instant > now:
                raise ValueError('timestamp')
            key = instant.astimezone(timezone.utc).isoformat()
            if key in seen:
                if seen[key] != set(findings):
                    invalid += 1
                continue
            seen[key] = set(findings)
            accepted.append((instant, set(findings)))
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid += 1
    accepted.sort(key=lambda row: row[0])
    counts = Counter(code for _, findings in accepted for code in findings)
    streak = 0
    for _, findings in reversed(accepted):
        if not findings:
            break
        streak += 1
    return {'accepted': len(accepted), 'invalid': invalid, 'issue_counts': dict(sorted(counts.items())),
            'latest_status': 'attention' if accepted and accepted[-1][1] else 'ok' if accepted else 'unknown',
            'latest_findings': sorted(accepted[-1][1]) if accepted else [],
            'consecutive_attention_runs': streak,
            'limitations': '投入された実行結果のみを集計。抜けた実行やスケジュール未発火は検出できません。'}
