"""Exercise five full preview exports without external services or WordPress."""
import json
from pathlib import Path

import auto_pipeline
import pytest
from stage31_45 import validate_preview, validate_preview_identity
from stage44_operations import preview_manifest, verify_manifest


@pytest.mark.parametrize('failure', ['none', 'first', 'middle', 'last', 'creative', 'fatal', 'usage_unknown', 'provider_timeout', 'real_quality', 'medical_quality', 'reuse_topics', 'paced'])
def test_five_generated_preview_exports_are_isolated(monkeypatch, tmp_path, failure):
    import article_history
    import generation_control
    import partial_repair
    import section_engine
    import stage5_repair
    import time
    from integrated_review import Preparation

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, 'sleep', lambda _: None)
    clock, starts = [0.0], []
    if failure == 'paced':
        monkeypatch.setenv('PONTE_ARTICLE_INTERVAL_SECONDS', '300')
        monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
        monkeypatch.setattr(time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0]+seconds))
    monkeypatch.setattr(article_history, '_config', lambda: None)
    items = [{'title': f'商品{i}', 'genre': '暮らし',
              'product_url': f'https://example.com/product/{i}',
              'affiliate_url': f'https://example.com/ad/{i}'} for i in range(5)]
    monkeypatch.setattr(auto_pipeline, 'load_verified_items', lambda: items)
    monkeypatch.setattr(auto_pipeline, 'affiliate_links', lambda: {})
    monkeypatch.setattr(auto_pipeline, 'public_url', lambda url: url)
    monkeypatch.setattr(auto_pipeline, 'page_text', lambda url: {
        'title': '公式商品', 'url': url, 'text': '公式商品の特徴。', 'sources': [], 'guides': []})
    monkeypatch.setattr(auto_pipeline, 'brave_search', lambda *args: [])
    generated = []
    if failure in ('usage_unknown', 'provider_timeout'):
        monkeypatch.setenv('PONTE_REPORTED_TOKEN_LIMIT', '600000')
    failed_call = {'first': 1, 'middle': 3, 'last': 5, 'fatal': 3}.get(failure)

    def forbidden_network(*args, **kwargs):
        raise AssertionError('Unexpected network connection')

    import socket
    monkeypatch.setattr(socket.socket, 'connect', forbidden_network)
    monkeypatch.setattr(socket, 'create_connection', forbidden_network)

    def fake_llm(prompt, **kwargs):
        generated.append(prompt)
        starts.append(time.monotonic())
        if failure == 'paced':
            clock[0] += 12  # Generation time.
        if failure == 'provider_timeout':
            from provider_metrics import measured
            from types import SimpleNamespace
            import requests
            def response():
                if len(generated) == 3:
                    raise requests.Timeout('api_key=DO_NOT_EXPORT')
                return SimpleNamespace(text='# 商品の記事\n\n## 特徴\n\n公式情報をご確認ください。',
                                       usage_metadata=SimpleNamespace(total_token_count=100))
            return measured('test-lite', response).text
        if failure == 'usage_unknown' and len(generated) == 3:
            from run_controls import active_budget
            active_budget.get().record_usage(None)
        if len(generated) == failed_call:
            if failure == 'fatal':
                import requests
                response = requests.Response()
                response.status_code = 401
                raise requests.HTTPError(response=response)
            raise ValueError('simulated article generation failure')
        return ('# 商品の記事\n\n※本記事にはアフィリエイト広告が含まれます。\n\n'
                '## 特徴\n\n購入前に公式情報を確認してください。\n\n'
                '## まとめ\n\n用途に合うかご確認ください。'
                + ('薬の服用を中止できます。' if failure == 'medical_quality' else ''))

    monkeypatch.setattr(auto_pipeline, 'llm', fake_llm)
    monkeypatch.setattr(generation_control, 'prepare_page', lambda *args: (
        Preparation(args[0], args[1], 'single_then_targeted_repair', 2, (), (), ()), []))
    if failure not in ('real_quality', 'medical_quality'):
        monkeypatch.setattr(auto_pipeline, 'full_quality', lambda *args: {
            'approved': False, 'issues': [{'code': 'human_review_required'}]})
    monkeypatch.setattr(partial_repair, 'repair_duplicates',
                        lambda md, quality, *args: (md, quality, 'none'))
    def fake_repair(md, quality, *args):
        if failure == 'paced':
            clock[0] += 31  # Inspection and targeted revision time.
        return md, quality, 'none'
    monkeypatch.setattr(stage5_repair, 'revise_checked_article', fake_repair)
    monkeypatch.setattr(section_engine, 'complete_sections',
                        lambda md, _, audit, *args, **kwargs: (md, audit(md), []))

    def fake_creative(md, title, product_name, post, link, original_article=None):
        if failure == 'paced':
            clock[0] += 7  # SNS generation and saving time.
        if failure == 'provider_timeout':
            from provider_metrics import measured
            from types import SimpleNamespace
            measured('test-creative', lambda: SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=10)))
        if failure == 'creative' and post == 2:
            return 'error: simulated creative failure'
        folder = Path('creative_outputs') / f'post_{post}'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'all_prompts.json').write_text(json.dumps({
            'post_id': post, 'title': title, 'affiliate_url': link,
        }), encoding='utf-8')
        return 'saved'

    monkeypatch.setattr(auto_pipeline, 'creative_for_draft', fake_creative)
    monkeypatch.setattr(auto_pipeline, 'wp_draft', lambda *a, **k:
                        (_ for _ in ()).throw(AssertionError('WordPress contacted')))
    monkeypatch.setattr(article_history, 'save_article', lambda *a, **k:
                        (_ for _ in ()).throw(AssertionError('History written')))

    if failure == 'reuse_topics':
        history = [{'key': task[1]} for task in article_history.next_topics(items, [], 100)]
        assert not article_history.next_topics(items, history, 5)
        monkeypatch.setattr(article_history, 'load_history', lambda: history)
    result = auto_pipeline.run_batch(5, preview=True, preview_reuse_topics=failure == 'reuse_topics')
    from preview_review import finalize_preview
    summary = finalize_preview(tmp_path, result, 5)
    if failure in ('usage_unknown', 'provider_timeout'):
        from operation_dashboard import render_github_summary, render_html
        assert len(generated) == 3
        assert result['stop_reason'] == 'generation_budget_exhausted'
        assert result['stop_detail'] == 'provider_usage_unknown'
        assert result['results'][-1]['reason'] == 'provider_usage_unknown'
        assert result['processed'] == 2 and result['unhandled_tasks'] == 2
        assert 'API使用量を確認できないため停止' in render_github_summary(result)
        assert 'API使用量を確認できないため停止' in render_html(result['operations_dashboard'])
        assert 'API使用量を確認できないため停止' in Path('preview_outputs/dashboard.html').read_text()
        assert summary['stop_detail'] == 'provider_usage_unknown'
        assert not summary['artifact_complete']
        assert not Path('preview_outputs/manifest.json').exists()
        if failure == 'provider_timeout':
            metrics = result['provider_metrics']
            assert metrics['attempts'] == 5 and metrics['known_total_tokens'] == 220
            assert metrics['total_tokens'] is None and metrics['unknown_usage_attempts'] == 1
            assert metrics['events'][-1]['failure_kind'] == 'transient'
            assert result['results'][-1]['provider_metrics']['attempts'] == 1
            assert 'DO_NOT_EXPORT' not in json.dumps(result)
        return
    if failure == 'fatal':
        assert len(generated) == 3
        assert result['stop_reason'] == 'fatal_provider_error'
        assert result['processed'] == 2 and result['unhandled_tasks'] == 2
        assert not summary['artifact_complete']
        return
    assert len(generated) == 5
    if failed_call is not None:
        assert result['processed'] == 4
        expected = ['preview_only'] * 5
        expected[failed_call - 1] = 'error'
        assert [row['status'] for row in result['results']] == expected
        assert not result['operations_dashboard']['publication_approved']
        with pytest.raises(RuntimeError, match='Preview incomplete'):
            validate_preview(result, 5)
        with pytest.raises(RuntimeError, match='Preview incomplete'):
            preview_manifest(Path('.'), result, 5)
        assert not summary['artifact_complete']
        return
    if failure == 'creative':
        assert result['results'][2]['creative'].startswith('error:')
        assert not summary['artifact_complete']
        assert not Path('preview_outputs/manifest.json').exists()
        return
    assert result['processed'] == 5
    if failure == 'paced':
        assert starts == [0, 350, 700, 1050, 1400]
        assert result['article_interval_seconds'] == 300
        assert result['article_interval_mode'] == 'after_completion'
    assert [row['status'] for row in result['results']] == ['preview_only'] * 5
    assert len({row['keyword'] for row in result['results']}) == 5
    assert all(not row['quality']['approved'] for row in result['results'])
    validate_preview(result, 5)
    validate_preview_identity(result, 5)
    manifest = preview_manifest(Path('.'), result, 5)
    from source_snapshot import review_snapshot
    from datetime import datetime, timezone
    detail = json.loads(Path('preview_outputs/article_01/article.json').read_text())
    snapshot = detail['seo_metadata']['source_snapshot']
    retained = review_snapshot(snapshot, Path('preview_outputs/article_01/article.md').read_text(),
                               snapshot['product'], detail['official_url'], datetime.now(timezone.utc))
    assert not retained['publication_approved'] and retained['source_refresh_performed'] is False
    assert verify_manifest(Path('.'), manifest)
    assert not manifest['publication_approved']
    assert summary['artifact_complete'] and not summary['publication_approved']
    if failure == 'reuse_topics':
        assert result['preview_topics_reused'] is True
        assert not article_history.next_topics(items, history, 5)
    if failure in ('real_quality', 'medical_quality'):
        assert all('article_too_short' in entry['article_review']['issue_codes']
                   for entry in manifest['articles'])
        assert len(result['operations_dashboard']['attention']) == 5
        if failure == 'medical_quality':
            assert all('high_risk_claim' in entry['article_review']['issue_codes']
                       for entry in manifest['articles'])
    else:
        assert all(entry['article_review']['issue_codes'] == ['human_review_required']
                   for entry in manifest['articles'])
