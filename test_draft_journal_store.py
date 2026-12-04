import base64
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

from draft_journal_store import GitHubJournalStore, configured_store
from test_wordpress_draft_safety import FakeWordPress, KEY, TITLE, BODY
from wordpress_draft_safety import DraftClient, WordPressSafetyStop


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a:pytest.fail('Network forbidden'))


class GitHub:
    def __init__(self):
        self.files = {}; self.puts = []; self.fail_get = self.fail_put = None
    def response(self,status,data):
        return Mock(status_code=status,json=lambda:copy.deepcopy(data))
    def get(self,url,**kwargs):
        assert kwargs['allow_redirects'] is False and kwargs['params']=={'ref':'feature-affiliate-v2-validation'}
        if self.fail_get:
            if isinstance(self.fail_get,Exception):raise self.fail_get
            return self.response(self.fail_get,{})
        return self.response(200,self.files[url]) if url in self.files else self.response(404,{})
    def put(self,url,**kwargs):
        self.puts.append(copy.deepcopy(kwargs['json']))
        assert kwargs['allow_redirects'] is False
        if self.fail_put:
            if isinstance(self.fail_put,Exception):raise self.fail_put
            return self.response(self.fail_put,{})
        data=kwargs['json']; old=self.files.get(url)
        if (old and data.get('sha')!=old['sha']) or (not old and 'sha' in data):
            return self.response(409,{})
        raw=base64.b64decode(data['content']); sha=hashlib.sha1(raw).hexdigest()
        self.files[url]={'type':'file','encoding':'base64','size':len(raw),'sha':sha,'content':data['content']}
        return self.response(200,{'content':{'sha':sha}})


def client(tmp_path,gh,wp,runner):
    store=GitHubJournalStore('NEVER_EXPORT','owner/repo','feature-affiliate-v2-validation',gh)
    return DraftClient('https://example.com/blog','writer','secret',wp,lambda u:u,tmp_path/runner,store)


def save(c):
    return c.save(TITLE,BODY,'確認',KEY,gate=c.preflight())


def test_new_runner_reads_confirmed_record_and_does_not_post_again(tmp_path):
    gh,wp=GitHub(),FakeWordPress()
    assert save(client(tmp_path,gh,wp,'first'))==42
    assert save(client(tmp_path,gh,wp,'fresh-runner'))==42
    assert len(wp.posts)==1
    records=[json.loads(base64.b64decode(p['content'])) for p in gh.puts]
    assert records[0]['state']=='pending' and records[0]['draft_id'] is None
    assert records[-1]['state']=='confirmed'
    exported=json.dumps(records)
    assert all(s not in exported for s in ('NEVER_EXPORT','secret','example.com',TITLE,BODY,'writer'))


def test_lost_post_response_stops_in_completely_fresh_runner(tmp_path):
    gh,wp=GitHub(),FakeWordPress(); wp.lose_reply=True
    with pytest.raises(WordPressSafetyStop,match='wp_save_unconfirmed'):save(client(tmp_path,gh,wp,'first'))
    with pytest.raises(WordPressSafetyStop,match='wp_unknown_save_requires_review'):save(client(tmp_path,gh,wp,'fresh'))
    assert len(wp.posts)==1


@pytest.mark.parametrize('failure',[403,409,422,500,requests.Timeout('secret')])
def test_failed_pending_persistence_prevents_first_wordpress_post(tmp_path,failure):
    gh,wp=GitHub(),FakeWordPress();gh.fail_put=failure
    with pytest.raises(WordPressSafetyStop,match='wp_journal_invalid') as e:save(client(tmp_path,gh,wp,'first'))
    assert wp.posts==[] and 'secret' not in str(e.value)


@pytest.mark.parametrize('failure',[403,302,500,requests.Timeout('secret')])
def test_failed_remote_read_stops_without_post(tmp_path,failure):
    gh,wp=GitHub(),FakeWordPress();gh.fail_get=failure
    with pytest.raises(WordPressSafetyStop,match='wp_journal_invalid'):save(client(tmp_path,gh,wp,'first'))
    assert wp.posts==[] and gh.puts==[]


def test_confirmed_metadata_write_failure_keeps_remote_pending_with_id(tmp_path):
    gh,wp=GitHub(),FakeWordPress();original=gh.put
    def fail_final(url,**kwargs):
        record=json.loads(base64.b64decode(kwargs['json']['content']))
        if record['state'] in ('confirmed','uncertain'):return gh.response(500,{})
        return original(url,**kwargs)
    gh.put=fail_final
    with pytest.raises(WordPressSafetyStop,match='wp_save_unconfirmed'):save(client(tmp_path,gh,wp,'first'))
    gh.put=original
    assert save(client(tmp_path,gh,wp,'fresh'))==42
    assert len(wp.posts)==1


