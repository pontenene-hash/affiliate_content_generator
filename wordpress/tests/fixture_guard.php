<?php
// Check the fixture marker BEFORE loading wp-config.php or connecting any DB.
function ponte_fixture_root($argv) {
    if (PHP_SAPI !== 'cli' || getenv('PONTE_WP_FIXTURE') !== '1' || !isset($argv[1])) exit(2);
    $root = realpath($argv[1]);
    $marker = $root ? dirname($root) . '/fixture-marker.json' : '';
    if (!$root || !is_file($marker) || !is_file($root . '/wp-config.php')) exit(2);
    $data = json_decode(file_get_contents($marker), true);
    if (!is_array($data) || ($data['purpose'] ?? '') !== 'ponte-disposable-wp-test'
        || ($data['root'] ?? '') !== $root
        || !in_array($data['database'] ?? '', ['mysql','sqlite'], true)
        || !hash_equals($data['config_sha256'] ?? '', hash_file('sha256', $root . '/wp-config.php'))) exit(2);
    return $root;
}
