"""Offline source review panel for exported preview files."""
import hashlib
import json
import re
from datetime import datetime, timezone
from improvement_workbench import load_json, MAX_BYTES
from source_snapshot import review_snapshot


def build_source_review(details_raw, article_raw, now=None, *, bundle_raw=None):
    details = load_json(details_raw)
    if not isinstance(details, dict): raise ValueError('記事JSONの形式を確認してください')
    metadata = details.get('seo_metadata')
    snapshot = metadata.get('source_snapshot') if isinstance(metadata, dict) else None
    if not isinstance(snapshot, dict):
        raise ValueError('この出力には取得資料が保存されていません。資料付きの出力を指定してください')
    if len(article_raw) > 1_000_000: raise ValueError('本文は1MB以下で指定してください')
    try:
        article = article_raw.decode('utf-8')
    except UnicodeError as exc:
        raise ValueError('本文はUTF-8のMarkdownを指定してください') from exc
    if not article.strip(): raise ValueError('照合する本文を入力してください')
    product, official = snapshot.get('product'), details.get('official_url')
    if not isinstance(product, str) or not product.strip() or not isinstance(official, str):
        raise ValueError('商品名と公式URLの形式を確認してください')
    try:
        report = review_snapshot(snapshot, article, product, official, now or datetime.now(timezone.utc))
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError('保存資料の形式・商品・ハッシュ・取得元を確認してください') from exc
    report.update(product=product, official_url=official,
                  article_sha256=hashlib.sha256(article_raw).hexdigest(),
                  checked_at=(now or datetime.now(timezone.utc)).isoformat())
    exported_title = details.get('title')
    current_title = re.search(r'^#\s+(.+)$', article, re.M)
    report['article_title_matches_export'] = (None if not isinstance(exported_title, str) else
        bool(current_title and current_title.group(1).strip() == exported_title.strip()))
    from auto_pipeline import article_char_count, ARTICLE_MIN_CHARS, ARTICLE_MAX_CHARS
    from editorial_review import verification_labels
    count = article_char_count(article)
    report['article_diagnostics'] = {'characters': count,
        'within_target_length': ARTICLE_MIN_CHARS <= count <= ARTICLE_MAX_CHARS,
        'unverified_review_labels': verification_labels(article)}
    original_hash = details.get('article_sha256')
    report['derivative_status'] = ('not_bound_to_original' if not isinstance(original_hash, str) else
        'unchanged_not_verified' if original_hash == report['article_sha256'] else 'edited_recheck_required')
    destination = details.get('affiliate_url')
    report['article_quality'] = None
    if isinstance(destination, str) and destination.strip():
        from auto_pipeline import full_quality
        report['article_quality'] = full_quality(article,
            {'title': product, 'url': official, 'text': '\n'.join(row['text'] for row in snapshot['sources'])},
            {'title': product, 'genre': details.get('genre', metadata.get('category', 'その他のサービス'))},
            destination)
    if bundle_raw is not None:
        if not isinstance(destination, str) or not destination.strip():
            raise ValueError('SNS照合には広告リンク情報付きの記事JSONが必要です')
        from derivative_review import review_derivatives
        report['derivative_review'] = review_derivatives(article, load_json(bundle_raw),
            product, destination, official_url=official)
    return report


def render_source_result(st, report):
    st.warning('候補の一致は事実の確認済みを意味しません。取得日・対象範囲・条件を確認してください。')
    if report.get('article_title_matches_export') is False:
        st.warning('JSONと本文のタイトルが異なります。別の記事を選んでいないか確認してください。')
    st.write({'商品': report['product'], '照合日時': report['checked_at'],
              '確認対象': len(report['tasks']), '保存資料': len(report['sources'])})
    variations = report.get('source_term_variations', [])
    if variations:
        st.warning('公式資料の金額に差があります。適用条件と更新時期を確認するまで金額を確定しないでください。')
        with st.expander('資料ごとの金額と条件を比較'):
            for variation in variations:
                st.write({'確認項目': variation['term'], '資料にある金額（円）': variation['values_yen']})
                st.caption(variation['action'])
                for statement in variation['source_statements']:
                    st.write({'資料ID': statement['source_id'], '取得日時': statement['fetched_at']})
                    st.code(statement['url'], language=None)
                    st.code(statement['excerpt'], language=None)
    if report.get('article_diagnostics'):
        diagnostics = report['article_diagnostics']
        st.write({'本文文字数': diagnostics['characters'],
                  '目安の文字数': '範囲内' if diagnostics['within_target_length'] else '要確認',
                  '確認済み等の見出し': '要確認' if diagnostics['unverified_review_labels'] else '検出なし'})
    quality = report.get('article_quality')
    if isinstance(quality, dict):
        st.write({'本文の品質指摘': len(quality.get('issues', []))})
        with st.expander('本文の再検査で見つかった確認事項'):
            for issue in quality.get('issues', []):
                st.code(str(issue.get('message', '本文を確認してください')), language=None)
    else:
        st.info('旧形式の記事JSONのため、本文品質の一括検査に必要な広告リンク情報がありません。根拠照合と文字数の結果を表示しています。')
    if report.get('derivative_status') != 'unchanged_not_verified':
        st.info('編集後の本文と既存SNS・LP・制作指示の整合は未確認です。旧データをそのまま完成版として使わないでください。')
    derivative = report.get('derivative_review')
    if derivative:
        st.write({'SNS等の確認事項': len(derivative['issues']),
                  '本文との版の対応': '一致（内容の承認ではありません）' if derivative['body_binding'] == 'matches' else '未登録または旧版'})
        with st.expander('SNS・画像文言・リンクの再検査'):
            st.caption(derivative['limitations'])
            for issue in derivative['issues']:
                st.write(derivative_issue_label(issue['code']))
                st.code(issue['path'] + '\n' + issue['excerpt'], language=None)
            for finding in derivative['instruction_findings']:
                st.write('制作指示内の文脈確認（禁止事項や注意書きも含みます）')
                st.code('\n'.join(finding['paths']) + '\n' + finding['excerpt'], language=None)
    if report['retained_sources_truncated'] or report['omitted_sources']:
        st.info('取得資料に省略があります。一致箇所がなくても、公式情報が存在しないとは断定できません。')
    if not report['sources']: st.info('再照合できる保存資料がありません。')
    for source in report['sources']:
        st.write({'資料ID': source['source_id'], '資料の状態': source['status']})
        st.code(str(source['url']), language=None)
    labels = {'source_missing': '使用できる保存資料なし', 'no_matching_excerpt': '取得範囲に一致箇所なし',
              'compare_scope_and_conditions': '候補あり・条件を要確認',
              'source_terms_variation_review_required': '資料の金額差あり・適用条件を要確認'}
    for index, task in enumerate(report['tasks'], 1):
        with st.expander(f"確認項目 {index}：{labels.get(task['status'], '要確認')}"):
            st.write('記事の記述')
            st.code(task['article_excerpt'], language=None)
            for candidate in task['source_candidates']:
                st.write({'資料ID': candidate['source_id'], '取得日時': candidate['fetched_at'],
                          '一部省略': candidate['truncated'], '表記の正規化': candidate['excerpt_normalized']})
                st.code(candidate['url'], language=None)
                st.code(candidate['excerpt'], language=None)
    if not report['tasks']: st.info('この検査の対象語を含む記述はありません。本文全体の確認済みを意味しません。')
    st.download_button('根拠の再照合結果を保存', json.dumps(report, ensure_ascii=False, indent=2),
                       file_name='source_recheck.json', mime='application/json', key='source_recheck_download')


