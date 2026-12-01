import copy
import json
from unittest.mock import Mock

import pytest
import requests

from wordpress_draft_safety import DraftClient, WordPressSafetyStop, writer_id, verify_readback

KEY = 'a' * 64
TITLE, BODY = '本文の題名', '<p>原稿の本文です。</p>'


class FakeWordPress:
    """Stateful fake: the server can save successfully and lose its response."""
    def __init__(self):
        self.gate = {'active': True, 'idempotent_drafts': True, 'human_only_approval': True, 'content_bound_approval': True}
        self.user = {'id': 7, 'roles': ['contributor'], 'capabilities': {'edit_posts': True}}
        self.rows, self.posts, self.gets = {}, [], []
        self.lose_reply = self.fail_read = self.redirect = False
        self.returned = None

    def response(self, data):
        return Mock(status_code=200, json=lambda: copy.deepcopy(data))

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        assert kwargs['allow_redirects'] is False
        if url.endswith('/review-gate'):
            return self.response(self.gate)
        if url.endswith('/users/me'):
            assert kwargs['params']['context'] == 'edit'
            return self.response(self.user)
        if '/posts/' in url:
            if self.fail_read:
                raise requests.Timeout('password=NEVER_EXPORT')
            return self.response(self.rows[int(url.rsplit('/', 1)[1])])
        raise AssertionError('Unexpected read')

    def post(self, url, **kwargs):
        assert url.endswith('/ponte/v1/held-drafts')
        assert kwargs['allow_redirects'] is False
        payload = kwargs['json']
        assert payload['status'] == 'draft'
        self.posts.append(copy.deepcopy(payload))
        self.rows.setdefault(42, {'id': 42, 'status': 'draft', 'author': 7,
                                'title': {'raw': payload['title']}, 'content': {'raw': payload['content']}})
        if self.lose_reply:
            raise requests.Timeout('password=NEVER_EXPORT')
        if self.redirect:
            return Mock(status_code=302)
        return self.response(self.returned or {'id': 42, 'status': 'draft', 'review': 'needs_review'})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('Actual network forbidden'))
    fake = FakeWordPress()
    client = DraftClient('https://example.com/blog', 'writer', 'secret', fake, lambda u: u, tmp_path/'journal')
    return client, fake


def save(client, **kwargs):
    return client.save(TITLE, BODY, '人が確認してください', KEY, gate=client.preflight(), **kwargs)


def test_confirmed_retry_reads_current_draft_without_another_post(setup):
    client, fake = setup
    assert save(client) == save(client) == 42
    assert len(fake.posts) == 1
    paths = list(client.journal_dir.glob('*.json'))
    record = json.loads(paths[0].read_text())
    assert record['state'] == 'confirmed' and record['draft_id'] == 42
    assert not any(value in paths[0].read_text() for value in ('secret', TITLE, BODY, 'example.com', 'writer'))


@pytest.mark.parametrize('flag', [None, False, 0, 1, 'true', [], {}])
def test_old_or_ambiguous_content_approval_gate_stops_before_user_or_post(setup, flag):
    client, fake = setup
    fake.gate['content_bound_approval'] = flag
    with pytest.raises(WordPressSafetyStop, match='wp_preflight_failed'):
        save(client)
    assert len(fake.gets) == 1 and fake.posts == []
    assert not client.journal_dir.exists()


@pytest.mark.parametrize('capability', ['publish_posts', 'edit_others_posts', 'manage_options', 'unfiltered_html'])
def test_privileged_writer_is_rejected_before_post(setup, capability):
    client, fake = setup
    fake.user['capabilities'][capability] = True
    with pytest.raises(WordPressSafetyStop, match='wp_preflight_failed'):
        save(client)
    assert fake.posts == [] and not client.journal_dir.exists()


@pytest.mark.parametrize('user', [None, {}, {'id': True}, {'id': 7,'roles':['administrator'],'capabilities':{'edit_posts':True}},
    {'id':7,'roles':['contributor'],'capabilities':{'edit_posts':True,'publish_posts':'false'}}])
def test_missing_or_ambiguous_capabilities_are_not_assumed_safe(user):
    with pytest.raises(ValueError): writer_id(user)


