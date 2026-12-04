"""Local browser fixture for the real app; all provider calls and saves stop."""
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests
import streamlit as st
from google import genai
import product_registry


def blocked(*args, **kwargs):
    raise RuntimeError('External API calls and registry writes are forbidden in this UI fixture')


requests.sessions.Session.request = blocked
genai.Client = blocked
product_registry.github_config = lambda: None
product_registry.write_items = blocked
folder = ROOT/'editorial_samples/46529940491/article_01'
bundle = json.loads((folder/'revised_creative.json').read_text(encoding='utf-8'))
if 'affiliate_result' not in st.session_state:
    st.session_state['affiliate_result'] = {
        'article': (folder/'revised_article.md').read_text(encoding='utf-8'),
        'intent': '画面検証用。保存済み記事の確認を行います。',
        'outline': '保存済みの見出しと本文を確認します。',
        'generated_at': 'migration_ui_fixture',
        'sales_mode': 'アフィリエイト',
        'page': {'text': '画面検証専用。記事の事実や条件は確認待ちです。'},
        'quality_context': {'sales_mode': 'アフィリエイト',
                            'product_name': bundle['product_name'],
                            'destination_url': bundle['affiliate_url'],
                            'source_text': '画面検証専用。実際の出典確認は別途必要です。'},
    }
    st.session_state['affiliate_social_plan'] = bundle['social_plan']
    st.session_state['affiliate_sales_assets'] = {}
runpy.run_path(str(ROOT/'app.py'), run_name='__main__')
