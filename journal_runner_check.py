"""Real GitHub journal transport on one isolated branch; WordPress stays simulated."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import requests

from draft_journal_store import GitHubJournalStore
from wordpress_draft_safety import DraftClient, WordPressSafetyStop, digest

REPO = 'pontenene-hash/affiliate_content_generator'
BRANCH = 'validation/draft-journal-20261204'
MARKER = 'PONTE_JOURNAL_CROSS_RUNNER_20261204'
BASE = 'https://journal-verification.invalid'
WRITER = 'verification-only'
TITLE, BODY = 'Journal verification fixture', '<p>Offline verification fixture only.</p>'


class SimulatedWordPress:
    """No sockets: requests terminate in memory and never reach a WordPress server."""
    def __init__(self, *, existing=False, lose_reply=False):
        self.posts = 0
        self.lose_reply = lose_reply
        self.row = {'id':42, 'status':'draft', 'author':7,
                    'title':{'raw':TITLE}, 'content':{'raw':BODY}} if existing else None

    def get(self, url, **kwargs):
        if url == BASE+'/wp-json/ponte/v1/review-gate':
            value = dict(active=True, idempotent_drafts=True, human_only_approval=True, content_bound_approval=True)
        elif url == BASE+'/wp-json/wp/v2/users/me':
            value = {'id':7, 'roles':['contributor'], 'capabilities':{'edit_posts':True}}
        elif url == BASE+'/wp-json/wp/v2/posts/42' and self.row is not None:
            value = self.row
        else:
            raise RuntimeError('Unexpected simulated read')
        return SimpleNamespace(status_code=200,json=lambda:value,raise_for_status=lambda:None)

    def post(self, url, **kwargs):
        if url != BASE+'/wp-json/ponte/v1/held-drafts':
            raise RuntimeError('Unexpected simulated write')
        self.posts += 1
        self.row = {'id':42, 'status':'draft', 'author':7,
                    'title':{'raw':TITLE}, 'content':{'raw':BODY}}
        if self.lose_reply:
            raise requests.Timeout('Simulated lost reply')
        return SimpleNamespace(status_code=200,json=lambda:{'id':42,'status':'draft','review':'needs_review'},raise_for_status=lambda:None)


class RestrictedGitHub:
    def __init__(self, http, names, counts):
        self.http, self.counts = http, counts
        self.urls = {f'https://api.github.com/repos/{REPO}/contents/data/wp_draft_journal/{name}' for name in names}

    def _call(self, method, url, **kwargs):
        if url not in self.urls or kwargs.get('allow_redirects') is not False:
            raise OSError('GitHub destination rejected')
        if method=='get' and kwargs.get('params') != {'ref':BRANCH}:
            raise OSError('GitHub read branch rejected')
        if method=='put' and kwargs.get('json',{}).get('branch') != BRANCH:
            raise OSError('GitHub write branch rejected')
        if self.counts[method] >= {'get':12,'put':8}[method]:
            raise OSError('GitHub verification request limit reached')
        self.counts[method] += 1
        response=getattr(self.http,method)(url,**kwargs)
        if method=='put' and response.status_code in (409,422):
            self.counts['conflicts']=self.counts.get('conflicts',0)+1
        return response

    def get(self,url,**kwargs):return self._call('get',url,**kwargs)
    def put(self,url,**kwargs):return self._call('put',url,**kwargs)


def run_phase(settings, phase, work_dir, http):
    report = {'schema':1,'phase':phase,'status':'configuration_required','checks':{},
              'github_get_requests':0,'github_put_requests':0,'github_conflict_responses':0,'simulated_wordpress_posts':0,
              'external_wordpress_requests':0,'generation_api_calls':0,'search_api_calls':0,
              'publication_approved':False,'data_branch':BRANCH,
              'source_commit':settings.get('GITHUB_SHA'), 'findings':[]}
    if (settings.get('GITHUB_REPOSITORY') != REPO or settings.get('GITHUB_REF_NAME') != BRANCH
            or settings.get('GITHUB_EVENT_NAME') != 'create' or settings.get('GITHUB_RUN_ATTEMPT') != '1'
            or settings.get('PONTE_JOURNAL_CHECK') != MARKER
            or not str(settings.get('GITHUB_RUN_ID','')).isdigit()
            or not settings.get('GH_HISTORY_TOKEN') or phase not in ('write','recover')):
        report['findings'].append('verification_activation_required')
        return report
    run_id = str(settings['GITHUB_RUN_ID'])
    keys = {name:digest([MARKER,run_id,name]) for name in ('confirmed','uncertain')}
    scope = digest([BASE,WRITER])
    names = [scope+'-'+key+'.json' for key in keys.values()]
    counts = {'get':0,'put':0}
    transport = RestrictedGitHub(http,names,counts)
    work_dir = Path(work_dir)
    posts = []
    try:
        if work_dir.exists():
            raise ValueError('Verification must start with an empty local directory')
        work_dir.mkdir(parents=True)
        report['checks']['started_without_local_journals'] = True
        def client(name,wp):
            posts.append(wp)
            return DraftClient(BASE,WRITER,'offline-fixture-password',wp,lambda u:u,work_dir/name,
                GitHubJournalStore(settings['GH_HISTORY_TOKEN'],REPO,BRANCH,transport))
        def save(c,name):return c.save(TITLE,BODY,'Verification fixture',keys[name],gate=c.preflight())
        wp = SimulatedWordPress(existing=phase=='recover')
        c = client('confirmed',wp)
        if phase=='write':
            if save(c,'confirmed') != 42 or wp.posts != 1:
                raise ValueError('Simulated first save failed')
            record=c._read_journal(c.journal_dir/(scope+'-'+keys['confirmed']+'.json'),
                                   keys['confirmed'],digest([TITLE,BODY]))
            if record['state']!='confirmed' or record['draft_id']!=42:
                raise ValueError('Confirmed record unavailable remotely')
            report['checks']['confirmed_record_persisted'] = True
            lost = SimulatedWordPress(lose_reply=True)
            uncertain = client('uncertain',lost)
            try:save(uncertain,'uncertain')
            except WordPressSafetyStop as exc:
                if exc.code != 'wp_save_unconfirmed' or lost.posts != 1:raise
            else:raise ValueError('Lost response was not stopped')
            record=uncertain._read_journal(uncertain.journal_dir/(scope+'-'+keys['uncertain']+'.json'),
                                           keys['uncertain'],digest([TITLE,BODY]))
            if record['state']!='uncertain' or record['draft_id'] is not None:
                raise ValueError('Uncertain record unavailable remotely')
            report['checks']['uncertain_record_persisted'] = True
        else:
            if save(c,'confirmed') != 42 or wp.posts != 0:
                raise ValueError('Confirmed record was resent')
            report['checks']['confirmed_record_recovered_without_post'] = True
            uncertain_wp = SimulatedWordPress()
            uncertain = client('uncertain',uncertain_wp)
            try:save(uncertain,'uncertain')
            except WordPressSafetyStop as exc:
                if exc.code != 'wp_unknown_save_requires_review' or uncertain_wp.posts != 0:raise
            else:raise ValueError('Uncertain record was resent')
            report['checks']['uncertain_record_stopped_without_post'] = True
            edited_wp=SimulatedWordPress(existing=True)
            edited_wp.row['content']['raw']='Human edited fixture only'
            edited=client('edited',edited_wp)
            try:save(edited,'confirmed')
            except WordPressSafetyStop as exc:
                if exc.code!='wp_save_unconfirmed' or edited_wp.posts!=0:raise
            else:raise ValueError('Human edit was overwritten')
            report['checks']['human_edit_preserved_without_post']=True
            a=GitHubJournalStore(settings['GH_HISTORY_TOKEN'],REPO,BRANCH,transport)
            b=GitHubJournalStore(settings['GH_HISTORY_TOKEN'],REPO,BRANCH,transport)
            name=scope+'-'+keys['confirmed']+'.json'
            record=a.read(name)
            b.read(name)
            updated=dict(record,updated_at=datetime.now(timezone.utc).isoformat())
            updated['checksum']=digest({k:v for k,v in updated.items() if k!='checksum'})
            a.write(name,updated)
            conflict_count=counts.get('conflicts',0)
            try:b.write(name,updated)
            except OSError:
                if counts.get('conflicts',0)!=conflict_count+1:raise
            else:raise ValueError('Stale concurrent record update accepted')
            report['checks']['stale_update_rejected']=True
        report['status'] = 'cross_runner_phase_passed'
    except Exception:
        report['status'] = 'cross_runner_verification_requires_review'
        report['findings'].append('verification_stopped_no_automatic_retry')
    finally:
        report['github_get_requests'],report['github_put_requests'] = counts['get'],counts['put']
        report['github_conflict_responses']=counts.get('conflicts',0)
        report['simulated_wordpress_posts'] = sum(wp.posts for wp in posts)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=['write','recover'],required=True)
    parser.add_argument('--work-dir',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    with requests.Session() as http:
        http.trust_env=False
        report=run_phase(os.environ,args.phase,args.work_dir,http)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['status']=='cross_runner_phase_passed' else 1


if __name__=='__main__':raise SystemExit(main())
