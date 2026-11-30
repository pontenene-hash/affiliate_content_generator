"""One to five real articles, no WordPress or persistent history writes."""
import json
import os
from pathlib import Path
from unittest.mock import patch


def configure_preview_limits(limit):
    """Set bounded preview defaults; explicit settings may only lower them."""
    from stage31_45 import preview_limit
    limit = preview_limit(limit)
    for key, ceiling in (('PONTE_GENERATION_ATTEMPT_LIMIT', 16 * limit),
                         ('PONTE_REPORTED_TOKEN_LIMIT', 120000 * limit)):
        raw = os.environ.get(key, str(ceiling))
        if not raw.isascii() or not raw.isdecimal() or not 1 <= int(raw) <= ceiling:
            raise ValueError('Preview usage limit must be a positive integer within its ceiling')
        os.environ[key] = str(int(raw))
    import math
    spacing = float(os.environ.get('PONTE_GENERATION_MIN_INTERVAL_SECONDS', '8'))
    if not math.isfinite(spacing) or not 8 <= spacing <= 60:
        raise ValueError('Preview generation spacing must be between 8 and 60 seconds')
    os.environ['PONTE_GENERATION_MIN_INTERVAL_SECONDS'] = str(spacing)
    interval = os.environ.get('PONTE_ARTICLE_INTERVAL_SECONDS', '300')
    if interval not in ('0', '300', '600'):
        raise ValueError('Article interval must be 0, 300 or 600 seconds')
    os.environ['PONTE_ARTICLE_INTERVAL_SECONDS'] = interval
    mode = os.environ.get('PONTE_ARTICLE_INTERVAL_MODE', 'after_completion')
    if mode not in ('after_completion', 'start_to_start'):
        raise ValueError('Unknown article interval mode')
    os.environ['PONTE_ARTICLE_INTERVAL_MODE'] = mode


def main():
    if os.environ.get('GITHUB_REF') != 'refs/heads/feature-affiliate-v2-validation':
        raise RuntimeError('Validation branch required')
    for key in ('WP_SITE_URL', 'WP_URL', 'WP_USERNAME', 'WP_APP_PASSWORD', 'WP_SAVE_HELD_DRAFTS'):
        os.environ.pop(key, None)
    for key in ('GEMINI_API_KEY', 'BRAVE_API_KEY', 'GH_HISTORY_TOKEN', 'GITHUB_TOKEN'):
        if not os.environ.get(key):
            raise RuntimeError(f'Missing required credential: {key}')
    from stage31_45 import preview_limit
    limit = preview_limit(os.environ.get('PREVIEW_LIMIT', '1'))
    configure_preview_limits(limit)
    import auto_pipeline as pipeline
    import article_history
    import product_registry
    dest = Path('preview_outputs')
    if dest.exists() or Path('creative_outputs').exists():
        raise RuntimeError('Preview output already exists; use a clean workspace')
    dest.mkdir(exist_ok=False)
    def forbidden(*args, **kwargs):
        raise AssertionError('Persistent write forbidden in preview')
    # Registry is read from main using the read-only workflow token; history is read from validation branch.
    with patch.object(pipeline, 'wp_draft', forbidden), \
         patch.object(pipeline, 'wp_review_gate_check', forbidden), \
         patch.object(pipeline, 'record_saved_draft', forbidden), \
         patch.object(article_history, 'save_article', forbidden), \
         patch.object(product_registry, 'write_items', forbidden):
        result = pipeline.run_batch(limit=limit, preview=True,
                                    preview_product=os.environ.get("PREVIEW_PRODUCT", "").strip(),
                                    preview_reuse_topics=os.environ.get('PREVIEW_REUSE_TOPICS', 'false') == 'true')
    (dest / 'run_report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    from preview_review import finalize_preview
    review = finalize_preview(Path('.'), result, limit)
    if not review['artifact_complete']:
        raise RuntimeError('Preview validation failed; inspect validation_report.json')


if __name__ == '__main__':
    main()
