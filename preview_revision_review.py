"""Recheck a saved preview revision offline, preserving original evidence."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from improvement_workbench import load_json, add_revision
from source_snapshot import review_snapshot

MAX_CREATIVE_BYTES = 5_000_000


def review_revision(details, original, edited, affiliate_url, now=None):
    if not isinstance(details, dict) or any(not isinstance(x, str) or not x.strip()
                                           for x in (original, edited, affiliate_url)):
        raise ValueError('Article, source context and registered destination required')
    if max(len(original.encode()), len(edited.encode())) > 1_000_000:
        raise ValueError('Article exceeds 1MB')
    metadata = details.get('seo_metadata', {})
    snapshot = metadata.get('source_snapshot') if isinstance(metadata, dict) else None
    if not isinstance(snapshot, dict):
        raise ValueError('Retained source snapshot required')
    sha = lambda text: hashlib.sha256(text.encode('utf-8')).hexdigest()
    if details.get('article_sha256') is not None and details['article_sha256'] != sha(original):
        raise ValueError('Original article checksum mismatch')
    if details.get('affiliate_url') is not None and details['affiliate_url'] != affiliate_url:
        raise ValueError('Destination does not match saved article')
    now = now or datetime.now(timezone.utc)
    source_review = review_snapshot(snapshot, edited, snapshot['product'], details['official_url'], now)
    from auto_pipeline import full_quality, article_char_count
    page = {'title': snapshot['product'], 'url': details['official_url'],
            'text': '\n'.join(row['text'] for row in snapshot['sources'])}
    item = {'title': snapshot['product'], 'genre': details.get('genre', metadata.get('category', 'その他のサービス'))}
    quality = full_quality(edited, page, item, affiliate_url)
    from editorial_review import editorial_review
    changed = sha(original) != sha(edited)
    return {'schema': 1, 'original_article_sha256': sha(original), 'article_sha256': sha(edited),
            'source_snapshot_sha256': hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            'checked_at': now.isoformat(), 'original_characters': article_char_count(original),
            'characters': article_char_count(edited), 'quality': quality,
            'editorial': editorial_review(edited), 'source_review': source_review,
            'derivative_status': 'edited_recheck_required' if changed else 'unchanged_not_verified',
            'generation_calls': 0, 'source_refresh_performed': False,
            'human_review_required': True, 'publication_approved': False,
            'limitations': 'Retained excerpts and automated text checks only. Source facts and edited article/SNS/LP alignment still require review.'}


def recheck_export(root, index, edited_path, output, *, bundle_path=None):
    from stage44_operations import verify_manifest
    from stage31_45 import preview_paths, validate_preview_identity
    root, edited_path, output = Path(root).resolve(), Path(edited_path), Path(output)
    if output.resolve().is_relative_to(root) or output.exists():
        raise ValueError('Use a new output directory outside the original export')
    manifest = load_json((root/'preview_outputs/manifest.json').read_bytes())
    verify_manifest(root, manifest)
    count = len(manifest['articles'])
    if type(index) is not int or not 1 <= index <= count:
        raise ValueError('Unknown article index')
    batch = load_json((root/'preview_outputs/run_report.json').read_bytes())
    validate_preview_identity(batch, count, root)
    dest, post = preview_paths(count, index-1)
    raw = (root/dest/'article.json').read_bytes()
    details = load_json(raw)
    original = (root/dest/'article.md').read_text(encoding='utf-8')
    if edited_path.is_symlink() or edited_path.stat().st_size > 1_000_000:
        raise ValueError('Invalid edited article file')
    edited = edited_path.read_text(encoding='utf-8')
    bundle = load_json((root/f'creative_outputs/post_{post}/all_prompts.json').read_bytes())
    report = review_revision(details, original, edited, bundle['affiliate_url'])
    report['original_details_sha256'] = hashlib.sha256(raw).hexdigest()
    revised_bundle = None
    if bundle_path is not None:
        bundle_path = Path(bundle_path)
        if bundle_path.is_symlink() or bundle_path.stat().st_size > MAX_CREATIVE_BYTES:
            raise ValueError('Invalid creative file')
        revised_bundle = load_json(bundle_path.read_bytes())
        if not isinstance(revised_bundle, dict) or revised_bundle.get('post_id') != post:
            raise ValueError('Creative post ID mismatch')
        from derivative_review import review_derivatives, digest
        submitted_digest = digest(revised_bundle)
        revised_bundle['publication_approved'] = False
        revised_bundle['human_review_required'] = True
        report['derivative_review'] = review_derivatives(edited, revised_bundle,
            bundle['product_name'], bundle['affiliate_url'], official_url=details['official_url'])
        report['submitted_bundle_sha256'] = submitted_digest
        report['original_bundle_sha256'] = digest(bundle)
        report['derivative_status'] = 'rechecked_human_review_required'
    context = {'product_name': details['seo_metadata']['source_snapshot']['product'],
               'destination_url': bundle['affiliate_url'],
               'source_text': '\n'.join(row['text'] for row in details['seo_metadata']['source_snapshot']['sources'])}
    archive = add_revision({'schema': 1, 'article_id': report['original_article_sha256'], 'revisions': []},
                           original, '取得済みプレビューの原稿を保持', context, [])
    archive = add_revision(archive, edited, '手動編集後のオフライン再検査。公開承認なし', context, [])
    output.mkdir(parents=True, exist_ok=False)
    from batch_safety import atomic_json, atomic_text
    atomic_text(output/'article.md', edited)
    atomic_json(output/'review.json', report)
    atomic_json(output/'revision_history.json', archive)
    if revised_bundle is not None:
        atomic_json(output/'revised_creative.json', revised_bundle)
        atomic_json(output/'derivative_review.json', report['derivative_review'])
    return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--index', required=True, type=int)
    parser.add_argument('--edited-md', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--creative-json', type=Path,
                        help='Optional manually edited all_prompts.json; audited without regeneration')
    args = parser.parse_args()
    report = recheck_export(args.root, args.index, args.edited_md, args.output_dir,
                           bundle_path=args.creative_json)
    print(json.dumps({k: report[k] for k in ('characters', 'derivative_status', 'generation_calls', 'publication_approved')}))


if __name__ == '__main__':
    main()
