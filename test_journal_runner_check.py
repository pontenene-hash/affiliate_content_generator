import copy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

from journal_runner_check import run_phase, REPO, BRANCH, MARKER, RestrictedGitHub
from test_draft_journal_store import GitHub


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Real network forbidden'))


class GitHubTransport(GitHub):
    def get(self,url,**kwargs):
        assert kwargs['params']=={'ref':BRANCH}
        kwargs['params']={'ref':'feature-affiliate-v2-validation'}
        return super().get(url,**kwargs)
    def put(self,url,**kwargs):
        assert kwargs['json']['branch']==BRANCH
        return super().put(url,**kwargs)


def settings():return {'GITHUB_REPOSITORY':REPO,'GITHUB_REF_NAME':BRANCH,'GITHUB_EVENT_NAME':'create',
    'GITHUB_RUN_ATTEMPT':'1','PONTE_JOURNAL_CHECK':MARKER,'GITHUB_RUN_ID':'20261204',
    'GITHUB_SHA':'a'*40,'GH_HISTORY_TOKEN':'NEVER_EXPORT'}


def test_two_fresh_directories_recover_only_from_shared_remote_records(tmp_path):
    gh=GitHubTransport()
    first=run_phase(settings(),'write',tmp_path/'writer',gh)
    assert first['status']=='cross_runner_phase_passed' and all(first['checks'].values())
    assert first['github_put_requests']==5 and first['github_get_requests']==4
    assert first['simulated_wordpress_posts']==2
    # None of the local data are transferred to the second phase.
    second=run_phase(settings(),'recover',tmp_path/'other-machine',gh)
    assert second['status']=='cross_runner_phase_passed' and all(second['checks'].values())
    assert second['simulated_wordpress_posts']==0
    assert second['checks']['confirmed_record_recovered_without_post']
    assert second['checks']['uncertain_record_stopped_without_post']
    assert second['checks']['human_edit_preserved_without_post']
    assert second['checks']['stale_update_rejected'] and second['github_conflict_responses']==1
    for r in (first,second):
        assert r['external_wordpress_requests']==r['generation_api_calls']==r['search_api_calls']==0
        assert 'NEVER_EXPORT' not in json.dumps(r)


@pytest.mark.parametrize('name,value',[
    ('GITHUB_REPOSITORY','other/repo'),('GITHUB_REF_NAME','main'),('GITHUB_REF_NAME','feature-affiliate-v2-validation'),
    ('GITHUB_EVENT_NAME','push'),('GITHUB_RUN_ATTEMPT','2'),('PONTE_JOURNAL_CHECK',''),
    ('GITHUB_RUN_ID','bad'),('GH_HISTORY_TOKEN','')])
def test_wrong_activation_does_not_touch_network_or_disk(tmp_path,name,value):
    s=settings();s[name]=value;http=Mock()
    r=run_phase(s,'write',tmp_path/'unused',http)
    assert r['status']=='configuration_required'
    assert r['github_get_requests']==r['github_put_requests']==0
    assert not (tmp_path/'unused').exists()
    http.get.assert_not_called();http.put.assert_not_called()


@pytest.mark.parametrize('kind',['get_failure','put_failure'])
def test_transport_failure_stops_with_redacted_report(tmp_path,kind):
    gh=GitHubTransport()
    if kind=='get_failure':gh.fail_get=requests.Timeout('NEVER_EXPORT')
    else:gh.fail_put=403
    r=run_phase(settings(),'write',tmp_path/'new',gh)
    assert r['status']=='cross_runner_verification_requires_review'
    assert r['simulated_wordpress_posts']==0 and 'NEVER_EXPORT' not in json.dumps(r)


def test_existing_local_directory_is_not_a_fresh_runner(tmp_path):
    http=Mock();p=tmp_path/'exists';p.mkdir()
    r=run_phase(settings(),'recover',p,http)
    assert r['status']=='cross_runner_verification_requires_review' and r['github_get_requests']==0


@pytest.mark.parametrize('mutation',['wrong_host','wrong_read_branch','wrong_write_branch','redirect_allowed'])
def test_restricted_transport_blocks_wrong_destination_before_network(mutation):
    name='a'*64+'-'+'b'*64+'.json';http=Mock();counts={'get':0,'put':0}
    t=RestrictedGitHub(http,[name],counts)
    url=next(iter(t.urls));kwargs={'params':{'ref':BRANCH},'allow_redirects':False}
    method='get'
    if mutation=='wrong_host':url=url.replace('api.github.com','example.com')
    if mutation=='wrong_read_branch':kwargs['params']['ref']='main'
    if mutation=='wrong_write_branch':method='put';kwargs={'json':{'branch':'main'},'allow_redirects':False}
    if mutation=='redirect_allowed':kwargs['allow_redirects']=True
    with pytest.raises(OSError):getattr(t,method)(url,**kwargs)
    http.get.assert_not_called();http.put.assert_not_called()


def test_workflow_uses_separate_jobs_pinned_to_initial_source_and_only_github_token():
    doc=yaml.load((Path(__file__).parent/'.github/workflows/journal_runner_check.yml').read_text(),Loader=yaml.BaseLoader)
    assert doc['on']=={'create':''}
    jobs=doc['jobs'];assert jobs['recover-records']['needs']=='write-records'
    for job in jobs.values():
        assert "github.event.ref_type == 'branch'" in job['if']
        assert BRANCH in job['if'] and "github.run_attempt == '1'" in job['if']
        checkout=next(s for s in job['steps'] if s.get('uses','').startswith('actions/checkout'))
        assert checkout['with']['ref']=='${{ github.sha }}'
        assert checkout['with']['persist-credentials']=='false'
        envs=[s['env'] for s in job['steps'] if 'env' in s]
        assert len(envs)==1 and set(envs[0])=={'GH_HISTORY_TOKEN','PONTE_JOURNAL_CHECK'}
        assert envs[0]['GH_HISTORY_TOKEN']=='${{ github.token }}'
