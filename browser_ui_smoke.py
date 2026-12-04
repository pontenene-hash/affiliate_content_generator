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
import zipfile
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
    current_width, revision, page = None, None, None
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
                    current_width = width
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
                    def save_download(label, suffix):
                        link = None
                        for _ in range(80):
                            for frame in page.frames:
                                candidate = frame.get_by_role('link', name=label, exact=True)
                                if candidate.count() == 1:
                                    link = candidate
                                    break
                            if link is not None:
                                break
                            page.wait_for_timeout(250)
                        if link is None:
                            raise RuntimeError('Prepared download link unavailable')
                        with page.expect_download(timeout=30000) as downloaded:
                            link.click()
                        saved = output/f'article-{width}-{revision}.{suffix}'
                        downloaded.value.save_as(saved)
                        return saved.read_bytes()

                    for revision in (1, 2):
                        marker = f'画面検証用の追記{revision}です。公開しないでください。'
                        edited = original+'\n\n'+marker
                        editor.fill(edited)
                        if revision == 2:
                            # A committed re-edit must invalidate previously prepared links.
                            editor.press('Tab')
                            from playwright.sync_api import expect
                            expect(page.locator('iframe')).to_have_count(0)
                        page.get_by_role('tab', name='📥 ダウンロード', exact=True).click()
                        # First revision intentionally has no Tab/wait after typing.
                        page.get_by_role('button', name='編集内容を反映してファイルを準備', exact=True).click()
                        md = save_download('記事一式（Markdown）', 'md')
                        html = save_download('WordPress用HTML', 'html')
                        packed = save_download('📦 すべてのファイルを一括ダウンロード', 'zip')
                        assert edited in md.decode('utf-8-sig'), 'Prepared Markdown missed the latest edit'
                        assert marker in html.decode('utf-8-sig'), 'Prepared HTML missed the latest edit'
                        import io
                        with zipfile.ZipFile(io.BytesIO(packed)) as archive:
                            assert len(archive.namelist()) == 8
                            assert archive.read('affiliate_article_migration_ui_fixture.md') == md
                            assert archive.read('affiliate_article_wordpress_migration_ui_fixture.html') == html
                            review = json.loads(archive.read('quality_review_migration_ui_fixture.json'))
                            assert review['sections']['article']['content_sha256'] == hashlib.sha256(edited.encode()).hexdigest()
                            assert not review['publication_approved']
                        assert page.url.startswith(base)
                        page.get_by_role('tab', name='📝 記事・構成', exact=True).click()
                        assert editor.input_value() == edited
                    assert page.locator('[data-testid="stException"]').count()==0
                    dimensions = page.evaluate('({viewport:innerWidth, document:document.documentElement.scrollWidth})')
                    assert dimensions['document'] <= dimensions['viewport']+1, dimensions
                    page.screenshot(path=str(output/f'viewport-{width}.png'), full_page=True)
                    rows.append({'viewport_width':width, 'document_width':dimensions['document'],
                                 'edit_export_matches':True, 'article_preserved_after_download':True,
                                 'edit_prepare_download_cycles':2, 'formats_verified':['markdown','html','zip','quality_review'],
                                 'content_sha256':hashlib.sha256(edited.encode()).hexdigest(),
                                 'blocked_external_browser_requests':len(blocked_urls)})
                    context.close()
            finally:
                browser.close()
        report = {'schema':2,'status':'passed','viewports':rows,'generation_api_calls':0,'production_wordpress_requests':0,
                  'publication_approved':False,'physical_iphone_tested':False,
                  'limitations':'Chromium widths, saved fixtures and local server only. No iOS/Safari, live credentials, provider billing or production deployment verification.'}
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        return report
    except Exception as exc:
        if page is not None and not page.is_closed():
            try:page.screenshot(path=str(output/f'viewport-failed-{current_width}.png'), full_page=True)
            except Exception:pass
        report = {'schema':2,'status':'failed','viewports':rows,'failed_viewport':current_width,
                  'failed_edit_cycle':revision,'exception_type':type(exc).__name__,
                  'generation_api_calls':0,'production_wordpress_requests':0,
                  'publication_approved':False,'physical_iphone_tested':False}
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        raise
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
