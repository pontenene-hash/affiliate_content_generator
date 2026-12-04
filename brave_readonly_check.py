"""One bounded search through the real application parser; never generates or posts."""
import argparse
import json
import os
from pathlib import Path

import requests

QUERY = 'Brave Search API documentation'
MARKER = 'PONTE_ONE_BRAVE_SEARCH_20261203'


def inspect_connection(settings, http):
    report = {'schema':1, 'status':'configuration_required', 'search_requests_attempted':0,
              'http_status':None, 'results_available':False, 'generation_api_calls':0,
              'wordpress_requests':0, 'billing_verified_automatically':False,
              'publication_approved':False, 'findings':[]}
    key = settings.get('BRAVE_API_KEY')
    if not isinstance(key,str) or not key.strip():
        report['findings'].append('search_key_missing')
        return report
    if settings.get('PONTE_BRAVE_FREE_CREDITS_CONFIRMED') != 'true':
        report['findings'].append('free_credit_confirmation_missing')
        return report
    import auto_pipeline as pipeline
    class BoundedHTTP:
        def get(self,url,**kwargs):
            if (report['search_requests_attempted'] != 0
                    or url != 'https://api.search.brave.com/res/v1/web/search'
                    or kwargs.get('params') != {'q':QUERY,'count':1,'country':'JP','search_lang':'jp'}
                    or kwargs.get('allow_redirects') is not False):
                raise RuntimeError('Search check boundary exceeded')
            report['search_requests_attempted'] += 1
            kwargs['timeout'] = (5,20)
            response = http.get(url,**kwargs)
            code = response.status_code
            if type(code) is not int or not 100 <= code <= 599:
                raise ValueError('Invalid HTTP status')
            report['http_status'] = code
            if len(response.content) > 131072:
                raise ValueError('Search response too large')
            return response
    old_http, old_config = pipeline.requests, pipeline.config
    try:
        pipeline.requests = BoundedHTTP()
        pipeline.config = lambda name,default='': key.strip() if name=='BRAVE_API_KEY' else default
        results = pipeline.brave_search(QUERY,1)
        if not isinstance(results,list) or not results or not all(
                isinstance(row,dict) and isinstance(row.get('title'),str) and row['title'].strip()
                and isinstance(row.get('url'),str) and row['url'].startswith('https://') for row in results):
            raise ValueError('Usable search result unavailable')
        report['results_available'] = True
        report['status'] = 'one_search_passed'
    except Exception:
        report['status'] = 'search_connection_review_required'
        report['findings'].append('search_request_unconfirmed')
        # Do not export exception strings, keys, response body, headers or result contents.
    finally:
        pipeline.requests, pipeline.config = old_http, old_config
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    if (os.getenv('PONTE_BRAVE_CHECK') != MARKER or os.getenv('GITHUB_RUN_ATTEMPT') != '1'
            or os.getenv('GITHUB_EVENT_NAME') != 'push'):
        raise SystemExit('Explicit first-attempt activation required; no request sent')
    with requests.Session() as http:
        http.trust_env = False
        report = inspect_connection(os.environ,http)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['status']=='one_search_passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
