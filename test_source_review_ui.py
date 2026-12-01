import json
from datetime import datetime, timezone, timedelta
import pytest
from evidence_ledger import Evidence
from source_snapshot import capture_sources
from source_review_ui import build_source_review

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def details():
    record = Evidence('s1', '商品', 'https://example.com/item', '店舗Aの料金は500円。店舗Bは対象外。', NOW)
    return {'official_url': record.url, 'seo_metadata': {
        'source_snapshot': capture_sources('商品', [record], {'example.com'}, NOW)}}


def test_offline_review_tracks_current_article_and_current_source_age(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *args: pytest.fail('Network contacted'))
    raw = json.dumps(details()).encode()
    before = bytes(raw)
    first = build_source_review(raw, '店舗Bの料金は500円。'.encode(), NOW)
    second = build_source_review(raw, '素材の選び方。'.encode(), NOW)
    assert first['article_sha256'] != second['article_sha256']
    assert first['tasks'][0]['status'] == 'compare_scope_and_conditions'
    assert not second['tasks'] and not second['publication_approved']
    stale = build_source_review(raw, '店舗Bの料金は500円。'.encode(), NOW+timedelta(days=2))
    assert stale['sources'][0]['status'] == 'stale_or_future'
    assert stale['tasks'][0]['source_candidates'] == []
    assert raw == before


@pytest.mark.parametrize('mode', ['legacy', 'bad_json', 'bad_utf8', 'empty', 'large', 'tamper', 'bad_url', 'bad_product'])
def test_bad_uploads_rejected_without_pretending_to_verify(mode):
    value = details(); article = '店舗の料金を確認。'.encode()
    if mode == 'legacy': del value['seo_metadata']['source_snapshot']
    if mode == 'tamper': value['seo_metadata']['source_snapshot']['sources'][0]['text'] += '無料'
    if mode == 'bad_url': value['official_url'] = None
    if mode == 'bad_product': value['seo_metadata']['source_snapshot']['product'] = None
    if mode == 'bad_utf8': article = b'\xff'
    if mode == 'empty': article = b' '
    if mode == 'large': article = b'a' * 1_000_001
    raw = b'{' if mode == 'bad_json' else json.dumps(value).encode()
    with pytest.raises(ValueError): build_source_review(raw, article, NOW)


def test_streamlit_panel_shows_text_safely_and_exports_unapproved_report():
    from streamlit.testing.v1 import AppTest
    report = build_source_review(json.dumps(details()).encode(), '店舗の料金。<script>alert(1)</script>'.encode(), NOW)
    app = AppTest.from_string('import streamlit as st\nfrom source_review_ui import render_source_result\n'
                             + 'render_source_result(st, ' + repr(report) + ')').run()
    assert not app.exception
    assert any('<script>' in block.value for block in app.code)
    assert len(app.warning) == 1


def test_complete_review_panel_starts_without_requesting_api_credentials():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string('import streamlit as st\nfrom source_review_ui import render_source_review\nrender_source_review(st)').run()
    assert not app.exception
    assert len(app.get('file_uploader')) == 2


def test_crossed_article_title_is_visible_without_falsely_approving_it():
    value = details(); value['title'] = '元の記事'
    report = build_source_review(json.dumps(value).encode(), '# 別の記事\n店舗の料金。'.encode(), NOW)
    assert report['article_title_matches_export'] is False
    assert report['publication_approved'] is False


def test_edited_new_export_is_rechecked_and_marks_sns_for_review():
    import hashlib
    value = details()
    original = '# 商品\n\n## 特徴\n\n素材の選び方。'
    value.update(affiliate_url='https://example.com/ad', genre='暮らし',
                 article_sha256=hashlib.sha256(original.encode()).hexdigest())
    edited = '# 商品\n\n## 確認済みの商品特徴\n\nこのサプリでがんが必ず治ります。'
    result = build_source_review(json.dumps(value).encode(), edited.encode(), NOW)
    assert result['derivative_status'] == 'edited_recheck_required'
    codes = [issue['code'] for issue in result['article_quality']['issues']]
    assert 'unverified_review_status' in codes and 'article_too_short' in codes
    assert 'high_risk_claim' in codes
    assert result['article_diagnostics']['within_target_length'] is False
    assert result['publication_approved'] is False
