import pytest
import requests
from stage44_operations import status_code, safe_error, wordpress_endpoint, reject_redirect, preview_manifest, article_review_flags
from stage25_30 import retry_kind

@pytest.mark.parametrize('code,expected', [(401,'stop_batch'),(403,'stop_batch'),(429,'stop_batch'),(503,'retry'),(404,'model_missing'),(400,'stop_request')])
def test_http_error(code,expected):
    response=requests.Response(); response.status_code=code
    exc=requests.HTTPError('secret=DO_NOT_EXPORT',response=response)
    assert status_code(exc)==code
    assert retry_kind(exc)==expected
    assert 'DO_NOT_EXPORT' not in safe_error(exc)

@pytest.mark.parametrize('base',['http://example.com','https://user:pass@example.com','https://example.com?x=1','https://example.com/#x','https:///'])
def test_bad_base(base):
    with pytest.raises(ValueError): wordpress_endpoint(base,'/api')

def test_good_base():
    assert wordpress_endpoint('https://example.com/blog/','/api')=='https://example.com/blog/api'

@pytest.mark.parametrize('code',[301,302,303,307,308])
def test_redirect(code):
    r=requests.Response(); r.status_code=code
    with pytest.raises(RuntimeError): reject_redirect(r)

def test_manifest(tmp_path):
    from stage31_45 import preview_paths
    import json
    for i in range(5):
        dest,post=preview_paths(5,i)
        for p in [dest/'article.md',dest/'article.html',dest/'article.json',__import__('pathlib').Path('creative_outputs')/f'post_{post}'/'all_prompts.json']:
            f=tmp_path/p; f.parent.mkdir(parents=True,exist_ok=True); f.write_text('{}')
    result={'processed':5,'results':[dict(keyword=str(i),angle='比較',status='preview_only',creative='saved') for i in range(5)]}
    m=preview_manifest(tmp_path,result,5)
    assert len(m['articles'])==5 and not m['publication_approved']
    assert len(m['articles'][0]['files'][0]['sha256'])==64
    assert m['articles'][0]['creative_flags']
    (tmp_path/'preview_outputs/article_01/article.md').unlink()
    with pytest.raises(RuntimeError): preview_manifest(tmp_path,result,5)

@pytest.mark.parametrize('value',[None,[],{'social_plan':None},{'social_plan':{'carousel':{'slides':None}}}])
def test_invalid_creative_schema(value):
    from stage44_operations import creative_flags
    assert creative_flags(value)==['invalid_creative_schema']

def test_valid_creative_schema():
    from stage44_operations import creative_flags
    assert 'carousel_count' in creative_flags({})


def test_preview_quality_summary_does_not_export_article_or_issue_messages():
    details = {'title': '非公開の商品名', 'quality': {'approved': False, 'issues': [
        {'code': 'article_too_short', 'message': '非公開の記事本文と秘密'},
        {'code': 'token=secret', 'message': '別の秘密'},
    ]}}
    summary = article_review_flags(details)
    assert summary == {'automatic_quality_passed': False,
                       'issue_codes': ['article_too_short', 'invalid_issue_code']}
    assert '秘密' not in str(summary)


@pytest.mark.parametrize('details', [{}, [], {'quality': {'approved': 1}},
                                     {'quality': {'approved': True, 'issues': 'bad'}}])
def test_preview_quality_summary_fails_closed(details):
    assert article_review_flags(details) == {
        'automatic_quality_passed': False, 'issue_codes': ['invalid_quality_schema']}
