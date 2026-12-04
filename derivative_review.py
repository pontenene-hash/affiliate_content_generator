"""Offline checks for edited creative data; a matching hash is never approval."""
import hashlib
import json
import re
from urllib.parse import urlsplit

from cross_review import cross_review, strings
from medical_expression_rules import MEDICAL_RISK_PATTERN, risk_matches
from text_review import prose_findings
from stage31_45 import audit_export
from stage23_creative import audit_bundle

CONTENT_KEYS = ('title', 'product_name', 'blog_images', 'social_plan', 'gbp', 'grounded_brief')
RISK = re.compile(MEDICAL_RISK_PATTERN, re.I)
VERIFIED = re.compile(r'(?:確認済み|検証済み|実証済み|審査済み)(?:の|である)?(?:商品|サービス|情報|特徴|効果|内容)')
URL = re.compile(r'https?://[^\s<>"\'（）()「」]+')
DISCLOSURE = re.compile(r'【PR】|アフィリエイト広告')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode()).hexdigest()


def body_digest(article):
    return hashlib.sha256(article.encode('utf-8')).hexdigest()


def _https(url):
    try:
        p = urlsplit(url)
        return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password
    except (TypeError, ValueError):
        return False


def _posts(plan, gbp):
    for i, row in enumerate(plan.get('x_posts', [])):
        yield f'/social_plan/x_posts/{i}/text', row.get('text', '')
    for key, field in [('threads', 'text'), ('facebook', 'text'), ('line', 'text'),
                       ('carousel', 'caption'), ('reel', 'caption'),
                       ('youtube', 'description'), ('tiktok', 'caption')]:
        yield f'/social_plan/{key}/{field}', plan.get(key, {}).get(field, '')
    yield '/gbp/post', gbp.get('post', '')


