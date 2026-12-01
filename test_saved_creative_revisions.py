"""Recheck actual retained editorial revisions, without external connections."""
import json
from pathlib import Path

import pytest

from derivative_review import body_digest, digest, review_derivatives


@pytest.mark.parametrize('index', range(1, 6))
def test_saved_real_article_and_revised_creative_stay_consistent(index, monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('Network forbidden'))
    folder = Path(__file__).parent/'editorial_samples/46529940491'/f'article_{index:02}'
    article = (folder/'revised_article.md').read_text(encoding='utf-8')
    bundle = json.loads((folder/'revised_creative.json').read_text(encoding='utf-8'))
    saved = json.loads((folder/'creative_recheck_summary.json').read_text(encoding='utf-8'))
    report = review_derivatives(article, bundle, bundle['product_name'], bundle['affiliate_url'])
    assert report['article_sha256'] == body_digest(article) == saved['article_sha256']
    assert report['bundle_sha256'] == digest(bundle) == saved['revised_bundle_sha256']
    assert report['body_binding'] == 'matches' and not report['publication_approved']
    codes = {i['code'] for i in report['issues']}
    assert not codes.intersection({'derivative_title_mismatch', 'prompt_copy_mismatch', 'unregistered_destination',
                                  'social_post_disclosure', 'derivative_medical_expression_review'})
    assert not any(code.startswith('creative_structure_') for code in codes)
    assert 'destination_setup_review' in codes  # A saved profile link is not deployed or verified.
    sequences = {tuple(s['caption'] for s in bundle['social_plan'][key]['scenes']) for key in ('reel','youtube','tiktok')}
    assert len(sequences) == 3
