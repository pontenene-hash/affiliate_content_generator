<?php
require __DIR__ . '/fixture_guard.php';
$root = ponte_fixture_root($argv);
require $root . '/wp-load.php';
if (!defined('PONTE_DISPOSABLE_WP_FIXTURE') || !PONTE_DISPOSABLE_WP_FIXTURE
    || DB_NAME !== 'ponte_fixture' || wp_get_environment_type() !== 'local'
    || WP_HOME !== 'http://127.0.0.1:8991') exit(2);
$id = (int) get_option('ponte_fixture_writer_id');
$user = get_user_by('id', $id);
if (!$user || $user->has_cap('publish_posts') || !$user->has_cap('edit_posts')) exit(3);
$path = dirname($root) . '/http-credentials.json';
$file = fopen($path, 'x');
if (!$file) exit(3);
chmod($path, 0600);
$result = WP_Application_Passwords::create_new_application_password($id, ['name'=>'Disposable local integration only']);
if (is_wp_error($result)) { fclose($file); exit(3); }
fwrite($file, wp_json_encode(['username'=>$user->user_login,'password'=>$result[0]]));
fclose($file);
echo "Disposable contributor application password prepared (not printed)\n";
