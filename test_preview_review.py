import json
import pytest
from preview_review import finalize_preview
from stage31_45 import preview_paths
from stage44_operations import verify_manifest


@pytest.fixture
def sample(tmp_path):
    rows = []
    for index in range(5):
        dest, post = preview_paths(5, index)
        row = {'title': f'秘密の記事{index}', 'keyword': f'語{index}', 'angle': '比較',
               'status': 'preview_only', 'creative': 'saved',
               'quality': {'approved': False, 'issues': [{'code': 'article_too_short'}]}}
        rows.append(row)
        files = {dest/'article.md': '秘密の本文', dest/'article.html': '<p>秘密</p>',
                 dest/'article.json': json.dumps(row),
                 tmp_path/'creative_outputs'/f'post_{post}'/'all_prompts.json':
                 json.dumps({'title': row['title'], 'post_id': post})}
        for path, data in files.items():
            path = tmp_path/path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding='utf-8')
    return tmp_path, {'results': rows, 'processed': 5}


def test_complete_is_not_quality_approval_and_outputs_are_content_free(sample):
    root, result = sample
    summary = finalize_preview(root, result, 5)
    assert summary['artifact_complete'] and not summary['publication_approved']
    assert len(summary['article_reviews']) == 5 and summary['actual_cost'] is None
    assert all(not row['article_review']['automatic_quality_passed']
               for row in summary['article_reviews'])
    for name in ('validation_report.json', 'dashboard.html'):
        assert '秘密' not in (root/'preview_outputs'/name).read_text()
    manifest = json.loads((root/'preview_outputs/manifest.json').read_text())
    assert verify_manifest(root, manifest)


@pytest.mark.parametrize('mode', ['missing', 'identity', 'invalid_json', 'symlink',
                                 'partial', 'status', 'no_report', 'bad_rows', 'bad_row'])
def test_failure_keeps_diagnostic_and_removes_old_manifest(sample, mode):
    root, result = sample
    finalize_preview(root, result, 5)
    article = root/'preview_outputs/article_03/article.json'
    if mode == 'missing': article.unlink()
    if mode == 'identity': article.write_bytes((root/'preview_outputs/article_01/article.json').read_bytes())
    if mode == 'invalid_json': article.write_text('{')
    if mode == 'symlink':
        other = root/'other.json'; article.rename(other); article.symlink_to(other)
    if mode == 'partial': result['processed'] = 4
    if mode == 'status': result['results'][2]['status'] = 'token=DO_NOT_EXPORT'
    if mode == 'no_report': result = None
    if mode == 'bad_rows': result['results'] = None
    if mode == 'bad_row': result['results'][2] = None
    summary = finalize_preview(root, result, 5)
    assert not summary['artifact_complete']
    assert summary['validation_codes']
    assert not (root/'preview_outputs/manifest.json').exists()
    assert (root/'preview_outputs/validation_report.json').is_file()
    assert 'DO_NOT_EXPORT' not in (root/'preview_outputs/dashboard.html').read_text()


@pytest.mark.parametrize('complete', [True, False])
def test_saved_report_cli_returns_failure_for_incomplete_outputs(sample, monkeypatch, capsys, complete):
    from preview_review import main
    import sys
    root, result = sample
    if not complete: result['processed'] = 4
    (root/'preview_outputs/run_report.json').write_text(json.dumps(result))
    monkeypatch.setattr(sys, 'argv', ['preview_review.py', '--root', str(root), '--limit', '5'])
    assert main() == (0 if complete else 1)
    assert json.loads(capsys.readouterr().out)['artifact_complete'] is complete


@pytest.mark.parametrize('detail', ['secret=DO_NOT_EXPORT', {'secret': 'DO_NOT_EXPORT'}, ['DO_NOT_EXPORT']])
def test_unknown_stop_detail_is_never_exported(sample, detail):
    root, result = sample
    result['stop_detail'] = detail
    summary = finalize_preview(root, result, 5)
    assert summary['stop_detail'] is None
    for name in ('validation_report.json', 'dashboard.html'):
        assert 'DO_NOT_EXPORT' not in (root/'preview_outputs'/name).read_text()
