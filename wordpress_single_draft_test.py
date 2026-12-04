"""One explicitly activated fixed test draft; no generation/search/publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from wordpress_draft_safety import DraftClient, WordPressSafetyStop, verify_readback

BASE = 'https://ponte-nene.net'
ACK = 'create-one-held-test-draft-20261201'
TITLE = '【動作確認・公開しない】PONTE 下書き保存テスト（2026-12-01）'
BODY = '<h2>下書き保存の動作確認</h2>\n<p>この記事は接続確認専用のテスト原稿です。公開しないでください。</p>\n<ul><li>本文が保存した内容と一致することを確認します。</li><li>人による確認待ちの下書きとして保存します。</li></ul>'
REASON = '接続確認専用。人による確認待ち。公開しないでください。'
KEY = hashlib.sha256(b'ponte-single-held-test-draft-20261201-v1').hexdigest()
PAYLOAD = dict(title=TITLE, content=BODY, status='draft', review_reason=REASON, idempotency_key=KEY)


class LimitedTransport:
    """Bound the attempts and allow only this held draft's endpoints."""
    def __init__(self, http, wire_base):
        self.http, self.base = http, wire_base.rstrip('/')
        self.reads = self.writes = 0
        self.readback_id = None

    def get(self, url, **kwargs):
        allowed = [self.base+'/wp-json/ponte/v1/review-gate',
                   self.base+'/wp-json/wp/v2/users/me']
        if self.readback_id is not None:
            allowed.append(self.base+f'/wp-json/wp/v2/posts/{self.readback_id}')
        if kwargs.get('allow_redirects') is not False or self.reads >= 3 or url not in allowed:
            raise ValueError('Read policy violation')
        self.reads += 1
        return self.http.get(url, **kwargs)

    def post(self, url, **kwargs):
        if (self.writes or url != self.base+'/wp-json/ponte/v1/held-drafts'
                or kwargs.get('json') != PAYLOAD or kwargs.get('allow_redirects') is not False):
            raise ValueError('Write policy violation')
        self.writes += 1
        return self.http.post(url, **kwargs)


class HeldClient(DraftClient):
    def _readback(self, draft_id, gate, title, content):
        self.http.readback_id = draft_id
        data = self.get(f'/wp-json/wp/v2/posts/{draft_id}', context='edit',
                       _fields='id,status,author,title.raw,content.raw,meta')
        verify_readback(data, draft_id, gate['writer_id'], title, content)
        if not isinstance(data.get('meta'), dict) or data['meta'].get('_ponte_affiliate_review') != 'needs_review':
            raise ValueError('Human review hold not verified')


def run_test(settings, http, public_url, journal_dir):
    report = dict(schema=1, status='not_started', findings=[], read_requests=0,
                  write_requests=0, generation_api_calls=0, search_api_calls=0,
                  publication_approved=False, draft_id=None, manual_review_required=False,
                  test_copy_only=True, idempotency_key=KEY)
    limited = None
    try:
        if settings.get('PONTE_LIVE_DRAFT_TEST') != ACK:
            raise ValueError('activation_missing')
        url = urlsplit(settings.get('WP_SITE_URL', '').strip())
        if (url.scheme != 'https' or url.netloc not in ('ponte-nene.net','ponte-nene.net:443')
                or url.path not in ('','/') or url.query or url.fragment):
            raise ValueError('destination_invalid')
        auth = [settings.get(k, '').strip() for k in ('WP_USERNAME','WP_APP_PASSWORD')]
        if not all(auth):
            raise ValueError('credentials_missing')
        limited = LimitedTransport(http, public_url(BASE))
        client = HeldClient(BASE, *auth, limited, public_url, journal_dir)
        gate = client.preflight()
        if gate.get('version') != '0.4.4':
            raise ValueError('deployed_version_unexpected')
        report['plugin_version'] = gate['version']
        draft_id = client.save(TITLE, BODY, REASON, KEY, gate=gate)
        report.update(status='held_draft_confirmed', draft_id=draft_id,
                      draft_status='draft', review_status='needs_review',
                      edit_url=BASE+f'/wp-admin/post.php?post={draft_id}&action=edit',
                      title=TITLE, content_sha256=hashlib.sha256(BODY.encode()).hexdigest())
    except WordPressSafetyStop as error:
        report.update(status='stopped', findings=[error.code], draft_id=error.draft_id)
    except Exception as error:
        safe = {'activation_missing','destination_invalid','credentials_missing','deployed_version_unexpected'}
        code = str(error) if isinstance(error, ValueError) and str(error) in safe else 'test_stopped'
        report.update(status='stopped', findings=[code])
    if limited:
        report.update(read_requests=limited.reads, write_requests=limited.writes)
    if report['status'] != 'held_draft_confirmed':
        report['manual_review_required'] = (
            report['write_requests'] > 0 or report['draft_id'] is not None
            or any(code in report['findings'] for code in (
                'wp_unknown_save_requires_review', 'wp_journal_invalid', 'wp_payload_changed')))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--journal-dir', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Existing report: inspect before any further request')
    import requests
    from auto_pipeline import public_url
    settings = {k:os.environ.get(k,'') for k in (
        'PONTE_LIVE_DRAFT_TEST','WP_SITE_URL','WP_USERNAME','WP_APP_PASSWORD')}
    with requests.Session() as session:
        session.trust_env = False
        report = run_test(settings, session, public_url, args.journal_dir)
    rendered = json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    with args.output.open('x',encoding='utf-8') as stream:
        stream.write(rendered)
    print(rendered,end='')
    return 0 if report['status']=='held_draft_confirmed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
