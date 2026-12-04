import io
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from build_wordpress_plugin import package_bytes


def test_plugin_package_is_reproducible_and_contains_only_installable_source():
    data = package_bytes()
    assert data == package_bytes()
    with ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ['ponte-affiliate-review/ponte-affiliate-review.php',
                                      'ponte-affiliate-review/README.md']
        source = archive.read(archive.namelist()[0]).decode()
        assert 'Version: 0.4.4' in source
        assert 'content_bound_approval' in source


def test_packager_never_overwrites_a_previous_download(tmp_path):
    dest = tmp_path/'plugin.zip'
    dest.write_bytes(b'previous reviewed release')
    result = subprocess.run([sys.executable, str(Path(__file__).parent/'build_wordpress_plugin.py'),
                             '--output', str(dest)], capture_output=True)
    assert result.returncode != 0
    assert dest.read_bytes() == b'previous reviewed release'


def test_packager_rejects_linked_source(tmp_path):
    (tmp_path/'ponte-affiliate-review.php').symlink_to(Path(__file__).parent/'wordpress/ponte-affiliate-review/ponte-affiliate-review.php')
    with pytest.raises(ValueError): package_bytes(tmp_path)
