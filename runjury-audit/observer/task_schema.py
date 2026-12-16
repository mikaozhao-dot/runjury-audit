"""Only enumerated labels and nonnegative counters cross the network."""
import json, hashlib, catalog, re
from datetime import date, datetime, timedelta, timezone

APPS = ('muse','codex','claude-code','deepseek-harness','openclaw','antigravity','antigravity-cli','antigravity-ide')
MAX_ROWS = 30000
PARTS = "runjury.parts.v1"
COUNTERS = ('finished','aborted','metered','tokens','tools','activity')
USAGE=('input_tokens','output_tokens','cache_write','cache_read')
LEGACY_AG=('calls',*USAGE)
AG_COUNTERS=(*LEGACY_AG,'text_replies','interrupted_replies')

def separate_replies(row):
    "0.4.2 used task fields for planner responses. Preserve the numbers in their own columns."
    if row['app'].startswith('antigravity') and 'calls' in row and 'text_replies' not in row:
        return dict(row,text_replies=row['finished'],interrupted_replies=row['aborted'],finished=0,aborted=0)
    return row

SCHEMA = 'runjury.tasks.v1'
ZONE = timezone(timedelta(hours=8))

def today():
    return datetime.now(ZONE).date()

def ensure(predicate):
    if not predicate:
        raise ValueError('Invalid task counters')

JOB='runjury.job.v1'
PHASES=('running','idle','background','interrupted','unconfirmed','incomplete')
JOB_TOTALS=('calls','tokens','tools','retries')
JOB_METRICS=(*JOB_TOTALS,'metered','text_replies','interrupted_replies')

MUSE_COUNTERS=('replies','timed_replies','server_ms')
BROWSER_PHASE={'Running':'running','Completed':'idle','Failed':'interrupted','Superseded':'interrupted',
               'Cancelled':'interrupted','Unknown':'unconfirmed'}

def known(app,label):
    return catalog.allowed(label) or (app=='muse' and label=='muse-spark')

def validate_muse(d):
    detail=d['muse']
    ensure(type(detail) is dict and set(detail)-{'output'}=={'kind','state','steps'})
    if 'output' in detail:
        ensure(detail['kind']=='execution' and d['calls']>0)
        ensure(detail['output'] in ('text_reply','video_attachment','video_card'))
    ensure(d['parent'] is None and d['review']=='unreviewed' and d['video'] is False)
    ensure(not any(d[k] for k in ('background_total','background_open','tool_errors','tools','retries','tokens')))
    ensure(all(not any(v[k] for k in JOB_METRICS if k!='calls') for v in d['models'].values()))
    ensure(type(detail['steps']) is int and 0<=detail['steps']<=10**7)
    if detail['kind']=='browser':
        ensure(not d['models'] and BROWSER_PHASE.get(detail['state'])==d['phase'])
    else:
        ensure(detail['kind']=='execution' and not detail['steps'])
        ensure((detail['state'],d['phase']) in (('Streaming','running'),('Unknown','unconfirmed')))

def validate_job(d):
    ensure(set(d)==({'muse'} if d.get('app')=='muse' else set())|{'schema','day','job','app','parent','phase','revision','background_total','background_open',
                    'tool_errors','video','review','models',*JOB_TOTALS})
    day=date.fromisoformat(d['day'])
    ensure(d['day']==day.isoformat() and 0<=(today()-day).days<30)
    ensure(d['app'] in APPS and (d['app']=='muse' or d['app'].startswith('antigravity')) and d['phase'] in PHASES)
    ensure(isinstance(d['job'],str) and re.fullmatch('[0-9a-f]{32}',d['job']))
    parent=d['parent']
    ensure(parent is None or isinstance(parent,str) and re.fullmatch('[0-9a-f]{32}',parent) and parent!=d['job'])
    for k in ('revision','background_total','background_open','tool_errors',*JOB_TOTALS):
        ensure(type(d[k]) is int and 0<=d[k]<=(10**13 if k=='tokens' else 10**7))
    ensure(d['revision']>0 and d['background_open']<=d['background_total'])
    ensure(not d['background_open'] or d['phase']=='background')
    ensure(type(d['video']) is bool and d['review'] in ('unreviewed','direct','edited','reject'))
    ensure(d['review']=='unreviewed' or (d['phase']=='idle' and d['video'] and d['calls']>0))
    ensure(isinstance(d['models'],dict) and len(d['models'])<=64)
    for model,v in d['models'].items():
        ensure(known(d['app'],model) and type(v) is dict and set(v)==set(JOB_METRICS))
        ensure(all(type(x) is int and x>=0 for x in v.values()))
        ensure(v['calls']>0 and v['metered']<=v['calls'] and v['text_replies']+v['interrupted_replies']<=v['calls'])
        ensure(bool(v['tokens'])==bool(v['metered']))
    for k in JOB_TOTALS:ensure(sum(m[k] for m in d['models'].values())==d[k])
    if d['app']=='muse':validate_muse(d)
    return d

