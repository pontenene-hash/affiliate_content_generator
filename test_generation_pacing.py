from types import SimpleNamespace

import pytest

from generation_pacing import Pacer, pacing_scope, active_pacer
from provider_metrics import measured, capture
from run_controls import AttemptBudget, BudgetExhausted, budget_scope


@pytest.fixture(autouse=True)
def isolated_environment():
    import os
    from unittest.mock import patch
    with patch.dict(os.environ):
        yield


def test_spacing_uses_elapsed_time_and_records_wait_without_real_sleep():
    clock = [0.0]
    waits, starts, events = [], [], []
    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds
    def call():
        starts.append(clock[0])
        clock[0] += 3
        return SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=10))
    with pacing_scope(Pacer(8, clock=lambda: clock[0], sleeper=sleep)), capture(events):
        for _ in range(3):
            measured('mock', call)
    assert starts == [0, 8, 16] and waits == [5, 5]
    assert [e['wait_seconds'] for e in events] == [0, 5, 5]
    assert active_pacer.get() is None


def test_unknown_usage_prevents_wait_and_next_request():
    waits = []
    with pacing_scope(Pacer(8, clock=lambda: 0, sleeper=waits.append)), budget_scope(AttemptBudget(token_limit=10)):
        with pytest.raises(BudgetExhausted):
            measured('mock', lambda: SimpleNamespace())
        with pytest.raises(BudgetExhausted):
            measured('mock', lambda: (_ for _ in ()).throw(AssertionError('extra call')))
    assert waits == []


@pytest.mark.parametrize('value', [-1, 61, float('nan'), float('inf'), True])
def test_invalid_spacing(value):
    with pytest.raises(ValueError):
        Pacer(value)


@pytest.mark.parametrize('value', ['0', '7', '61', 'nan', 'inf'])
def test_preview_spacing_cannot_be_disabled_or_unbounded(monkeypatch, value):
    from run_live_preview import configure_preview_limits
    monkeypatch.setenv('PONTE_GENERATION_MIN_INTERVAL_SECONDS', value)
    with pytest.raises(ValueError):
        configure_preview_limits(5)


@pytest.mark.parametrize('interval', [300, 600])
def test_five_articles_start_on_requested_interval_without_real_wait(interval):
    from generation_pacing import ArticleSchedule
    now = [0.0]
    waits, starts = [], []
    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds
    schedule = ArticleSchedule(interval, mode='start_to_start', clock=lambda: now[0], sleeper=sleep)
    for _ in range(5):
        schedule.wait()
        starts.append(now[0])
        now[0] += 55
    assert starts == [interval*i for i in range(5)]
    assert waits == [interval-55] * 4


def test_slow_article_does_not_add_unnecessary_delay():
    from generation_pacing import ArticleSchedule
    now = [0]
    schedule = ArticleSchedule(300, mode='start_to_start', clock=lambda: now[0], sleeper=lambda _: (_ for _ in ()).throw(AssertionError('unneeded wait')))
    schedule.wait()
    now[0] = 350
    assert schedule.wait() == 0


def test_preview_default_five_minute_interval(monkeypatch):
    import os
    from run_live_preview import configure_preview_limits
    monkeypatch.delenv('PONTE_ARTICLE_INTERVAL_SECONDS', raising=False)
    configure_preview_limits(5)
    assert os.environ['PONTE_ARTICLE_INTERVAL_SECONDS'] == '300'
    assert os.environ['PONTE_ARTICLE_INTERVAL_MODE'] == 'after_completion'


@pytest.mark.parametrize('duration,interval', [(55, 300), (650, 300), (55, 600)])
def test_cooldown_starts_after_completion_even_when_repairs_take_longer(duration, interval):
    from generation_pacing import ArticleSchedule
    now, waits, starts = [0.0], [], []
    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds
    schedule = ArticleSchedule(interval, clock=lambda: now[0], sleeper=sleep)
    for _ in range(5):
        schedule.wait()
        starts.append(now[0])
        now[0] += duration
        schedule.finish()
    assert starts == [(duration+interval)*i for i in range(5)]
    assert waits == [interval] * 4  # No wait before the first or after the last.


def test_completion_is_required_before_starting_next_article():
    from generation_pacing import ArticleSchedule
    schedule = ArticleSchedule(300, clock=lambda: 0, sleeper=lambda _: None)
    schedule.wait()
    with pytest.raises(RuntimeError, match='has not finished'):
        schedule.wait()


def test_invalid_article_mode_is_rejected():
    from generation_pacing import ArticleSchedule
    with pytest.raises(ValueError):
        ArticleSchedule(300, mode='unknown')
