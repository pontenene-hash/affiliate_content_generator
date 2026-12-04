import pytest

from run_controls import BudgetExhausted


@pytest.mark.parametrize('component', ['revision','section'])
@pytest.mark.parametrize('failure', ['usage_unknown','authorization','ordinary'])
def test_repairs_propagate_stop_conditions_but_keep_original_on_ordinary_failure(component, failure):
    import requests
    if failure == 'usage_unknown': error = BudgetExhausted('usage unknown')
    elif failure == 'authorization':
        response=requests.Response();response.status_code=401
        error=requests.HTTPError(response=response)
    else: error = ValueError('invalid generated text')
    def generate(*a, **kw): raise error
    article = '# 商品\n\n## 特徴\n\n本文。\n\n## まとめ\n\n確認。'
    quality = {'approved':False,'issues':[{'code':'article_too_short'}]}
    def run():
        if component == 'revision':
            from stage5_repair import revise_checked_article
            return revise_checked_article(article, quality, '公式説明', '商品','商品 特徴',generate,
                                          lambda _:quality,lambda x:x,len)
        from section_engine import complete_sections
        return complete_sections(article,generate,lambda _:quality,len,attempts=1)
    if failure == 'ordinary': assert run()[0] == article
    else:
        with pytest.raises(type(error)): run()