FLOW='runjury.journey.v1'
REASONS=('motion','physics','visual','continuity','audio','accuracy','execution','other')

def validate_flow(d):
    ensure(set(d)=={'schema','job','app','day','medium','revision','deliveries','quality','changes','retries',
                   'reasons','outcome','first_pass','elapsed_s','partial','pending'})
    day=date.fromisoformat(d['day'])
    ensure(d['day']==day.isoformat() and 0<=(today()-day).days<30)
    ensure(d['app'] in APPS and isinstance(d['job'],str) and re.fullmatch('[0-9a-f]{32}',d['job']))
    ensure(d['medium'] in ('reply','video') and d['outcome'] in ('accepted','unknown','rejected','cancelled'))
    ensure(type(d['partial']) is bool and type(d['pending']) is bool)
    for k in ('deliveries','revision','quality','changes','retries','elapsed_s'):
        ensure(type(d[k]) is int and 0<=d[k]<=10**7)
    ensure(d['revision'] and d['deliveries'] and d['deliveries']<=1+d['quality']+d['changes']+d['retries'])
    ensure(not (d['pending'] and d['outcome']=='accepted'))
    ensure(type(d['reasons']) is dict and all(k in REASONS and type(v) is int and v>0 for k,v in d['reasons'].items()))
    ensure(sum(d['reasons'].values())==d['quality'])
    expected=None
    if not d['partial'] and (not d['changes'] or d['quality']) and d['outcome'] in ('accepted','rejected'):
        expected=d['outcome']=='accepted' and d['deliveries']==1 and not (d['quality'] or d['retries'])
    ensure(d['first_pass'] is expected)
    return d

def validate(data):
    if type(data) is dict and data.get('schema')==FLOW:return validate_flow(data)
    if type(data) is dict and data.get('schema')==JOB:return validate_job(data)
    ensure(type(data) is dict and set(data)=={'schema','day','rows'} and data['schema']==SCHEMA)
    day = date.fromisoformat(data['day'])
    ensure(data['day']==day.isoformat() and 0 <= (today()-day).days < 30)
    rows = data['rows']
    ensure(type(rows) is list and 1<=len(rows)<=MAX_ROWS)
    seen = set()
    for r in rows:
        ensure(type(r) is dict)
        extended='calls' in r
        split='text_replies' in r
        counters=COUNTERS+(AG_COUNTERS if split else LEGACY_AG) if extended else COUNTERS
        if r.get('app')=='muse':counters=COUNTERS+MUSE_COUNTERS
        ensure(set(r)=={'app','model',*counters})
        key = r['app'], r['model']
        ensure(key[0] in APPS and known(*key) and key not in seen)
        seen.add(key)
        for k in counters:
            ensure(type(r[k]) is int and 0<=r[k]<= (10**13 if k in ('tokens','server_ms',*USAGE) else 10**7))
        n = r['finished']+r['aborted']
        if key[0]=='muse':
            ensure(not any(r[k] for k in COUNTERS))
            ensure(0<r['replies'] and r['timed_replies']<=r['replies'])
            ensure(r['server_ms']<=86400000*r['timed_replies'])
            continue
        ag=key[0].startswith('antigravity')
        if extended:
            if split:
                ensure(n==0 and r['text_replies']+r['interrupted_replies']<=r['calls'])
            ensure(ag and 0<r['calls'] and n<=r['calls'] and r['metered']<=r['calls'])
            ensure(sum(r[k] for k in USAGE)==r['tokens'] and r['tokens']>=r['metered'])
            ensure(not r['activity'] or key[1]=='other')
        else:
            ensure(r['metered']<=n)
        ensure(r['tokens']==0 or r['metered']>0)
        if extended:continue
        if ag:
            ensure(r['activity']>0 and not n and not r['tools'] and key[1]=='other')
        else:
            ensure(n>0 and r['activity']==0)
    return data

def canonical(data):
    return json.dumps(validate(data),sort_keys=True,separators=(',',':')).encode()

def receipt(data):
    return hashlib.sha256(canonical(data)).hexdigest()

def frames(data):
    """One v1 snapshot or independently validated pages under the 32 KiB limit."""
    raw=canonical(data)
    if len(raw)<=31500:
        yield raw
        return
    digest=hashlib.sha256(raw).hexdigest()
    pages=[]
    current=[]
    size=0
    for row in data['rows']:
        cost=len(json.dumps(row,separators=(',',':')))+1
        if size+cost>31000:
            pages.append(current)
            current=[]
            size=0
        current.append(row)
        size+=cost
    pages.append(current)
    for i,rows in enumerate(pages):
        yield json.dumps(dict(schema=PARTS,day=data['day'],digest=digest,index=i,
                              count=len(pages),rows=rows),separators=(',',':')).encode()
