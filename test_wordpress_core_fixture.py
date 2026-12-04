import hashlib
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location('wp_fixture', Path(__file__).parent/'wordpress/tests/prepare_core_fixture.py')
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)


def test_fixture_will_not_overwrite_an_existing_directory(tmp_path, monkeypatch):
    (tmp_path/'wp-config.php').write_text('previous source must remain')
    monkeypatch.setattr(fixture, 'download', lambda *args:pytest.fail('Network before destination validation'))
    with pytest.raises(FileExistsError): fixture.prepare(tmp_path, 'mysql', 'php')
    assert (tmp_path/'wp-config.php').read_text() == 'previous source must remain'


def test_fixture_rejects_an_arbitrary_database_type_before_creating_files(tmp_path):
    path = tmp_path/'site'
    with pytest.raises(ValueError): fixture.prepare(path, 'production', 'php')
    assert not path.exists()


def test_fixture_download_requires_pinned_hash_before_writing(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(fixture.urllib.request,'urlopen', lambda *args,**kwargs:io.BytesIO(b'altered archive'))
    dest = tmp_path/'archive'
    with pytest.raises(ValueError): fixture.download('https://wordpress.org/example', dest, '0'*64)
    assert not dest.exists()
    fixture.download('https://wordpress.org/example',dest,hashlib.sha256(b'altered archive').hexdigest())
    assert dest.read_bytes() == b'altered archive'
