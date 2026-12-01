<?php
/**
 * Plugin Name: PONTE Affiliate Review Gate
 * Description: Human-only approval and idempotent held drafts for automated affiliate posts.
 * Version: 0.4.4
 * Requires PHP: 7.4
 */
if (!defined('ABSPATH')) { exit; }

function ponte_review_is_automation() {
    return defined('REST_REQUEST') && REST_REQUEST;
}
// Approval binds the exact title/body/excerpt, not a mutable status alone.
function ponte_review_content_hash($post) {
    return hash('sha256', wp_json_encode([
        (string) $post->post_title, (string) $post->post_content,
        (string) ($post->post_excerpt ?? ''),
    ], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES));
}
function ponte_review_is_managed($post_id) {
    return get_post_meta($post_id, '_ponte_affiliate_review', true) !== ''
        || get_post_meta($post_id, '_ponte_affiliate_idempotency_key', true) !== '';
}
function ponte_review_matches_approval($post_id, $post) {
    $hash = get_post_meta($post_id, '_ponte_affiliate_approved_hash', true);
    return $post && get_post_meta($post_id, '_ponte_affiliate_review', true) === 'approved'
        && is_string($hash) && preg_match('/^[a-f0-9]{64}$/', $hash)
        && hash_equals($hash, ponte_review_content_hash($post));
}
function ponte_review_is_approved($post_id) {
    return ponte_review_matches_approval($post_id, get_post($post_id));
}
function ponte_review_is_blocked($post_id) {
    return ponte_review_is_managed($post_id) && !ponte_review_is_approved($post_id);
}
function ponte_review_invalidate_approval($post_id) {
    // Keep the previous approver/time as an audit trace; only the active hash is removed.
    delete_post_meta($post_id, '_ponte_affiliate_approved_hash');
    update_post_meta($post_id, '_ponte_affiliate_review', 'needs_review');
}
add_action('init', function () {
    foreach (['_ponte_affiliate_review', '_ponte_affiliate_review_reason'] as $key) {
        register_post_meta('post', $key, [
            'type' => 'string', 'single' => true, 'default' => '',
            'show_in_rest' => ['schema' => ['type' => 'string']],
            'sanitize_callback' => $key === '_ponte_affiliate_review_reason' ? 'sanitize_textarea_field' : 'sanitize_text_field',
            // Only site administrators can edit review metadata through ordinary REST API.
            // The dedicated draft endpoint below sets needs_review server-side.
            'auth_callback' => function () { return current_user_can('manage_options'); },
        ]);
    }
});

// Approval cannot be supplied in any REST request, even by administrators.
add_filter('rest_pre_insert_post', function ($prepared, $request) {
    if (is_wp_error($prepared)) { return $prepared; }
    $meta = $request->get_param('meta');
    if (is_array($meta) && array_intersect(array_keys($meta), [
        '_ponte_affiliate_review', '_ponte_affiliate_approved_hash',
        '_ponte_affiliate_approved_by', '_ponte_affiliate_approved_at',
        '_ponte_affiliate_idempotency_key',
    ])) {
        return new WP_Error('ponte_review_meta_readonly', 'PONTE: RESTから審査状態は変更できません。', ['status' => 403]);
    }
    $id = absint($request->get_param('id'));
    if ($id && ponte_review_is_managed($id)
        && in_array($prepared->post_status ?? '', ['publish', 'future', 'private'], true)
        && (!current_user_can('manage_options') || ponte_review_is_blocked($id))) {
        return new WP_Error('ponte_review_required', 'PONTE: 要確認記事は公開できません。', ['status' => 403]);
    }
    return $prepared;
}, 10, 2);

