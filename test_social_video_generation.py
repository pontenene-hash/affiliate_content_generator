"""Small structured video responses, with no service connections."""
import json
from types import SimpleNamespace

import pytest

from social_tools import generate_social_plan


@pytest.mark.parametrize('failure', ['none', 'youtube_json', 'budget'])
def test_video_groups_are_separate_and_only_failed_group_is_retried(monkeypatch, failure):
    import social_tools
    from run_controls import BudgetExhausted
    calls = []
    monkeypatch.setattr(social_tools, '_normalize_social_plan', lambda data, *args: data)
    monkeypatch.setattr(social_tools, '_validate_social_plan', lambda data: None)
    def llm(client, model, prompt, limit, **kwargs):
        schema = kwargs.get('response_json_schema')
        key = schema['required'][0] if schema else 'carousel' if '【今回の生成対象】Instagram' in prompt else 'posts'
        calls.append(key)
        if key == 'youtube' and failure == 'budget':
            raise BudgetExhausted('usage unknown')
        if key == 'youtube' and failure == 'youtube_json' and calls.count(key) == 1:
            return '{"youtube":'
        if schema:
            assert schema['properties'][key]['properties']['scenes']['minItems'] == 5
            assert kwargs['response_mime_type'] == 'application/json'
            assert limit == 4500
            return json.dumps({key: {'scenes': [{'caption': key}]}})
        return json.dumps({'carousel': {}} if key == 'carousel' else
                          {name: {} for name in ('x_posts', 'x_image', 'threads', 'facebook', 'line')})
    if failure == 'budget':
        with pytest.raises(BudgetExhausted):
            generate_social_plan(None, 'mock', '# 商品\n## 特徴\n確認事項', llm)
        assert calls == ['posts', 'carousel', 'reel', 'youtube']
        return
    result = generate_social_plan(None, 'mock', '# 商品\n## 特徴\n確認事項', llm)
    assert set(result) == {'x_posts', 'x_image', 'threads', 'facebook', 'line', 'carousel', 'reel', 'youtube', 'tiktok'}
    assert calls == (['posts', 'carousel', 'reel', 'youtube', 'youtube', 'tiktok']
                     if failure == 'youtube_json' else ['posts', 'carousel', 'reel', 'youtube', 'tiktok'])


def test_creative_call_passes_sdk_response_schema(monkeypatch):
    import auto_creative
    from google.genai import types
    from social_tools import _video_response_schema
    monkeypatch.setattr(auto_creative, 'types', types)
    captured = []
    def generate(**kwargs):
        captured.append(kwargs)
        return SimpleNamespace(text='{}', usage_metadata=SimpleNamespace(total_token_count=5))
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
    schema = _video_response_schema('reel')
    assert auto_creative._gemini_call(client, 'mock', 'prompt', 4500,
        response_mime_type='application/json', response_json_schema=schema) == '{}'
    assert captured[0]['config'].response_json_schema == schema
