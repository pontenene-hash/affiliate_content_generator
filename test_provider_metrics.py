from types import SimpleNamespace as S
import pytest
from provider_metrics import capture, measured, report

def test_usage():
    events=[]
    with capture(events):
        measured('lite',lambda:S(usage_metadata=S(prompt_token_count=5,candidates_token_count=7,total_token_count=12)))
    assert report(events)['total_tokens']==12
    assert report(events)['actual_cost'] is None

def test_unknown():
    events=[]
    with capture(events): measured('lite',lambda:S())
    assert report(events)['total_tokens'] is None

def test_error():
    events=[]
    with capture(events), pytest.raises(TimeoutError):
        measured('lite',lambda: (_ for _ in ()).throw(TimeoutError()))
    assert events[0]['status']=='transient'
    assert report(events)['total_tokens'] is None

def test_isolation():
    a=[]; b=[]
    with capture(a):
        with capture(b): measured('lite',lambda:S())
        measured('other',lambda:S())
    assert a[0]['model']=='other' and b[0]['model']=='lite'


def test_propagated_reused_article_sink_does_not_duplicate_prior_calls():
    batch, article = [], []
    with capture(batch):
        for _ in range(2):
            with capture(article, propagate=True):
                measured('lite', lambda: S(usage_metadata=S(total_token_count=7)))
        measured('creative', lambda: S(usage_metadata=S(total_token_count=3)))
    assert len(article) == 2 and len(batch) == 3
    assert report(batch)['known_total_tokens'] == 17


@pytest.mark.parametrize('code,kind', [(401, 'authorization'), (429, 'rate_limit'),
                                      (503, 'transient'), (400, 'request_error')])
def test_provider_failure_retained_when_unknown_usage_stops_budget(code, kind):
    from run_controls import AttemptBudget, BudgetExhausted, budget_scope
    error = RuntimeError('api_key=DO_NOT_EXPORT https://private.example/token')
    error.code = code
    events = []
    with capture(events), budget_scope(AttemptBudget(token_limit=10)), pytest.raises(BudgetExhausted):
        measured('lite', lambda: (_ for _ in ()).throw(error))
    assert events[0]['status'] == 'usage_unknown'
    assert events[0]['failure_kind'] == kind and events[0]['http_status'] == code
    assert 'DO_NOT_EXPORT' not in str(report(events))


def test_response_missing_usage_does_not_invent_provider_failure():
    from run_controls import AttemptBudget, BudgetExhausted, budget_scope
    events = []
    with capture(events), budget_scope(AttemptBudget(token_limit=10)), pytest.raises(BudgetExhausted):
        measured('lite', lambda: S())
    assert events[0]['status'] == 'usage_unknown'
    assert events[0]['failure_kind'] is None and events[0]['http_status'] is None


@pytest.mark.parametrize('transport', ['requests_timeout', 'requests_connection', 'httpx_timeout', 'httpx_network'])
def test_transport_errors_are_classified_without_messages(transport):
    import requests
    import httpx
    errors = {'requests_timeout': requests.Timeout,
              'requests_connection': requests.ConnectionError,
              'httpx_timeout': httpx.ReadTimeout, 'httpx_network': httpx.ConnectError}
    events = []
    with capture(events), pytest.raises(errors[transport]):
        measured('lite', lambda: (_ for _ in ()).throw(errors[transport]('DO_NOT_EXPORT')))
    assert events[0]['failure_kind'] == 'transient'
    assert events[0]['http_status'] is None
    assert 'DO_NOT_EXPORT' not in str(events)
