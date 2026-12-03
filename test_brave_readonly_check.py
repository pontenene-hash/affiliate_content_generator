import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

from brave_readonly_check import inspect_connection, QUERY


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Network forbidden'))


def settings():return {'BRAVE_API_KEY':'NEVER_EXPORT','PONTE_BRAVE_FREE_CREDITS_CONFIRMED':'true'}


def response(code=200,data=None):
    r=Mock(status_code=code,content=b'{}',json=lambda:data if data is not None else {
        'web':{'results':[{'title':'Official documentation','url':'https://example.com/docs','description':'PRIVATE_RESULT'}]}})
    if code>=400:r.raise_for_status.side_effect=requests.HTTPError('NEVER_EXPORT')
    return r


def test_actual_parser_issues_one_fixed_request_and_exports_no_key_or_result():
    import auto_pipeline
    previous=auto_pipeline.requests,auto_pipeline.config
    http=Mock();http.get.return_value=response()
    r=inspect_connection(settings(),http)
    assert r['status']=='one_search_passed' and r['search_requests_attempted']==1
    assert r['generation_api_calls']==r['wordpress_requests']==0
    assert not r['billing_verified_automatically'] and not r['publication_approved']
    assert (auto_pipeline.requests,auto_pipeline.config)==previous
    http.get.assert_called_once()
    kw=http.get.call_args.kwargs
    assert kw['params']=={'q':QUERY,'count':1,'country':'JP','search_lang':'jp'}
    assert kw['allow_redirects'] is False and kw['timeout']==(5,20)
    assert all(x not in json.dumps(r) for x in ('NEVER_EXPORT','PRIVATE_RESULT','Official documentation','example.com'))


@pytest.mark.parametrize('code',[302,401,403,402,429,500])
def test_error_or_redirect_is_not_retried_or_exported(code):
    http=Mock();http.get.return_value=response(code)
    r=inspect_connection(settings(),http)
    assert r['status']=='search_connection_review_required' and r['http_status']==code
    assert r['search_requests_attempted']==http.get.call_count==1
    assert 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('error',[requests.Timeout('NEVER_EXPORT'),ValueError('NEVER_EXPORT')])
def test_uncertain_request_stops_without_retry(error):
    http=Mock();http.get.side_effect=error
    r=inspect_connection(settings(),http)
    assert r['status']=='search_connection_review_required' and http.get.call_count==1
    assert 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('mutation',['key','free','ambiguous_free'])
def test_missing_confirmation_or_key_prevents_connection(mutation):
    s=settings()
    if mutation=='key':s['BRAVE_API_KEY']=''
    if mutation=='free':s.pop('PONTE_BRAVE_FREE_CREDITS_CONFIRMED')
    if mutation=='ambiguous_free':s['PONTE_BRAVE_FREE_CREDITS_CONFIRMED']=True
    http=Mock();r=inspect_connection(s,http)
    assert r['search_requests_attempted']==0
    http.get.assert_not_called()


@pytest.mark.parametrize('data',[None,{},[],{'web':{'results':[]}}, {'web':{'results':[{'title':'','url':'http://example.com'}]}}])
def test_malformed_or_empty_results_do_not_report_success(data):
    http=Mock();r=response();r.json=lambda:data;http.get.return_value=r
    result=inspect_connection(settings(),http)
    assert result['status']=='search_connection_review_required' and http.get.call_count==1


def test_workflow_has_exact_parent_marker_first_attempt_and_no_other_provider_secrets():
    doc=yaml.load((Path(__file__).parent/'.github/workflows/brave_readonly_check.yml').read_text(),Loader=yaml.BaseLoader)
    assert doc['on']=={'push':{'branches':['feature-affiliate-v2-validation']}}
    job=doc['jobs']['one-search'];condition=job['if']
    assert "github.run_attempt == '1'" in condition
    assert "github.event.before == 'a6bc765e30b6c6acca87dbfa4ece8c83774e7a8c'" in condition
    assert "github.event.head_commit.message == 'PONTE_ONE_BRAVE_SEARCH_20261203'" in condition
    secret_steps=[s for s in job['steps'] if 'env' in s]
    assert len(secret_steps)==1
    env=secret_steps[0]['env']
    assert env['BRAVE_API_KEY']=='${{ secrets.BRAVE_API_KEY }}'
    assert not any('WP_' in k or 'GEMINI' in k for k in env)