def test_two_runners_cannot_both_claim_missing_record(tmp_path):
    gh,wp=GitHub(),FakeWordPress()
    first,second=client(tmp_path,gh,wp,'first'),client(tmp_path,gh,wp,'second')
    payload_hash=__import__('wordpress_draft_safety').digest([TITLE,BODY])
    for c in (first,second):
        path=c.journal_dir/(c.scope+'-'+KEY+'.json')
        assert c._read_journal(path,KEY,payload_hash) is None
    path=first.journal_dir/(first.scope+'-'+KEY+'.json')
    first._write_journal(path,KEY,payload_hash,'pending')
    path=second.journal_dir/(second.scope+'-'+KEY+'.json')
    with pytest.raises(OSError,match='persistence unconfirmed'):second._write_journal(path,KEY,payload_hash,'pending')
    assert wp.posts==[]


def test_corrupt_record_and_deleted_durable_record_do_not_reset_to_first_run(tmp_path):
    gh,wp=GitHub(),FakeWordPress();c=client(tmp_path,gh,wp,'first');save(c)
    url=next(iter(gh.files));gh.files[url]['content']='bad'
    with pytest.raises(WordPressSafetyStop,match='wp_journal_invalid'):save(client(tmp_path,gh,wp,'fresh'))
    gh.files.clear()
    with pytest.raises(WordPressSafetyStop,match='wp_journal_invalid'):save(c)
    assert len(wp.posts)==1


def test_new_runner_preserves_human_edit_and_changed_payload_stop(tmp_path):
    gh,wp=GitHub(),FakeWordPress();save(client(tmp_path,gh,wp,'first'))
    wp.rows[42]['content']['raw']='人による編集'
    with pytest.raises(WordPressSafetyStop,match='wp_save_unconfirmed'):save(client(tmp_path,gh,wp,'fresh'))
    c=client(tmp_path,gh,wp,'third')
    with pytest.raises(WordPressSafetyStop,match='wp_payload_changed'):
        c.save(TITLE,'変更','確認',KEY,gate=c.preflight())
    assert len(wp.posts)==1 and wp.rows[42]['content']['raw']=='人による編集'


@pytest.mark.parametrize('backend',['bad','github'])
def test_config_error_is_redacted(monkeypatch,backend):
    monkeypatch.setenv('PONTE_DRAFT_JOURNAL_BACKEND',backend)
    monkeypatch.delenv('GH_HISTORY_TOKEN',raising=False)
    with pytest.raises(OSError):configured_store()


def test_scheduled_batch_enables_durable_backend_on_the_executed_branch():
    doc=yaml.load((Path(__file__).parent/'.github/workflows/affiliate_auto.yml').read_text(),Loader=yaml.BaseLoader)
    s=next(s for s in doc['jobs']['generate']['steps'] if s['name']=='Generate affiliate drafts and creative prompts')
    assert s['env']['PONTE_DRAFT_JOURNAL_BACKEND']=='github'
    assert s['env']['GH_HISTORY_TOKEN']=='${{ github.token }}'
    assert s['env']['GITHUB_BRANCH']=='${{ github.ref_name }}'


def test_lost_github_pending_reply_prevents_post_on_both_runners(tmp_path):
    gh,wp=GitHub(),FakeWordPress();original=gh.put
    def lose_reply(url,**kwargs):
        original(url,**kwargs)
        raise requests.Timeout('NEVER_EXPORT')
    gh.put=lose_reply
    with pytest.raises(WordPressSafetyStop,match='wp_journal_invalid'):save(client(tmp_path,gh,wp,'first'))
    gh.put=original
    with pytest.raises(WordPressSafetyStop,match='wp_unknown_save_requires_review'):save(client(tmp_path,gh,wp,'fresh'))
    assert wp.posts==[]


def test_lost_github_id_write_reply_is_read_back_by_new_runner(tmp_path):
    gh,wp=GitHub(),FakeWordPress();original=gh.put
    def lose_reply(url,**kwargs):
        record=json.loads(base64.b64decode(kwargs['json']['content']))
        if record['state']=='uncertain':return gh.response(500,{})
        response=original(url,**kwargs)
        if record['draft_id']==42:raise requests.Timeout('NEVER_EXPORT')
        return response
    gh.put=lose_reply
    with pytest.raises(WordPressSafetyStop,match='wp_save_unconfirmed'):save(client(tmp_path,gh,wp,'first'))
    gh.put=original
    assert save(client(tmp_path,gh,wp,'fresh'))==42 and len(wp.posts)==1
