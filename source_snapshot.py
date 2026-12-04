"""Bounded source retention for offline editorial checks; never approval."""
import hashlib
from datetime import datetime
from urllib.parse import urlsplit
from evidence_ledger import Evidence, check
from editorial_evidence import source_checklist

MAX_SOURCES = 4
MAX_TEXT = 7000
MAX_TOTAL = 16000


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def capture_sources(product, records, hosts, now):
    rows = []
    remaining = MAX_TOTAL
    omitted = 0
    for record in records:
        status = check(record.excerpt, product, record, hosts, now, 1)
        if status not in ('traceable_excerpt_review_required', 'conditions_review_required'):
            omitted += 1
            continue
        if len(rows) >= MAX_SOURCES or not remaining:
            omitted += 1
            continue
        text = record.excerpt[:min(MAX_TEXT, remaining)]
        rows.append({'id': record.id, 'product': product, 'url': record.url,
                     'fetched_at': record.fetched_at.isoformat(), 'text': text,
                     'sha256': digest(text), 'original_sha256': digest(record.excerpt),
                     'truncated': len(text) < len(record.excerpt),
                     'conditions': record.conditions[:1000]})
        remaining -= len(text)
    return {'schema': 1, 'product': product, 'sources': rows, 'omitted_sources': omitted,
            'captured_at': now.isoformat(), 'publication_approved': False,
            'limitations': 'Checksums detect content changes, not source authenticity. Retained text may be truncated; recheck dates and scope before use.'}


def review_snapshot(snapshot, article, product, official_url, now):
    """Use caller-provided identity and current time; no network or source refresh."""
    if (not isinstance(snapshot, dict) or type(snapshot.get('schema')) is not int
            or snapshot['schema'] != 1 or snapshot.get('publication_approved') is not False):
        raise ValueError('Invalid source snapshot')
    rows = snapshot.get('sources')
    if snapshot.get('product') != product:
        raise ValueError('Source snapshot product mismatch')
    if not isinstance(rows, list) or len(rows) > MAX_SOURCES:
        raise ValueError('Invalid source snapshot rows')
    host = urlsplit(official_url)
    if host.scheme != 'https' or not host.hostname or host.username or host.password:
        raise ValueError('Invalid official URL')
    records = []
    ids = set()
    total = 0
    for row in rows:
        if not isinstance(row, dict): raise ValueError('Invalid source snapshot row')
        text = row.get('text')
        if not isinstance(text, str) or not text or len(text) > MAX_TEXT:
            raise ValueError('Invalid retained source text')
        total += len(text)
        if total > MAX_TOTAL or digest(text) != row.get('sha256'):
            raise ValueError('Retained source size or checksum mismatch')
        identity = row.get('id')
        if not isinstance(identity, str) or not identity or identity in ids:
            raise ValueError('Invalid source ID')
        ids.add(identity)
        if row.get('product') != product:
            raise ValueError('Source product mismatch')
        try:
            record = Evidence(identity, product, row['url'], text,
                              datetime.fromisoformat(row['fetched_at']), row.get('conditions', ''))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('Invalid source metadata') from exc
        records.append(record)
    result = source_checklist(article, product, records, {host.hostname}, now)
    result['retained_sources_truncated'] = any(row.get('truncated') is not False for row in rows)
    result['omitted_sources'] = snapshot.get('omitted_sources')
    result['source_refresh_performed'] = False
    return result


def main():
    import argparse
    import json
    from datetime import timezone
    from pathlib import Path
    from batch_safety import atomic_json
    parser = argparse.ArgumentParser(description='Recheck retained sources without API or WordPress access')
    parser.add_argument('--article-json', required=True, type=Path)
    parser.add_argument('--article-md', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.resolve() in (args.article_json.resolve(), args.article_md.resolve()):
        raise ValueError('Output must not replace article inputs')
    details = json.loads(args.article_json.read_text(encoding='utf-8'))
    metadata = details.get('seo_metadata') if isinstance(details, dict) else None
    if not isinstance(metadata, dict) or not isinstance(metadata.get('source_snapshot'), dict):
        raise ValueError('No retained source snapshot; acquire original sources separately')
    snapshot = metadata['source_snapshot']
    result = review_snapshot(snapshot, args.article_md.read_text(encoding='utf-8'),
                             snapshot['product'], details['official_url'], datetime.now(timezone.utc))
    atomic_json(args.output, result)


if __name__ == '__main__':
    main()
