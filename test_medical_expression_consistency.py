import pytest
from affiliate_article_guard import review_article
from affiliate_quality_v5 import safe_sentences
from test_affiliate_article_guard import article, URL

@pytest.mark.parametrize('claim', [
    '腰痛が治る。', '体験談：飲んだら治った。個人の感想です。',
    '薬をやめられる。', '服薬を中止できます。',
    '副作用はゼロ。', '副作用がありません。',
    '陰性なら病気ではありません。', '陰性であればがんではない。',
    '医師が認めた効果。', '飲むだけで血糖値が下がります。',
    '薬の服用を中止できます。', 'この食品で処方薬をやめることができます。',
    '病院に行かなくてよい。', '医療機関での検査の代わりになります。',
    '陰性なら安心です。',
])
def test_medical_claims_held_in_article_and_removed_from_social(claim):
    result = review_article(article(body=claim), '生活用品', '暮らし', URL, claim)
    assert not result['approved']
    assert 'high_risk_claim' in {i['code'] for i in result['issues']}
    assert claim not in safe_sentences(claim)

@pytest.mark.parametrize('sentence', ['素材とサイズを確認してください。', '服薬中の方は医師や薬剤師に相談してください。'])
def test_neutral_guidance_remains_in_social(sentence):
    assert safe_sentences(sentence) == sentence

@pytest.mark.parametrize('claim', ['薬の服用を\n中止できます。',
                                  '陰性なら\n安心です。',
                                  '病院に行かなくて\nよい。'])
def test_line_break_cannot_hide_medical_claim(claim):
    result = review_article(article(body=claim), '生活用品', '暮らし', URL, claim)
    assert 'high_risk_claim' in {issue['code'] for issue in result['issues']}
    assert safe_sentences(claim) == '商品の特徴と利用前の注意点を記事でご確認ください。'
