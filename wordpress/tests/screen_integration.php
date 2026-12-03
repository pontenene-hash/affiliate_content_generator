<?php
// Render and submit the real manual form in a disposable local WordPress only.
require __DIR__.'/fixture_guard.php';
$root = ponte_fixture_root($argv);
define('REST_REQUEST', false);
define('WP_ADMIN', true);
require $root.'/wp-load.php';
require_once ABSPATH.'wp-admin/includes/template.php';
if (!defined('PONTE_DISPOSABLE_WP_FIXTURE') || !PONTE_DISPOSABLE_WP_FIXTURE
    || DB_NAME !== 'ponte_fixture' || WP_HOME !== 'http://127.0.0.1:8991'
    || wp_get_environment_type() !== 'local') exit(2);
$admin = (int)get_option('ponte_fixture_admin_id');
$writer = (int)get_option('ponte_fixture_writer_id');
$passed = [];
class PonteScreenDenied extends RuntimeException {}
function screen_assert($ok, $message) {
    if (!$ok) throw new RuntimeException($message);
}
add_filter('wp_die_handler', function () {
    return function () { throw new PonteScreenDenied('Expected form rejection'); };
});
function screen_html($id) {
    $_GET = ['post_id'=>$id];
    ob_start();
    try { ponte_review_screen(); return ob_get_contents(); }
    finally { ob_end_clean(); }
}
function form_field($html, $name) {
    preg_match('/name="'.preg_quote($name,'/').'" value="([^"]*)"/', $html, $match);
    screen_assert(isset($match[1]), 'Missing form field '.$name);
    return html_entity_decode($match[1], ENT_QUOTES, 'UTF-8');
}
function submit_screen($fields) {
    $_POST = $fields; $_REQUEST = $fields;
    do_action('admin_post_ponte_review_approve_manual');
}
function reject_form($fields, $id) {
    $depth = ob_get_level(); ob_start();
    try {
        submit_screen($fields);
        throw new RuntimeException('Invalid form returned without rejection');
    } catch (PonteScreenDenied $expected) {
        screen_assert(!ponte_review_is_approved($id) && get_post_status($id)==='draft',
                      'Rejected form changed approval or draft status');
    } finally {
        while (ob_get_level()>$depth) ob_end_clean();
    }
}
wp_set_current_user($writer);
$request = new WP_REST_Request('POST','/ponte/v1/held-drafts');
$request->set_body_params(['idempotency_key'=>hash('sha256','approval-screen-fixture'),
    'title'=>'Approval screen fixture', 'content'=>'<p>【PR】画面検証用の本文です。</p>',
    'review_reason'=>'<script>screen_escape_probe()</script>']);
$response = rest_do_request($request);
screen_assert($response->get_status()===200, 'Cannot prepare held screen fixture');
$id = (int)$response->get_data()['id'];
wp_set_current_user($admin);
// The REST endpoint sanitizes input before storage. Also exercise the renderer
// against legacy/imported metadata which did not pass through that endpoint.
screen_assert(strpos(get_post_meta($id,'_ponte_affiliate_review_reason',true),'<script>')===false,
              'REST review reason must be sanitized');
// update_post_meta also runs the registered sanitizer. Seed a legacy row in this
// guarded disposable database directly, then invalidate WordPress's meta cache.
global $wpdb;
$seeded = $wpdb->update($wpdb->postmeta,
    ['meta_value'=>'<script>screen_escape_probe()</script>'],
    ['post_id'=>$id,'meta_key'=>'_ponte_affiliate_review_reason'],['%s'],['%d','%s']);
screen_assert($seeded!==false, 'Cannot seed disposable legacy metadata');
wp_cache_delete($id,'post_meta');
screen_assert(get_post_meta($id,'_ponte_affiliate_review_reason',true)==='<script>screen_escape_probe()</script>',
              'Legacy renderer fixture must contain the original markup');
$list = screen_html(0);
screen_assert(strpos($list, 'post_id='.$id)!==false, 'Held draft absent from queue');
$passed[]='held draft listed for administrator';
$html = screen_html($id);
$fields = ['post_id'=>$id, '_wpnonce'=>form_field($html,'_wpnonce'),
           'snapshot'=>form_field($html,'snapshot'), 'checks'=>array_keys(ponte_review_checks())];
screen_assert(wp_verify_nonce($fields['_wpnonce'],'ponte_review_manual_'.$id)!==false, 'Rendered nonce invalid');
screen_assert(hash_equals(ponte_review_snapshot(get_post($id)), $fields['snapshot']), 'Rendered snapshot differs');
screen_assert(substr_count($html,'name="checks[]"')===5 && strpos($html,' checked')===false, 'Checklist must start unchecked');
screen_assert(strpos($html,'確認完了・承認する（公開しない）')!==false, 'Approval-only label missing');
$passed[]='rendered nonce snapshot and five unchecked checklist items';
screen_assert(strpos($html,'<script>screen_escape_probe()')===false &&
              strpos($html,'&lt;script&gt;screen_escape_probe()')!==false, 'Reason must render as text');
$passed[]='review reason escaped';
wp_set_current_user($writer);
try { screen_html($id); throw new RuntimeException('Contributor opened admin review screen'); }
catch (PonteScreenDenied $expected) { $passed[]='contributor cannot access approval screen'; }
wp_set_current_user($admin);
$bad = $fields; $bad['_wpnonce']='invalid';
reject_form($bad,$id); $passed[]='invalid nonce rejected';
$bad = $fields; array_pop($bad['checks']);
reject_form($bad,$id); $passed[]='incomplete checklist rejected';
$bad = $fields; $bad['checks']='facts,prices,links,seo,body';
reject_form($bad,$id); $passed[]='scalar checklist rejected';
wp_update_post(['ID'=>$id,'post_content'=>'<p>人が変更した最終本文です。</p>']);
reject_form($fields,$id); $passed[]='old rendered form rejected after content edit';
// Submit the fresh, actually rendered form; the production handler exits after redirect.
$html = screen_html($id);
$fields['_wpnonce']=form_field($html,'_wpnonce');
$fields['snapshot']=form_field($html,'snapshot');
$redirect_ok = false;
add_filter('wp_redirect', function ($url) use (&$redirect_ok,$id) {
    $redirect_ok = $url===ponte_review_admin_url($id);
    return $url;
});
register_shutdown_function(function () use (&$passed,&$redirect_ok,$id) {
    if (!$redirect_ok || !ponte_review_is_approved($id) || get_post_status($id)!=='draft') {
        fwrite(STDERR,"FAIL fresh screen approval must redirect and preserve draft\n"); exit(1);
    }
    $passed[]='fresh manual form approval preserves draft';
    foreach ($passed as $name) echo "PASS screen: $name\n";
    echo count($passed)." WordPress approval screen scenarios passed; disposable database only\n";
});
submit_screen($fields);
throw new RuntimeException('Approval handler should redirect and exit');
