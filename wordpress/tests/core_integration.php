<?php
// Real WordPress core, real DB and REST dispatch. No production URLs or credentials.
require __DIR__ . '/fixture_guard.php';
$root = ponte_fixture_root($argv);
define('REST_REQUEST', true);
require $root . '/wp-load.php';
if (!defined('PONTE_DISPOSABLE_WP_FIXTURE') || !PONTE_DISPOSABLE_WP_FIXTURE
    || DB_NAME !== 'ponte_fixture' || wp_get_environment_type() !== 'local'
    || WP_HOME !== 'http://127.0.0.1:8991') exit(2);
if (!function_exists('ponte_review_create_held_draft')) { fwrite(STDERR, "Review gate not active\n"); exit(3); }
$writer = (int) get_option('ponte_fixture_writer_id');
$admin = (int) get_option('ponte_fixture_admin_id');
$count = 0;
function verify($condition, $message) { if (!$condition) throw new RuntimeException($message); }
function rest_call($method, $path, $params = []) {
    $request = new WP_REST_Request($method, $path);
    if ($method === 'GET') $request->set_query_params($params);
    else $request->set_body_params($params);
    return rest_do_request($request);
}
function test_case($name, $callback) {
    $callback(); $GLOBALS['count']++; echo "PASS $name\n";
}
function create_held($name, $extra = []) {
    wp_set_current_user($GLOBALS['writer']);
    $payload = array_merge(['idempotency_key'=>hash('sha256', $name), 'title'=>$name,
        'content'=>"<p>【PR】価格・口コミは要確認。'引用' C:\\folder</p>",
        'review_reason'=>'未確認の根拠・口コミは公開前に確認', 'status'=>'publish'], $extra);
    $response = rest_call('POST', '/ponte/v1/held-drafts', $payload);
    verify($response->get_status() === 200, 'held draft endpoint: '.wp_json_encode($response->get_data()));
    return [$response->get_data()['id'], $payload];
}
test_case('real contributor capabilities and gate', function () use ($writer) {
    wp_set_current_user($writer);
    $gate = rest_call('GET', '/ponte/v1/review-gate');
    verify($gate->get_status() === 200 && $gate->get_data()['content_bound_approval'] === true, 'gate');
    $user = rest_call('GET','/wp/v2/users/me',['context'=>'edit','_fields'=>'id,roles,capabilities']);
    verify($user->get_status() === 200, 'writer readback');
    $caps = (array) $user->get_data()['capabilities'];
    verify($caps['edit_posts'] === true, 'edit capability');
    verify(empty($caps['publish_posts']), 'no publication capability');
});
test_case('held draft ignores publish request and preserves literal text', function () {
    [$id,$payload] = create_held('literal draft'); $post = get_post($id);
    verify($post->post_status === 'draft', 'must be draft');
    verify((int)$post->post_author === $GLOBALS['writer'], 'writer identity');
    verify($post->post_title === $payload['title'] && $post->post_content === $payload['content'], 'literal saved text');
    verify(ponte_review_is_blocked($id), 'review hold');
    $read = rest_call('GET', '/wp/v2/posts/'.$id, ['context'=>'edit','_fields'=>'id,status,author,title.raw,content.raw']);
    verify($read->get_status() === 200 && $read->get_data()['content']['raw'] === $payload['content'], 'REST raw text');
});
test_case('same-key REST retry returns one identical draft', function () {
    [$id,$payload] = create_held('same key');
    $again = rest_call('POST','/ponte/v1/held-drafts',$payload);
    verify($again->get_status() === 200 && $again->get_data()['id'] === $id && $again->get_data()['reused'] === true, 'idempotent reuse');
});
test_case('pending key stops insertion', function () {
    wp_set_current_user($GLOBALS['writer']); $key = hash('sha256','pending');
    add_option('ponte_affiliate_post_'.$key,'pending','',false);
    $response = rest_call('POST','/ponte/v1/held-drafts',['title'=>'pending','content'=>'本文','idempotency_key'=>$key]);
    verify($response->get_status() === 409, 'pending retry');
});
foreach (['post_title','post_content','post_excerpt'] as $field) {
    foreach (['draft','publish','future','private'] as $status) {
        test_case("approved $field edit with $status returns to review", function () use ($field,$status,$admin) {
            [$id,$payload] = create_held($field.' '.$status);
            wp_set_current_user($admin); verify(ponte_review_approve_snapshot(get_post($id)), 'manual approval storage');
            $changes = ['ID'=>$id,$field=>"変更した本文 'と' C:\\new", 'post_status'=>$status];
            if ($status === 'future') { $changes['post_date'] = '2030-01-01 08:00:00'; $changes['post_date_gmt'] = '2029-12-31 23:00:00'; }
            $result = wp_update_post(wp_slash($changes), true);
            verify(!is_wp_error($result) && get_post_status($id) === 'draft', 'edited post must remain draft');
            verify(ponte_review_is_blocked($id) && get_post_meta($id,'_ponte_affiliate_review',true) === 'needs_review', 'reset approval');
            verify(get_post_meta($id,'_ponte_affiliate_approved_hash',true) === '', 'invalidate hash');
            verify(ponte_review_approve_snapshot(get_post($id)) && ponte_review_is_approved($id), 'reapproval of final saved text');
            verify(get_post_status($id) === 'draft', 'approval never publishes');
        });
    }
}
test_case('REST edit and publish cannot retain old approval', function () use ($admin) {
    [$id] = create_held('REST changed final content'); wp_set_current_user($admin);
    verify(ponte_review_approve_snapshot(get_post($id)), 'approval');
    $response = rest_call('POST','/wp/v2/posts/'.$id,['content'=>'<p>変更した本文です。</p>','status'=>'publish']);
    verify($response->get_status() === 200, 'REST update');
    verify(get_post_status($id) === 'draft' && ponte_review_is_blocked($id), 'REST update must remain held');
});
test_case('approval remains valid for unchanged human status change', function () use ($admin) {
    [$id] = create_held('same body human action'); wp_set_current_user($admin);
    verify(ponte_review_approve_snapshot(get_post($id)), 'approval');
    wp_update_post(['ID'=>$id,'post_status'=>'pending']);
    verify(ponte_review_is_approved($id) && get_post_status($id) === 'pending', 'status-only update');
});
test_case('old approval missing fingerprint blocks publish', function () use ($admin) {
    [$id] = create_held('legacy approval'); wp_set_current_user($admin);
    update_post_meta($id,'_ponte_affiliate_review','approved');
    wp_update_post(['ID'=>$id,'post_status'=>'publish']);
    verify(get_post_status($id) === 'draft' && ponte_review_is_blocked($id), 'legacy gate');
});
test_case('REST cannot inject approval metadata even as administrator', function () use ($admin) {
    [$id] = create_held('REST metadata'); wp_set_current_user($admin);
    $response = rest_call('POST','/wp/v2/posts/'.$id,['meta'=>['_ponte_affiliate_review'=>'approved']]);
    verify($response->get_status() === 403 && ponte_review_is_blocked($id), 'REST review write rejection');
});
test_case('sanitized unsafe HTML is observable by raw readback', function () {
    [$id,$payload] = create_held('unsafe HTML',['content'=>'<p>本文</p><script>alert(1)</script>']);
    verify(get_post($id)->post_content !== $payload['content'], 'server must remove unsafe HTML');
    verify(ponte_review_is_blocked($id), 'sanitization never grants approval');
});
test_case('other writer cannot reuse an existing draft key', function () {
    [$id,$payload] = create_held('writer identity replay');
    $other = wp_insert_user(['user_login'=>'other_writer','user_pass'=>bin2hex(random_bytes(20)),'role'=>'contributor']);
    verify(!is_wp_error($other),'other contributor'); wp_set_current_user($other);
    verify(rest_call('POST','/ponte/v1/held-drafts',$payload)->get_status() === 409, 'author mismatch');
});
test_case('missing approval-meta write returns error and prevents repeat insert', function () {
    wp_set_current_user($GLOBALS['writer']);
    $failure = function ($value,$id,$key) { return $key === '_ponte_affiliate_review' ? false : $value; };
    add_filter('update_post_metadata',$failure,10,3);
    $payload = ['title'=>'failed metadata','content'=>'本文','idempotency_key'=>hash('sha256','failed metadata')];
    $first = rest_call('POST','/ponte/v1/held-drafts',$payload);
    remove_filter('update_post_metadata',$failure,10);
    verify($first->get_status() === 500, 'metadata failure must not report success');
    verify(rest_call('POST','/ponte/v1/held-drafts',$payload)->get_status() === 409, 'pending after metadata failure');
});
echo "$count real WordPress core scenarios passed; disposable database only\n";
