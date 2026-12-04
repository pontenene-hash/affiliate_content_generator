"""Create a NEW disposable local WordPress, never configure an existing site."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile

WP_VERSION = '6.9.12'
WP_SHA256 = '9a3c0b04cb05186f6b2cad955bd6b0d709ea21985476c8ace425ffd336fcb513'
SQLITE_SHA256 = 'f6ce35e8419d0b9326221a907627d905e25c2a5ba2afc86492811f14c851efe0'
FIXTURE_URL = 'http://127.0.0.1:8991'


def download(url, target, expected):
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(45_000_001)
    if len(data) > 45_000_000 or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Fixture download checksum mismatch')
    target.write_bytes(data)


def php_string(value):
    return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'") + "'"


def prepare(destination, database, php):
    if database not in ('sqlite','mysql'):
        raise ValueError('Disposable database type required')
    destination = Path(destination)
    destination.mkdir(exist_ok=False, parents=True)
    destination = destination.resolve()
    archive = destination/'wordpress.tar.gz'
    download(f'https://wordpress.org/wordpress-{WP_VERSION}.tar.gz', archive, WP_SHA256)
    with tarfile.open(archive) as tar:
        tar.extractall(destination, filter='data')
    root = destination/'wordpress'
    if database == 'sqlite':
        source = destination/'sqlite.zip'
        download('https://downloads.wordpress.org/plugin/sqlite-database-integration.3.1.3.zip', source, SQLITE_SHA256)
        with zipfile.ZipFile(source) as archive:
            for name in archive.namelist():
                if not (root/'wp-content/plugins'/name).resolve().is_relative_to(root/'wp-content/plugins'):
                    raise ValueError('Unsafe SQLite package path')
            archive.extractall(root/'wp-content/plugins')
        shutil.copyfile(root/'wp-content/plugins/sqlite-database-integration/db.copy', root/'wp-content/db.php')
    plugin = Path(__file__).resolve().parent.parent/'ponte-affiliate-review'
    shutil.copytree(plugin, root/'wp-content/plugins/ponte-affiliate-review')
    values = {'DB_NAME':'ponte_fixture', 'DB_USER':'ponte_fixture',
              'DB_PASSWORD':'ponte-disposable-test-only', 'DB_HOST':'127.0.0.1:3306',
              'DB_CHARSET':'utf8mb4', 'DB_COLLATE':'', 'WP_HOME':FIXTURE_URL, 'WP_SITEURL':FIXTURE_URL,
              'WP_ENVIRONMENT_TYPE':'local'}
    if database == 'sqlite':
        values['DB_PATH'] = str(destination/'fixture.sqlite')
    config = "<?php\nif (getenv('PONTE_WP_FIXTURE') !== '1') { exit('Disposable fixture only'); }\n"
    config += ''.join(f'define({php_string(k)}, {php_string(v)});\n' for k,v in values.items())
    config += """define('PONTE_DISPOSABLE_WP_FIXTURE', true);
define('DISABLE_WP_CRON', true);
define('WP_HTTP_BLOCK_EXTERNAL', true);
define('AUTOMATIC_UPDATER_DISABLED', true);
define('WP_AUTO_UPDATE_CORE', false);
define('DISALLOW_FILE_MODS', true);
define('WP_DEBUG', true);
define('WP_DEBUG_DISPLAY', false);
define('WP_DISABLE_FATAL_ERROR_HANDLER', true);
$table_prefix = 'ponte_fixture_';
if (!defined('ABSPATH')) define('ABSPATH', __DIR__ . '/');
require_once ABSPATH . 'wp-settings.php';
"""
    # These salts protect only disposable test cookies, never a real user session.
    config = config.replace("$table_prefix =", ''.join(
        f'define({php_string(k)}, {php_string(os.urandom(32).hex())});\n'
        for k in ['AUTH_KEY','SECURE_AUTH_KEY','LOGGED_IN_KEY','NONCE_KEY','AUTH_SALT','SECURE_AUTH_SALT','LOGGED_IN_SALT','NONCE_SALT'])+'$table_prefix =')
    (root/'wp-config.php').write_text(config)
    (destination/'fixture-marker.json').write_text(json.dumps({
        'purpose':'ponte-disposable-wp-test','root':str(root),'database':database,
        'config_sha256':hashlib.sha256((root/'wp-config.php').read_bytes()).hexdigest()}))
    mu = root/'wp-content/mu-plugins'
    mu.mkdir(exist_ok=True)
    (mu/'ponte-fixture-only.php').write_text("""<?php
if (!defined('PONTE_DISPOSABLE_WP_FIXTURE') || !PONTE_DISPOSABLE_WP_FIXTURE) exit;
add_filter('pre_wp_mail', '__return_false');
add_filter('pre_http_request', function () { return new WP_Error('fixture_external_http_blocked'); });
""")
    env = dict(os.environ, PONTE_WP_FIXTURE='1')
    subprocess.run([php, str(Path(__file__).with_name('setup_core_fixture.php')), str(root)], env=env, check=True)
    print('Disposable WordPress prepared:', WP_VERSION, database)
    return root


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--database', choices=['sqlite','mysql'], required=True)
    parser.add_argument('--php', default='php')
    args = parser.parse_args()
    prepare(args.work_dir, args.database, args.php)
