"""Optional per-process generation attempt cap and advisory maintenance summaries."""
from contextvars import ContextVar
from contextlib import contextmanager
from collections import Counter
from datetime import datetime, timedelta

active_budget = ContextVar('active_budget', default=None)

class BudgetExhausted(RuntimeError):
    pass

class AttemptBudget:
    def __init__(self, limit=None, token_limit=None):
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError('positive attempt limit required')
        if token_limit is not None and (type(token_limit) is not int or token_limit < 1):
            raise ValueError('positive reported token limit required')
        self.limit, self.attempts = limit, 0
        self.token_limit, self.observed_tokens, self.unknown_usage_attempts = token_limit, 0, 0
        self.blocked_reason = None
    def reserve(self):
        if self.token_limit is not None and (self.unknown_usage_attempts or self.observed_tokens >= self.token_limit):
            self.blocked_reason = self.exhaustion_reason()
            raise BudgetExhausted('Reported token budget exhausted or usage unknown')
        if self.limit is not None and self.attempts >= self.limit:
            self.blocked_reason = self.exhaustion_reason()
            raise BudgetExhausted('Generation attempt budget exhausted')
        self.attempts += 1
    def record_usage(self, total_tokens):
        if self.token_limit is None:
            return
        if type(total_tokens) is not int or total_tokens < 0:
            self.unknown_usage_attempts += 1
            self.blocked_reason = 'provider_usage_unknown'
            raise BudgetExhausted('Provider usage unknown; reported token budget cannot be enforced')
        self.observed_tokens += total_tokens
        if self.observed_tokens > self.token_limit:
            self.blocked_reason = 'reported_token_limit_reached'
            raise BudgetExhausted('Reported token budget exceeded after provider response')
    def exhaustion_reason(self):
        if self.token_limit is not None and self.unknown_usage_attempts:
            return 'provider_usage_unknown'
        if self.token_limit is not None and self.observed_tokens >= self.token_limit:
            return 'reported_token_limit_reached'
        if self.limit is not None and self.attempts >= self.limit:
            return 'generation_attempt_limit_reached'
        return None

    def report(self):
        return {'limit': self.limit, 'attempts': self.attempts,
                'remaining': None if self.limit is None else self.limit-self.attempts,
                'reported_token_limit': self.token_limit,
                'observed_tokens': self.observed_tokens if not self.unknown_usage_attempts else None,
                'unknown_usage_attempts': self.unknown_usage_attempts,
                'scope': 'measured generation calls in this batch only; excludes model listing, searches, SDK retries and other processes; actual cost unknown'}

@contextmanager
def budget_scope(budget):
    token = active_budget.set(budget)
    try: yield
    finally: active_budget.reset(token)

def freshness(last_checked, now, source_change, days=30):
    if now.utcoffset() is None or type(days) is not int or days < 1:
        raise ValueError('aware time and positive interval required')
    if source_change == 'changed': return 'review_changed_source'
    if source_change == 'unavailable': return 'review_unavailable_source'
    try:
        age = now - datetime.fromisoformat(last_checked)
    except (TypeError, ValueError, OverflowError): return 'review_unknown_date'
    if age < timedelta(0): return 'review_unknown_date'
    return 'review_due' if age >= timedelta(days=days) else 'recent_check_not_verified'

def batch_overview(results):
    counts = Counter(r.get('status', 'unknown') for r in results)
    return {'status_counts': dict(counts), 'record_count': len(results),
            'publication_verified': False}
