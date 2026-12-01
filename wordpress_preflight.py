"""GET-only diagnosis of the configured WordPress gate and draft-writer account."""
import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from stage44_operations import wordpress_endpoint, status_code
from wordpress_draft_safety import writer_id

FEATURES = ('active', 'idempotent_drafts', 'human_only_approval', 'content_bound_approval')


def inspect_connection(settings, http, public_url):
    report = {'schema':1, 'status':'configuration_required', 'findings':[],
              'missing_settings':[], 'requests_attempted':0, 'write_requests':0,
              'generation_api_calls':0, 'search_api_calls':0,
              'plugin_version':None, 'plugin_features':{}, 'draft_writer_verified':False,
              'gemini_key_configured':bool(settings.get('GEMINI_API_KEY', '').strip()),
              'gemini_project_binding_verified':False, 'provider_billing_verified':False,
              'draft_save_test_performed':False, 'publication_approved':False}
    for name in ('WP_SITE_URL','WP_USERNAME','WP_APP_PASSWORD'):
        if not isinstance(settings.get(name),str) or not settings[name].strip():
            report['missing_settings'].append(name)
    if report['missing_settings']:
        return report
    base = settings['WP_SITE_URL'].strip()
    try:
        wordpress_endpoint(base, '')
        url = urlsplit(base)
        # This diagnostic is for the explicitly requested site, not any URL from a secret.
        if url.hostname != 'ponte-nene.net' or url.port not in (None,443) or url.path not in ('','/'):
            raise ValueError('Unexpected destination')
        urls = {name:public_url(wordpress_endpoint(base,suffix)) for name,suffix in (
            ('gate','/wp-json/ponte/v1/review-gate'),('writer','/wp-json/wp/v2/users/me'))}
    except Exception:
        report['findings'].append('wordpress_destination_invalid')
        return report
    auth = (settings['WP_USERNAME'].strip(), settings['WP_APP_PASSWORD'].strip())
    def read(name, **params):
        report['requests_attempted'] += 1
        try:
            response = http.get(urls[name], auth=auth, params=params, timeout=15, allow_redirects=False)
            code = response.status_code
            if type(code) is not int or not 100 <= code <= 599:
                raise ValueError('Invalid status')
            report[name+'_http_status'] = code
            if code != 200:
                report['findings'].append(name+'_http_error')
                return None
            if len(response.content) > 65536:
                raise ValueError('Oversized response')
            value = response.json()
            if not isinstance(value,dict):
                raise ValueError('Invalid object')
            return value
        except Exception as error:
            report['findings'].append(name+'_read_failed')
            # Export no exception message, URL, credential, response body or headers.
            code = status_code(error)
            if code and 100 <= code <= 599:
                report[name+'_http_status'] = code
            return None
    gate = read('gate')
    if gate is not None:
        report['plugin_features'] = {name:gate.get(name) is True for name in FEATURES}
        version = gate.get('version')
        if isinstance(version,str) and re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}',version):
            report['plugin_version'] = version
        if not all(report['plugin_features'].values()):
            report['findings'].append('gate_features_missing')
    # Read the account even when the gate refuses it, to distinguish a privileged writer.
    user = read('writer',context='edit',_fields='id,roles,capabilities')
    if user is not None:
        try:
            writer_id(user)
            report['draft_writer_verified'] = True
        except ValueError:
            report['findings'].append('writer_not_draft_only')
    report['status'] = 'read_only_preflight_passed' if not report['findings'] else 'connection_review_required'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    import requests
    from auto_pipeline import public_url
    settings = {k:os.environ.get(k,'') for k in ('WP_SITE_URL','WP_USERNAME','WP_APP_PASSWORD','GEMINI_API_KEY')}
    report = inspect_connection(settings,requests,public_url)
    rendered = json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    with args.output.open('x',encoding='utf-8') as stream:
        stream.write(rendered)
    print(rendered,end='')
    return 0 if report['status']=='read_only_preflight_passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
