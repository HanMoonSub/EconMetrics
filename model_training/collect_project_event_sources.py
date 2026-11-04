"""Verify only listed official pages; article HTML stays in ignored local cache."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import ssl
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = 'data/external/project_events_20261103/registry.json'
MANIFEST = 'data/external/project_events_20261103/source_manifest.json'
ALLOWED = {'www.korea.kr','m.korea.kr','www.chungbuk.go.kr','www.eum.go.kr','www.kr.or.kr'}


def official_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or parsed.hostname not in ALLOWED or parsed.username or parsed.password:
        raise ValueError('Only listed official HTTPS sources are permitted')
    return url


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        official_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style'}:self.hidden+=1
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden:self.parts.append(data)


def verify_page(source, raw):
    parser=PlainText();parser.feed(raw.decode('utf-8-sig'))
    text=' '.join(' '.join(parser.parts).split())
    return bool(source['date_text'] and source['date_text'] in text
                and all(marker in text for marker in source['markers']))


def collect(root=ROOT):
    root=Path(root); output=root/MANIFEST
    if output.exists():raise ValueError('Read the recorded source manifest; no overwrites')
    registry=json.loads((root/REGISTRY).read_text())
    cache=root/'.work/project-event-sources-20261103';cache.mkdir(parents=True,exist_ok=True)
    context=ssl.create_default_context(cafile='/etc/ssl/cert.pem' if Path('/etc/ssl/cert.pem').exists() else None)
    opener=urllib.request.build_opener(OfficialRedirect(),urllib.request.HTTPSHandler(context=context))
    results=[]
    for source in registry['sources']:
        entry={'source_id':source['source_id'],'url':source['url'],'publisher':source['publisher'],
               'published_on':source['published_on'],'reviewed_on':registry['reviewed_on'],
               'status':source['status'],'full_article_redistributed':False}
        if source['status']!='candidate':
            entry.update(full_page_checked=False,usable_for_timing=False)
        else:
            try:
                request=urllib.request.Request(official_url(source['url']),headers={'User-Agent':'EconMetrics public-source review/1.0'})
                with opener.open(request,timeout=25) as response:
                    official_url(response.url);raw=response.read(8_000_001)
                if len(raw)>8_000_000:raise ValueError('Oversized source')
                (cache/(source['source_id']+'.html')).write_bytes(raw)
                verified=verify_page(source,raw)
                entry.update(status='verified' if verified else 'held_content_not_verified',
                             full_page_checked=verified,usable_for_timing=verified,
                             retrieved_content_sha256=hashlib.sha256(raw).hexdigest())
            except (ValueError,UnicodeError,urllib.error.URLError,OSError):
                entry.update(status='held_fetch_unavailable',full_page_checked=False,usable_for_timing=False)
        results.append(entry)
        print(source['source_id'],entry['status'],flush=True)
    report={'registry_sha256':hashlib.sha256((root/REGISTRY).read_bytes()).hexdigest(),
            'retrieved_on':registry['reviewed_on'],'sources':results,
            'historical_first_publication_or_revision_history_verified':False,
            'raw_html_published':False,'restricted_inputs_read':False}
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return report


if __name__=='__main__':
    try:collect()
    except (ValueError,KeyError,OSError):
        raise SystemExit('Official source verification stopped; no source body or credentials printed.') from None
