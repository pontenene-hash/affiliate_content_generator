"""Branch-scoped durable confirmation records; never stores article text or credentials."""
import base64
import json
import os
import re

import requests


class GitHubJournalStore:
    def __init__(self, token, repo, branch, http=requests):
        if (not token or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo)
                or not branch or branch.startswith('-') or '..' in branch
                or re.search(r'[\s~^:?*\[\\]', branch)):
            raise OSError('Draft journal configuration unavailable')
        self.token, self.repo, self.branch, self.http = token, repo, branch, http
        self.versions = {}

    def _url(self, name):
        if not re.fullmatch(r'[a-f0-9]{64}-[a-f0-9]{64}\.json', name):
            raise OSError('Draft journal filename invalid')
        return f'https://api.github.com/repos/{self.repo}/contents/data/wp_draft_journal/{name}'

    def _request(self, method, url, **kwargs):
        try:
            return getattr(self.http, method)(url, headers={
                'Authorization': f'Bearer {self.token}', 'Accept': 'application/vnd.github+json'},
                timeout=30, allow_redirects=False, **kwargs)
        except Exception:
            raise OSError('Draft journal transport failed') from None

    def read(self, name):
        response = self._request('get', self._url(name), params={'ref': self.branch})
        if response.status_code == 404:
            self.versions[name] = None
            return None
        try:
            if response.status_code != 200:
                raise ValueError()
            data = response.json()
            if (data.get('type') != 'file' or data.get('encoding') != 'base64'
                    or type(data.get('size')) is not int or not 0 < data['size'] <= 5000
                    or not re.fullmatch(r'[a-f0-9]{40}', data.get('sha', ''))
                    or not isinstance(data.get('content'), str) or len(data['content']) > 7000):
                raise ValueError()
            raw = base64.b64decode(''.join(data['content'].split()), validate=True)
            if len(raw) != data['size']:
                raise ValueError()
            record = json.loads(raw)
            self.versions[name] = data['sha']
            return record
        except Exception:
            raise OSError('Draft journal response invalid') from None

    def write(self, name, record):
        # Refuse arbitrary metadata even if a caller accidentally supplies it.
        fields = {'schema','scope','key','payload_hash','state','draft_id','updated_at','checksum'}
        if (name not in self.versions or not isinstance(record, dict) or set(record) != fields
                or any(not isinstance(record[k], str) or not re.fullmatch(r'[a-f0-9]{64}', record[k])
                       for k in ('scope','key','payload_hash','checksum'))
                or record['schema'] != 1 or record['state'] not in ('pending','uncertain','confirmed')
                or (record['draft_id'] is not None and
                    (type(record['draft_id']) is not int or record['draft_id'] <= 0))
                or not isinstance(record['updated_at'], str) or len(record['updated_at']) > 64):
            raise OSError('Draft journal record invalid')
        raw = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
        payload = {'message':'Persist draft confirmation record', 'branch':self.branch,
                   'content':base64.b64encode(raw).decode()}
        if self.versions[name] is not None:
            payload['sha'] = self.versions[name]
        response = self._request('put', self._url(name), json=payload)
        try:
            if response.status_code not in (200, 201):
                raise ValueError()
            sha = response.json()['content']['sha']
            if not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{40}',sha):
                raise ValueError()
            self.versions[name] = sha
        except Exception:
            # No blind retry: another runner or an uncertain write requires inspection.
            raise OSError('Draft journal persistence unconfirmed') from None


def configured_store():
    backend = os.getenv('PONTE_DRAFT_JOURNAL_BACKEND', '').strip()
    if not backend:
        return None  # Existing local/manual clients retain their explicit local journal.
    if backend != 'github':
        raise OSError('Draft journal backend invalid')
    return GitHubJournalStore(os.getenv('GH_HISTORY_TOKEN','').strip(),
                              os.getenv('GITHUB_REPOSITORY','').strip(),
                              os.getenv('GITHUB_BRANCH','').strip())