// Runs before the database write and before publication hooks. Incoming fields are slashed.
add_filter('wp_insert_post_data', function ($data, $postarr) {
    if (($data['post_type'] ?? '') !== 'post') { return $data; }
    $id = absint($postarr['ID'] ?? 0);
    if (!$id || !ponte_review_is_managed($id)) { return $data; }
    $old = get_post($id);
    if (!$old) { return $data; }
    $candidate = clone $old;
    foreach (['post_title', 'post_content', 'post_excerpt'] as $field) {
        if (array_key_exists($field, $data)) { $candidate->$field = wp_unslash($data[$field]); }
    }
    $approved = ponte_review_matches_approval($id, $candidate);
    if (!$approved) { ponte_review_invalidate_approval($id); }
    $automation = ponte_review_is_automation() && !current_user_can('manage_options');
    if ((!$approved || $automation) && in_array($data['post_status'] ?? '', ['publish', 'future', 'private'], true)) {
        $data['post_status'] = 'draft';
    }
    return $data;
}, PHP_INT_MAX, 2);

add_action('add_meta_boxes_post', function () {
    add_meta_box('ponte_affiliate_review_box', 'PONTE アフィリエイト確認', function ($post) {
        $status = ponte_review_is_blocked($post->ID) ? 'needs_review' : (ponte_review_is_approved($post->ID) ? 'approved' : '');
        $reason = get_post_meta($post->ID, '_ponte_affiliate_review_reason', true);
        echo '<p><strong>状態：</strong>' . esc_html($status === 'needs_review' ? '要確認・公開制限' : ($status === 'approved' ? '承認済み' : '未設定')) . '</p>';
        foreach (['category'=>'推奨カテゴリー','keyword'=>'SEOキーワード','description'=>'SEO説明文','category_note'=>'カテゴリー確認'] as $field=>$label) {
            $value = get_post_meta($post->ID, '_ponte_seo_' . $field, true);
            if ($value) { echo '<p><strong>' . esc_html($label) . '：</strong>' . esc_html($value) . '</p>'; }
        }
        if ($reason) { echo '<p><strong>確認事項：</strong><br>' . nl2br(esc_html($reason)) . '</p>'; }
        if ($status === 'needs_review' && current_user_can('manage_options')) {
            echo '<p><a class="button" href="' . esc_url(ponte_review_admin_url($post->ID)) . '">専用確認画面を開く</a></p>';
        }
    }, 'post', 'normal', 'high');
});

add_filter('manage_post_posts_columns', function ($columns) { $columns['ponte_review'] = 'PONTE確認'; return $columns; });
add_action('manage_post_posts_custom_column', function ($column, $post_id) {
    if ($column !== 'ponte_review') { return; }
    echo esc_html(ponte_review_is_blocked($post_id) ? '要確認・公開制限' : (ponte_review_is_approved($post_id) ? '承認済み' : '—'));
    if (ponte_review_is_blocked($post_id) && current_user_can('manage_options')) { echo '<br><a href="' . esc_url(ponte_review_admin_url($post_id)) . '">確認・承認画面</a>'; }
}, 10, 2);

add_action('rest_api_init', function () {
    register_rest_route('ponte/v1', '/review-gate', [
        'methods' => 'GET',
        'callback' => function () { return rest_ensure_response(['active' => true, 'version' => '0.4.4', 'review_meta' => '_ponte_affiliate_review', 'idempotent_drafts' => true, 'human_only_approval' => true, 'editorial_metadata' => true, 'content_bound_approval' => true]); },
        'permission_callback' => function () { return current_user_can('edit_posts') && !current_user_can('manage_options'); },
    ]);
    register_rest_route('ponte/v1', '/held-drafts', [
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('edit_posts') && !current_user_can('manage_options'); },
        'callback' => 'ponte_review_create_held_draft',
    ]);
});

