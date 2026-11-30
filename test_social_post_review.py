import pytest
from social_post_review import review_posts
from social_tools import social_text
from manual_quality import review_manual_outputs


@pytest.mark.parametrize('heading', ['Threads投稿', 'Facebook投稿', 'LINE配信文', 'Instagram投稿',
                                      'Instagramリール', 'YouTube', 'TikTok'])
def test_pr_in_first_post_does_not_cover_later_platform(heading):
    text = 'X（旧Twitter）投稿案\n【パターン1】\n【PR】紹介します。\n\n' + heading + '\n商品を見てください。'
    r = review_posts(text, True)
    assert r['post_count'] == 2
    assert r['issues'] == [{'code': 'social_post_disclosure', 'severity': 'block',
                            'message': f'{heading}の冒頭に【PR】等の広告表記がありません'}]


def test_two_x_posts_each_require_ad_disclosure():
    text = 'X（旧Twitter）投稿案\n【パターン1】\n【PR】商品案内\n【パターン2】\n商品案内'
    assert review_posts(text, True)['issues'][0]['message'].startswith('【パターン2】')


def test_disclosure_only_at_end_is_flagged():
    text = 'LINE配信文\n' + '商品案内' * 35 + '【PR】'
    assert review_posts(text, True)['issues'][0]['code'] == 'social_post_disclosure'


def test_unstructured_edit_cannot_be_inferred_as_platform_pass():
    r = review_posts('【PR】商品案内', True)
    assert r['post_count'] == 0
    assert r['issues'][0]['code'] == 'social_format_review'


def test_store_only_has_no_affiliate_disclosure_requirement():
    assert review_posts('LINE配信文\n【商品案内】院内でご相談ください', False)['issues'] == []


def test_generated_post_format_and_manual_download_review():
    plan = {'x_posts': [{'text': '【PR】購入前に比較', 'hashtags': []},
                        {'text': '購入前に比較', 'hashtags': []}],
            'line': {'text': '【PR】利用条件をご確認ください'}}
    text = social_text(plan)
    result = {'article': '# 商品\n## 選び方\n' + '製品を比較しましょう。' * 40,
              'sales_mode': 'アフィリエイト',
              'quality_context': {'sales_mode': 'アフィリエイト', 'product_name': '商品',
                                  'destination_url': 'https://example.com/ad', 'source_text': '説明'},
              'social_text_override': text}
    r = review_manual_outputs(result, plan, {})
    assert r['social_posts']['post_count'] >= 3
    assert any(i['code'] == 'social_post_disclosure' and 'パターン2' in i['message']
               for i in r['sections']['social']['issues'])
    assert not r['publication_approved']


def test_streamlit_review_updates_after_social_editor_change(monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    import requests, product_registry
    from google import genai
    from test_manual_quality import sample

    def forbidden(*args, **kwargs):
        raise AssertionError('external connection')
    monkeypatch.setattr(requests.sessions.Session, 'request', forbidden)
    monkeypatch.setattr(genai, 'Client', forbidden)
    monkeypatch.setattr(product_registry, 'read_items', lambda: [])
    monkeypatch.setattr(product_registry, 'github_config', lambda: None)
    result, plan, assets = sample()
    result['quality_context'].update(sales_mode='アフィリエイト', destination_url='https://example.com/ad')
    result['social_text_override'] = 'LINE配信文\n【PR】商品案内'
    app = AppTest.from_file(str(Path(__file__).with_name('app.py')), default_timeout=20)
    app.session_state['affiliate_result'] = result
    app.session_state['affiliate_social_plan'] = {'x_posts': []}
    app.session_state['affiliate_sales_assets'] = assets
    app.run()
    assert not app.exception
    app.text_area(key='edit_social_offline').set_value('LINE配信文\n商品案内').run()
    assert not app.exception
    assert any('LINE配信文の冒頭に【PR】' in x.value for x in app.markdown)
