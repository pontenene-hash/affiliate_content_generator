import copy
import hashlib
import json

import pytest

from derivative_review import review_derivatives, body_digest
from test_revision_recheck import details, export

LINK = 'https://example.com/ad?ref=registered'
ARTICLE = '# 商品の選び方\n\n## 特徴\n\n用途と確認事項を整理します。'


@pytest.fixture
def bundle():
    post = {'text': '【PR】\n用途と確認事項を整理します。\n' + LINK}
    video = {'caption': '【PR】利用前に確認しましょう。',
             'description': '【PR】利用前に確認しましょう。', 'total_duration': '45秒',
             'scenes': [{'caption': '利用前の確認', 'duration': f'{n}秒'} for n in (4, 8, 8, 7, 7, 7, 4)]}
    plan = {'x_posts': [copy.deepcopy(post)], **{k: copy.deepcopy(post) for k in ('threads', 'facebook', 'line')},
            'carousel': {'caption': '【PR】利用前に確認しましょう。',
                         'slides': [{'title': '確認事項', 'body': f'用途の観点{i}を整理しましょう。'} for i in range(9)]},
            **{k: copy.deepcopy(video) for k in ('reel', 'youtube', 'tiktok')},
            'creative_prompts': {k: {'prompt': '記事に沿った説明用イメージ。'} for k in ('product_promo_image', 'store_pop_image')}}
    for key in ('reel', 'youtube', 'tiktok'):
        plan[key]['scenes'][1].update(scene_type='content', caption=key + '用の確認ポイント')
    return {'post_id': 0, 'title': '商品の選び方', 'product_name': '商品', 'affiliate_url': LINK,
            'article_sha256': body_digest(ARTICLE), 'social_plan': plan,
            'blog_images': [{'prompt': '説明用イメージ。'} for _ in range(4)],
            'gbp': {'post': '【PR】用途と確認事項を整理します。',
                    'image_prompt': '説明用イメージ。', 'video_prompt': '45秒。ナレーションなし。'}}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('Network forbidden'))


def check(bundle, article=ARTICLE):
    return review_derivatives(article, bundle, '商品', LINK, official_url='https://example.com/')


def test_complete_is_always_unapproved_and_does_not_modify_input(bundle):
    before = copy.deepcopy(bundle)
    report = check(bundle)
    assert report['issues'] == [] and report['body_binding'] == 'matches'
    assert report['post_count'] == 9 and report['generation_calls'] == 0
    assert not report['publication_approved'] and report['human_review_required']
    assert bundle == before


def test_editing_body_or_title_invalidates_old_creative_binding(bundle):
    result = check(bundle, ARTICLE.replace('商品の選び方', '商品を依頼する前に'))
    assert {r['code'] for r in result['issues']} >= {'derivative_title_mismatch', 'derivative_body_binding_required'}


def test_claims_are_checked_even_when_identical_to_article_or_hash_matches(bundle):
    article = ARTICLE + '\n陰性なら安心です。'
    bundle['social_plan']['reel']['scenes'][0]['caption'] = '陰性なら安心です。'
    bundle['article_sha256'] = body_digest(article)
    issues = check(bundle, article)['issues']
    assert any(i['code'] == 'derivative_medical_expression_review' and 'scenes/0/caption' in i['path'] for i in issues)


@pytest.mark.parametrize('field,text,expected', [
    ('threads', '料金は700円です。', 'derivative_claim_context_review'),
    ('facebook', '詳しくは記事はこちら：' + LINK, 'article_cta_uses_advertiser_url'),
    ('line', '詳細はhttps://other.example/ad', 'unregistered_destination'),
    ('threads', '確認済みの商品特徴です。', 'derivative_unverified_status'),
])
def test_edited_copy_requires_context_review(bundle, field, text, expected):
    bundle['social_plan'][field]['text'] = '【PR】' + text
    assert expected in {i['code'] for i in check(bundle)['issues']}


def test_each_post_disclosure_and_destination_setup_are_checked(bundle):
    bundle['social_plan']['carousel']['caption'] = 'プロフィールをご覧ください。'
    bundle['gbp']['post'] = ''
    issues = check(bundle)['issues']
    assert any(i['code'] == 'social_post_disclosure' and 'carousel' in i['path'] for i in issues)
    assert any(i['code'] == 'destination_setup_review' for i in issues)
    assert any(i['code'] == 'social_post_missing' and i['path'] == '/gbp/post' for i in issues)


def test_line_wrapped_medical_text_and_divergent_image_prompt_are_checked(bundle):
    bundle['social_plan']['reel']['scenes'][1]['caption'] = '薬の服用を\n中止できます。'
    bundle['social_plan']['creative_prompts']['product_promo_image'] = {
        'catch_copy': '新しい見出し', 'sub_copy': '補足',
        'prompt': '画像内の見出しは「古い見出し」、補足は「」。'}
    codes = {i['code'] for i in check(bundle)['issues']}
    assert codes >= {'derivative_medical_expression_review', 'prompt_copy_mismatch'}


def test_prompt_line_breaks_after_punctuation_are_not_content_mismatches(bundle):
    bundle['social_plan']['creative_prompts']['product_promo_image'] = {
        'catch_copy': '確認した？', 'sub_copy': '利用前に確認。',
        'prompt': '画像内の見出しは「確認した？\n」、補足は「利用前に確認。\n」。'}
    assert 'prompt_copy_mismatch' not in {i['code'] for i in check(bundle)['issues']}


def test_historical_findings_never_reenter_content_scan(bundle):
    before = check(bundle)
    bundle['cross_review'] = {'flags': [{'claim': '必ず治る。https://other.example/ad'}]}
    bundle['creative_export_review'] = {'nested': '陰性なら安心です。'}
    bundle['stage31_45_review'] = before
    assert check(bundle)['issues'] == before['issues']


