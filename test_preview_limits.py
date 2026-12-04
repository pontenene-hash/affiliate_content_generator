import pytest
from run_live_preview import configure_preview_limits


@pytest.fixture(autouse=True)
def isolated_environment():
    import os
    from unittest.mock import patch
    with patch.dict(os.environ):
        yield


@pytest.mark.parametrize('limit', [1, 5])
def test_preview_has_measured_generation_limits(monkeypatch, limit):
    import os
    for name in ('PONTE_GENERATION_ATTEMPT_LIMIT', 'PONTE_REPORTED_TOKEN_LIMIT'):
        monkeypatch.delenv(name, raising=False)
    configure_preview_limits(limit)
    assert os.environ['PONTE_GENERATION_ATTEMPT_LIMIT'] == str(limit * 16)
    assert os.environ['PONTE_REPORTED_TOKEN_LIMIT'] == str(limit * 120000)


def test_lower_limits_are_preserved(monkeypatch):
    import os
    monkeypatch.setenv('PONTE_GENERATION_ATTEMPT_LIMIT', '2')
    monkeypatch.setenv('PONTE_REPORTED_TOKEN_LIMIT', '10000')
    configure_preview_limits(1)
    assert os.environ['PONTE_GENERATION_ATTEMPT_LIMIT'] == '2'
    assert os.environ['PONTE_REPORTED_TOKEN_LIMIT'] == '10000'


@pytest.mark.parametrize('value', ['0', '-1', '17', '1.5', 'abc', ''])
def test_invalid_or_increased_attempt_limit_rejected(monkeypatch, value):
    monkeypatch.setenv('PONTE_GENERATION_ATTEMPT_LIMIT', value)
    with pytest.raises(ValueError): configure_preview_limits(1)
