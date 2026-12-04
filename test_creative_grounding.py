import pytest
from creative_grounding import build_brief
A='## 品揃え\n## 送料\n### 交換部品\n## まとめ'
def b(**kw): return build_brief(A,'商品',**kw)
def test_slides(): assert len(b()['slides'])==9
def test_videos(): assert set(b()['videos'])=={'reel','youtube','tiktok','gbp'}
def test_duration(): assert all(sum(s['seconds'] for s in v['scenes'])==45 for v in b()['videos'].values())
def test_brief_timing_matches_export_cover_and_cta():
    assert all(v['scenes'][0]['seconds']==v['scenes'][-1]['seconds']==4 for v in b()['videos'].values())
    assert b()['videos']['gbp']['ratio']=='9:16'
def test_dubbing_uses_service_terms():
    brief=build_brief(A,'エイペックスダビング',affiliate_url='https://example.com/ad')
    assert 'サービス情報' in brief['social']['x']['cta']['text']
    assert '#利用前チェック' in brief['hashtags']
def test_gbp_primary_and_safety_fallback_keep_four_second_cover_and_cta():
    from auto_creative import _gbp_video_prompt
    from affiliate_quality_v5 import _safe_gbp_prompt
    import re
    for prompt in (_gbp_video_prompt('記事','商品'), _safe_gbp_prompt('必ず治る',video=True)):
        ranges=[tuple(map(int,m)) for m in re.findall(r'(\d+)〜(\d+)秒',prompt)]
        assert ranges[0]==(0,4) and ranges[-1]==(41,45)
        assert all(a[1]==b[0] for a,b in zip(ranges,ranges[1:]))
def test_styles(): assert len({v['style'] for v in b()['videos'].values()})==4
def test_no_narration(): assert not any(v['narration'] for v in b()['videos'].values())
def test_topics(): assert b()['topics']==['品揃え','送料','交換部品']
def test_hashtags(): assert len(b()['hashtags'])==5
def test_no_approval(): assert b()['human_review_required'] and not b()['publication_approved']
def test_no_url(): assert b()['social']['x']['cta']['url'] is None
def test_affiliate(): assert '広告' in b(affiliate_url='https://example.com/ad')['social']['x']['cta']['text']
def test_article(): assert b(article_url='https://example.com/post')['social']['x']['cta']['text']=='記事を読む'
def test_same_url():
    with pytest.raises(ValueError): b(article_url='https://example.com/ad',affiliate_url='https://example.com/ad')
def test_bad_url():
    with pytest.raises(ValueError): b(article_url='javascript:alert(1)')
def test_short():
    with pytest.raises(ValueError): build_brief('## 一つ','商品')
