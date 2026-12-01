"""Exercise the production DraftClient against an isolated loopback WordPress."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wordpress_draft_safety import DraftClient, WordPressSafetyStop
from wordpress_preflight import inspect_connection
from wordpress_single_draft_test import run_test as run_single_draft_test, ACK


class LoopbackTransport:
    """Test-only adapter: no change to the production HTTPS/public-host checks."""
    def __init__(self):
        self.session = requests.Session()
        self.session.trust_env = False
        self.writes = 0
        self.drop_reply = False

    def request(self, method, url, **kwargs):
        prefix = 'https://ponte-fixture.invalid/wp-json/'
        if not url.startswith(prefix):
            raise ValueError('Loopback test transport only')
        params = dict(kwargs.pop('params', {}), rest_route='/'+url[len(prefix):])
        kwargs['timeout'] = 5
        response = self.session.request(method, 'http://127.0.0.1:8991/', params=params, **kwargs)
        if method == 'POST' and url.endswith('/held-drafts'):
            self.writes += 1
            if self.drop_reply:
                raise requests.Timeout('Intentionally lost local fixture response')
        return response

    def get(self, url, **kwargs): return self.request('GET', url, **kwargs)
    def post(self, url, **kwargs): return self.request('POST', url, **kwargs)


def expect_stop(callback, code):
    try:
        callback()
    except WordPressSafetyStop as error:
        assert error.code == code, error.code
        return error
    raise AssertionError('Unsafe fixture operation was accepted')


def exercise(root, php):
    root = Path(root).resolve()
    if os.environ.get('PONTE_WP_FIXTURE') != '1' or not (root/'wp-config.php').is_file():
        raise ValueError('Disposable local WordPress required')
    subprocess.run([php, str(Path(__file__).with_name('create_http_credentials.php')), str(root)], check=True)
    credentials = json.loads((root.parent/'http-credentials.json').read_text())
    transport = LoopbackTransport()
    auth = (credentials['username'], credentials['password'])
    log = (root.parent/'http-server.log').open('w')
    server = subprocess.Popen([php, '-S', '127.0.0.1:8991', '-t', str(root)], stdout=log, stderr=log)
    try:
        for attempt in range(30):
            if server.poll() is not None:
                raise RuntimeError('Local fixture server did not start')
            try:
                response = transport.get('https://ponte-fixture.invalid/wp-json/ponte/v1/review-gate', auth=auth)
                if response.status_code == 200: break
            except requests.ConnectionError:
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError('Local fixture readiness failed')
        client = DraftClient('https://ponte-fixture.invalid', *auth, transport, lambda u:u, root.parent/'client-journal')
        gate = client.preflight()
        diagnosis = inspect_connection({'WP_SITE_URL':'https://ponte-nene.net',
            'WP_USERNAME':auth[0],'WP_APP_PASSWORD':auth[1]}, transport,
            lambda u:u.replace('https://ponte-nene.net/', 'https://ponte-fixture.invalid/',1))
        assert diagnosis['status']=='read_only_preflight_passed' and diagnosis['requests_attempted']==2
        assert diagnosis['write_requests']==0 and transport.writes==0
        completed = []
        import hashlib
        def key(name): return hashlib.sha256(name.encode()).hexdigest()
        body = '<p>【PR】条件を確認するテスト本文。引用と C:\\folder を含みます。</p>'
        for index in range(5):
            title = f'HTTP fixture draft {index+1}'
            request_key = key(title)
            post_id = client.save(title, body, '人による最終確認が必要', request_key, gate=gate)
            assert client.save(title, body, '人による最終確認が必要', request_key, gate=gate) == post_id
            completed.append(post_id)
        assert len(set(completed)) == 5 and transport.writes == 5
        # Preserve a human edit; a known-ID retry must only GET, never overwrite it.
        edited = '<p>人が編集した最終本文。</p>'
        url = f'https://ponte-fixture.invalid/wp-json/wp/v2/posts/{completed[0]}'
        response = transport.post(url, auth=auth, json={'content':edited}, allow_redirects=False)
        response.raise_for_status()
        expect_stop(lambda: client.save('HTTP fixture draft 1', body, '確認', key('HTTP fixture draft 1'), gate=gate), 'wp_save_unconfirmed')
        assert transport.writes == 5
        response = transport.get(url, auth=auth, params={'context':'edit'})
        assert response.json()['content']['raw'] == edited
        # WordPress really saved the request, but the client never receives its ID.
        transport.drop_reply = True
        expect_stop(lambda:client.save('Lost response fixture',body,'確認',key('lost'),gate=gate),'wp_save_unconfirmed')
        transport.drop_reply = False
        expect_stop(lambda:client.save('Lost response fixture',body,'確認',key('lost'),gate=gate),'wp_unknown_save_requires_review')
        assert transport.writes == 6
        # Actual WordPress sanitization must be observed, not silently accepted.
        error = expect_stop(lambda:client.save('Sanitized fixture','<p>本文</p><script>alert(1)</script>',
                           '確認',key('sanitize'),gate=gate),'wp_save_unconfirmed')
        assert error.draft_id and transport.writes == 7
        expect_stop(lambda:client.save('Sanitized fixture','<p>本文</p><script>alert(1)</script>',
                    '確認',key('sanitize'),gate=gate),'wp_save_unconfirmed')
        assert transport.writes == 7
        # Exact one-off copy and held-meta readback through real WordPress core.
        one_settings = {'WP_SITE_URL':'https://ponte-nene.net', 'WP_USERNAME':auth[0],
                        'WP_APP_PASSWORD':auth[1], 'PONTE_LIVE_DRAFT_TEST':ACK}
        before_single = transport.writes
        one = run_single_draft_test(one_settings, transport,
            lambda u:u.replace('https://ponte-nene.net', 'https://ponte-fixture.invalid',1),
            root.parent/'single-test-journal')
        assert one['status']=='held_draft_confirmed', one
        assert one['write_requests']==1 and one['read_requests']==3
        assert transport.writes==before_single+1
        retry = run_single_draft_test(one_settings, transport,
            lambda u:u.replace('https://ponte-nene.net', 'https://ponte-fixture.invalid',1),
            root.parent/'single-test-journal')
        assert retry['status']=='held_draft_confirmed' and retry['write_requests']==0
        assert transport.writes==before_single+1
        summary = {'schema':1,'transport':'loopback_http_application_password',
                   'readonly_preflight_passed':True,'single_test_draft_and_hold_confirmed':True,
                   'five_sequential_drafts_confirmed':True,'retry_post_count_unchanged':True,
                   'human_edit_preserved':True,'lost_response_stops_automatic_retry':True,
                   'real_sanitization_difference_stops_confirmation':True,
                   'held_draft_posts':transport.writes,'production_requests':0,'generation_api_calls':0,
                   'limitations':'Disposable local WordPress, not production TLS, plugins or deployed credentials.'}
        (root.parent/'http-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
        print('PASS real HTTP: five sequential drafts, GET-only retry, human edits, lost reply, sanitizer differences')
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except subprocess.TimeoutExpired: server.kill(); server.wait(timeout=5)
        transport.session.close()
        log.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--php',default='php')
    args = parser.parse_args()
    exercise(args.root,args.php)
