import json
import re
from pathlib import Path
from auto_pipeline import full_quality, article_char_count


def test_revised_saved_article_preserves_length_ads_and_source_review():
    folder = Path(__file__).parent / 'editorial_samples/46373634788'
    article = (folder/'revised_article.md').read_text(encoding='utf-8')
    report = json.loads((folder/'revision_review.json').read_text(encoding='utf-8'))
    link = re.search(r'\]\((https://px\.a8\.net/[^)]+)\)', article).group(1)
    result = full_quality(article, {'url': 'https://www.v-apex.com/', 'title': 'エイペックスダビング', 'text': ''},
                          {'title': 'エイペックスダビング', 'genre': 'エンタメ'}, link)
    codes = {issue['code'] for issue in result['issues']}
    assert 5000 <= article_char_count(article) <= 8000
    assert 'アフィリエイト広告' in article[:1200]
    assert 'review_source_missing' not in codes and 'source_context_review' in codes
    assert not result['approved'] and not report['publication_approved']
