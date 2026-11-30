"""Source candidates for editorial checks; never semantic verification."""
import re
from evidence_ledger import check
from stage4_metadata import commercial_claim_lines

TERMS = ('店舗', '認証', '納期', '送料', '価格', '料金', '営業時間', '保証', '支払い')


def source_checklist(article, product, records, hosts, now):
    tasks = []
    for line in commercial_claim_lines(article):
        terms = [term for term in TERMS if term in line]
        if not terms:
            continue
        candidates = []
        for record in records:
            if check(record.excerpt, product, record, hosts, now, 1) not in (
                    'traceable_excerpt_review_required', 'conditions_review_required'):
                continue
            for excerpt in re.split(r'(?<=[。！？])|\n', record.excerpt):
                hits = [term for term in terms if term in excerpt]
                if hits and excerpt.strip():
                    candidates.append({'source_id': record.id, 'url': record.url,
                                       'fetched_at': record.fetched_at.isoformat(),
                                       'excerpt': excerpt.strip()[:400], 'terms': hits})
        candidates.sort(key=lambda row: -len(row['terms']))
        tasks.append({'article_excerpt': line[:400], 'terms': terms,
                      'source_candidates': candidates[:3],
                      'status': 'compare_scope_and_conditions' if candidates else 'source_missing',
                      'verified': False, 'human_review_required': True})
    return {'tasks': tasks, 'publication_approved': False,
            'limitations': 'Shared terms locate candidates only; dates, certification, product scope and conditions require human review.'}