def test_repeated_instructions_are_grouped_but_never_silently_approved(bundle):
    for item in bundle['social_plan']['creative_prompts'].values():
        item['prompt'] = '陰性なら安心です。'
    report = check(bundle)
    assert len(report['instruction_findings']) == 1
    assert len(report['instruction_findings'][0]['paths']) == 2
    assert report['status'] == 'review_required' and not report['publication_approved']


def test_missing_x_and_blog_data_remain_incomplete(bundle):
    bundle['social_plan']['x_posts'] = []
    bundle.pop('blog_images')
    assert {i['code'] for i in check(bundle)['issues']} >= {'social_post_missing', 'creative_structure_blog_images'}


def test_duplicate_carousel_copy_is_not_treated_as_finished_creative(bundle):
    bundle['social_plan']['carousel']['slides'][1] = copy.deepcopy(bundle['social_plan']['carousel']['slides'][0])
    assert 'creative_structure_repeated_slide_body' in {i['code'] for i in check(bundle)['issues']}


@pytest.mark.parametrize('mode', ['wrong_product', 'wrong_link', 'bad_plan', 'bad_post', 'bad_id', 'oversized'])
def test_crossed_or_malformed_uploads_are_rejected(bundle, mode):
    if mode == 'wrong_product': bundle['product_name'] = '別商品'
    if mode == 'wrong_link': bundle['affiliate_url'] = 'https://example.com/wrong'
    if mode == 'bad_plan': bundle['social_plan'] = []
    if mode == 'bad_post': bundle['social_plan']['threads'] = []
    if mode == 'bad_id': bundle['post_id'] = True
    if mode == 'oversized': bundle['untrusted'] = 'a' * 5_000_001
    with pytest.raises(ValueError): check(bundle)


def test_source_panel_uses_current_uploaded_creative_not_saved_quality_status(bundle):
    from source_review_ui import build_source_review, render_source_result
    from test_source_review_ui import details, NOW
    from streamlit.testing.v1 import AppTest
    value = details()
    value.update(affiliate_url=LINK, article_sha256=body_digest(ARTICLE))
    first = build_source_review(json.dumps(value).encode(), ARTICLE.encode(), NOW, bundle_raw=json.dumps(bundle).encode())
    bundle['social_plan']['line']['text'] = '薬の服用を中止できます。<script>test</script>'
    second = build_source_review(json.dumps(value).encode(), ARTICLE.encode(), NOW, bundle_raw=json.dumps(bundle).encode())
    assert first['derivative_review']['bundle_sha256'] != second['derivative_review']['bundle_sha256']
    assert any(i['code'] == 'derivative_medical_expression_review' for i in second['derivative_review']['issues'])
    app = AppTest.from_string('import streamlit as st\nfrom source_review_ui import render_source_result\n'
                             + 'render_source_result(st, ' + repr(second) + ')').run()
    assert not app.exception
    assert any('<script>test</script>' in row.value for row in app.code)


def test_offline_revision_export_preserves_original_bundle_and_current_review(export, tmp_path, bundle):
    from preview_revision_review import recheck_export
    from test_revision_recheck import LINK as saved_link
    original = (export/'creative_outputs/post_0/all_prompts.json').read_bytes()
    edited = tmp_path/'edited.md'; edited.write_text(ARTICLE)
    bundle['affiliate_url'] = saved_link
    creative = tmp_path/'edited.json'; creative.write_text(json.dumps(bundle))
    output = tmp_path/'rechecked'
    report = recheck_export(export, 1, edited, output, bundle_path=creative)
    assert (export/'creative_outputs/post_0/all_prompts.json').read_bytes() == original
    assert report['derivative_status'] == 'rechecked_human_review_required'
    assert not report['derivative_review']['publication_approved']
    saved = json.loads((output/'revised_creative.json').read_text())
    assert saved == dict(bundle, publication_approved=False, human_review_required=True)
    assert json.loads((output/'derivative_review.json').read_text()) == report['derivative_review']


def test_wrong_post_id_fails_before_creating_revision_directory(export, tmp_path, bundle):
    from preview_revision_review import recheck_export
    edited = tmp_path/'edited.md'; edited.write_text(ARTICLE)
    bundle['post_id'] = 1
    creative = tmp_path/'edited.json'; creative.write_text(json.dumps(bundle))
    with pytest.raises(ValueError, match='post ID'):
        recheck_export(export, 1, edited, tmp_path/'out', bundle_path=creative)
    assert not (tmp_path/'out').exists()


def test_generation_pipeline_binds_bundle_to_real_body_and_exports_review(monkeypatch, tmp_path, bundle):
    import auto_pipeline
    import auto_creative
    saved = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_pipeline, 'gemini_call_with_fallback', lambda generate: generate('fixture'))
    monkeypatch.setattr(auto_creative, 'build_bundle', lambda *args: copy.deepcopy(bundle))
    monkeypatch.setattr(auto_creative, 'save_bundle', lambda result: saved.append(copy.deepcopy(result)))
    assert auto_pipeline.creative_for_draft('## 送料\n## 比較\n## 注意', '商品の選び方',
                                           '商品', 0, LINK, original_article=ARTICLE) == 'saved'
    assert saved[0]['article_sha256'] == body_digest(ARTICLE)
    assert saved[0]['creative_context_sha256'] != saved[0]['article_sha256']
    assert saved[0]['derivative_review']['body_binding'] == 'matches'
    assert not saved[0]['derivative_review']['publication_approved']