function ponte_review_category_map() {
    return ['健康・サプリメント'=>'affiliate-health','美容・スキンケア'=>'affiliate-beauty','食品・宅配食'=>'affiliate-food','スポーツ・フィットネス'=>'affiliate-fitness','暮らし・生活用品'=>'affiliate-living','ファッション'=>'affiliate-fashion','ペット用品'=>'affiliate-pets','エンタメ'=>'affiliate-entertainment','その他のサービス'=>'affiliate-services'];
}
function ponte_review_parent() {
    $term = get_term_by('slug', 'ponte-recommendations', 'category');
    return $term && $term->name === 'おすすめ商品・サービス' && (int)$term->parent === 0 ? $term : false;
}
function ponte_review_category($name) {
    $map = ponte_review_category_map();
    $parent = ponte_review_parent();
    if (!$parent || !isset($map[$name])) return false;
    $term = get_term_by('slug', $map[$name], 'category');
    return $term && $term->name === $name && (int)$term->parent === (int)$parent->term_id ? $term : false;
}
add_action('admin_menu', function () {
    add_management_page('PONTEカテゴリー設定','PONTEカテゴリー設定','manage_options','ponte-category-setup',function () {
        if (!current_user_can('manage_options')) return;
        echo '<div class="wrap"><h1>PONTEカテゴリー設定</h1><p>既存カテゴリー・投稿を変更せず、専用カテゴリーを追加します。</p>';
        foreach (ponte_review_category_map() as $name=>$slug) echo '<p>'.esc_html($name).'：'.(ponte_review_category($name)?'登録済み':'未登録').'</p>';
        echo '<form method="post" action="'.esc_url(admin_url('admin-post.php')).'"><input type="hidden" name="action" value="ponte_setup_categories">';
        wp_nonce_field('ponte_setup_categories'); submit_button('専用カテゴリーを登録'); echo '</form></div>';
    });
});
add_action('admin_post_ponte_setup_categories', function () {
    if (!current_user_can('manage_options')) wp_die('権限がありません');
    check_admin_referer('ponte_setup_categories');
    $parent = ponte_review_parent();
    if (!$parent) {
        if (get_term_by('slug','ponte-recommendations','category')) wp_die('親カテゴリーのスラッグが競合しています。');
        $result = wp_insert_term('おすすめ商品・サービス','category',['slug'=>'ponte-recommendations']);
        if (is_wp_error($result) || !ponte_review_parent()) wp_die('親カテゴリーの登録を確認してください。');
        $parent = ponte_review_parent();
    }
    foreach (ponte_review_category_map() as $name=>$slug) {
        if (ponte_review_category($name)) continue;
        if (get_term_by('slug',$slug,'category')) wp_die('カテゴリーのスラッグが競合：'.esc_html($name));
        $result = wp_insert_term($name,'category',['slug'=>$slug,'parent'=>(int)$parent->term_id]);
        if (is_wp_error($result) || !ponte_review_category($name)) wp_die('カテゴリーの登録を確認：'.esc_html($name));
    }
    wp_safe_redirect(admin_url('tools.php?page=ponte-category-setup')); exit;
});

function ponte_review_reuse_held_draft($post_id, $key) {
    $post = get_post($post_id);
    if (!$post || $post->post_type !== 'post' || (int) $post->post_author !== get_current_user_id()
        || $post->post_status !== 'draft'
        || get_post_meta($post_id, '_ponte_affiliate_review', true) !== 'needs_review'
        || get_post_meta($post_id, '_ponte_affiliate_idempotency_key', true) !== $key) {
        return new WP_Error('ponte_existing_draft_unverified', '既存投稿の投稿者・キー・下書き状態を管理者が確認してください。', ['status' => 409]);
    }
    return rest_ensure_response(['id' => $post_id, 'status' => 'draft', 'review' => 'needs_review', 'reused' => true]);
}

