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