@pytest.mark.parametrize('mutation', ['title', 'content', 'published', 'author', 'raw_missing', 'id'])
def test_wrong_saved_post_is_never_confirmed_or_overwritten(setup, mutation):
    client, fake = setup
    fake.rows[42] = {'id':42, 'status':'draft', 'author':7, 'title':{'raw':TITLE},'content':{'raw':BODY}}
    if mutation in ('title', 'content'): fake.rows[42][mutation]['raw'] += '違う内容'
    if mutation == 'published': fake.rows[42]['status'] = 'publish'
    if mutation == 'author': fake.rows[42]['author'] = 8
    if mutation == 'raw_missing': fake.rows[42]['content'] = {'rendered':BODY}
    if mutation == 'id': fake.rows[42]['id'] = True
    before = copy.deepcopy(fake.rows)
    with pytest.raises(WordPressSafetyStop) as error: save(client)
    assert error.value.code == 'wp_save_unconfirmed' and error.value.draft_id == 42
    assert fake.rows == before
    with pytest.raises(WordPressSafetyStop): save(client)
    assert len(fake.posts) == 1


def test_lost_reply_records_uncertainty_and_no_automatic_post_retry(setup):
    client, fake = setup
    fake.lose_reply = True
    with pytest.raises(WordPressSafetyStop) as error: save(client)
    assert error.value.draft_id is None and 'NEVER_EXPORT' not in str(error.value)
    fake.lose_reply = False
    with pytest.raises(WordPressSafetyStop, match='wp_unknown_save_requires_review'): save(client)
    assert len(fake.posts) == 1 and len(fake.rows) == 1


def test_readback_timeout_can_recover_known_id_by_get_only(setup):
    client, fake = setup
    fake.fail_read = True
    with pytest.raises(WordPressSafetyStop) as error: save(client)
    assert error.value.draft_id == 42
    fake.fail_read = False
    assert save(client) == 42 and len(fake.posts) == 1


def test_known_pending_id_survives_client_restart_without_reposting(setup):
    client, fake = setup
    fake.fail_read = True
    with pytest.raises(WordPressSafetyStop): save(client)
    restarted = DraftClient(client.base, 'writer', 'secret', fake, lambda u:u, client.journal_dir)
    fake.fail_read = False
    assert save(restarted) == 42 and len(fake.posts) == 1


def test_same_key_with_changed_body_does_not_overwrite_existing_draft(setup):
    client, fake = setup
    save(client)
    with pytest.raises(WordPressSafetyStop, match='wp_payload_changed'):
        client.save(TITLE, BODY+'変更', '確認', KEY, gate=client.preflight())
    assert len(fake.posts) == 1 and fake.rows[42]['content']['raw'] == BODY


def test_human_edit_after_confirmation_is_preserved(setup):
    client, fake = setup
    save(client)
    fake.rows[42]['content']['raw'] = '人が編集した文章'
    with pytest.raises(WordPressSafetyStop): save(client)
    assert len(fake.posts) == 1 and fake.rows[42]['content']['raw'] == '人が編集した文章'


@pytest.mark.parametrize('failure', ['pending_write', 'corrupt', 'symlink', 'post_redirect'])
def test_local_or_redirect_failures_do_not_silently_confirm(setup, monkeypatch, tmp_path, failure):
    import wordpress_draft_safety as module
    client, fake = setup
    if failure == 'pending_write':
        monkeypatch.setattr(module, 'atomic_json', lambda *a: (_ for _ in ()).throw(OSError('disk full')))
    elif failure in ('corrupt', 'symlink'):
        save(client)
        path = next(client.journal_dir.glob('*.json'))
        if failure == 'corrupt': path.write_text('{')
        else:
            path.unlink(); path.symlink_to(tmp_path/'outside')
    else: fake.redirect = True
    before = len(fake.posts)
    with pytest.raises(WordPressSafetyStop): save(client)
    assert len(fake.posts) == before + (1 if failure == 'post_redirect' else 0)


def test_confirm_record_write_failure_recovers_without_reposting(setup, monkeypatch):
    client, fake = setup
    original = client._write_journal
    def write(path, key, checksum, state, draft_id=None):
        if state == 'confirmed': raise OSError('disk full')
        original(path, key, checksum, state, draft_id)
    with monkeypatch.context() as patch:
        patch.setattr(client, '_write_journal', write)
        with pytest.raises(WordPressSafetyStop): save(client)
    assert save(client) == 42 and len(fake.posts) == 1


def test_only_line_endings_are_normalized_in_readback():
    value={'id':42,'status':'draft','author':7,'title':{'raw':'題名'},'content':{'raw':'a\r\nb'}}
    verify_readback(value,42,7,'題名','a\nb')
    with pytest.raises(ValueError): verify_readback(value,42,7,'題名','a b')
