"""A WordPress uncertainty must stop later generation, saves, and SNS work."""
from unittest.mock import Mock

import pytest

import article_history
import auto_pipeline as pipeline
from wordpress_draft_safety import WordPressSafetyStop


@pytest.mark.parametrize('held', [False, True])
@pytest.mark.parametrize('code,draft_id', [('wp_preflight_failed',None),('wp_save_unconfirmed',42),
                                         ('wp_unknown_save_requires_review',None)])
def test_batch_stops_both_save_routes_and_retains_recovery_id(monkeypatch,tmp_path,held,code,draft_id):
    import generation_control
    import partial_repair
    import section_engine
    import stage5_repair
    import socket
    import time
    from integrated_review import Preparation
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('WP_SAVE_HELD_DRAFTS','true')
    monkeypatch.setattr(time,'sleep',lambda _:None)
    monkeypatch.setattr(socket.socket,'connect',lambda *a:pytest.fail('Network forbidden'))
    monkeypatch.setattr(article_history,'_config',lambda:None)
    monkeypatch.setattr(article_history,'load_history',lambda:[])
    items=[{'title':f'商品{i}','genre':'暮らし','product_url':f'https://example.com/{i}',
            'affiliate_url':f'https://example.com/ad/{i}'} for i in range(5)]
    monkeypatch.setattr(pipeline,'load_verified_items',lambda:items)
    monkeypatch.setattr(pipeline,'affiliate_links',lambda:{})
    monkeypatch.setattr(pipeline,'public_url',lambda url:url)
    monkeypatch.setattr(pipeline,'page_text',lambda url:{'title':'商品','url':url,'text':'公式説明。'})
    monkeypatch.setattr(pipeline,'brave_search',lambda *a:[])
    monkeypatch.setattr(generation_control,'prepare_page',lambda *a:(Preparation('商品','暮らし',
        'single_then_targeted_repair',2,(),(),()),[]))
    generate=Mock(return_value='# 商品の選び方\n\n## 特徴\n\n利用前に確認しましょう。')
    monkeypatch.setattr(pipeline,'llm',generate)
    monkeypatch.setattr(pipeline,'full_quality',lambda *a:{'approved':not held,'issues':[]})
    monkeypatch.setattr(partial_repair,'repair_duplicates',lambda md,q,*a:(md,q,'none'))
    monkeypatch.setattr(stage5_repair,'revise_checked_article',lambda md,q,*a:(md,q,'none'))
    monkeypatch.setattr(section_engine,'complete_sections',lambda md,_,audit,*a,**k:(md,audit(md),[]))
    save=Mock(side_effect=WordPressSafetyStop(code,key='a'*64,draft_id=draft_id))
    history=Mock(side_effect=AssertionError('Unconfirmed draft recorded'))
    creative=Mock(side_effect=AssertionError('SNS called after uncertain save'))
    monkeypatch.setattr(pipeline,'wp_draft',save)
    monkeypatch.setattr(article_history,'save_article',history)
    monkeypatch.setattr(pipeline,'creative_for_draft',creative)
    result=pipeline.run_batch(5)
    assert result['processed']==0 and result['unhandled_tasks']==4
    assert result['batch_status']=='stopped' and result['stop_reason']=='wordpress_safety_stop'
    assert result['stop_detail']==code and len(result['results'])==1
    row=result['results'][0]
    assert row['draft_save']=={'request_key':'a'*64,'draft_id':draft_id,'confirmation_required':True}
    assert row.get('wp_id')==draft_id
    assert generate.call_count==save.call_count==1
    history.assert_not_called();creative.assert_not_called()
    from operation_dashboard import render_html,render_github_summary,stop_detail_label
    assert stop_detail_label(code) in render_html(result['operations_dashboard'])
    assert stop_detail_label(code) in render_github_summary(result)
    assert result['operations_dashboard']['attention'][0]['wp_id']==draft_id
    from workbench_ui import report_rows
    display=report_rows(result,'fixture')['rows'][0]
    assert display['理由']==stop_detail_label(code)
    assert display['下書き確認用ID']==(draft_id if draft_id is not None else '未取得')
    assert '再送しない' in display['次の操作']


def test_error_diagnostics_do_not_export_arbitrary_key_or_identifier():
    error=WordPressSafetyStop('wp_save_unconfirmed',key='password=NEVER_EXPORT',draft_id='secret')
    assert error.key is None and error.draft_id is None and 'NEVER_EXPORT' not in str(error)


def test_draft_journal_artifact_retains_only_json_for_review():
    from pathlib import Path
    import yaml
    w=yaml.load((Path(__file__).parent/'.github/workflows/affiliate_auto.yml').read_text(),Loader=yaml.BaseLoader)
    step=next(s for s in w['jobs']['generate']['steps'] if s['name']=='Upload draft confirmation records')
    assert step['if']=='always()' and step['with']['path']=='data/wp_draft_journal/*.json'
