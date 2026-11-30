"""Check each editable social post in the exported combined text."""
import re

POST_HEADER = re.compile(r'^(【パターン[0-9０-９]+】|Threads投稿|Facebook投稿|LINE配信文|Instagram投稿|Instagramリール|YouTube|TikTok)$')
X_HEADER = 'X（旧Twitter）投稿案'
DISCLOSURE = re.compile(r'【PR】|アフィリエイト広告')


def review_posts(exported_text, affiliate):
    """Review post boundaries, never infer publication approval."""
    if not isinstance(exported_text, str):
        raise TypeError('SNS出力は文字列で指定してください')
    posts = []
    label = None
    lines = []
    saw_heading = False
    prefix = []

    def finish():
        if label is not None and '\n'.join(lines).strip():
            posts.append((label, '\n'.join(lines).strip()))

    for line in exported_text.splitlines():
        stripped = line.strip()
        if stripped == X_HEADER:
            finish()
            label, lines, saw_heading = None, [], True
        elif POST_HEADER.fullmatch(stripped):
            finish()
            label, lines, saw_heading = stripped, [], True
        elif label is not None:
            lines.append(line)
        elif stripped:
            prefix.append(line)
    finish()
    issues = []
    if prefix or (exported_text.strip() and not saw_heading):
        issues.append({'code': 'social_format_review', 'severity': 'block',
                       'message': 'SNS文に媒体を判別できない内容があります。各投稿と広告表記を確認してください'})
    if affiliate:
        for label, content in posts:
            if not DISCLOSURE.search(content[:140]):
                issues.append({'code': 'social_post_disclosure', 'severity': 'block',
                               'message': f'{label}の冒頭に【PR】等の広告表記がありません'})
    return {'post_count': len(posts), 'issues': issues,
            'publication_approved': False, 'limits': 'テキスト上の区切りと冒頭140文字だけを検査。画像・動画内の文字や媒体の表示仕様は未確認。'}