def render_source_review(st):
    with st.expander('🔎 保存した公式資料と本文を照合', expanded=False):
        st.caption('記事JSONとMarkdownを選ぶと、保存資料だけで再照合できます。資料の取得日は更新しません。本文を修正したら再度照合してください。')
        details = st.file_uploader('資料付きの記事JSON（article.json）', type=['json'], key='source_review_details')
        article = st.file_uploader('照合する本文（article.md）', type=['md'], key='source_review_article')
        creative = st.file_uploader('SNS・画像動画の制作データ（任意・all_prompts.json）', type=['json'], key='source_review_creative')
        if details is None or article is None: return
        details_raw, article_raw = details.getvalue(), article.getvalue()
        try:
            if len(details_raw) > MAX_BYTES: raise ValueError('記事JSONは5MB以下で指定してください')
            if len(article_raw) > 1_000_000: raise ValueError('本文は1MB以下で指定してください')
            initial = article_raw.decode('utf-8')
            identity = hashlib.sha256(details_raw + b'\0' + article_raw).hexdigest()
            edited = st.text_area('照合する本文を修正', value=initial, height=300, key='source_edit_' + identity)
            edited_raw = edited.encode('utf-8')
            st.download_button('照合用の修正本文を保存', edited, file_name='reviewed_article.md',
                               mime='text/markdown', key='source_review_article_download')
            creative_raw = creative.getvalue() if creative is not None else None
            if creative_raw is not None and len(creative_raw) > MAX_BYTES:
                raise ValueError('SNS制作データは5MB以下で指定してください')
            fingerprint = hashlib.sha256(details_raw + b'\0' + edited_raw + b'\0' + (creative_raw or b'')).hexdigest()
            if st.button('保存資料で照合する', key='source_review_run'):
                st.session_state['source_review_result'] = (fingerprint, build_source_review(details_raw, edited_raw, bundle_raw=creative_raw))
            saved = st.session_state.get('source_review_result')
            if saved and saved[0] == fingerprint:
                render_source_result(st, saved[1])
            else:
                st.info('現在の本文の照合結果はまだありません。「保存資料で照合する」を押してください。')
        except (ValueError, UnicodeError):
            st.error('ファイルの形式・容量、保存資料の有無、商品名と取得元、ハッシュを確認してください。')


def derivative_issue_label(code):
    labels = {'derivative_title_mismatch': '本文とSNSの題名が異なります',
              'derivative_body_binding_required': '現在の本文とSNSの版を対応させてください',
              'social_post_missing': '投稿文がありません',
              'social_post_disclosure': '投稿冒頭の広告表記を確認してください',
              'destination_setup_review': 'プロフィール等の案内先の設定を確認してください',
              'derivative_medical_expression_review': '医療表現の根拠と文脈を確認してください',
              'derivative_unverified_status': '確認済み等の表現を見直してください',
              'derivative_unexpected_script': '日本語への別言語の混入か、必要な引用かを確認してください',
              'creative_instruction_language_review': '制作指示の言語の混入を確認してください',
              'creative_instruction_medical_expression_review': '制作指示の医療表現と根拠を確認してください',
              'unregistered_destination': '登録された案内先と異なるURLがあります',
              'article_cta_uses_advertiser_url': '記事への案内と広告主へのリンクが混在しています',
              'derivative_claim_context_review': '本文と異なる条件・効果等の表現を確認してください',
              'prompt_copy_mismatch': '画像内の指定文言と制作指示が一致しません'}
    return labels.get(code, '画像・動画の構成や広告表記を確認してください')
