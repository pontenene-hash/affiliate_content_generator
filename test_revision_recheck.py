import copy
import hashlib
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from evidence_ledger import Evidence
from source_snapshot import capture_sources
from preview_revision_review import review_revision, recheck_export

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
LINK = 'https://example.com/ad'
ORIGINAL = '# 商品\n\n本記事にはアフィリエイト広告が含まれます。\n\n## 特徴\n\n素材の特徴。\n\n[商品](https://example.com/ad)'


@pytest.fixture
def details():
    snapshot = capture_sources('商品', [Evidence('0', '商品', 'https://example.com/',
        '店舗での送料は条件によります。素材の特徴をご案内します。', NOW)], {'example.com'}, NOW)
    return {'title': '商品', 'keyword': '商品 特徴', 'angle': '特徴', 'official_url': 'https://example.com/',
            'genre': '暮らし', 'affiliate_url': LINK,
            'article_sha256': hashlib.sha256(ORIGINAL.encode()).hexdigest(),
            'quality': {'approved': False, 'issues': []}, 'seo_metadata': {'source_snapshot': snapshot}}


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('Network forbidden'))


def test_edited_review_keeps_evidence_and_marks_derivatives_for_recheck(details):
    before = copy.deepcopy(details)
    result = review_revision(details, ORIGINAL, ORIGINAL+'\n\n## 確認済みの商品特徴\n\n追加した文章。', LINK, NOW)
    assert result['derivative_status'] == 'edited_recheck_required'
    assert 'unverified_review_status' in [x['code'] for x in result['quality']['issues']]
    assert result['generation_calls'] == 0 and not result['source_refresh_performed']
    assert not result['publication_approved'] and details == before
    assert result['original_article_sha256'] != result['article_sha256']


def test_stale_sources_remain_stale_after_editing(details):
    result = review_revision(details, ORIGINAL, ORIGINAL+'\n店舗の送料を確認します。', LINK, NOW+timedelta(days=2))
    assert result['source_review']['sources'][0]['status'] == 'stale_or_future'
    assert result['source_review']['tasks'][0]['source_candidates'] == []
    assert result['derivative_status'] == 'edited_recheck_required'


@pytest.mark.parametrize('mode', ['checksum', 'source', 'destination', 'oversized'])
def test_invalid_revision_inputs_are_rejected(details, mode):
    original, edited, link = ORIGINAL, ORIGINAL, LINK
    if mode == 'checksum': original += '違う原稿'
    if mode == 'source': details['seo_metadata']['source_snapshot']['sources'][0]['text'] += '改変'
    if mode == 'destination': link = 'https://other.example/ad'
    if mode == 'oversized': edited = 'a' * 1_000_001
    with pytest.raises(ValueError):
        review_revision(details, original, edited, link, NOW)


@pytest.fixture
def export(tmp_path, details):
    from stage44_operations import preview_manifest
    root = tmp_path/'original'
    dest = root/'preview_outputs'
    dest.mkdir(parents=True)
    bundle = root/'creative_outputs/post_0'
    bundle.mkdir(parents=True)
    (bundle/'all_prompts.json').write_text(json.dumps({'title':'商品', 'post_id':0,
        'affiliate_url':LINK, 'product_name':'商品'}))
    (dest/'article.md').write_text(ORIGINAL)
    (dest/'article.html').write_text('<p>商品</p>')
    (dest/'article.json').write_text(json.dumps(details))
    result = {'processed':1,'results':[{'title':'商品','keyword':'商品 特徴','angle':'特徴',
              'status':'preview_only','creative':'saved'}]}
    (dest/'run_report.json').write_text(json.dumps(result))
    (dest/'manifest.json').write_text(json.dumps(preview_manifest(root,result,1)))
    return root


def test_revision_export_is_separate_and_history_retains_original(export, tmp_path):
    from improvement_workbench import validate_archive
    original = (export/'preview_outputs/article.md').read_bytes()
    edited = tmp_path/'edited.md'; edited.write_text(ORIGINAL+'\n\n追加した検討事項。')
    output = tmp_path/'revision'
    report = recheck_export(export, 1, edited, output)
    assert (export/'preview_outputs/article.md').read_bytes() == original
    assert set(x.name for x in output.iterdir()) == {'article.md','review.json','revision_history.json'}
    archive = validate_archive(json.loads((output/'revision_history.json').read_text()))
    assert archive['revisions'][0]['article'] == ORIGINAL
    assert archive['revisions'][1]['article'] == edited.read_text()
    assert report['derivative_status'] == 'edited_recheck_required' and not report['publication_approved']
    with pytest.raises(ValueError): recheck_export(export,1,edited,output)


@pytest.mark.parametrize('mode', ['tamper', 'symlink', 'inside_original'])
def test_unsafe_exports_do_not_create_revision_files(export, tmp_path, mode):
    edited = tmp_path/'edited.md'; edited.write_text(ORIGINAL)
    output = export/'revision' if mode == 'inside_original' else tmp_path/'out'
    if mode == 'tamper': (export/'preview_outputs/article.md').write_text('改変')
    if mode == 'symlink':
        actual = export/'preview_outputs/article.md'
        actual.rename(tmp_path/'replaced.md');actual.symlink_to(tmp_path/'replaced.md')
    with pytest.raises(ValueError): recheck_export(export,1,edited,output)
    assert not output.exists()
