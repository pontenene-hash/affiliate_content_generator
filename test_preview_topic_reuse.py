import pytest
import auto_pipeline


@pytest.mark.parametrize('value', [True, 'true', 1, None])
def test_topic_reuse_not_available_to_production(value, monkeypatch):
    monkeypatch.setattr(auto_pipeline, 'db_connect', lambda: pytest.fail('DB opened'))
    with pytest.raises(ValueError, match='preview-only'):
        auto_pipeline._run_batch(1, preview_reuse_topics=value)
