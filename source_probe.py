"""Fetch one registered official page, without generation, search or posting."""
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from editorial_evidence import TERMS


def probe_source(url):
    from auto_pipeline import page_text
    page = page_text(url, collect_guides=False)
    source = page['sources'][0]
    text = source['text']
    checks = {'nonempty': bool(text.strip()),
              'japanese_present': bool(re.search(r'[ぁ-んァ-ヶ一-龠]', text)),
              'no_replacement_character': '\ufffd' not in text}
    return {
        'schema': 1, 'status': 'passed' if all(checks.values()) else 'review_required',
        'checks': checks, 'source_host': urlsplit(source['url']).hostname,
        'fetched_at': source['fetched_at'], 'characters': len(text),
        'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
        'term_counts': {term: text.count(term) for term in TERMS},
        'generation_calls': 0, 'search_calls': 0, 'publication_approved': False,
        'limitations': 'One entry page only, up to four public redirects; no guides. Character checks do not verify facts, prices, conditions, medical claims or all encodings.',
    }


def main():
    if os.environ.get('GITHUB_REF') != 'refs/heads/feature-affiliate-v2-validation':
        raise RuntimeError('Validation branch required')
    for key in ('GEMINI_API_KEY', 'BRAVE_API_KEY', 'WP_SITE_URL', 'WP_URL',
                'WP_USERNAME', 'WP_APP_PASSWORD', 'WP_SAVE_HELD_DRAFTS'):
        os.environ.pop(key, None)
    # No registry API token is supplied by the workflow. Read the checked-out
    # V2 catalog, without changing it or touching topic history.
    from auto_pipeline import load_verified_items
    items = load_verified_items()
    selected = os.environ.get('PREVIEW_PRODUCT', '').strip().casefold()
    if selected:
        items = [item for item in items if selected in item['title'].casefold()]
        if len(items) != 1:
            raise ValueError('Source probe must select exactly one registered product')
    if not items:
        raise ValueError('No enabled registered product')
    dest = Path('source_probe_outputs')
    dest.mkdir(exist_ok=False)
    try:
        result = probe_source(items[0]['product_url'])
    except Exception as exc:
        from stage44_operations import safe_error
        result = {'schema': 1, 'status': 'unavailable', 'error': safe_error(exc),
                  'generation_calls': 0, 'search_calls': 0, 'publication_approved': False}
    from batch_safety import atomic_json
    atomic_json(dest / 'report.json', result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
