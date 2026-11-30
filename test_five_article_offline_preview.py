"""Exercise five full preview exports without external services or WordPress."""
import json
from pathlib import Path

import auto_pipeline
import pytest
from stage31_45 import validate_preview, validate_preview_identity
from stage44_operations import preview_manifest, verify_manifest


@pytest.mark.parametrize('failed_call', [None, 3])
def test_five_generated_preview_exports_are_isolated(monkeypatch, tmp_path, failed_call):
    import article_history
    import generation_control
    import partial_repair
    import section_engine
    import stage5_repair
    import time
    from integrated_review import Preparation

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, 'sleep', lambda _: None)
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

    def fake_llm(prompt, **kwargs):
        generated.append(prompt)
        if len(generated) == failed_call:
            raise ValueError('simulated article generation failure')
        return ('# 商品の記事\n\n※本記事にはアフィリエイト広告が含まれます。\n\n'
                '## 特徴\n\n購入前に公式情報を確認してください。\n\n'
                '## まとめ\n\n用途に合うかご確認ください。')

    monkeypatch.setattr(auto_pipeline, 'llm', fake_llm)
    monkeypatch.setattr(generation_control, 'prepare_page', lambda *args: (
        Preparation(args[0], args[1], 'single_then_targeted_repair', 2, (), (), ()), []))
    monkeypatch.setattr(auto_pipeline, 'full_quality', lambda *args: {
        'approved': False, 'issues': [{'code': 'human_review_required'}]})
    monkeypatch.setattr(partial_repair, 'repair_duplicates',
                        lambda md, quality, *args: (md, quality, 'none'))
    monkeypatch.setattr(stage5_repair, 'revise_checked_article',
                        lambda md, quality, *args: (md, quality, 'none'))
    monkeypatch.setattr(section_engine, 'complete_sections',
                        lambda md, _, audit, *args, **kwargs: (md, audit(md), []))

    def fake_creative(md, title, product_name, post, link, original_article=None):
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

    result = auto_pipeline.run_batch(5, preview=True)
    assert len(generated) == 5
    if failed_call is not None:
        assert result['processed'] == 4
        assert [row['status'] for row in result['results']] == [
            'preview_only', 'preview_only', 'error', 'preview_only', 'preview_only']
        assert not result['operations_dashboard']['publication_approved']
        with pytest.raises(RuntimeError, match='Preview incomplete'):
            validate_preview(result, 5)
        with pytest.raises(RuntimeError, match='Preview incomplete'):
            preview_manifest(Path('.'), result, 5)
        return
    assert result['processed'] == 5
    assert [row['status'] for row in result['results']] == ['preview_only'] * 5
    assert len({row['keyword'] for row in result['results']}) == 5
    assert all(not row['quality']['approved'] for row in result['results'])
    validate_preview(result, 5)
    validate_preview_identity(result, 5)
    manifest = preview_manifest(Path('.'), result, 5)
    assert verify_manifest(Path('.'), manifest)
    assert not manifest['publication_approved']
    assert all(entry['article_review']['issue_codes'] == ['human_review_required']
               for entry in manifest['articles'])