function ponte_review_create_held_draft($request) {
    $key = $request->get_param('idempotency_key');
    $title = $request->get_param('title');
    $content = $request->get_param('content');
    $reason = $request->get_param('review_reason');
    if (!is_string($key) || !preg_match('/^[a-f0-9]{64}$/', $key) || !is_string($title) || trim($title) === '' || !is_string($content) || trim($content) === '') {
        return new WP_Error('ponte_invalid_draft', '投稿キー・タイトル・本文が不正です。', ['status' => 400]);
    }
    $option_key = 'ponte_affiliate_post_' . $key;
    $existing = absint(get_option($option_key, 0));
    if ($existing && get_post($existing)) { return ponte_review_reuse_held_draft($existing, $key); }
    $duplicate = get_posts(['post_type'=>'post','post_status'=>'any','title'=>sanitize_text_field($title),'author'=>get_current_user_id(),'numberposts'=>1,'fields'=>'ids','suppress_filters'=>true]);
    if ($duplicate) { return new WP_Error('ponte_duplicate_title', '同じタイトルの既存記事があります。投稿ID: ' . absint($duplicate[0]), ['status'=>409]); }
    // add_option is an atomic unique-key claim; retries never create a second post.
    if (!add_option($option_key, 'pending', '', false)) {
        $existing = absint(get_option($option_key, 0));
        if ($existing && get_post($existing)) { return ponte_review_reuse_held_draft($existing, $key); }
        return new WP_Error('ponte_pending_draft', '投稿作成中または要復旧です。管理者が確認してください。', ['status' => 409]);
    }
    $metadata = $request->get_param('editorial_metadata');
    $metadata = is_array($metadata) ? $metadata : [];
    $category = sanitize_text_field($metadata['category'] ?? '');
    $term = ponte_review_category($category);
    $post_id = wp_insert_post(wp_slash([
        'post_type' => 'post', 'post_status' => 'draft',
        'post_title' => sanitize_text_field($title),
        'post_content' => wp_kses_post($content),
        'post_author' => get_current_user_id(),
    ]), true);
    if (is_wp_error($post_id) || !$post_id) {
        // Keep the pending key to fail closed and prevent ambiguous retries.
        return new WP_Error('ponte_insert_failed', '下書き作成に失敗。管理者が投稿キーを確認してください。', ['status' => 500]);
    }
    // A failed meta write must never be reported as a successful reviewed draft.
    $reason_text = sanitize_textarea_field(wp_html_excerpt((string) $reason, 3000, ''));
    $saved_review = update_post_meta($post_id, '_ponte_affiliate_review', 'needs_review');
    $saved_reason = update_post_meta($post_id, '_ponte_affiliate_review_reason', $reason_text);
    $saved_key = update_post_meta($post_id, '_ponte_affiliate_idempotency_key', $key);
    $verified = $saved_review !== false && $saved_reason !== false && $saved_key !== false
        && get_post_meta($post_id, '_ponte_affiliate_review', true) === 'needs_review'
        && get_post_meta($post_id, '_ponte_affiliate_review_reason', true) === $reason_text
        && get_post_meta($post_id, '_ponte_affiliate_idempotency_key', true) === $key;
    if (!$verified) {
        // Keep the atomic option claim at pending: no retry may create a duplicate.
        // Attempt to quarantine the draft; if that fails, the pending claim still blocks retries.
        wp_update_post(['ID' => $post_id, 'post_status' => 'draft']);
        return new WP_Error('ponte_review_meta_failed', '審査情報の保存検証に失敗しました。管理者による復旧が必要です。投稿ID: ' . $post_id, ['status' => 500]);
    }
    if ($metadata) {
        foreach (['category', 'keyword', 'description'] as $field) {
            $value = sanitize_text_field($metadata[$field] ?? '');
            update_post_meta($post_id, '_ponte_seo_' . $field, $value);
        }
        if ($term && !is_wp_error($term)) {
            $assigned = wp_set_post_categories($post_id, [(int) $term->term_id]);
            if (is_wp_error($assigned) || !in_array((int) $term->term_id, wp_get_post_categories($post_id), true)) {
                update_post_meta($post_id, '_ponte_seo_category_note', 'カテゴリー設定失敗：手動確認');
            }
        } else {
            update_post_meta($post_id, '_ponte_seo_category_note', '一致する既存カテゴリーなし：手動確認');
        }
    }
    ponte_review_apply_seo($post_id, $metadata);
    $issues = [];
    foreach (array_slice(is_array($metadata['review_issues'] ?? null) ? $metadata['review_issues'] : [], 0, 100) as $issue) {
        if (!is_array($issue)) continue;
        $issues[] = ['code'=>sanitize_key($issue['code'] ?? ''), 'message'=>sanitize_textarea_field($issue['message'] ?? '')];
    }
    if ($issues) update_post_meta($post_id, '_ponte_review_issues', $issues);
    // Do not report success until the idempotency claim points to the verified draft.
    if (!update_option($option_key, $post_id, false) || absint(get_option($option_key, 0)) !== $post_id) {
        return new WP_Error('ponte_claim_finalize_failed', '投稿キー確定に失敗しました。管理者による復旧が必要です。投稿ID: ' . $post_id, ['status' => 500]);
    }
    return rest_ensure_response(['id' => $post_id, 'status' => 'draft', 'review' => 'needs_review', 'reused' => false]);
}


