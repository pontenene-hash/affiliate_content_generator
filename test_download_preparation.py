"""Exercise pending widget values and invalidation through the actual app UI."""
import base64
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from streamlit.testing.v1 import AppTest


def app_with_saved_text(monkeypatch):
    import product_registry
    import requests
    from google import genai
    from test_manual_quality import sample

    def blocked(*args, **kwargs):
        raise AssertionError('No network or API usage in download preparation tests')

    monkeypatch.setattr(requests.sessions.Session, 'request', blocked)
    monkeypatch.setattr(genai, 'Client', blocked)
    monkeypatch.setattr(product_registry, 'read_items', lambda: [])
    monkeypatch.setattr(product_registry, 'github_config', lambda: None)
    result, _, assets = sample()
    assets.update(landing_page='前のLP', gbp_post='前のGBP', store_pop='前のPOP')
    app = AppTest.from_file(str(Path(__file__).with_name('app.py')), default_timeout=20)
    app.session_state['affiliate_result'] = result
    app.session_state['affiliate_social_plan'] = {'x_posts': []}
    app.session_state['affiliate_sales_assets'] = assets
    return app.run()


def exported_files(app):
    files = {}
    for element in app.get('iframe'):
        html = element.proto.srcdoc
        payload = re.search(r'href="data:[^;]+;base64,([^"]+)"', html)
        name = re.search(r'download="([^"]+)"', html)
        if payload and name:
            files[name[1]] = base64.b64decode(payload[1])
    return files


def test_prepare_commits_pending_edits_into_all_downloads(monkeypatch):
    app = app_with_saved_text(monkeypatch)
    assert not app.exception and not exported_files(app)
    values = {
        'article': '# 今回の本文\n\n保存直前の編集です。必ず治る。',
        'research': '今回の調査資料', 'intent': '今回の検索意図', 'outline': '今回の構成',
        'product_summary': '今回の商品要約', 'landing_page': '今回のLP',
        'gbp': '今回のGBP', 'store_pop': '今回のPOP',
        'social': '今回のSNS', 'prompts': '今回の制作指示',
    }
    # No intervening run/blur: submit the pending input and preparation together.
    for key, value in values.items():
        app.text_area(key=f'edit_{key}_offline').set_value(value)
    app.button(key='prepare_downloads_offline').click().run()
    assert not app.exception
    files = exported_files(app)
    assert len(files) == 9
    assert values['article'] in files['affiliate_article_offline.md'].decode('utf-8-sig')
    assert values['intent'] in files['affiliate_article_offline.md'].decode('utf-8-sig')
    assert values['outline'] in files['affiliate_article_offline.md'].decode('utf-8-sig')
    research = files['product_research_offline.md'].decode('utf-8-sig')
    assert values['research'] in research and values['product_summary'] in research
    assert '保存直前の編集です。必ず治る。' in files['affiliate_article_wordpress_offline.html'].decode('utf-8-sig')
    assert values['social'] in files['affiliate_social_posts_offline.txt'].decode('utf-8-sig')
    assert values['prompts'] in files['affiliate_creative_prompts_offline.md'].decode('utf-8-sig')
    assert values['landing_page'] in files['sales_landing_page_offline.md'].decode('utf-8-sig')
    promotion = files['store_promotion_offline.txt'].decode('utf-8-sig')
    assert values['gbp'] in promotion and values['store_pop'] in promotion
    report = json.loads(files['quality_review_offline.json'])
    assert report['sections']['article']['content_sha256'] == hashlib.sha256(values['article'].encode()).hexdigest()
    assert not report['publication_approved']
    assert any(i['code'] == 'high_risk_claim' for i in report['sections']['article']['issues'])
    with zipfile.ZipFile(io.BytesIO(files['affiliate_all_files_offline.zip'])) as archive:
        assert set(archive.namelist()) == set(files) - {'affiliate_all_files_offline.zip'}
        assert all(archive.read(name) == data for name, data in files.items() if not name.endswith('.zip'))


def test_reediting_removes_old_downloads_until_prepared_again(monkeypatch):
    app = app_with_saved_text(monkeypatch)
    app.button(key='prepare_downloads_offline').click().run()
    assert exported_files(app)
    new_text = '# 再編集\n新しく編集した本文を保存します。'
    app.text_area(key='edit_article_offline').set_value(new_text).run()
    assert not app.exception and not exported_files(app)
    assert app.text_area(key='edit_article_offline').value == new_text
    app.button(key='prepare_downloads_offline').click().run()
    assert not app.exception
    assert new_text in exported_files(app)['affiliate_article_offline.md'].decode('utf-8-sig')
