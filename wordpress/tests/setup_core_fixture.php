<?php
require __DIR__ . '/fixture_guard.php';
$root = ponte_fixture_root($argv);
define('WP_INSTALLING', true);
require $root . '/wp-load.php';
if (!defined('PONTE_DISPOSABLE_WP_FIXTURE') || !PONTE_DISPOSABLE_WP_FIXTURE
    || DB_NAME !== 'ponte_fixture' || wp_get_environment_type() !== 'local'
    || WP_HOME !== 'http://127.0.0.1:8991') exit(2);
require_once ABSPATH . 'wp-admin/includes/upgrade.php';
if (is_blog_installed()) { fwrite(STDERR, "Refusing an already installed site\n"); exit(3); }
$password = bin2hex(random_bytes(24));
$installed = wp_install('PONTE disposable integration fixture', 'ponte_admin', 'ponte@example.invalid', false, '', $password);
if (is_wp_error($installed)) exit(3);
$writer = wp_insert_user(['user_login'=>'ponte_writer', 'user_pass'=>bin2hex(random_bytes(24)),
    'user_email'=>'writer@example.invalid', 'role'=>'contributor']);
if (is_wp_error($writer)) exit(3);
update_option('active_plugins', ['ponte-affiliate-review/ponte-affiliate-review.php']);
update_option('ponte_fixture_admin_id', (int) $installed['user_id']);
update_option('ponte_fixture_writer_id', $writer);
echo "New disposable WordPress installed; email and external HTTP disabled\n";
