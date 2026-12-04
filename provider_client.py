"""One SDK request per measured call; application budget owns any retry."""
from google import genai

REQUEST_TIMEOUT_MS = 120_000


def gemini_client(api_key, *, client_factory=None):
    factory = client_factory if client_factory is not None else genai.Client
    return factory(api_key=api_key, http_options={
        'timeout': REQUEST_TIMEOUT_MS, 'retry_options': {'attempts': 1}})
