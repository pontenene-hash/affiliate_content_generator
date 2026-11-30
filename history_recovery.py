"""Offline history snapshots. Restore only to a NEW file, never over live state."""
import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from article_history import validated_articles
from batch_safety import atomic_json, exclusive_lock

MAX_BYTES = 10_000_000


def checksum(payload):
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode()).hexdigest()


def read_json(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('履歴ファイルの上限10MBを超えています')
    return json.loads(raw)


def write_new(path, payload):
    if len((json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()) > MAX_BYTES:
        raise ValueError('バックアップの上限10MBを超えています')
    path = Path(path)
    with exclusive_lock(path.with_suffix(path.suffix + '.recovery.lock')):
        if path.exists() or path.is_symlink():
            raise FileExistsError('既存ファイルには復元しません。新しい出力先を指定してください')
        # Hard-link publication is atomic and fails if another writer wins the race.
        with tempfile.TemporaryDirectory(dir=path.parent, prefix='.recovery-') as folder:
            staged = Path(folder) / 'history.json'
            atomic_json(staged, payload)
            os.link(staged, path)


def backup(source, output):
    source = Path(source)
    # Use exactly the writer's lock so the snapshot represents a whole history.
    with exclusive_lock(source.with_suffix('.lock')):
        payload = read_json(source)
        validated_articles(payload)
        snapshot = {'schema': 1, 'kind': 'ponte_history_backup',
                    'created_at': datetime.now(timezone.utc).isoformat(),
                    'payload': payload, 'checksum': checksum(payload)}
        write_new(output, snapshot)
    return len(payload['articles'])


def restore(source, output):
    snapshot = read_json(source)
    if (not isinstance(snapshot, dict) or snapshot.get('schema') != 1
            or snapshot.get('kind') != 'ponte_history_backup'
            or checksum(snapshot.get('payload')) != snapshot.get('checksum')):
        raise ValueError('バックアップの形式またはチェックサムが不正です')
    payload = snapshot['payload']
    validated_articles(payload)
    write_new(output, payload)
    return len(payload['articles'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('backup', 'restore'))
    parser.add_argument('--source', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    count = (backup if args.action == 'backup' else restore)(args.source, args.output)
    print(f'{args.action}: {count} records; output written (no API/WordPress access)')


if __name__ == '__main__':
    main()
