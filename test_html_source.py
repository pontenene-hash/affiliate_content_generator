"""Regression for the Japanese source mojibake observed in real previews."""
from datetime import datetime, timezone

import pytest
import requests

import auto_pipeline
from editorial_evidence import source_checklist
from evidence_ledger import Evidence
from html_source import response_html


def response(body, encoding='utf-8', content_type='text/html'):
    result = requests.Response()
    result.url = 'https://example.com/'
    result.status_code = 200
    result.headers['Content-Type'] = content_type
    result._content = body.encode(encoding)
    result.encoding = requests.utils.get_encoding_from_headers(result.headers)
    return result


@pytest.mark.parametrize('encoding,meta,header', [
    ('utf-8', '', 'text/html'),
    ('utf-8', '<meta charset="utf-8">', 'text/html'),
    ('utf-8-sig', '', 'text/html'),
    ('shift_jis', '<meta charset="Shift_JIS">', 'text/html'),
    ('cp932', '', 'text/html; charset="windows-31j"'),
    ('utf-8', '', 'text/html; charset=UTF-8'),
])
def test_japanese_bytes_and_declared_encodings(encoding, meta, header):
    body = f'<html><head>{meta}<title>公式商品のご案内</title></head><body>店舗の料金は500円。納期は条件により異なります。</body></html>'
    result = response(body, encoding, header)
    if header == 'text/html' and encoding == 'utf-8':
        assert '店舗' not in result.text  # The previous implementation.
    soup = response_html(result)
    assert soup.title.text == '公式商品のご案内'
    assert '店舗の料金は500円' in soup.get_text()


@pytest.mark.parametrize('charset', ['utf-8', 'not-a-real-charset'])
def test_invalid_declared_encoding_is_not_used_as_evidence(charset):
    result = response('<p>店舗の料金です。</p>', 'shift_jis', f'text/html; charset={charset}')
    with pytest.raises(ValueError, match='文字コード'):
        response_html(result)


def test_japanese_source_guide_and_evidence_pipeline_without_network(monkeypatch):
    root = response('<title>公式案内</title><p>店舗の料金は500円です。</p><a href="/guide">ご利用ガイド</a>')
    guide = response('<title>利用条件</title><p>送料は地域によって異なります。</p>')
    guide.url = 'https://example.com/guide'
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        assert kwargs['allow_redirects'] is False
        return {root.url: root, guide.url: guide}[url]

    monkeypatch.setattr(auto_pipeline, 'public_url', lambda url: url)
    monkeypatch.setattr(auto_pipeline.requests, 'get', fetch)
    page = auto_pipeline.page_text(root.url)
    assert calls == [root.url, guide.url]
    assert page['guides'] == [guide.url]
    assert '店舗の料金は500円' in page['sources'][0]['text']
    assert '送料は地域' in page['sources'][1]['text']
    now = datetime.now(timezone.utc)
    records = [Evidence(str(i), '商品', row['url'], row['text'],
                        datetime.fromisoformat(row['fetched_at']))
               for i, row in enumerate(page['sources'])]
    review = source_checklist('店舗の料金は500円です。送料は条件によります。',
                              '商品', records, {'example.com'}, now)
    assert review['tasks'] and all(task['source_candidates'] for task in review['tasks'])
    assert all(not task['verified'] for task in review['tasks'])
    assert not review['publication_approved']
