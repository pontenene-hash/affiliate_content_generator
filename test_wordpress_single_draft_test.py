"""Behavioral checks of single-draft bounds without network."""
import copy
import json
from pathlib import Path

import pytest

from test_wordpress_draft_safety import FakeWordPress
from wordpress_single_draft_test import ACK, BASE, BODY, PAYLOAD, LimitedTransport, run_test

SETTINGS = {'WP_SITE_URL':BASE,'WP_USERNAME':'writer',
            'WP_APP_PASSWORD':'secret-NOT-FOR-EXPORT','PONTE_LIVE_DRAFT_TEST':ACK}


class HeldWordPress(FakeWordPress):
    def __init__(self):
        super().__init__()
        self.gate['version'] = '0.4.4'
        self.hold = 'needs_review'

    def post(self, url, **kwargs):
        response = super().post(url, **kwargs)
        self.rows[42]['meta'] = {'_ponte_affiliate_review':self.hold}
        return response


@pytest.fixture
def fake(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Actual network forbidden'))
    return HeldWordPress()


def run(fake,tmp_path,settings=None):
    return run_test(SETTINGS if settings is None else settings,fake,lambda u:u,tmp_path/'journal')


def test_exact_single_held_draft_and_get_only_retry(fake,tmp_path):
    result = run(fake,tmp_path)
    assert result['status']=='held_draft_confirmed'
    assert result['read_requests']==3 and result['write_requests']==1
    assert result['draft_id']==42 and result['review_status']=='needs_review'
    assert fake.posts==[PAYLOAD] and fake.rows[42]['content']['raw']==BODY
    assert result['generation_api_calls']==result['search_api_calls']==0
    assert result['publication_approved'] is False
    assert SETTINGS['WP_APP_PASSWORD'] not in json.dumps(result)
    assert '"confirmed"' in next((tmp_path/'journal').glob('*.json')).read_text()
    result = run(fake,tmp_path)
    assert result['status']=='held_draft_confirmed' and result['write_requests']==0
    assert len(fake.posts)==1


@pytest.mark.parametrize('change',[
    {'PONTE_LIVE_DRAFT_TEST':''},{'WP_APP_PASSWORD':''},
    {'WP_SITE_URL':'https://evil.example'},{'WP_SITE_URL':BASE+'?x=1'},
    {'WP_SITE_URL':BASE+'/subdir'},{'WP_SITE_URL':'http://ponte-nene.net'},
    {'WP_SITE_URL':'https://user:pass@ponte-nene.net'},
    {'WP_SITE_URL':'https://ponte-nene.net:444'}])
def test_bad_setup_makes_zero_requests(fake,tmp_path,change):
    result=run(fake,tmp_path,dict(SETTINGS,**change))
    assert result['status']=='stopped' and result['write_requests']==0
    assert fake.gets==[] and fake.posts==[]


@pytest.mark.parametrize('failure',['version','old_gate','privileged_writer'])
def test_failed_preflight_never_posts(fake,tmp_path,failure):
    if failure=='version':fake.gate['version']='0.4.3'
    if failure=='old_gate':fake.gate['content_bound_approval']=False
    if failure=='privileged_writer':fake.user['capabilities']['publish_posts']=True
    assert run(fake,tmp_path)['status']=='stopped' and fake.posts==[]


@pytest.mark.parametrize('hold',['approved',None,False,''])
def test_readback_must_be_held(fake,tmp_path,hold):
    fake.hold=hold
    result=run(fake,tmp_path)
    assert result['status']=='stopped' and result['draft_id']==42
    assert result['manual_review_required'] is True
    assert run(fake,tmp_path)['status']=='stopped' and len(fake.posts)==1


def test_lost_response_stops_retry_and_redacts_error(fake,tmp_path):
    fake.lose_reply=True
    result=run(fake,tmp_path)
    assert result['write_requests']==1 and result['manual_review_required'] is True
    assert 'NEVER_EXPORT' not in json.dumps(result)
    fake.lose_reply=False
    retry=run(fake,tmp_path)
    assert retry['findings']==['wp_unknown_save_requires_review']
    assert retry['manual_review_required'] is True
    assert len(fake.posts)==1


def test_human_edit_preserved(fake,tmp_path):
    assert run(fake,tmp_path)['status']=='held_draft_confirmed'
    fake.rows[42]['content']['raw']='人の修正'
    result=run(fake,tmp_path)
    assert result['status']=='stopped' and result['write_requests']==0
    assert fake.rows[42]['content']['raw']=='人の修正'


def test_transport_rejects_other_writes_and_second_post(fake):
    limited=LimitedTransport(fake,BASE)
    for url,payload in [(BASE+'/wp-json/wp/v2/posts',PAYLOAD),
                       (BASE+'/wp-json/ponte/v1/held-drafts',dict(PAYLOAD,status='publish'))]:
        with pytest.raises(ValueError):
            limited.post(url,json=payload,allow_redirects=False)
    limited.post(BASE+'/wp-json/ponte/v1/held-drafts',json=copy.deepcopy(PAYLOAD),allow_redirects=False)
    with pytest.raises(ValueError):
        limited.post(BASE+'/wp-json/ponte/v1/held-drafts',json=PAYLOAD,allow_redirects=False)
    assert len(fake.posts)==1


def test_transport_limits_reads_to_exact_destinations(fake):
    limited=LimitedTransport(fake,BASE)
    with pytest.raises(ValueError):
        limited.get(BASE+'/wp-json/wp/v2/posts/99',allow_redirects=False)
    for _ in range(3):
        limited.get(BASE+'/wp-json/ponte/v1/review-gate',allow_redirects=False)
    with pytest.raises(ValueError):
        limited.get(BASE+'/wp-json/ponte/v1/review-gate',allow_redirects=False)


def test_workflow_is_explicit_one_off_and_has_no_generation_credentials():
    import yaml
    text=Path('.github/workflows/wordpress_single_draft_test.yml').read_text()
    workflow=yaml.safe_load(text)
    events=workflow.get('on',workflow.get(True))
    assert events=={'push':{'branches':['feature-affiliate-v2-validation']}}
    job=workflow['jobs']['one-test-draft']
    assert "github.ref == 'refs/heads/feature-affiliate-v2-validation'" in job['if']
    assert "github.event.head_commit.message == 'PONTE_APPROVED_SINGLE_DRAFT_SMOKE_20261201'" in job['if']
    assert "github.run_attempt == '1'" in job['if']
    assert 'GEMINI_API_KEY' not in text and 'BRAVE_API_KEY' not in text
    assert workflow['permissions']=={'contents':'read'}
    steps=job['steps']
    live=next(i for i,s in enumerate(steps) if 'wordpress_single_draft_test.py --output' in s.get('run',''))
    assert any(s.get('run')=='python -m pytest -q' for s in steps[:live])
    assert [i for i,s in enumerate(steps) if 'WP_APP_PASSWORD' in s.get('env',{})]==[live]
