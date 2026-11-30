from datetime import datetime, timezone, timedelta
import pytest
from evidence_ledger import Evidence
from editorial_evidence import source_checklist

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def test_matching_word_is_candidate_only_and_keeps_source_context():
    source = Evidence('s1', '商品', 'https://example.com/info', '店舗Aでは料金500円。店舗Bは対象外。', NOW)
    report = source_checklist('店舗Bの料金は500円です。', '商品', [source], {'example.com'}, NOW)
    task = report['tasks'][0]
    assert task['status'] == 'compare_scope_and_conditions'
    assert task['source_candidates'][0]['excerpt'] == '店舗Aでは料金500円。'
    assert not task['verified'] and not report['publication_approved']


@pytest.mark.parametrize('host, age, product', [('other.com', 0, '商品'),
                                             ('example.com', 2, '商品'),
                                             ('example.com', 0, '別商品')])
def test_wrong_product_host_or_stale_source_not_presented_as_candidate(host, age, product):
    source = Evidence('s1', product, f'https://{host}/info', '店舗に認証表示があります。', NOW-timedelta(days=age))
    task = source_checklist('店舗で認証を取得しています。', '商品', [source], {'example.com'}, NOW)['tasks'][0]
    assert task['source_candidates'] == [] and task['status'] == 'source_missing'


def test_no_matching_word_distinct_from_no_usable_source():
    source = Evidence('s1', '商品', 'https://example.com/info', '素材について説明します。', NOW)
    report = source_checklist('店舗の認証を取得しています。', '商品', [source], {'example.com'}, NOW)
    assert report['tasks'][0]['status'] == 'no_matching_excerpt'
    assert report['source_status_counts'] == {'traceable_excerpt_review_required': 1}


def test_spaced_label_locates_original_excerpt_but_stays_unverified():
    source = Evidence('s1', '商品', 'https://example.com/info', '店 舗での支払いのみ対象です。', NOW)
    task = source_checklist('店舗で利用できます。', '商品', [source], {'example.com'}, NOW)['tasks'][0]
    assert task['source_candidates'][0]['excerpt'] == source.excerpt
    assert not task['verified']


def test_long_page_excerpt_includes_matching_phrase_and_truncation_notice():
    source = Evidence('s1', '商品', 'https://example.com/info', '説明 '*400+'店舗Aのみ対象です。', NOW)
    task = source_checklist('店舗で利用できます。', '商品', [source], {'example.com'}, NOW)['tasks'][0]
    candidate = task['source_candidates'][0]
    assert '店舗Aのみ対象' in candidate['excerpt'] and candidate['truncated']
