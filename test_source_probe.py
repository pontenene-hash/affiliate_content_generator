import json
from pathlib import Path

import pytest

import auto_pipeline
from source_probe import main, probe_source


@pytest.mark.parametrize('text,status', [('店舗の料金と納期をご案内します。', 'passed'),
                                        ('DVD only', 'review_required'),
                                        ('', 'review_required'),
                                        ('店舗\ufffd', 'review_required'),
                                        ('ã\x82¨ã\x82¤ã\x83\x9a', 'review_required')])
def test_source_probe_inspects_without_generation(monkeypatch, text, status):
    calls = []

    def fake_page(url, collect_guides):
        calls.append((url, collect_guides))
        return {'sources': [{'url': url, 'text': text,
                             'fetched_at': '2026-11-30T14:00:00+00:00'}]}

    monkeypatch.setattr(auto_pipeline, 'page_text', fake_page)
    def forbidden(*a, **k):
        raise AssertionError('Generation, search and WordPress forbidden')
    for name in ('llm', 'brave_search', 'wp_draft', 'record_saved_draft'):
        monkeypatch.setattr(auto_pipeline, name, forbidden)
    result = probe_source('https://example.com/info?secret=DO_NOT_EXPORT')
    assert calls == [('https://example.com/info?secret=DO_NOT_EXPORT', False)]
    assert result['status'] == status and not result['publication_approved']
    assert result['generation_calls'] == result['search_calls'] == 0
    assert 'DO_NOT_EXPORT' not in json.dumps(result)
    assert 'text' not in result and 'title' not in result


@pytest.mark.parametrize('failure', [False, True])
def test_cli_retains_sanitized_diagnostic_and_removes_unneeded_keys(monkeypatch, tmp_path, capsys, failure):
    import source_probe
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/feature-affiliate-v2-validation')
    monkeypatch.setenv('PREVIEW_PRODUCT', '対象商品')
    for key in ('GEMINI_API_KEY', 'BRAVE_API_KEY', 'WP_APP_PASSWORD'):
        monkeypatch.setenv(key, 'DO_NOT_EXPORT')
    monkeypatch.setattr(auto_pipeline, 'load_verified_items', lambda: [
        {'title': '対象商品', 'product_url': 'https://example.com/'}])
    def fake_probe(url):
        import os
        assert not any(os.environ.get(k) for k in ('GEMINI_API_KEY', 'BRAVE_API_KEY', 'WP_APP_PASSWORD'))
        if failure:
            raise TimeoutError('DO_NOT_EXPORT')
        return {'status': 'passed', 'publication_approved': False}
    monkeypatch.setattr(source_probe, 'probe_source', fake_probe)
    assert main() == (1 if failure else 0)
    saved = Path('source_probe_outputs/report.json').read_text()
    assert 'DO_NOT_EXPORT' not in saved + capsys.readouterr().out
    assert json.loads(saved)['status'] == ('unavailable' if failure else 'passed')


def test_main_branch_is_rejected_before_any_connection(monkeypatch):
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    with pytest.raises(RuntimeError, match='Validation branch'):
        main()


def test_source_probe_workflow_has_no_paid_credentials_and_cannot_mix_modes():
    import yaml
    workflow = yaml.load(Path('.github/workflows/affiliate_v5_test.yml').read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['workflow_dispatch']['inputs']['source_probe']['default'] == 'false'
    job = workflow['jobs']['source-probe']
    assert 'inputs.run_live != true' in job['if'] and job['needs'] == 'test-v5'
    assert not any('secrets.' in json.dumps(step) for step in job['steps'])
    guard = next(s for s in workflow['jobs']['test-v5']['steps'] if s['name'] == 'Reject mixed connection modes')
    assert 'inputs.source_probe == true && inputs.run_live == true' == guard['if']
    assert 'exit 1' in guard['run']