def review_derivatives(article, bundle, product, affiliate_url, *, official_url=None):
    """Review submitted data without mutating, sanitizing, fetching, or approving it.

    All existing diagnostics are excluded from input scanning, so rerunning a
    review cannot recursively flag its own historical findings.
    """
    if (not isinstance(article, str) or not article.strip() or len(article.encode()) > 1_000_000
            or not isinstance(product, str) or not product.strip() or not _https(affiliate_url)
            or not isinstance(bundle, dict)):
        raise ValueError('本文・SNS制作データ・正式名称・登録済み広告リンクを確認してください')
    try:
        if len(json.dumps(bundle, ensure_ascii=False, allow_nan=False).encode()) > 5_000_000:
            raise ValueError('SNS制作データは5MB以下で指定してください')
        plan, gbp = bundle.get('social_plan'), bundle.get('gbp')
        if not isinstance(plan, dict) or not isinstance(gbp, dict):
            raise ValueError('SNSとGBPの構成が必要です')
        posts = list(_posts(plan, gbp))
        if any(not isinstance(text, str) for _, text in posts):
            raise ValueError('投稿文は文字列で指定してください')
        structure = audit_export(bundle)
    except (TypeError, AttributeError, KeyError, RecursionError) as exc:
        raise ValueError('SNS制作データの形式を確認してください') from exc
    if (bundle.get('product_name') != product or bundle.get('affiliate_url') != affiliate_url
            or type(bundle.get('post_id')) is not int or bundle['post_id'] < 0):
        raise ValueError('商品名・広告リンク・投稿IDが元の記事と一致しません')

    issues, seen = [], set()

    def add(code, path, text=''):
        key = (code, path, text)
        if key not in seen:
            seen.add(key)
            issues.append({'code': code, 'path': path, 'excerpt': text[:240], 'severity': 'block'})

    titles = re.findall(r'^#\s+(.+)$', article, re.M)
    if len(titles) != 1 or bundle.get('title') != titles[0].strip():
        add('derivative_title_mismatch', '/title', str(bundle.get('title', '')))
    current_hash = body_digest(article)
    binding = 'matches' if bundle.get('article_sha256') == current_hash else 'missing_or_stale'
    if binding != 'matches':
        add('derivative_body_binding_required', '/article_sha256')
    if not plan.get('x_posts'):
        add('social_post_missing', '/social_plan/x_posts')
    if not isinstance(bundle.get('blog_images'), list) or len(bundle['blog_images']) != 4:
        add('creative_structure_blog_images', '/blog_images')
    for flag in structure['flags']:
        add('creative_structure_' + flag, '/')
    for flag in audit_bundle(bundle)['flags']:
        add('creative_structure_' + flag['kind'], ' / '.join(flag['paths']))
    for path, text in posts:
        if not text.strip():
            add('social_post_missing', path)
        elif not DISCLOSURE.search(text[:140]):
            add('social_post_disclosure', path, text)
        if re.search(r'プロフィール|概要欄|ブログ記事をご確認', text):
            add('destination_setup_review', path, text)

    content = {key: bundle[key] for key in CONTENT_KEYS if key in bundle}
    for path, text in strings(content):
        for url in URL.findall(text):
            url = url.rstrip('。、.,;')
            if url not in {affiliate_url, official_url}:
                add('unregistered_destination', path, url)
    displayed = _display_content(content)
    for path, text in strings(displayed):
        if risk_matches(RISK, text):
            # Identical wording in the article is not proof of a medical claim.
            add('derivative_medical_expression_review', path, text)
        if prose_findings(text):
            add('derivative_unexpected_script', path, text)
        if VERIFIED.search(text):
            add('derivative_unverified_status', path, text)
        if affiliate_url in text and re.search(
                r'(?:記事|ブログ)(?:はこちら|を読む|を見る)[：:\s]*' + re.escape(affiliate_url), text):
            add('article_cta_uses_advertiser_url', path, text)
    for flag in cross_review(article, displayed)['flags']:
        add('derivative_claim_context_review', flag['path'], flag['claim'])
    # Instructions also contain prohibitions and cautions. Keep their findings
    # separate and group repeated sentences, without silently treating them as
    # safe or presenting the same boilerplate as dozens of public copy claims.
    instructions = {}
    for path, prompt in _instructions(content):
        if not isinstance(prompt, str):
            raise ValueError('制作指示は文字列で指定してください')
        if risk_matches(RISK, prompt):
            add('creative_instruction_medical_expression_review', path, prompt)
        if prose_findings(prompt):
            add('creative_instruction_language_review', path, prompt)
        findings = cross_review(article, {'prompt': prompt})['flags']
        for flag in findings:
            key = flag['claim']
            row = instructions.setdefault(key, {'code': 'creative_instruction_context_review',
                                                'excerpt': key[:500], 'paths': []})
            row['paths'].append(path)
    for path, value in _prompt_items(content):
        prompt = value.get('prompt', '')
        if not isinstance(prompt, str):
            raise ValueError('制作指示は文字列で指定してください')
        match = re.search(r'画像内の見出しは「([^」]*)」、補足は「([^」]*)」', prompt)
        if match and (str(value.get('catch_copy', '')).strip() != match[1].strip()
                      or str(value.get('sub_copy', '')).strip() != match[2].strip()):
            add('prompt_copy_mismatch', path, prompt[match.start():match.end()])
    return {'schema': 1, 'article_sha256': current_hash, 'bundle_sha256': digest(bundle),
            'body_binding': binding, 'issues': issues, 'post_count': len(posts),
            'instruction_findings': list(instructions.values()),
            'generation_calls': 0, 'human_review_required': True, 'publication_approved': False,
            'status': 'review_required' if issues or instructions else 'automated_checks_completed_human_review_required',
            'limitations': '文章と構成のルール検査のみ。ハッシュ一致は意味の整合や根拠の確認ではありません。画像・動画の実物、リンク先とプロフィールの配備、医療・広告の専門判断は未確認。'}


def _prompt_items(value, path=''):
    if isinstance(value, dict):
        if 'prompt' in value:
            yield path, value
        for key, child in value.items():
            yield from _prompt_items(child, path + '/' + key)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _prompt_items(child, path + '/' + str(index))


def _display_content(value):
    if isinstance(value, dict):
        return {key: _display_content(child) for key, child in value.items()
                if key not in ('prompt', 'instruction') and not key.endswith('_prompt')}
    if isinstance(value, list):
        return [_display_content(child) for child in value]
    return value


def _instructions(value, path=''):
    if isinstance(value, dict):
        for key, child in value.items():
            current = path + '/' + key
            if key in ('prompt', 'instruction') or key.endswith('_prompt'):
                yield current, child
            else:
                yield from _instructions(child, current)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _instructions(child, path + '/' + str(index))
