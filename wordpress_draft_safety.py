"""Draft-only WordPress transport with local uncertainty records and readback.

No publication endpoint is called. Local records do not replace server-side
idempotency. The scheduled batch also persists records before POST to GitHub.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from batch_safety import atomic_json, exclusive_lock
from stage25_30 import valid_draft_response
from stage44_operations import reject_redirect, wordpress_endpoint


class WordPressSafetyStop(RuntimeError):
    def __init__(self, code, *, key=None, draft_id=None):
        if code not in {'wp_preflight_failed', 'wp_journal_invalid', 'wp_payload_changed',
                        'wp_save_unconfirmed', 'wp_unknown_save_requires_review'}:
            raise ValueError('Unknown WordPress stop code')
        super().__init__(code)
        self.code = code
        self.key = key if isinstance(key, str) and re.fullmatch(r'[a-f0-9]{64}', key) else None
        self.draft_id = draft_id if type(draft_id) is int and draft_id > 0 else None


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def writer_id(user):
    if not isinstance(user, dict) or type(user.get('id')) is not int or user['id'] <= 0:
        raise ValueError('Writer identity unavailable')
    caps, roles = user.get('capabilities'), user.get('roles')
    dangerous = ('publish_posts', 'edit_others_posts', 'edit_published_posts', 'manage_options',
                 'unfiltered_html', 'edit_users', 'create_users', 'promote_users',
                 'install_plugins', 'activate_plugins', 'manage_network', 'manage_sites')
    if (not isinstance(caps, dict) or caps.get('edit_posts') is not True
            or any(caps.get(cap, False) is not False for cap in dangerous)
            or not isinstance(roles, list) or not roles
            or any(not isinstance(role, str) or not role.strip() for role in roles)
            or set(roles) & {'administrator', 'editor', 'author'}):
        raise ValueError('A draft-only writer is required')
    return user['id']


def _text(value):
    return value.replace('\r\n', '\n').replace('\r', '\n')


def verify_readback(data, draft_id, author_id, title, content):
    if (not isinstance(data, dict) or type(data.get('id')) is not int or data['id'] != draft_id
            or data.get('status') != 'draft' or type(data.get('author')) is not int
            or data['author'] != author_id):
        raise ValueError('Draft state or author mismatch')
    for name, expected in (('title', title), ('content', content)):
        field = data.get(name)
        if not isinstance(field, dict) or not isinstance(field.get('raw'), str):
            raise ValueError('Raw saved text unavailable')
        if _text(field['raw']) != _text(expected):
            raise ValueError('Saved text differs; inspect without overwriting it')


class DraftClient:
    def __init__(self, base, username, password, http, public_url, journal_dir, journal_store=None):
        if any(not isinstance(v, str) or not v.strip() for v in (base, username, password)):
            raise WordPressSafetyStop('wp_preflight_failed')
        try:
            wordpress_endpoint(base, '')
        except ValueError:
            raise WordPressSafetyStop('wp_preflight_failed') from None
        self.base, self.auth, self.http, self.public_url = base, (username, password), http, public_url
        self.journal_dir = Path(journal_dir)
        self.journal_store = journal_store
        self.scope = digest([base.rstrip('/'), username])

    def endpoint(self, suffix):
        return self.public_url(wordpress_endpoint(self.base, suffix))

    def get(self, suffix, **params):
        response = self.http.get(self.endpoint(suffix), auth=self.auth, params=params,
                                 timeout=30, allow_redirects=False)
        reject_redirect(response)
        return response.json()

    def preflight(self):
        try:
            gate = self.get('/wp-json/ponte/v1/review-gate')
            if not isinstance(gate, dict) or any(gate.get(k) is not True for k in (
                    'active', 'idempotent_drafts', 'human_only_approval', 'content_bound_approval')):
                raise ValueError('Required review-gate features unavailable')
            user = self.get('/wp-json/wp/v2/users/me', context='edit', _fields='id,roles,capabilities')
            return dict(gate, writer_id=writer_id(user))
        except Exception:
            raise WordPressSafetyStop('wp_preflight_failed') from None

    def _read_journal(self, path, key, payload_hash):
        try:
            if path.is_symlink():
                raise ValueError('Linked journal')
            if self.journal_store is not None:
                record = self.journal_store.read(path.name)
                if record is None:
                    if path.exists():
                        raise ValueError('Durable journal missing')
                    return None
            else:
                if not path.exists():
                    return None
                if path.stat().st_size > 5000:
                    raise ValueError('Oversized journal')
                record = json.loads(path.read_text(encoding='utf-8'))
            fields = {k: v for k, v in record.items() if k != 'checksum'}
            if (record.get('checksum') != digest(fields) or record.get('schema') != 1
                    or record.get('scope') != self.scope or record.get('key') != key
                    or record.get('state') not in ('pending', 'uncertain', 'confirmed')
                    or (record.get('draft_id') is not None and
                        (type(record['draft_id']) is not int or record['draft_id'] <= 0))):
                raise ValueError('Invalid journal')
        except (OSError, ValueError, TypeError, AttributeError):
            raise WordPressSafetyStop('wp_journal_invalid', key=key) from None
        if record.get('payload_hash') != payload_hash:
            raise WordPressSafetyStop('wp_payload_changed', key=key, draft_id=record.get('draft_id'))
        return record

    def _write_journal(self, path, key, payload_hash, state, draft_id=None):
        if path.is_symlink():
            raise OSError('Linked journal')
        record = {'schema': 1, 'scope': self.scope, 'key': key, 'payload_hash': payload_hash,
                  'state': state, 'draft_id': draft_id,
                  'updated_at': datetime.now(timezone.utc).isoformat()}
        record = dict(record, checksum=digest(record))
        atomic_json(path, record)
        if self.journal_store is not None:
            self.journal_store.write(path.name, record)

    def _readback(self, draft_id, gate, title, content):
        data = self.get(f'/wp-json/wp/v2/posts/{draft_id}', context='edit',
                        _fields='id,status,author,title.raw,content.raw')
        verify_readback(data, draft_id, gate['writer_id'], title, content)

    def save(self, title, content, reason, key, metadata=None, *, gate):
        if (not re.fullmatch(r'[a-f0-9]{64}', str(key))
                or any(not isinstance(v, str) or not v.strip() for v in (title, content, reason))):
            raise ValueError('Draft text and a 64-character request key are required')
        if (not isinstance(gate, dict) or type(gate.get('writer_id')) is not int
                or gate['writer_id'] <= 0):
            raise WordPressSafetyStop('wp_preflight_failed', key=key)
        payload_hash = digest([_text(title), _text(content)])
        path = self.journal_dir / (self.scope + '-' + key + '.json')
        if self.journal_dir.is_symlink() or path.with_suffix('.lock').is_symlink():
            raise WordPressSafetyStop('wp_journal_invalid', key=key)
        with exclusive_lock(path.with_suffix('.lock')):
            record = self._read_journal(path, key, payload_hash)
            draft_id = record.get('draft_id') if record else None
            if record and draft_id is None:
                # A request may have reached WordPress before its reply was lost.
                # Do not silently issue another POST without knowing its result.
                raise WordPressSafetyStop('wp_unknown_save_requires_review', key=key)
            if not record:
                try:
                    self._write_journal(path, key, payload_hash, 'pending')
                except OSError:
                    raise WordPressSafetyStop('wp_journal_invalid', key=key) from None
            try:
                if draft_id is None:
                    payload = {'title': title, 'content': content, 'status': 'draft',
                               'review_reason': reason[:3000], 'idempotency_key': key}
                    if metadata and gate.get('editorial_metadata') is True:
                        payload['editorial_metadata'] = metadata
                    response = self.http.post(self.endpoint('/wp-json/ponte/v1/held-drafts'),
                        auth=self.auth, json=payload, timeout=40, allow_redirects=False)
                    reject_redirect(response)
                    data = response.json()
                    # Retain a plausible ID even if its returned status is unsafe.
                    if isinstance(data, dict) and type(data.get('id')) is int and data['id'] > 0:
                        draft_id = data['id']
                    draft_id = valid_draft_response(data)
                    self._write_journal(path, key, payload_hash, 'pending', draft_id)
                self._readback(draft_id, gate, title, content)
                self._write_journal(path, key, payload_hash, 'confirmed', draft_id)
                return draft_id
            except Exception:
                try:
                    self._write_journal(path, key, payload_hash, 'uncertain', draft_id)
                except OSError:
                    pass  # The original pending record and exception still require a stop.
                raise WordPressSafetyStop('wp_save_unconfirmed', key=key, draft_id=draft_id) from None
