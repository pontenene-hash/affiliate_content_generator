from datetime import datetime, timedelta, timezone
import pytest
from health_history import summarize

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def sample(day, findings):
    return {'status': 'attention' if findings else 'ok', 'findings': findings,
            'measured_at': (NOW - timedelta(days=day)).isoformat()}


def test_order_duplicate_streak_and_missing_is_not_claimed():
    rows = [sample(2, ['unhandled_tasks']), sample(0, ['batch_stopped']),
            sample(1, []), sample(0, ['batch_stopped'])]
    result = summarize(rows, now=NOW)
    assert result['accepted'] == 3 and result['invalid'] == 0
    assert result['latest_status'] == 'attention' and result['consecutive_attention_runs'] == 1
    assert result['issue_counts']['batch_stopped'] == 1
    assert '未発火は検出できません' in result['limitations']


def test_invalid_or_future_is_unknown_not_success():
    rows = [sample(-1, ['error']), {'status': 'ok', 'findings': ['error'],
                                   'measured_at': NOW.isoformat()}, {'status': 'ok',
                                   'findings': [], 'measured_at': 'invalid'}]
    result = summarize(rows, now=NOW)
    assert result['accepted'] == 0 and result['invalid'] == 3
    assert result['latest_status'] == 'unknown'


def test_invalid_input_limit():
    with pytest.raises(ValueError): summarize([{}] * 1001, now=NOW)


def test_conflicting_duplicate_is_counted_invalid():
    a = sample(0, ['batch_stopped'])
    b = sample(0, [])
    result = summarize([a, b], now=NOW)
    assert result['accepted'] == 1 and result['invalid'] == 1
    assert result['latest_status'] == 'attention'
