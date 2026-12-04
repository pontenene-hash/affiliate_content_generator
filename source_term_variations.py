"""Find differing fee statements; never choose a price or prove a contradiction."""
import re
import unicodedata

_FEE = re.compile(
    r'(?P<label>代金引換手数料|代引(?:き)?手数料|送料)'
    r'\s*(?:(?:は|が|税込|税別|消費税込|消費税別)|[：:=()（）\s])*'
    r'(?:1個口(?:または1個)?(?:あたり|につき)\s*)?'
    r'(?:[¥￥]\s*(?P<symbol>\d[\d,]*)|(?P<yen>\d[\d,]*)\s*円)'
    r'(?![\d,円])')
_RANGE = re.compile(r'^\s*(?:[〜～~\-–]|から)\s*[¥￥]?\d')


def monetary_variations(records):
    groups = {}
    for record in records:
        normalized = unicodedata.normalize('NFKC', record.excerpt)
        for match in _FEE.finditer(normalized):
            if _RANGE.search(normalized[match.end():]):
                continue
            amount = int((match['symbol'] or match['yen']).replace(',', ''))
            label = '送料' if match['label'] == '送料' else '代引手数料'
            start, end = max(0, match.start()-60), min(len(normalized), match.end()+70)
            row = {'source_id':record.id, 'url':record.url,
                   'fetched_at':record.fetched_at.isoformat(), 'yen':amount,
                   'excerpt':normalized[start:end], 'excerpt_normalized':True}
            rows = groups.setdefault(label, [])
            if not any(x['url']==row['url'] and x['yen']==amount and x['excerpt']==row['excerpt'] for x in rows):
                rows.append(row)
    result = []
    for label, rows in groups.items():
        if len({x['url'] for x in rows}) < 2 or len({x['yen'] for x in rows}) < 2:
            continue
        result.append({'term':label, 'status':'source_terms_variation_review_required',
                       'values_yen':sorted({x['yen'] for x in rows}),
                       'source_statements':rows, 'verified':False,
                       'human_review_required':True,
                       'action':'金額差があります。税・適用条件・対象・更新時期を確認し、安い方や新しい取得日だけで選ばないでください'})
    return result
