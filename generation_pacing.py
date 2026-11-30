"""Process-local spacing for measured generation calls, not a quota guarantee."""
from contextlib import contextmanager
from contextvars import ContextVar
import math
import time

active_pacer = ContextVar('generation_pacer', default=None)


class Pacer:
    def __init__(self, interval, *, clock=None, sleeper=None):
        if type(interval) not in (int, float) or not math.isfinite(interval) or not 0 <= interval <= 60:
            raise ValueError('Generation spacing must be finite and between 0 and 60 seconds')
        self.interval = interval
        self.clock, self.sleep = clock or time.monotonic, sleeper or time.sleep
        self.last_start = None

    def wait(self):
        now = self.clock()
        delay = max(0, self.interval - (now - self.last_start)) if self.last_start is not None else 0
        if delay:
            self.sleep(delay)
        self.last_start = self.clock()
        return delay


class ArticleSchedule(Pacer):
    def __init__(self, interval, **kwargs):
        if type(interval) is not int or interval not in (0, 300, 600):
            raise ValueError('Article interval must be 0, 300 or 600 seconds')
        super().__init__(0, **kwargs)
        self.interval = interval


@contextmanager
def pacing_scope(pacer):
    token = active_pacer.set(pacer)
    try:
        yield
    finally:
        active_pacer.reset(token)
