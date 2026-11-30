from datetime import datetime, timezone, timedelta
import pytest
from run_controls import AttemptBudget, BudgetExhausted, budget_scope, freshness, batch_overview, active_budget
from provider_metrics import measured

def test_cap_blocks_before_call():
    b=AttemptBudget(1); calls=[]
    with budget_scope(b):
        measured('m', lambda: calls.append(1))
        with pytest.raises(BudgetExhausted): measured('m', lambda: calls.append(2))
    assert calls==[1] and b.report()['remaining']==0
    assert active_budget.get() is None

def test_failure_counts():
    b=AttemptBudget(1)
    with budget_scope(b):
        with pytest.raises(TimeoutError): measured('m', lambda: (_ for _ in ()).throw(TimeoutError()))
    assert b.attempts==1

@pytest.mark.parametrize('limit',[0,-1,True,1.5])
def test_invalid(limit):
    with pytest.raises(ValueError): AttemptBudget(limit)

def test_unlimited():
    b=AttemptBudget(); b.reserve(); assert b.report()['remaining'] is None

@pytest.mark.parametrize('age,change,expected',[(0,'changed','review_changed_source'),(0,'unavailable','review_unavailable_source'),(30,'unchanged','review_due'),(29,'unchanged','recent_check_not_verified'),(-1,'unchanged','review_unknown_date')])
def test_freshness(age,change,expected):
    now=datetime.now(timezone.utc)
    assert freshness((now-timedelta(days=age)).isoformat(),now,change)==expected

def test_missing_date():
    assert freshness(None,datetime.now(timezone.utc),'unchanged')=='review_unknown_date'

def test_overview():
    assert batch_overview([{'status':'draft'},{'status':'error'},{'status':'draft'}])=={'status_counts':{'draft':2,'error':1},'record_count':3,'publication_verified':False}


def test_reported_token_limit_blocks_next_call_and_never_calls_on_unknown_usage():
    from types import SimpleNamespace
    b = AttemptBudget(token_limit=10)
    calls = []
    with budget_scope(b):
        measured('m', lambda: (calls.append(1), SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=10)))[1])
        with pytest.raises(BudgetExhausted):
            measured('m', lambda: calls.append(2))
    assert calls == [1] and b.report()['observed_tokens'] == 10
    unknown = AttemptBudget(token_limit=10)
    with budget_scope(unknown):
        with pytest.raises(BudgetExhausted): measured('m', lambda: SimpleNamespace())
        with pytest.raises(BudgetExhausted): measured('m', lambda: calls.append(3))
    assert calls == [1] and unknown.report()['observed_tokens'] is None
    assert unknown.report()['unknown_usage_attempts'] == 1


def test_token_limit_after_response_stops_with_usage_recorded():
    from types import SimpleNamespace
    from provider_metrics import capture
    b = AttemptBudget(token_limit=4); events = []
    with budget_scope(b), capture(events):
        with pytest.raises(BudgetExhausted):
            measured('m', lambda: SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=5)))
    assert b.report()['observed_tokens'] == 5
    assert events[0]['total_tokens'] == 5
    assert events[0]['status'] != 'ok'


@pytest.mark.parametrize('limit', [0, -1, True, 1.5])
def test_invalid_token_limit(limit):
    with pytest.raises(ValueError): AttemptBudget(token_limit=limit)


def test_failed_request_with_token_limit_stops_fallback_immediately():
    from provider_metrics import capture
    b = AttemptBudget(token_limit=10); events = []
    with budget_scope(b), capture(events):
        with pytest.raises(BudgetExhausted):
            measured('m', lambda: (_ for _ in ()).throw(TimeoutError()))
    assert b.report()['unknown_usage_attempts'] == 1
    assert events[0]['status'] == 'usage_unknown'


@pytest.mark.parametrize('mode,reason', [
    ('attempt', 'generation_attempt_limit_reached'),
    ('token', 'reported_token_limit_reached'),
    ('unknown', 'provider_usage_unknown'),
])
def test_budget_stop_reason_uses_state_not_exception_text(mode, reason):
    budget = AttemptBudget(1, token_limit=10)
    assert budget.exhaustion_reason() is None
    budget.reserve()
    if mode == 'token':
        budget.record_usage(10)
    elif mode == 'unknown':
        with pytest.raises(BudgetExhausted):
            budget.record_usage(None)
    assert budget.exhaustion_reason() == reason
    with pytest.raises(BudgetExhausted):
        budget.reserve()


@pytest.mark.parametrize('mode', ['exact', 'unknown', 'token', 'attempt'])
def test_final_export_budget_stop_is_visible_but_exact_limit_success_is_not_stopped(monkeypatch, tmp_path, mode):
    import auto_pipeline
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PONTE_GENERATION_ATTEMPT_LIMIT', '1')
    monkeypatch.setenv('PONTE_REPORTED_TOKEN_LIMIT', '10')
    def batch(*args):
        try:
            measured('creative', lambda: SimpleNamespace(usage_metadata=SimpleNamespace(
                total_token_count=None if mode == 'unknown' else 11 if mode == 'token' else 10 if mode == 'exact' else 1)))
            if mode == 'attempt':
                measured('creative', lambda: (_ for _ in ()).throw(AssertionError('extra call')))
        except BudgetExhausted:
            pass  # Same conversion to a status string as creative_for_draft.
        return {'processed': 1, 'results': [], 'batch_status': 'processed',
                'unhandled_tasks': 0, 'stop_reason': None}
    monkeypatch.setattr(auto_pipeline, '_run_batch', batch)
    result = auto_pipeline.run_batch(1, preview=True)
    assert result['batch_status'] == ('processed' if mode == 'exact' else 'stopped')
    assert result['provider_metrics']['attempts'] == 1
    if mode != 'exact':
        assert result['stop_reason'] == 'generation_budget_exhausted'
        assert result['stop_detail'] == {
            'unknown': 'provider_usage_unknown', 'token': 'reported_token_limit_reached',
            'attempt': 'generation_attempt_limit_reached'}[mode]
