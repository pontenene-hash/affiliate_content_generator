"""Verify the requested schedule and batch routing without starting any job."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml


def workflow():
    source = Path(__file__).parent / '.github/workflows/affiliate_auto.yml'
    return source, yaml.load(source.read_text(), Loader=yaml.BaseLoader)


def test_schedule_is_eight_am_in_japan_on_original_monthly_days():
    _, data = workflow()
    schedules = data['on']['schedule']
    assert len(schedules) == 1
    schedule = schedules[0]
    minute, hour, days, month, weekday = schedule['cron'].split()
    zone = ZoneInfo(schedule['timezone'])
    assert zone.key == 'Asia/Tokyo' and month == weekday == '*'
    actual = []
    for month_number in range(1, 13):
        for day in map(int, days.split(',')):
            utc = datetime(2027, month_number, day, int(hour), int(minute), tzinfo=zone).astimezone(ZoneInfo('UTC'))
            local = utc.astimezone(ZoneInfo('Asia/Tokyo'))
            actual.append((local.month, local.day, local.hour, local.minute))
    assert actual == [(month_number, day, 8, 0) for month_number in range(1, 13) for day in (5, 15, 25)]


def test_scheduled_batch_uses_five_articles_and_completion_cooldown(monkeypatch, tmp_path):
    import auto_pipeline
    source, data = workflow()
    step = next(s for s in data['jobs']['generate']['steps']
                if s['name'] == 'Generate affiliate drafts and creative prompts')
    assert step['env']['PONTE_ARTICLE_INTERVAL_SECONDS'] == '300'
    assert step['env']['PONTE_ARTICLE_INTERVAL_MODE'] == 'after_completion'
    assert step['env']['PONTE_GENERATION_MIN_INTERVAL_SECONDS'] == '8'
    assert step['env']['PONTE_GENERATION_ATTEMPT_LIMIT'] == '80'
    assert step['env']['PONTE_REPORTED_TOKEN_LIMIT'] == '600000'
    calls = []
    monkeypatch.setattr(auto_pipeline, 'run_batch', lambda **kwargs: calls.append(kwargs) or {
        'processed': 5, 'results': [], 'batch_status': 'processed', 'unhandled_tasks': 0})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'schedule')
    monkeypatch.setenv('DRY_RUN', 'true')
    script = step['run'].split("python - <<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
    exec(compile(script, str(source), 'exec'), {})
    assert calls == [{'limit': 5, 'dry_run': True}]
