from types import SimpleNamespace

import pytest

from provider_client import gemini_client, REQUEST_TIMEOUT_MS


def test_sdk_retries_disabled_and_timeout_bounded_without_network(monkeypatch):
    import provider_client
    calls = []
    monkeypatch.setattr(provider_client.genai, 'Client', lambda **kw: calls.append(kw) or SimpleNamespace())
    gemini_client('test-key')
    assert len(calls) == 1
    from google.genai import types
    options = types.HttpOptions.model_validate(calls[0]['http_options'])
    assert options.retry_options.attempts == 1
    assert options.timeout == REQUEST_TIMEOUT_MS == 120000


@pytest.mark.parametrize('path,count', [('auto_pipeline.py', 2), ('auto_creative.py', 1)])
def test_all_batch_clients_use_bounded_shared_factory(path, count):
    import ast
    from pathlib import Path
    tree = ast.parse(Path(path).read_text())
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert len([node for node in calls if isinstance(node.func, ast.Name)
                and node.func.id == 'gemini_client']) == count
    assert not any(isinstance(node.func, ast.Attribute) and node.func.attr == 'Client'
                   for node in calls)
