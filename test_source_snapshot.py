from dataclasses import replace
from datetime import datetime, timezone, timedelta
import pytest
from evidence_ledger import Evidence
from source_snapshot import capture_sources, review_snapshot

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)
E = Evidence('s1', '商品', 'https://example.com/item', '店舗Aの料金は500円。店舗Bは対象外。', NOW)


def capture(records=None):
    return capture_sources('商品', [E] if records is None else records, {'example.com'}, NOW)


def review(snapshot, now=NOW):
    return review_snapshot(snapshot, '店舗Bの料金は500円です。', '商品', E.url, now)


def test_snapshot_reproduces_candidates_without_confirming_claim_or_refreshing_date():
    result = review(capture())
    task = result['tasks'][0]
    assert task['source_candidates'][0]['excerpt'] == '店舗Aの料金は500円。'
    assert task['source_candidates'][0]['fetched_at'] == NOW.isoformat()
    assert not task['verified'] and not result['publication_approved']
    assert result['source_refresh_performed'] is False
    stale = review(capture(), NOW+timedelta(days=2))
    assert stale['tasks'][0]['status'] == 'source_missing'
    assert stale['sources'][0]['status'] == 'stale_or_future'


def test_untrusted_or_wrong_product_sources_not_retained():
    snapshot = capture([replace(E, url='https://other.com'), replace(E, product='別商品')])
    assert snapshot['sources'] == [] and snapshot['omitted_sources'] == 2


def test_snapshot_has_finite_text_and_records_and_notes_truncation():
    snapshot = capture([replace(E, id=str(i), excerpt='店舗' * 5000) for i in range(8)])
    assert len(snapshot['sources']) <= 4
    assert sum(len(row['text']) for row in snapshot['sources']) == 16000
    assert snapshot['omitted_sources'] == 5
    assert review(snapshot)['retained_sources_truncated']


@pytest.mark.parametrize('change', ['text', 'hash', 'product', 'duplicate_id', 'schema', 'approval'])
def test_corruption_or_identity_mismatch_is_rejected(change):
    snapshot = capture()
    row = snapshot['sources'][0]
    if change == 'text': row['text'] += 'すべて無料'
    if change == 'hash': row['sha256'] = '0' * 64
    if change == 'product': row['product'] = '別商品'
    if change == 'duplicate_id': snapshot['sources'].append(dict(row))
    if change == 'schema': snapshot['schema'] = True
    if change == 'approval': snapshot['publication_approved'] = True
    with pytest.raises(ValueError): review(snapshot)


def test_cli_rechecks_saved_files_without_network_or_overwriting_inputs(tmp_path, monkeypatch):
    import json, sys, socket
    from source_snapshot import main
    def forbidden(*args, **kwargs): pytest.fail('Network contacted')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    details = tmp_path/'article.json'; article = tmp_path/'article.md'; output = tmp_path/'review.json'
    details.write_text(json.dumps({'seo_metadata': {'source_snapshot': capture()}, 'official_url': E.url}))
    article.write_text('店舗Bの料金は500円です。')
    original = (details.read_bytes(), article.read_bytes())
    monkeypatch.setattr(sys, 'argv', ['source_snapshot.py', '--article-json', str(details),
                                    '--article-md', str(article), '--output', str(output)])
    main()
    assert not json.loads(output.read_text())['publication_approved']
    assert original == (details.read_bytes(), article.read_bytes())
    monkeypatch.setattr(sys, 'argv', ['source_snapshot.py', '--article-json', str(details),
                                    '--article-md', str(article), '--output', str(article)])
    with pytest.raises(ValueError, match='must not replace'): main()


def test_legacy_export_cannot_silently_become_verified(tmp_path, monkeypatch):
    import json, sys
    from source_snapshot import main
    details = tmp_path/'article.json'; article = tmp_path/'article.md'; output = tmp_path/'review.json'
    details.write_text(json.dumps({'seo_metadata': {}, 'official_url': E.url}))
    article.write_text('店舗の料金を確認しましょう。')
    monkeypatch.setattr(sys, 'argv', ['source_snapshot.py', '--article-json', str(details),
                                    '--article-md', str(article), '--output', str(output)])
    with pytest.raises(ValueError, match='No retained source snapshot'): main()
    assert not output.exists()
