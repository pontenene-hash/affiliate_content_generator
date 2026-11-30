import pytest
from affiliate_article_guard import _review_text_requires_verification
from release_review import review_quotes
from generation_control import prepare_page, CallBudget
from stage20_quality import initial_sections
from datetime import datetime, timezone


@pytest.mark.parametrize('text', [
    '未検証の体験談や出典不明の情報を事実として受け取ると誤解につながります。特にこのサービスでは仕様を確認しましょう。',
    '感情的な口コミや評判ではなく、客観的な仕様を基準に比較しましょう。',
    '口コミを調べる際は、あくまで「どのような点に注意して自ら確認すべきか」というヒントの一つとして捉えましょう。',
])
def test_procedural_cautions_not_treated_as_testimonial_attribution(text):
    assert not _review_text_requires_verification(text)
    assert not review_quotes(text, [])


@pytest.mark.parametrize('text', ['口コミでは満足という声があります。', '口コミによると便利です。',
                                  '口コミ：「使いやすかった」', '口コミを確認しましょう。口コミでは安いと評判です。'])
def test_actual_attribution_still_requires_review(text):
    assert _review_text_requires_verification(text) or review_quotes(text, [])


def test_general_article_gets_two_planned_halves_without_increasing_call_budget():
    now = datetime.now(timezone.utc)
    page = {'url': 'https://example.com/item', 'sources': [
        {'url': 'https://example.com/item', 'text': '商品の素材と用途の説明。', 'fetched_at': now.isoformat()}]}
    preparation, _ = prepare_page('生活用品', '暮らし', page, '選び方', now)
    assert preparation.strategy == 'planned_sections' and preparation.max_calls == 3
    calls = []
    def generate(prompt, **kwargs):
        calls.append(prompt)
        return '前半' if len(calls) == 1 else '後半'
    budget = CallBudget(generate, preparation.max_calls)
    assert initial_sections(budget, '制作ルール', '生活用品', '暮らし', preparation.strategy) == '前半\n\n後半'
    assert '章別目標' in calls[0] and '章別目標' in calls[1] and budget.remaining == 1
