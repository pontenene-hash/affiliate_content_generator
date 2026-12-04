import json
from unittest.mock import Mock

import pytest

from wordpress_preflight import inspect_connection, FEATURES

SETTINGS = {'WP_SITE_URL':'https://ponte-nene.net','WP_USERNAME':'PRIVATE_WRITER',
            'WP_APP_PASSWORD':'PRIVATE_PASSWORD','GEMINI_API_KEY':'PRIVATE_API_KEY'}
GATE = dict.fromkeys(FEATURES,True) | {'version':'0.4.4'}
USER = {'id':7,'roles':['contributor'],'capabilities':{'edit_posts':True}}


def response(value,code=200):
    return Mock(status_code=code,content=b'fixture JSON',json=lambda:value)


def http(gate=None,user=None):
    mock = Mock()
    mock.get.side_effect = [gate or response(GATE),user or response(USER)]
    return mock


def inspect(settings=SETTINGS,client=None,validator=lambda url:url):
    return inspect_connection(settings,client or http(),validator)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *args:pytest.fail('Unexpected network'))


def test_read_only_success_has_only_two_gets_and_no_approval_or_billing_claim():
    client = http()
    report = inspect(client=client)
    assert report['status']=='read_only_preflight_passed'
    assert report['requests_attempted']==2 and report['write_requests']==0
    assert report['draft_writer_verified'] and report['plugin_version']=='0.4.4'
    assert report['gemini_key_configured'] and not report['gemini_project_binding_verified']
    assert not report['provider_billing_verified'] and not report['publication_approved']
    client.post.assert_not_called();client.put.assert_not_called();client.delete.assert_not_called()
    assert all(call.kwargs['allow_redirects'] is False and call.kwargs['timeout']==15 for call in client.get.call_args_list)
    rendered = json.dumps(report)
    assert not any(value in rendered for value in SETTINGS.values())


@pytest.mark.parametrize('name',['WP_SITE_URL','WP_USERNAME','WP_APP_PASSWORD'])
def test_missing_setting_does_not_connect(name):
    client = http();settings = dict(SETTINGS);settings[name] = ''
    report = inspect(settings,client)
    assert name in report['missing_settings'] and report['requests_attempted']==0
    client.get.assert_not_called()


@pytest.mark.parametrize('url',['http://ponte-nene.net','https://other.example',
    'https://ponte-nene.net@evil.example','https://ponte-nene.net:8443','https://ponte-nene.net/other',
    'https://127.0.0.1','https://ponte-nene.net/?token=PRIVATE_TOKEN','https://ponte-nene.net/#fragment'])
def test_unexpected_destination_is_rejected_before_credentials_are_sent(url):
    client = http();report = inspect(dict(SETTINGS,WP_SITE_URL=url),client)
    assert report['findings']==['wordpress_destination_invalid']
    client.get.assert_not_called()


def test_dns_validation_failure_does_not_connect():
    client = http()
    def reject(url): raise ValueError('PRIVATE_PASSWORD')
    report = inspect(client=client,validator=reject)
    client.get.assert_not_called()
    assert 'PRIVATE_PASSWORD' not in json.dumps(report)


@pytest.mark.parametrize('code',[301,302,401,403,404,500])
def test_http_error_is_recorded_without_body_or_redirect(code):
    client = http(gate=response({'password':'PRIVATE_RESPONSE'},code))
    report = inspect(client=client)
    assert report['status']=='connection_review_required' and report['gate_http_status']==code
    assert report['requests_attempted']==2 and report['draft_writer_verified']
    assert 'PRIVATE_RESPONSE' not in json.dumps(report)


def test_admin_can_be_diagnosed_even_when_gate_returns_403():
    admin = {'id':1,'roles':['administrator'],'capabilities':{'edit_posts':True,'manage_options':True}}
    report = inspect(client=http(gate=response({},403),user=response(admin)))
    assert 'writer_not_draft_only' in report['findings'] and not report['draft_writer_verified']


@pytest.mark.parametrize('flag',[None,False,1,'true'])
def test_old_or_ambiguous_content_bound_gate_is_not_ready(flag):
    report = inspect(client=http(gate=response(dict(GATE,content_bound_approval=flag))))
    assert 'gate_features_missing' in report['findings']


def test_failures_do_not_export_provider_exception_or_user_identity():
    client = http()
    client.get.side_effect = [RuntimeError('PRIVATE_PASSWORD'),response({'name':'PRIVATE_WRITER','id':True})]
    report = inspect(client=client)
    assert report['status']=='connection_review_required'
    assert 'PRIVATE_' not in json.dumps(report)


def test_oversized_body_is_not_parsed():
    large = response(GATE);large.content = b'x'*65537;large.json = Mock()
    report = inspect(client=http(gate=large))
    large.json.assert_not_called()
    assert 'gate_read_failed' in report['findings']


def test_dispatch_mode_is_explicit_draft_only_and_uses_existing_secret_names():
    from pathlib import Path
    import yaml
    doc = yaml.load((Path(__file__).parent/'.github/workflows/affiliate_v5_test.yml').read_text(),Loader=yaml.BaseLoader)
    assert doc['on']['workflow_dispatch']['inputs']['wordpress_preflight']['default']=='false'
    job = doc['jobs']['wordpress-preflight']
    assert "inputs.wordpress_preflight == true" in job['if']
    assert "inputs.run_live != true" in job['if'] and "inputs.source_probe != true" in job['if']
    step = next(s for s in job['steps'] if s.get('run','').startswith('python wordpress_preflight.py'))
    assert step['env']['WP_SITE_URL']=='${{ secrets.WP_URL }}'
    assert 'BRAVE_API_KEY' not in step['env']
    guard = next(s for s in doc['jobs']['test-v5']['steps'] if s['name']=='Reject mixed WordPress preflight mode')
    assert guard['if']=='inputs.wordpress_preflight == true && (inputs.source_probe == true || inputs.run_live == true)'
