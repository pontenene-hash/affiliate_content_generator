import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from gemini_connection_check import inspect_connection, MODEL, PROMPT


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Network forbidden'))


def settings():return {'GEMINI_API_KEY':'NEVER_EXPORTwkPA','PONTE_GEMINI_FREE_KEY_CONFIRMED':'true'}


def factory(text='OK',usage=None,error=None):
    client=Mock()
    if error:client.models.generate_content.side_effect=error
    else:client.models.generate_content.return_value=SimpleNamespace(text=text,usage_metadata=usage)
    return Mock(return_value=client),client


def test_one_short_request_uses_shared_retry_limit_and_never_exports_key():
    usage=SimpleNamespace(prompt_token_count=8,candidates_token_count=1,total_token_count=9)
    f,c=factory(usage=usage);r=inspect_connection(settings(),f)
    assert r['status']=='one_gemini_reply_passed' and r['gemini_generation_requests_attempted']==1
    assert r['reply_matches'] and r['key_suffix_matches_observed']
    assert r['input_tokens']==8 and r['output_tokens']==1 and r['total_tokens']==9
    assert r['article_generations']==r['search_requests']==r['wordpress_requests']==0
    assert not r['provider_billing_verified_automatically'] and not r['publication_approved']
    assert r['key_suffix_is_not_full_key_verification']
    f.assert_called_once()
    assert f.call_args.kwargs['http_options']['retry_options']['attempts']==1
    assert f.call_args.kwargs['http_options']['timeout']==120000
    c.models.generate_content.assert_called_once()
    kw=c.models.generate_content.call_args.kwargs
    assert kw['model']==MODEL and kw['contents']==PROMPT
    assert kw['config'].max_output_tokens==32 and kw['config'].candidate_count==1
    assert kw['config'].thinking_config.thinking_level.value=='MINIMAL'
    assert not kw['config'].tools and not kw['config'].cached_content
    c.models.list.assert_not_called();c.close.assert_called_once()
    assert 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('code',[400,401,403,404,429,500,503])
def test_provider_error_never_retries_or_uses_another_model(code):
    error=RuntimeError('NEVER_EXPORT');error.code=code
    f,c=factory(error=error);r=inspect_connection(settings(),f)
    assert r['status']=='gemini_connection_requires_review' and r['http_status']==code
    assert r['gemini_generation_requests_attempted']==c.models.generate_content.call_count==1
    c.models.list.assert_not_called();c.close.assert_called_once()
    assert 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('text',[None,'','Expected text: OK','NEVER_EXPORT','NO'])
def test_empty_or_unexpected_reply_is_not_silently_accepted(text):
    f,c=factory(text);r=inspect_connection(settings(),f)
    assert r['status']=='gemini_reply_requires_review' and c.models.generate_content.call_count==1
    assert not r['reply_matches'] and 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('mutation',['key','free','ambiguous_free','suffix'])
def test_missing_declaration_or_wrong_observed_key_stops_without_request(mutation):
    s=settings()
    if mutation=='key':s['GEMINI_API_KEY']=''
    if mutation=='free':s.pop('PONTE_GEMINI_FREE_KEY_CONFIRMED')
    if mutation=='ambiguous_free':s['PONTE_GEMINI_FREE_KEY_CONFIRMED']=True
    if mutation=='suffix':s['GEMINI_API_KEY']='NEVER_EXPORT-other'
    f=Mock();r=inspect_connection(s,f)
    assert r['status']=='configuration_required' and r['gemini_generation_requests_attempted']==0
    f.assert_not_called()


def test_missing_usage_does_not_become_zero():
    f,c=factory();r=inspect_connection(settings(),f)
    assert r['total_tokens'] is None and r['input_tokens'] is None and r['output_tokens'] is None


def test_client_setup_failure_does_not_count_as_generation():
    f=Mock(side_effect=ValueError('NEVER_EXPORT'));r=inspect_connection(settings(),f)
    assert r['gemini_generation_requests_attempted']==0 and 'NEVER_EXPORT' not in json.dumps(r)


def test_workflow_requires_exact_parent_marker_first_attempt_and_only_gemini_key():
    doc=yaml.load((Path(__file__).parent/'.github/workflows/gemini_connection_check.yml').read_text(),Loader=yaml.BaseLoader)
    assert doc['on']=={'push':{'branches':['feature-affiliate-v2-validation']}}
    job=doc['jobs']['one-short-reply'];condition=job['if']
    assert "github.run_attempt == '1'" in condition
    assert "github.event.before == 'cfbfb3c0068d64cc370d1e05f77e266c78130e94'" in condition
    assert "github.event.head_commit.message == 'PONTE_ONE_GEMINI_REPLY_20261203'" in condition
    secret_steps=[s for s in job['steps'] if 'env' in s]
    assert len(secret_steps)==1
    env=secret_steps[0]['env'];assert env['GEMINI_API_KEY']=='${{ secrets.GEMINI_API_KEY }}'
    assert not any('WP_' in k or 'BRAVE' in k for k in env)
