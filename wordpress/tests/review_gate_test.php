<?php
// Offline contract harness. Executes the real plugin against in-memory WP doubles.
// This is not a WordPress installation or a database/concurrency test.
define('ABSPATH', __DIR__);
define('REST_REQUEST', true);
$hooks = [];
function add_filter($name, $callback, $priority = 10, $args = 1) {
    $GLOBALS['hooks'][$name][$priority][] = [$callback, $args];
}
function add_action($name, $callback, $priority = 10, $args = 1) { add_filter($name, $callback, $priority, $args); }
function apply_filters($name, $value, ...$args) {
    $rows = $GLOBALS['hooks'][$name] ?? []; ksort($rows);
    foreach ($rows as $group) foreach ($group as $row) $value = $row[0](...array_slice([$value, ...$args], 0, $row[1]));
    return $value;
}
function do_action($name) {
    foreach ($GLOBALS['hooks'][$name] ?? [] as $rows) foreach ($rows as $row) $row[0]();
}
function get_post($id) { return isset($GLOBALS['posts'][$id]) ? clone $GLOBALS['posts'][$id] : null; }
function get_post_meta($id, $key, $single = true) { return $GLOBALS['meta'][$id][$key] ?? ''; }
function update_post_meta($id, $key, $value) {
    if ($key === $GLOBALS['fail_meta']) return false;
    $GLOBALS['meta'][$id][$key] = $value; return 1;
}
function delete_post_meta($id, $key) {
    if ($key === $GLOBALS['fail_meta']) return false;
    unset($GLOBALS['meta'][$id][$key]); return true;
}
function wp_json_encode($value, $flags = 0) { return json_encode($value, $flags); }
function wp_unslash($value) { return is_array($value) ? array_map('wp_unslash', $value) : (is_string($value) ? stripslashes($value) : $value); }
function wp_slash($value) { return is_array($value) ? array_map('wp_slash', $value) : (is_string($value) ? addslashes($value) : $value); }
function absint($value) { return abs((int) $value); }
function current_user_can($cap, ...$args) { return $cap === 'edit_posts' ? true : $GLOBALS['admin']; }
function get_current_user_id() { return 7; }
function current_time($format, $gmt = false) { return '2026-12-01 01:00:00'; }
function sanitize_key($value) { return (string) $value; }
function sanitize_text_field($value) { return trim((string) $value); }
function sanitize_textarea_field($value) { return trim((string) $value); }
function wp_html_excerpt($text, $count, $more = '') { return substr($text, 0, $count); }
function wp_kses_post($value) { return $value; } // Sanitization itself requires real WordPress.
function get_term_by(...$args) { return false; }
function get_option($key, $default = false) { return $GLOBALS['options'][$key] ?? $default; }
function add_option($key, $value, ...$args) {
    if (array_key_exists($key, $GLOBALS['options'])) return false;
    $GLOBALS['options'][$key] = $value; return true;
}
function update_option($key, $value, ...$args) {
    if ($GLOBALS['fail_claim']) return false;
    $GLOBALS['options'][$key] = $value; return true;
}
function get_posts($args) { return []; } // Title searches are not part of this harness.
function get_post_status($id) { $post = get_post($id); return $post ? $post->post_status : false; }
function wp_insert_post($args, $error = false) {
    $GLOBALS['inserts']++;
    $id = 100;
    $args = wp_unslash(apply_filters('wp_insert_post_data', $args, []));
    $GLOBALS['posts'][$id] = (object) array_merge($args, ['ID'=>$id, 'post_excerpt'=>'', 'post_modified_gmt'=>'2026-12-01 00:00:00']);
    return $id;
}
function wp_update_post($args) {
    $id = $args['ID'];
    foreach ($args as $key=>$value) $GLOBALS['posts'][$id]->$key = $value;
    return $id;
}
class WP_Error {
    public $code;
    function __construct($code, $message = '', $data = []) { $this->code = $code; }
}
function is_wp_error($value) { return $value instanceof WP_Error; }
class WPDie extends Exception {}
function wp_die($value) { throw new WPDie($value); }
function check_admin_referer($key) { if (!$GLOBALS['nonce']) wp_die('bad nonce'); }
function register_rest_route($namespace, $route, $definition) { $GLOBALS['routes'][$route] = $definition; }
function rest_ensure_response($value) { return $value; }
class Request {
    private $data;
    function __construct($data) { $this->data = $data; }
    function get_param($key) { return $this->data[$key] ?? null; }
}
require __DIR__ . '/../ponte-affiliate-review/ponte-affiliate-review.php';

