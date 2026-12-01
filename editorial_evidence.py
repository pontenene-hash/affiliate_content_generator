"""Source candidates for editorial checks; never semantic verification."""
import re
from collections import Counter
import unicodedata
from evidence_ledger import check
from stage4_metadata import commercial_claim_lines
from source_term_variations import monetary_variations

TERMS = ('店舗', '認証', '納期', '送料', '価格', '料金', '営業時間', '保証', '支払い', '手数料')


def term_pattern(term):
    # Keep the original excerpt for review; spaced-out page labels can still
    # locate a candidate, but never establish that the article claim is true.
    return re.compile(r'\s*'.join(re.escape(char) for char in term))


def source_checklist(article, product, records, hosts, now):
    tasks = []
    eligible = []
    diagnostics = []
    for record in records:
        status = check(record.excerpt, product, record, hosts, now, 1)
        diagnostics.append({'source_id': record.id, 'url': record.url,
                            'status': status, 'characters': len(record.excerpt)})
        if status in ('traceable_excerpt_review_required', 'conditions_review_required'):
            eligible.append(record)
    variations = monetary_variations(eligible)
    for line in commercial_claim_lines(article):
        terms = [term for term in TERMS if term in line]
        if not terms:
            continue
        candidates = []
        for record in eligible:
            for excerpt in re.split(r'(?<=[。！？])|\n', record.excerpt):
                normalized = unicodedata.normalize('NFKC', excerpt)
                hits = [term for term in terms if term_pattern(term).search(normalized)]
                if hits and excerpt.strip():
                    # Long page text may lack punctuation. Keep the matching
                    # phrase visible instead of returning an unrelated prefix.
                    start = min(term_pattern(term).search(normalized).start() for term in hits)
                    offset = max(0, start - 100) if len(excerpt) > 400 else 0
                    selected = excerpt[offset:offset+400].strip() if len(normalized) == len(excerpt) else normalized[offset:offset+400].strip()
                    hits = [term for term in hits if term_pattern(term).search(unicodedata.normalize('NFKC', selected))]
                    candidates.append({'source_id': record.id, 'url': record.url,
                                       'fetched_at': record.fetched_at.isoformat(),
                                       'excerpt': selected, 'terms': hits,
                                       'excerpt_normalized': len(normalized) != len(excerpt),
                                       'truncated': len(excerpt.strip()) > 400})
        candidates.sort(key=lambda row: -len(row['terms']))
        relevant = [row for row in variations if row['term'] in line
                    or (row['term']=='代引手数料' and '手数料' in line)]
        tasks.append({'article_excerpt': line[:400], 'terms': terms,
                      'source_term_variations': relevant,
                      'source_candidates': candidates[:3],
                      'status': ('source_terms_variation_review_required' if relevant else
                                 'compare_scope_and_conditions' if candidates else
                                 'no_matching_excerpt' if eligible else 'source_missing'),
                      'verified': False, 'human_review_required': True})
    return {'tasks': tasks, 'sources': diagnostics, 'source_term_variations': variations,
            'source_status_counts': dict(Counter(row['status'] for row in diagnostics)),
            'publication_approved': False,
            'limitations': 'Shared terms locate candidates only; dates, certification, product scope and conditions require human review.'}
