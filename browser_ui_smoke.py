"""Exercise real local Streamlit editing/downloads at mobile and desktop widths.

Uses saved text only; never connects to providers or production WordPress.
Chromium mobile widths are not a physical iPhone/Safari validation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import urlopen


def run(output):
    from playwright.sync_api import sync_playwright
    root = Path(__file__).resolve().parent
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ)
    for key in ('GEMINI_API_KEY', 'BRAVE_API_KEY', 'WP_SITE_URL', 'WP_URL', 'WP_USERNAME',
                'WP_APP_PASSWORD', 'AFFILIATE_GITHUB_TOKEN', 'GITHUB_TOKEN'):
        env.pop(key, None)
    base = 'http://127.0.0.1:8501'
    log = (output/'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run',
        str(root/'tests/browser_fixture_app.py'), '--server.address=127.0.0.1',
        '--server.port=8501', '--server.headless=true', '--server.fileWatcherType=none',
        '--browser.gatherUsageStats=false'], cwd=root, env=env, stdout=log, stderr=log)
    rows = []
    try:
        for _ in range(60):
            if server.poll() is not None:
                raise RuntimeError('Local fixture server stopped')
            try:
                with urlopen(base+'/_stcore/health', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError('Local fixture server did not become ready')
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                for width in (390, 430, 1280):
                    context = browser.new_context(viewport={'width':width,'height':844},
                                                  accept_downloads=True)
                    blocked_urls = []
                    def route(request):
                        url = urlsplit(request.request.url)
                        if (url.hostname == '127.0.0.1' and url.port == 8501) or url.scheme in ('data','blob'):
                            request.continue_()
                        else:
                            blocked_urls.append(url.hostname or url.scheme)
                            request.abort()
                    context.route('**/*', route)
                    page = context.new_page()
                    page.goto(base, wait_until='domcontentloaded')
                    page.get_by_role('heading', name='物販記事・販促コンテンツ一括生成').wait_for()
                    page.get_by_role('tab', name='📝 記事・構成', exact=True).click()
                    editor = page.get_by_role('textbox', name='記事本文（編集可）', exact=True)
                    editor.wait_for()
                    original = editor.input_value()
                    assert original.startswith('※本記事') and len(original)>5000
                    edited = original+'\n\n画面検証用の追記です。公開しないでください。'
                    editor.fill(edited)
                    editor.press('Tab')
                    page.get_by_role('tab', name='📥 ダウンロード', exact=True).click()
                    links = None
                    for _ in range(80):
                        for frame in page.frames:
                            candidate = frame.get_by_role('link', name='記事一式（Markdown）', exact=True)
                            if candidate.count() == 1:
                                links = candidate
                                break
                        if links is not None:
                            break
                        page.wait_for_timeout(250)
                    if links is None:
                        raise RuntimeError('Rendered Markdown download link unavailable')
                    with page.expect_download(timeout=30000) as downloaded:
                        links.click()
                    download = downloaded.value
                    saved = output/f'article-{width}.md'
                    download.save_as(saved)
                    assert edited in saved.read_text(encoding='utf-8-sig')
                    assert page.url.startswith(base)
                    page.get_by_role('tab', name='📝 記事・構成', exact=True).click()
                    assert editor.input_value() == edited
                    assert page.locator('[data-testid="stException"]').count()==0
                    dimensions = page.evaluate('({viewport:innerWidth, document:document.documentElement.scrollWidth})')
                    assert dimensions['document'] <= dimensions['viewport']+1, dimensions
                    page.screenshot(path=str(output/f'viewport-{width}.png'), full_page=True)
                    rows.append({'viewport_width':width, 'document_width':dimensions['document'],
                                 'edit_export_matches':True, 'article_preserved_after_download':True,
                                 'content_sha256':hashlib.sha256(edited.encode()).hexdigest(),
                                 'blocked_external_browser_requests':len(blocked_urls)})
                    context.close()
            finally:
                browser.close()
        report = {'schema':1,'viewports':rows,'generation_api_calls':0,'production_wordpress_requests':0,
                  'publication_approved':False,'physical_iphone_tested':False,
                  'limitations':'Chromium widths, saved fixtures and local server only. No iOS/Safari, live credentials, provider billing or production deployment verification.'}
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        return report
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
        log.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    run(args.output)