function reset_fixture() {
    $GLOBALS['posts'] = [42 => (object) ['ID'=>42, 'post_type'=>'post', 'post_status'=>'draft',
        'post_title'=>"読者の悩みと商品's", 'post_content'=>"<p>価格と条件を確認。C:\\path</p>",
        'post_excerpt'=>'要約', 'post_author'=>7, 'post_modified_gmt'=>'2026-12-01 00:00:00']];
    $GLOBALS['meta'] = [42 => ['_ponte_affiliate_review'=>'needs_review', '_ponte_affiliate_idempotency_key'=>str_repeat('a',64)]];
    $GLOBALS['fail_meta'] = null; $GLOBALS['admin'] = true; $GLOBALS['nonce'] = true;
    $GLOBALS['options'] = []; $GLOBALS['inserts'] = 0; $GLOBALS['fail_claim'] = false;
    $_POST = [];
}
function check($condition, $message = 'assertion failed') { if (!$condition) throw new Exception($message); }
function approve() { check(ponte_review_approve_snapshot(get_post(42))); }
function filtered($status, $changes = []) {
    $row = array_merge((array) get_post(42), $changes, ['post_status'=>$status]);
    return apply_filters('wp_insert_post_data', wp_slash($row), ['ID'=>42]);
}
function attempt_manual($changes = []) {
    $_POST = array_merge(['post_id'=>42, 'checks'=>array_keys(ponte_review_checks()),
        'snapshot'=>ponte_review_snapshot(get_post(42))], $changes);
    $callback = $GLOBALS['hooks']['admin_post_ponte_review_approve_manual'][10][0][0];
    try { $callback(); } catch (WPDie $error) { return; }
    throw new Exception('manual approval was unexpectedly accepted');
}
$count = 0;
function scenario($name, $callback) {
    reset_fixture(); $callback(); $GLOBALS['count']++; echo "PASS $name\n";
}
scenario('approval binds content and never publishes', function () {
    approve(); check(ponte_review_is_approved(42)); check(!ponte_review_is_blocked(42));
    check(get_post(42)->post_status === 'draft');
});
foreach (['post_title','post_content','post_excerpt'] as $field) {
    foreach (['draft','publish','future','private'] as $status) {
        scenario("edited $field to $status requires new review", function () use ($field, $status) {
            approve(); $result = filtered($status, [$field=>'変更された内容']);
            check($result['post_status'] === 'draft');
            check(get_post_meta(42, '_ponte_affiliate_review') === 'needs_review');
            check(get_post_meta(42, '_ponte_affiliate_approved_hash') === '');
            check(get_post_meta(42, '_ponte_affiliate_approved_by') === 7);
        });
    }
}
foreach (['publish','future','private'] as $status) {
    scenario("unreviewed $status blocked", function () use ($status) { check(filtered($status)['post_status'] === 'draft'); });
    scenario("unchanged approved human $status allowed", function () use ($status) {
        approve(); check(filtered($status)['post_status'] === $status); check(ponte_review_is_approved(42));
    });
    scenario("unchanged approved automation $status blocked", function () use ($status) {
        approve(); $GLOBALS['admin'] = false; check(filtered($status)['post_status'] === 'draft');
    });
}
scenario('status-only save preserves approval with escaped content', function () {
    approve(); $result = filtered('pending'); check($result['post_status'] === 'pending'); check(ponte_review_is_approved(42));
});
scenario('edited and saved draft can be approved again', function () {
    approve(); $row = filtered('draft', ['post_content'=>'修正した最終本文']);
    $GLOBALS['posts'][42] = (object) wp_unslash($row);
    check(ponte_review_is_blocked(42)); approve();
    check(ponte_review_is_approved(42)); check(filtered('publish')['post_status'] === 'publish');
});
scenario('old approval without hash fails closed', function () {
    $GLOBALS['meta'][42]['_ponte_affiliate_review'] = 'approved';
    check(ponte_review_is_blocked(42)); check(filtered('publish')['post_status'] === 'draft');
});
scenario('content changed outside normal save invalidates hash', function () {
    approve(); $GLOBALS['posts'][42]->post_content = '別の本文'; check(ponte_review_is_blocked(42));
});
scenario('missing review state with existing idempotency marker blocks', function () {
    unset($GLOBALS['meta'][42]['_ponte_affiliate_review']); check(filtered('publish')['post_status'] === 'draft');
});
scenario('unmanaged existing article is not restricted', function () {
    $GLOBALS['meta'][42] = []; check(filtered('publish')['post_status'] === 'publish');
});
scenario('new ordinary post is not restricted', function () {
    $data = ['post_type'=>'post','post_status'=>'publish'];
    check(apply_filters('wp_insert_post_data', $data, []) === $data);
});
scenario('other post type and revision are not changed', function () {
    foreach (['page','revision'] as $type) {
        $data = ['post_type'=>$type,'post_status'=>'publish'];
        check(apply_filters('wp_insert_post_data', $data, ['ID'=>42]) === $data);
    }
});
foreach (['_ponte_affiliate_approved_hash','_ponte_affiliate_approved_by','_ponte_affiliate_approved_at','_ponte_affiliate_review'] as $key) {
    scenario("approval write failure $key fails closed", function () use ($key) {
        $GLOBALS['fail_meta'] = $key; check(!ponte_review_approve_snapshot(get_post(42)));
        check(!ponte_review_is_approved(42)); check(filtered('publish')['post_status'] === 'draft');
    });
}
scenario('failed metadata reset cannot publish changed content', function () {
    approve(); $GLOBALS['fail_meta'] = '_ponte_affiliate_review';
    check(filtered('publish', ['post_content'=>'別の本文'])['post_status'] === 'draft');
});
scenario('stale approval snapshot rejected', function () {
    $before = get_post(42); $GLOBALS['posts'][42]->post_content = '後で変わった本文';
    check(!ponte_review_approve_snapshot($before)); check(ponte_review_is_blocked(42));
});
scenario('status changed during approval rejected', function () {
    $before = get_post(42); $GLOBALS['posts'][42]->post_status = 'publish';
    check(!ponte_review_approve_snapshot($before)); check(ponte_review_is_blocked(42));
});
scenario('hash cannot confuse boundaries between fields', function () {
    $one = get_post(42); $two = clone $one;
    $one->post_title = "a\nb"; $one->post_content = 'c';
    $two->post_title = 'a'; $two->post_content = "b\nc";
    check(ponte_review_content_hash($one) !== ponte_review_content_hash($two));
});
foreach (['_ponte_affiliate_review','_ponte_affiliate_approved_hash','_ponte_affiliate_approved_by','_ponte_affiliate_approved_at','_ponte_affiliate_idempotency_key'] as $key) {
    scenario("REST protected metadata $key rejected", function () use ($key) {
        $result = apply_filters('rest_pre_insert_post', (object) [], new Request(['meta'=>[$key=>'approved']]));
        check(is_wp_error($result) && $result->code === 'ponte_review_meta_readonly');
    });
}
scenario('REST ordinary draft edit allowed', function () {
    $prepared = (object) ['post_content'=>'編集'];
    check(apply_filters('rest_pre_insert_post', $prepared, new Request(['id'=>42])) === $prepared);
});
scenario('REST approved automated publication rejected', function () {
    approve(); $GLOBALS['admin'] = false;
    check(is_wp_error(apply_filters('rest_pre_insert_post', (object) ['post_status'=>'publish'], new Request(['id'=>42]))));
});
scenario('manual approval missing checks rejected', function () { attempt_manual(['checks'=>['facts']]); });
scenario('manual approval wrong snapshot rejected', function () { attempt_manual(['snapshot'=>'changed']); });
scenario('manual approval missing permission rejected', function () { $GLOBALS['admin'] = false; attempt_manual(); });
scenario('manual approval wrong nonce rejected', function () { $GLOBALS['nonce'] = false; attempt_manual(); });
scenario('capability is advertised by actual endpoint', function () {
    do_action('rest_api_init'); $callback = $GLOBALS['routes']['/review-gate']['callback'];
    $gate = $callback(); check($gate['content_bound_approval'] === true && $gate['version'] === '0.4.4');
});
function draft_request($changes = []) {
    return new Request(array_merge(['idempotency_key'=>str_repeat('b',64), 'title'=>"商品の選び方's",
        'content'=>'<p>読者向けの説明 C:\\path "test"</p>', 'review_reason'=>'根拠の確認', 'status'=>'publish'], $changes));
}
scenario('held-draft endpoint stores exact escaped text as draft', function () {
    $request = draft_request(); $result = ponte_review_create_held_draft($request);
    check(!is_wp_error($result)); $saved = get_post($result['id']);
    check($saved->post_status === 'draft' && $saved->post_author === 7);
    check($saved->post_title === $request->get_param('title'));
    check($saved->post_content === $request->get_param('content'));
    check(ponte_review_is_blocked($saved->ID));
});
scenario('actual endpoint same-key retry reuses one insertion', function () {
    $first = ponte_review_create_held_draft(draft_request());
    $again = ponte_review_create_held_draft(draft_request());
    check(!is_wp_error($again) && $again['id'] === $first['id'] && $again['reused']);
    check($GLOBALS['inserts'] === 1);
});
scenario('pending key never inserts another draft', function () {
    $GLOBALS['options']['ponte_affiliate_post_'.str_repeat('b',64)] = 'pending';
    check(is_wp_error(ponte_review_create_held_draft(draft_request())));
    check($GLOBALS['inserts'] === 0);
});
foreach (['_ponte_affiliate_review','_ponte_affiliate_review_reason','_ponte_affiliate_idempotency_key'] as $key) {
    scenario("failed draft metadata $key retains pending and stops retry", function () use ($key) {
        $GLOBALS['fail_meta'] = $key;
        check(is_wp_error(ponte_review_create_held_draft(draft_request())));
        $GLOBALS['fail_meta'] = null;
        check(is_wp_error(ponte_review_create_held_draft(draft_request())));
        check($GLOBALS['inserts'] === 1 && get_post(100)->post_status === 'draft');
    });
}
scenario('failed claim finalization cannot be reported as success', function () {
    $GLOBALS['fail_claim'] = true;
    check(is_wp_error(ponte_review_create_held_draft(draft_request())));
    check(is_wp_error(ponte_review_create_held_draft(draft_request())));
    check($GLOBALS['inserts'] === 1);
});
foreach ([['idempotency_key'=>'bad'], ['title'=>''], ['content'=>[]]] as $index=>$change) {
    scenario("invalid draft input $index stops before insertion", function () use ($change) {
        check(is_wp_error(ponte_review_create_held_draft(draft_request($change)))); check($GLOBALS['inserts'] === 0);
    });
}
scenario('same idempotent draft can be reused', function () {
    $result = ponte_review_reuse_held_draft(42, str_repeat('a',64));
    check(!is_wp_error($result) && $result['id'] === 42 && $result['reused'] === true);
});
foreach (['other_author','other_key','published','approved','wrong_type','missing'] as $mutation) {
    scenario("unsafe existing draft $mutation cannot be reused", function () use ($mutation) {
        if ($mutation === 'other_author') $GLOBALS['posts'][42]->post_author = 8;
        if ($mutation === 'other_key') $GLOBALS['meta'][42]['_ponte_affiliate_idempotency_key'] = str_repeat('b',64);
        if ($mutation === 'published') $GLOBALS['posts'][42]->post_status = 'publish';
        if ($mutation === 'approved') approve();
        if ($mutation === 'wrong_type') $GLOBALS['posts'][42]->post_type = 'page';
        if ($mutation === 'missing') unset($GLOBALS['posts'][42]);
        check(is_wp_error(ponte_review_reuse_held_draft(42, str_repeat('a',64))));
    });
}
echo "$count PHP scenarios passed; no WordPress or network connection\n";
