import copy

import pytest

from affiliate_article_guard import review_article
from affiliate_quality_v5 import FALLBACK, safe_sentences
from derivative_review import review_derivatives
from editorial_review import editorial_review
from test_affiliate_article_guard import article, URL
from test_derivative_review import bundle, ARTICLE, LINK
from text_review import prose_findings


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('Network forbidden'))


CLAIMS = [
    '腰痛が治\u200bる。', '腰痛が治**る**。', '腰痛が治&#x308b;。',
    '腰痛が治<span>る</span>。', '腰痛が治<!--注記-->る。',
    '腰痛が治\ufe0fる。', '副作用が<strong>ゼロ</strong>。',
    '副作用が<span>０</span>。', '薬の服用を\u2060中止できます。',
    '陰性なら安&#x5fc3;です。', '陰性なら安\n心です。',
    '腰痛が治_る_。', '腰痛が治`る`。', '腰痛が治~~る~~。',
]


@pytest.mark.parametrize('claim', CLAIMS)
def test_formatted_claim_is_held_and_never_exported_as_safe_social(claim):
    md = article(body=claim)
    before = md
    result = review_article(md, '生活用品', '暮らし', URL, '公式資料')
    assert 'high_risk_claim' in {x['code'] for x in result['issues']}
    assert not result['approved'] and md == before
    assert safe_sentences(claim) == FALLBACK


@pytest.mark.parametrize('claim', CLAIMS)
def test_formatted_medical_claim_in_video_or_image_copy_is_reviewed(bundle, claim):
    bundle['social_plan']['reel']['scenes'][0]['caption'] = claim
    before = copy.deepcopy(bundle)
    result = review_derivatives(ARTICLE, bundle, '商品', LINK)
    assert any(x['code'] == 'derivative_medical_expression_review'
               and 'scenes/0/caption' in x['path'] for x in result['issues'])
    assert not result['publication_approved'] and bundle == before


@pytest.mark.parametrize('text', [
    '素材とサイズを確認してください。',
    '服薬中の方は医師や薬剤師に相談してください。',
    '服薬中の方は<strong>医師</strong>や薬剤師に相談してください。',
    'VHS・DVD・MP4の対応形式を確認しましょう。',
    'ＣＯＮＣの商品情報をご確認ください。',
])
def test_ordinary_guidance_is_not_removed(text):
    assert safe_sentences(text) == text
    assert not prose_findings(text)


@pytest.mark.parametrize('text', [
    '発送による納品の 경우는、条件を確認します。',
    '発送による納品の <b>경우는</b>、条件を確認します。',
    '発送による納品の &#xacbd;&#xc6b0;&#xb294;、条件を確認します。',
    '発送による納品の \u1100\u1167\u11bc\u110b\u116e\u1102\u1173\u11ab、条件を確認します。',
])
def test_unexpected_hangul_in_article_is_reviewed_without_automatic_translation(text):
    assert prose_findings(text)[0]['code'] == 'unexpected_script'
    md = article(body=text)
    result = review_article(md, '生活用品', '暮らし', URL, '公式資料')
    assert 'unexpected_script' in {x['code'] for x in result['issues']}
    assert not result['approved']
    assert 'unexpected_script' in {x['code'] for x in editorial_review(md)['findings']}
    assert safe_sentences(text) == FALLBACK


def test_hangul_name_is_a_review_candidate_not_a_false_translation_approval():
    assert prose_findings('正式名称「한국」を引用しています。')
    assert not prose_findings('VHS/Hi8/MP4で納品します。')
    assert not prose_findings('```\ncode = "한국"\n```')
    assert not prose_findings('[参照](https://example.com/한국)')


def test_mixed_language_in_carousel_is_flagged_at_its_exact_path(bundle):
    bundle['social_plan']['carousel']['slides'][0]['body'] = '発送の 경우는、条件を確認します。'
    result = review_derivatives(ARTICLE, bundle, '商品', LINK)
    assert any(x['code'] == 'derivative_unexpected_script' and 'slides/0/body' in x['path']
               for x in result['issues'])


def test_one_risky_sentence_does_not_remove_separate_neutral_guidance():
    safe = '利用前に公式案内を確認してください。'
    assert safe_sentences('腰痛が治\u200bる。' + safe) == safe


def test_multiple_risks_cannot_hide_one_another_after_sentence_filtering():
    assert safe_sentences('腰痛が治る。別の腰痛も治<!--注記-->る。') == FALLBACK


def test_hidden_claim_and_language_mixture_in_generation_instructions_stay_held(bundle):
    bundle['social_plan']['creative_prompts']['product_promo_image']['prompt'] = (
        '画像に「治**る**」と記載。発送の 경우는、条件を確認。')
    report = review_derivatives(ARTICLE, bundle, '商品', LINK)
    assert {'creative_instruction_medical_expression_review', 'creative_instruction_language_review'} <= {
        x['code'] for x in report['issues']}
    assert report['status'] == 'review_required' and not report['publication_approved']


def test_repaired_saved_article_retains_original_and_matches_its_creative_binding():
    import hashlib
    import json
    from pathlib import Path
    root = Path('editorial_samples/46529940491/article_01')
    original = (root/'original_article.md').read_text()
    repaired = (root/'revised_article.md').read_text()
    assert prose_findings(original) and not prose_findings(repaired)
    assert 'にいざビデオテープ' in original and 'にいざビデオテープ' not in repaired
    bundle = json.loads((root/'revised_creative.json').read_text())
    assert bundle['article_sha256'] == hashlib.sha256(repaired.encode()).hexdigest()


def test_manual_export_and_batch_share_the_new_language_and_medical_guards():
    from test_manual_quality import sample
    from manual_quality import review_manual_outputs
    from auto_pipeline import full_quality
    result, plan, assets = sample()
    text = result['article'] + '\n腰痛が治**る**。発送の 경우는、条件を確認。'
    result['article'] = text
    manual = review_manual_outputs(result, plan, assets)
    expected = {'unexpected_script', 'high_risk_claim'}
    assert expected <= {x['code'] for x in manual['sections']['article']['issues']}
    batch = full_quality(text, {'text':'公式資料','title':'商品'}, {'title':'商品','genre':'暮らし'}, URL)
    assert expected <= {x['code'] for x in batch['issues']}
    assert not manual['publication_approved'] and not batch['approved']
