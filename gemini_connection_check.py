"""One short Gemini reply after observed free-project key replacement; no article workflow."""
import argparse
import json
import os
from pathlib import Path

from provider_client import gemini_client
from stage44_operations import status_code

MODEL = 'gemini-3.5-flash-lite'
MARKER = 'PONTE_ONE_GEMINI_REPLY_20261203'
PROMPT = 'Return exactly OK. No explanation.'
OBSERVED_KEY_SUFFIX = 'wkPA'


def inspect_connection(settings, client_factory=None):
    report = {'schema':1, 'status':'configuration_required', 'model':MODEL,
              'gemini_generation_requests_attempted':0, 'article_generations':0,
              'search_requests':0, 'wordpress_requests':0, 'reply_matches':False,
              'key_suffix_matches_observed':False, 'key_suffix_is_not_full_key_verification':True,
              'project_binding_basis':'user_free_project_screenshot_and_key_replacement',
              'provider_billing_verified_automatically':False, 'publication_approved':False,
              'input_tokens':None, 'output_tokens':None, 'total_tokens':None,
              'http_status':None, 'findings':[]}
    key = settings.get('GEMINI_API_KEY')
    if not isinstance(key,str) or not key.strip():
        report['findings'].append('gemini_key_missing')
        return report
    if settings.get('PONTE_GEMINI_FREE_KEY_CONFIRMED') != 'true':
        report['findings'].append('free_project_key_confirmation_missing')
        return report
    report['key_suffix_matches_observed'] = key.strip().endswith(OBSERVED_KEY_SUFFIX)
    if not report['key_suffix_matches_observed']:
        report['findings'].append('observed_key_suffix_mismatch')
        return report
    client = None
    try:
        from google.genai import types
        client = gemini_client(key.strip(),client_factory=client_factory)
        report['gemini_generation_requests_attempted'] = 1
        response = client.models.generate_content(model=MODEL,contents=PROMPT,
            config=types.GenerateContentConfig(max_output_tokens=32,candidate_count=1,
                thinking_config=types.ThinkingConfig(thinking_level='minimal')))
        usage = getattr(response,'usage_metadata',None)
        for name,attr in [('input_tokens','prompt_token_count'),('output_tokens','candidates_token_count'),
                          ('total_tokens','total_token_count')]:
            value = getattr(usage,attr,None)
            if type(value) is int and value>=0: report[name] = value
        text = response.text
        if not isinstance(text,str) or text.strip() != 'OK':
            report['status'] = 'gemini_reply_requires_review'
            report['findings'].append('expected_reply_unconfirmed')
            return report
        report['status'] = 'one_gemini_reply_passed'
        report['reply_matches'] = True
        return report
    except Exception as exc:
        report['status'] = 'gemini_connection_requires_review'
        code = status_code(exc)
        if type(code) is int and 400<=code<=599: report['http_status'] = code
        report['findings'].append('request_unconfirmed_no_automatic_retry')
        return report
    finally:
        if client is not None:
            try: client.close()
            except Exception: pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    if (os.getenv('PONTE_GEMINI_CHECK') != MARKER or os.getenv('GITHUB_RUN_ATTEMPT') != '1'
            or os.getenv('GITHUB_EVENT_NAME') != 'push'):
        raise SystemExit('Explicit first-attempt activation required; no request sent')
    report = inspect_connection(os.environ)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['status']=='one_gemini_reply_passed' else 1


if __name__=='__main__':raise SystemExit(main())