function ponte_review_admin_url($id) {
    return add_query_arg(['page'=>'ponte-review','post_id'=>absint($id)], admin_url('edit.php'));
}
function ponte_review_apply_seo($id, $metadata) {
    $map = ['seo_title'=>'the_page_seo_title','description'=>'the_page_meta_description','meta_keywords'=>'the_page_meta_keywords'];
    foreach ($map as $field=>$key) {
        $value = sanitize_text_field($metadata[$field] ?? '');
        if ($value !== '') { update_post_meta($id, $key, $value); update_post_meta($id, '_ponte_seo_'.$field, $value); if (get_post_meta($id,$key,true) !== $value) update_post_meta($id,'_ponte_seo_'.$field.'_note','保存確認失敗'); }
    }
    $tags = $metadata['tags'] ?? [];
    if (is_array($tags)) {
        $tags = array_values(array_filter(array_map('sanitize_text_field', array_slice(array_filter($tags,'is_string'),0,8))));
        if ($tags) { $result = wp_set_post_tags($id, $tags, false); if (is_wp_error($result)) { update_post_meta($id,'_ponte_seo_tag_note','タグ設定失敗：手動確認'); } }
    }
}
function ponte_review_checks() {
    return ['facts'=>'口コミ・出典・掲載条件','prices'=>'価格・送料・サービス条件','links'=>'広告表記・アフィリエイトリンク','seo'=>'SEO情報・カテゴリー・タグ','body'=>'本文全体と重複記事'];
}
add_action('admin_menu', function () {
    add_submenu_page('edit.php','PONTE確認','PONTE確認','manage_options','ponte-review','ponte_review_screen');
});
function ponte_review_screen() {
    if (!current_user_can('manage_options')) { wp_die('権限がありません'); }
    $id = absint($_GET['post_id'] ?? 0);
    echo '<div class="wrap"><h1>PONTE 記事確認・承認</h1>';
    if (!$id) {
        $posts = get_posts(['post_type'=>'post','post_status'=>'draft','numberposts'=>100,'meta_key'=>'_ponte_affiliate_review','meta_value'=>'needs_review']);
        foreach ($posts as $post) { echo '<p><a href="'.esc_url(ponte_review_admin_url($post->ID)).'">'.esc_html($post->post_title).'</a> (#'.absint($post->ID).')</p>'; }
        echo '</div>'; return;
    }
    $post = get_post($id);
    if (!$post || $post->post_type !== 'post' || !current_user_can('edit_post',$id)) { wp_die('記事を確認できません'); }
    echo '<h2>'.esc_html($post->post_title).'</h2><p>状態：'.esc_html(ponte_review_is_blocked($id)?'要確認・公開制限':(ponte_review_is_approved($id)?'承認済み':'未設定')).'</p>';
    echo '<p><a class="button" href="'.esc_url(get_edit_post_link($id,'raw')).'">記事編集へ</a></p>';
    echo '<h3>品質チェックの指摘</h3>';
    $issues = get_post_meta($id,'_ponte_review_issues',true);
    if (is_array($issues) && $issues) {
        $groups = [];
        foreach ($issues as $issue) {
            $code = $issue['code'] ?? '';
            $group = preg_match('/review_source|review_title|testimonial/', $code) ? '口コミ・出典' : (preg_match('/price|numeric|context|commercial/', $code) ? '価格・サービス条件' : 'その他の確認事項');
            $groups[$group][] = $issue['message'] ?? '';
        }
        foreach ($groups as $label=>$messages) {
            echo '<h4>'.esc_html($label).'</h4><ul style="list-style:disc;padding-left:1.5em;overflow-wrap:anywhere">';
            foreach ($messages as $message) echo '<li style="margin-bottom:10px">'.esc_html($message).'</li>';
            echo '</ul>';
        }
        echo '<details><summary>編集者メモ・従来の指摘全文</summary>';
    }
    $reason = get_post_meta($id,'_ponte_affiliate_review_reason',true);
    echo '<p style="white-space:pre-wrap;overflow-wrap:anywhere">'.esc_html($reason).'</p>';
    if (is_array($issues) && $issues) echo '</details>';
    foreach (['category'=>'推奨カテゴリー','keyword'=>'検索キーワード','description'=>'説明文','seo_title'=>'SEOタイトル','meta_keywords'=>'メタキーワード','category_note'=>'カテゴリー確認','tag_note'=>'タグ確認','seo_title_note'=>'SEOタイトル保存確認','description_note'=>'説明文保存確認','meta_keywords_note'=>'メタキーワード保存確認'] as $field=>$label) { $v=get_post_meta($id,'_ponte_seo_'.$field,true); if ($v) echo '<p>'.esc_html($label).'：'.esc_html($v).'</p>'; }
    if (ponte_review_is_blocked($id) && $post->post_status==='draft') {
        echo '<form method="post" action="'.esc_url(admin_url('admin-post.php')).'"><input type="hidden" name="action" value="ponte_review_approve_manual"><input type="hidden" name="post_id" value="'.$id.'">';
        wp_nonce_field('ponte_review_manual_'.$id);
        echo '<input type="hidden" name="snapshot" value="'.esc_attr(ponte_review_snapshot($post)).'">';
        foreach (ponte_review_checks() as $key=>$label) { echo '<p><label><input type="checkbox" required name="checks[]" value="'.esc_attr($key).'"> '.esc_html($label).'</label></p>'; }
        submit_button('確認完了・承認する（公開しない）'); echo '</form>';
    }
    echo '<p>承認だけでは公開されません。公開は記事編集画面から別途行ってください。</p></div>';
}
function ponte_review_snapshot($post) { return hash('sha256', wp_json_encode([ponte_review_content_hash($post), $post->post_modified_gmt])); }
add_action('admin_post_ponte_review_approve_manual', function () {
    $id=absint($_POST['post_id'] ?? 0);
    if (!current_user_can('manage_options') || !current_user_can('edit_post',$id)) wp_die('権限がありません');
    check_admin_referer('ponte_review_manual_'.$id);
    $post=get_post($id);
    $checks=isset($_POST['checks']) && is_array($_POST['checks']) ? array_map('sanitize_key',wp_unslash($_POST['checks'])) : [];
    if (!$post || $post->post_type!=='post' || $post->post_status!=='draft' || !ponte_review_is_blocked($id) || array_diff(array_keys(ponte_review_checks()),$checks) || !hash_equals(ponte_review_snapshot($post),sanitize_text_field(wp_unslash($_POST['snapshot'] ?? '')))) wp_die('確認項目または記事状態が変わりました。再確認してください。');
    if (!ponte_review_approve_snapshot($post)) wp_die('承認情報の保存または本文の確認に失敗しました。再確認してください。');
    wp_safe_redirect(ponte_review_admin_url($id)); exit;
});

// Called only after the manual handler checks capability, nonce, checklist and snapshot.
function ponte_review_approve_snapshot($post) {
    $id = $post->ID;
    $values = [
        '_ponte_affiliate_approved_by' => get_current_user_id(),
        '_ponte_affiliate_approved_at' => current_time('mysql', true),
        '_ponte_affiliate_approved_hash' => ponte_review_content_hash($post),
    ];
    foreach ($values as $key => $value) {
        update_post_meta($id, $key, $value);
        if ((string) get_post_meta($id, $key, true) !== (string) $value) {
            ponte_review_invalidate_approval($id); return false;
        }
    }
    $current = get_post($id);
    if (!$current || $current->post_status !== 'draft'
        || !hash_equals(ponte_review_snapshot($post), ponte_review_snapshot($current))) {
        ponte_review_invalidate_approval($id); return false;
    }
    update_post_meta($id, '_ponte_affiliate_review', 'approved');
    if (!ponte_review_is_approved($id)) { ponte_review_invalidate_approval($id); return false; }
    return true; // Never publishes or changes the post status.
}
