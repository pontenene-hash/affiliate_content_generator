import copy
import json
from datetime import datetime, timezone, timedelta

import pytest

from editorial_evidence import source_checklist
from evidence_ledger import Evidence
from source_snapshot import capture_sources
from source_review_ui import build_source_review

NOW = datetime(2026,12,1,tzinfo=timezone.utc)


def source(i, text, **kwargs):
    return Evidence(str(i), kwargs.get('product','商品'),
                    kwargs.get('url',f'https://example.com/page{i}'),text,
                    NOW-timedelta(days=kwargs.get('age',0)))


def run(article, sources):
    return source_checklist(article,'商品',sources,{'example.com'},NOW)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Network forbidden'))


def test_fee_difference_is_not_silently_presented_as_one_matching_candidate():
    records=[source(1,'発送の代引手数料は440円（税込）です。'),
             source(2,'別の案内には代引手数料は324円と記載。')]
    before=copy.deepcopy(records)
    report=run('発送の代引手数料は440円です。',records)
    row=report['source_term_variations'][0]
    assert row['values_yen']==[324,440] and row['term']=='代引手数料'
    assert len(row['source_statements'])==2 and not row['verified']
    assert report['tasks'][0]['status']=='source_terms_variation_review_required'
    assert report['tasks'][0]['source_term_variations']==[row]
    assert not report['publication_approved'] and records==before
    assert 'selected_price' not in row


def test_fourth_source_difference_survives_three_candidate_display_limit():
    rows=[source(i,'代引手数料は440円です。') for i in range(3)]
    rows.append(source(3,'代引手数料は324円です。'))
    report=run('代引手数料は440円です。',rows)
    assert len(report['tasks'][0]['source_candidates'])==3
    assert report['source_term_variations'][0]['values_yen']==[324,440]
    assert len(report['source_term_variations'][0]['source_statements'])==4


@pytest.mark.parametrize('text',['代引手数料￥４４０（税込み）','代引き手数料：440円',
                                '代金引換手数料は440円'])
def test_normalized_label_currency_and_fullwidth_digits(text):
    report=run('代引手数料を確認します。',[source(1,text),source(2,'代引手数料は324円。')])
    assert report['source_term_variations'][0]['values_yen']==[324,440]


@pytest.mark.parametrize('other',[
    source(2,'代引手数料324円。',age=2),
    source(2,'代引手数料324円。',product='別商品'),
    source(2,'代引手数料324円。',url='https://other.example/info')])
def test_ineligible_source_cannot_become_a_variation_candidate(other):
    assert run('代引手数料440円。',[source(1,'代引手数料440円。'),other])['source_term_variations']==[]


@pytest.mark.parametrize('first,second',[
    ('送料500円。','代引手数料440円。'),
    ('代引手数料440円。','代引手数料440円。'),
    ('商品価格500円。','商品価格700円。'),
    ('送料500〜1000円。','送料700円。'),
    ('送料￥500～￥1000。','送料700円。'),
])
def test_distinct_fee_kinds_equal_values_and_ranges_are_not_conflated(first,second):
    assert run('送料と代引手数料を確認。',[source(1,first),source(2,second)])['source_term_variations']==[]


def test_different_scope_is_preserved_as_a_question_not_a_proven_contradiction():
    report=run('送料を確認します。',[source(1,'本州の送料は500円。'),
                                   source(2,'離島の送料は900円。')])
    row=report['source_term_variations'][0]
    assert '本州' in row['source_statements'][0]['excerpt']
    assert '離島' in row['source_statements'][1]['excerpt']
    assert row['status']=='source_terms_variation_review_required'
    assert row['human_review_required'] and not row['verified']


def test_same_page_only_does_not_create_cross_page_difference():
    rows=[source(1,'送料500円。送料900円。')]
    assert run('送料を確認。',rows)['source_term_variations']==[]


@pytest.mark.parametrize('label', ['送料\n1個口につき880円。',
                                  '送料1個口または1個あたり880円。',
                                  '送料１個口あたり８８０円。'])
def test_per_parcel_shipping_label_does_not_hide_a_page_difference(label):
    report=run('送料を確認します。',[source(1,label),source(2,'送料756円。')])
    row=report['source_term_variations'][0]
    assert row['term']=='送料' and row['values_yen']==[756,880]
    assert not row['verified'] and not report['publication_approved']


def test_shipping_label_cannot_consume_a_following_cod_fee():
    report=run('送料と代引手数料を確認。',
               [source(1,'送料は別途必要。代引手数料440円。'),source(2,'送料756円。')])
    assert report['source_term_variations']==[]


def test_current_source_review_ui_displays_variations_without_html_execution():
    from streamlit.testing.v1 import AppTest
    sources=[source(1,'代引手数料440円。<script>alert(1)</script>'),
             source(2,'代引手数料324円。')]
    details={'official_url':'https://example.com/',
             'seo_metadata':{'source_snapshot':capture_sources('商品',sources,{'example.com'},NOW)}}
    report=build_source_review(json.dumps(details).encode(),'代引手数料を確認。'.encode(),NOW)
    app=AppTest.from_string('import streamlit as st\nfrom source_review_ui import render_source_result\n'
                           +'render_source_result(st, '+repr(report)+')').run()
    assert not app.exception
    assert any('金額に差' in x.value for x in app.warning)
    assert any('<script>' in x.value for x in app.code)
    assert report['publication_approved'] is False
