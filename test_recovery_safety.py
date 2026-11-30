import base64
import json
import sqlite3
from datetime import datetime, timezone
from unittest.mock import Mock
import pytest
import article_history as h
import batch_safety as safety
import history_recovery as recovery
import review_storage


def local(monkeypatch, tmp_path):
    path = tmp_path / 'history.json'
    monkeypatch.setattr(h, 'HISTORY_PATH', str(path))
    monkeypatch.setattr(h, '_config', lambda: None)
    return path


@pytest.mark.parametrize('failure', ['fsync', 'replace'])
def test_failed_history_write_preserves_old_file_and_cleans_temporary(monkeypatch, tmp_path, failure):
    path = local(monkeypatch, tmp_path)
    h.save_article({'key': 'a', 'wp_id': 1})
    old = path.read_bytes()
    def fail(*args): raise OSError('simulated disk failure')
    with monkeypatch.context() as patch:
        patch.setattr(safety.os, failure, fail)
        with pytest.raises(OSError): h.save_article({'key':'b','wp_id':2})
    assert path.read_bytes() == old
    assert not list(tmp_path.glob('.pending-*'))
    h.save_article({'key':'b','wp_id':2})
    assert len(h.load_history()) == 2


def test_conflicting_local_id_stops_without_overwrite(monkeypatch, tmp_path):
    path = local(monkeypatch, tmp_path)
    h.save_article({'key':'a','wp_id':1})
    old = path.read_bytes()
    with pytest.raises(ValueError, match='WordPress ID'):
        h.save_article({'key':'a','wp_id':2})
    assert path.read_bytes() == old


def test_remote_conflict_never_puts(monkeypatch):
    monkeypatch.setattr(h, '_config', lambda: ('fake', 'owner/repo','v2'))
    get = Mock(return_value=Mock(status_code=200, json=lambda: {
        'sha':'old','content':base64.b64encode(json.dumps({'articles':[{'key':'a','wp_id':1}]}).encode()).decode()}))
    put = Mock()
    monkeypatch.setattr(h.requests,'get',get); monkeypatch.setattr(h.requests,'put',put)
    with pytest.raises(ValueError): h.save_article({'key':'a','wp_id':2})
    put.assert_not_called()


def test_remote_saved_but_response_lost_is_idempotent_on_retry(monkeypatch):
    import requests
    monkeypatch.setattr(h, '_config', lambda: ('fake', 'owner/repo','v2'))
    state = {'articles': []}
    def get(*args, **kwargs):
        return Mock(status_code=200, json=lambda: {'sha':'current','content':base64.b64encode(json.dumps(state).encode()).decode()})
    def put(*args, **kwargs):
        state.update(json.loads(base64.b64decode(kwargs['json']['content'])))
        raise requests.Timeout('response lost after save')
    writer = Mock(side_effect=put)
    monkeypatch.setattr(h.requests,'get',get); monkeypatch.setattr(h.requests,'put',writer)
    with pytest.raises(requests.Timeout): h.save_article({'key':'a','wp_id':1})
    h.save_article({'key':'a','wp_id':1})
    assert writer.call_count == 1 and len(state['articles']) == 1


def test_snapshot_restore_reproduces_topic_selection_without_replacing_live(monkeypatch, tmp_path):
    path = local(monkeypatch, tmp_path)
    item = {'title':'商品','genre':'暮らし','product_url':'https://example.com/p'}
    key = h.article_key(item['product_url'], h.ANGLES[0][0])
    h.save_article({'key':key,'wp_id':1})
    expected = h.next_topics([item], h.load_history(), 5)
    snapshot, restored = tmp_path/'backup.json', tmp_path/'restored.json'
    assert recovery.backup(path,snapshot) == 1
    assert recovery.restore(snapshot,restored) == 1
    assert h.next_topics([item], recovery.read_json(restored)['articles'],5) == expected
    with pytest.raises(FileExistsError): recovery.restore(snapshot,path)
    assert h.load_history() == recovery.read_json(restored)['articles']


def test_corrupt_backup_refused_without_creating_output(tmp_path):
    path = tmp_path/'backup.json'; output = tmp_path/'new.json'
    path.write_text(json.dumps({'schema':1,'kind':'ponte_history_backup','payload':{'articles':[]},'checksum':'invalid'}))
    with pytest.raises(ValueError): recovery.restore(path,output)
    assert not output.exists()


def test_concurrent_destination_creation_is_not_overwritten(monkeypatch, tmp_path):
    destination = tmp_path/'new.json'
    original_link = recovery.os.link
    def race(source, target):
        destination.write_text('another process saved this')
        return original_link(source, target)
    monkeypatch.setattr(recovery.os,'link',race)
    with pytest.raises(FileExistsError): recovery.write_new(destination, {'articles':[]})
    assert destination.read_text() == 'another process saved this'
    assert not list(tmp_path.glob('.recovery-*'))


def test_connections_closed_on_repeated_operations_and_failure(monkeypatch, tmp_path):
    real_connect = sqlite3.connect
    connections = []
    class Tracked(sqlite3.Connection):
        closed = False
        def close(self):
            self.closed = True
            super().close()
    def connect(*args, **kwargs):
        db = real_connect(*args, factory=Tracked, **kwargs)
        connections.append(db)
        return db
    monkeypatch.setattr(review_storage.sqlite3, 'connect', connect)
    store = review_storage.ReviewStorage(tmp_path/'cache.db')
    now = datetime.now(timezone.utc)
    for index in range(100):
        store.generate(['item'], str(index), lambda prompt:'article', now)
        store.prune(now)
    with pytest.raises(ValueError): store._write('bad', float('nan'), now)
    assert all(db.closed for db in connections)
    assert store._read('bad', now, __import__('datetime').timedelta(days=1)) is None


def test_separate_process_lock_blocks_and_releases(tmp_path):
    import subprocess, sys
    lock = tmp_path/'batch.lock'
    command = [sys.executable, '-c',
               'from batch_safety import exclusive_lock; import sys\nwith exclusive_lock(sys.argv[1]): pass',str(lock)]
    with safety.exclusive_lock(lock):
        result = subprocess.run(command, capture_output=True, timeout=10)
        assert result.returncode != 0 and b'Another local operation' in result.stderr
    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 0


def test_oversized_backup_is_not_created(monkeypatch, tmp_path):
    monkeypatch.setattr(recovery, 'MAX_BYTES', 20)
    with pytest.raises(ValueError): recovery.write_new(tmp_path/'large.json', {'articles':[{'key':'a'*30}]})
    assert not (tmp_path/'large.json').exists()
