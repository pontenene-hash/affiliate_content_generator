"""Require a separate free-API declaration before hosted connection jobs.

This reads a declaration only; it cannot inspect the provider's billing account
or guarantee future prices/quotas. Offline tests and source-only probes do not
need it. No external request is made here.
"""
import os


def require_free_api_declaration(value):
    if value != 'true':
        raise RuntimeError('無料枠の接続先確認が未完了です。生成・検索APIの処理を開始しません。')
    return {'declaration_present': True, 'billing_verified_automatically': False,
            'network_calls': 0, 'publication_approved': False}


def main():
    import json
    print(json.dumps(require_free_api_declaration(os.getenv('PONTE_FREE_API_CONFIRMED', '')),
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
