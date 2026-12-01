"""A8 approved-program registry, optional GitHub-backed storage."""
import base64
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse
import requests
import copy

FILE = Path('data/affiliate_products.json')


def validate_items(items):
    if not isinstance(items, list):
        raise ValueError('商品登録は配列で指定してください')
    seen = set()
    for row in items:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not row['id'].strip() or row['id'] in seen):
            raise ValueError('商品IDの欠落・重複を確認してください')
        if 'enabled' in row and type(row['enabled']) is not bool:
            raise ValueError('商品の有効・停止はtrue/falseで指定してください')
        seen.add(row['id'])
    return copy.deepcopy(items)


def registry_items(payload):
    if not isinstance(payload, dict) or 'products' not in payload:
        raise ValueError('products配列を持つ商品登録JSONを指定してください')
    return validate_items(payload['products'])


def deduplicate_identical_registry(payload):
    """Explicit offline repair only. Never chooses between different records."""
    if not isinstance(payload, dict) or not isinstance(payload.get('products'), list):
        raise ValueError('商品登録JSONの形式を確認してください')
    unique, seen, removed = [], {}, 0
    for row in payload['products']:
        validate_items([row])
        key = row['id']
        if key in seen:
            if seen[key] != row:
                raise ValueError('同じ商品IDの登録内容が異なります。停止状態やURLを確認してください')
            removed += 1
        else:
            seen[key] = row
            unique.append(row)
    return dict(copy.deepcopy(payload), products=validate_items(unique)), removed

def parse_ad_code(code, asp='A8.net'):
    """Extract a publisher-issued tracking URL without altering its parameters."""
    from html import unescape
    m = re.search(r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\']', code, re.I)
    url = unescape(m.group(1) if m else code.strip())
    p = urlparse(url)
    if p.scheme != 'https' or not p.hostname or p.username or p.password:
        raise ValueError('HTTPSの正規アフィリエイトURLを入力してください')
    host = p.hostname.lower()
    if asp == 'A8.net':
        if host not in ('px.a8.net','www.a8.net') or not p.path.startswith('/svt/ejp') or 'a8mat=' not in p.query:
            raise ValueError('A8.netの正規広告コード（px.a8.net/svt/ejp）を貼り付けてください')
    elif asp == 'infotop':
        if host not in ('infotop.jp','www.infotop.jp') and not host.endswith('.infotop.jp'):
            raise ValueError('インフォトップが発行したinfotop.jpドメインのリンクを入力してください')
        if not p.path or p.path == '/':
            raise ValueError('商品別のアフィリエイトリンクを入力してください')
    else:
        raise ValueError('対応していないASPです')
    return url

def github_config():
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    repo = os.environ.get('GITHUB_REPOSITORY', '').strip()
    # V2 development must never silently write the production registry.
    branch = os.environ.get('PONTE_REGISTRY_BRANCH', 'feature-affiliate-v2-validation').strip()
    if not branch or any(x in branch for x in ('..', '@{', '\\', ' ')) or branch.startswith('/'):
        raise ValueError('PONTE_REGISTRY_BRANCHを確認してください')
    if token and re.fullmatch(r'[\w.-]+/[\w.-]+', repo):
        return token, repo, branch
    return None

def read_items():
    cfg = github_config()
    if cfg:
        token, repo, branch = cfg
        r = requests.get(f'https://api.github.com/repos/{repo}/contents/{FILE.as_posix()}', params={'ref':branch}, headers={'Authorization':f'Bearer {token}', 'Accept':'application/vnd.github+json'}, timeout=15)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return registry_items(json.loads(base64.b64decode(r.json()['content']).decode('utf-8')))
    if not FILE.exists(): return []
    return registry_items(json.loads(FILE.read_text(encoding='utf-8')))

def write_items(items):
    items = validate_items(items)
    payload = json.dumps({'products':items}, ensure_ascii=False, indent=2) + '\n'
    cfg = github_config()
    if cfg:
        token, repo, branch = cfg
        url = f'https://api.github.com/repos/{repo}/contents/{FILE.as_posix()}'
        headers = {'Authorization':f'Bearer {token}', 'Accept':'application/vnd.github+json'}
        r = requests.get(url, params={'ref':branch}, headers=headers, timeout=15)
        if r.status_code not in (200,404): r.raise_for_status()
        body = {'message':'Manage approved A8 affiliate products', 'content':base64.b64encode(payload.encode()).decode(), 'branch':branch}
        if r.status_code == 200: body['sha'] = r.json()['sha']
        updated = requests.put(url, json=body, headers=headers, timeout=20)
        updated.raise_for_status()
    else:
        from batch_safety import atomic_json
        atomic_json(FILE, {'products': items})

def normalize_item(name, genre, product_url, ad_code, keyword='', enabled=True, asp='A8.net'):
    if type(enabled) is not bool:
        raise ValueError('商品の有効・停止はtrue/falseで指定してください')
    name = name.strip()
    if not name: raise ValueError('商品名を入力してください')
    product_url = product_url.strip()
    p = urlparse(product_url)
    if p.scheme not in ('https','http') or not p.hostname or p.username or p.password:
        raise ValueError('公式の商品紹介ページURLを入力してください')
    ad_url = parse_ad_code(ad_code, asp)
    import hashlib
    return {'id':hashlib.sha256((asp + ':' + ad_url).encode()).hexdigest()[:16], 'asp':asp, 'name':name, 'genre':genre, 'product_url':product_url, 'affiliate_url':ad_url, 'affiliate_html':ad_code.strip(), 'keyword':keyword.strip(), 'enabled':bool(enabled)}
