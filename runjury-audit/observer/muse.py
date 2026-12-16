"""Read Muse v7 main-chat snapshots. Response completion never ends an execution."""
import json,os,stat,time
from datetime import datetime
from pathlib import Path
import catalog,journey
from ag_jobs import ident,readkey
from task_schema import (BROWSER_PHASE,COUNTERS,JOB,JOB_METRICS,ZONE,canonical,today)

SOURCE=Path('Library/Caches/com.meta.endo/HatchEmbedDurableCache/chat-main-transcript.json')
LIMIT=16*1024*1024
# Keep Muse records in the common revision/receipt queue, outside AG's step indices.
TURN=-1

def valid_id(s):
    return isinstance(s,str) and 0<len(s)<=512

def label(s):
    if isinstance(s,str) and s.strip().lower() in ('muse spark','muse-spark'):
        return 'muse-spark'
    return catalog.resolve(s)

def stamp(s):
    if not isinstance(s,str) or len(s)>48:return 0
    try:
        dt=datetime.fromisoformat(s.replace('Z','+00:00'))
        return dt.timestamp() if dt.tzinfo else 0
    except (ValueError,OverflowError,OSError):return 0

def count(db,key,event,day,a,accumulate):
    if not db.execute('INSERT OR IGNORE INTO seen VALUES(?,?)',(ident(key,'muse:reply:'+event),day)).rowcount:
        return
    start,end=a.get('serverStartedAtMs'),a['serverCompletedAtMs']
    timed=type(start) is int and 0<start<=end and end-start<=86400000
    model=label(a.get('finalModel'))
    row=dict.fromkeys(COUNTERS,0)
    row.update(model=model,replies=1,timed_replies=int(timed),server_ms=end-start if timed else 0)
    accumulate(db,day,'muse',row)
    return model

OUTPUTS=(None,'text_reply','video_attachment','video_card')

def objects(items):
    if isinstance(items,list):
        yield from (x for x in items if isinstance(x,dict))

def original(media):
    variants=media.get('variants')
    s=variants.get('original') if isinstance(variants,dict) else None
    return s if isinstance(s,str) and 0<len(s)<=8192 else None

def index_cards(cards,m):
    # Match only identical structured resource references in this snapshot.
    # No navigation, URL parsing, persistence of links or time-based guesses.
    for p in objects(m.get('presentations')):
        if p.get('kind')!='video' or not isinstance(p.get('data'),dict):continue
        for v in objects(p['data'].get('videos')):
            ref=original(v)
            if not ref or v.get('missing') is not False or v.get('mime')!='video/mp4':continue
            if not all(type(v.get(k)) is int and 0<v[k]<=limit for k,limit in
                       [('width',65536),('height',65536),('durationMs',86400000),('byteLen',10**12)]):continue
            spec={k:v[k] for k in ('width','height','durationMs')}
            if cards.setdefault(ref,spec)!=spec:cards[ref]=None

def output_evidence(messages,cards):
    found=None
    for m in messages:
        for f in objects(m.get('files')):
            media=f.get('media')
            if (f.get('category')!='video' or f.get('mimeType')!='video/mp4' or
                not isinstance(media,dict) or media.get('kind')!='video' or media.get('mime_type')!='video/mp4'):
                continue
            spec=cards.get(original(media))
            if spec:return 'video_card',spec
            found='video_attachment'
        if not found and not any(m.get(k) for k in ('files','widgets','resources','presentations')) and m.get('content'):
            found='text_reply'
    return found,None

def update(db,job,day,kind,state,steps=0,updated=0,labels=(),evidence=(None,None)):
    existing=db.execute('SELECT context,body,rev FROM ag_jobs WHERE channel=? AND turn=?',(job,TURN)).fetchone()
    old,revision=None,0
    previous={}
    if existing:
        context,raw,revision=existing
        previous=json.loads(context)
        if updated<previous['updated']:return
        old=json.loads(raw)
        day=old['day']
    models=old['models'] if old else {}
    for model in labels:
        counter=models.setdefault(model,dict.fromkeys(JOB_METRICS,0))
        counter['calls']+=1
    phase=BROWSER_PHASE[state] if kind=='browser' else ('running' if state=='Streaming' else 'unconfirmed')
    body=dict(schema=JOB,day=day,app='muse',job=job,revision=revision,parent=None,phase=phase,
              models=models,calls=sum(v['calls'] for v in models.values()),tokens=0,tools=0,retries=0,
              review='unreviewed',video=False,background_open=0,background_total=0,tool_errors=0,
              muse=dict(kind=kind,state=state,steps=steps))
    output,spec=evidence
    prior=old['muse'].get('output') if old else None
    # Cache eviction must not retract observed evidence or invent a second reply.
    if OUTPUTS.index(prior)>OUTPUTS.index(output):
        output,spec=prior,previous.get('card')
    if output and body['calls']:body['muse']['output']=output
    context=json.dumps(dict(artifact=None,updated=updated,card=spec))
    if body==old:
        if updated or previous.get('card')!=spec:db.execute('UPDATE ag_jobs SET context=? WHERE channel=? AND turn=?',(context,job,TURN))
        return
    body['revision']+=1
    canonical(body)
    db.execute("""INSERT INTO ag_jobs(channel,turn,day,context,body,rev) VALUES(?,?,?,?,?,?)
        ON CONFLICT(channel,turn) DO UPDATE SET context=excluded.context,body=excluded.body,rev=excluded.rev""",
        (job,TURN,day,context,json.dumps(body),body['revision']))

def browsers(db,key,m,day):
    for w in m.get('widgets',[]):
        if not isinstance(w,dict) or w.get('kind')!='browser_task':continue
        b=w.get('data',{}).get('browserTask',{})
        bid=b.get('browser_task_id')
        steps,at=b.get('step_count'),b.get('updated_at_ms')
        if not valid_id(bid) or type(at) is not int or at<=0:continue
        if type(steps) is not int or not 0<=steps<=10**7:continue
        state=b.get('status')
        if state not in BROWSER_PHASE:state='Unknown'
        update(db,ident(key,'muse:browser:'+bid),day,'browser',state,steps,at)

def consume(db,doc,since,now,accumulate):
    if (doc.get('schemaVersion')!=7 or not isinstance(doc.get('messagesById'),dict)
        or not isinstance(doc.get('messageIds'),list) or len(doc['messageIds'])>5000):
        raise ValueError('unknown Muse layout')
    key=readkey(db)
    groups={}
    cards={}
    events=[]
    for mid in doc['messageIds']:
        if not valid_id(mid):continue
        m=doc['messagesById'].get(mid)
        if not isinstance(m,dict) or mid!=m.get('messageId'):continue
        created=stamp(m.get('createdAt'))
        if not since<=created<=now:continue
        date=datetime.fromtimestamp(created,ZONE).date()
        if not 0<=(today()-date).days<30:continue
        day=date.isoformat()
        if m.get('role')=='assistant':
            browsers(db,key,m,day)
            index_cards(cards,m)
        if m.get('presentationCarrier') or m.get('source')!='runtime' or m.get('role') not in ('assistant','user'):
            continue
        root=m.get('rootMessageExecutionId')
        group=None
        if valid_id(root):
            channel=ident(key,'muse:execution:'+root)
            group=groups.setdefault(channel,dict(day=day,labels=[],stream=False,replies=[]))
        if group:events.append((created,m,root))
        if m['role']!='assistant':continue
        if m.get('isTextStreaming') is True:
            if group:group['stream']=True
            continue
        a=m.get('analytics')
        if not isinstance(a,dict) or m.get('isTextStreaming') is not False:continue
        end=a.get('serverCompletedAtMs')
        if type(end) is not int or end<=0:continue
        model=count(db,key,mid,day,a,accumulate)
        if group:
            group['replies'].append(m)
            if model:group['labels'].append(model)
    # Sort cached records by creation. Only the user's own turn can supply a verdict.
    scope=doc.get('sourceKey') or 'main'
    for at,m,root in sorted(events,key=lambda e:e[0]):
        if m['role']=='user':
            journey.begin(db,'muse',scope,root,m.get('content'),at)
            continue
        a=m.get('analytics') or {}
        end=a.get('serverCompletedAtMs')
        if type(end) is not int or end<=0 or m.get('isTextStreaming') is not False:continue
        output,spec=output_evidence([m],cards)
        if not output:continue
        medium='video' if output.startswith('video_') else 'reply'
        asset=next((original(f['media']) for f in objects(m.get('files')) if isinstance(f.get('media'),dict) and f['media'].get('kind')=='video'),None)
        done=end/1000 if at<=end/1000<=now else at
        journey.deliver(db,'muse',scope,root,done,medium,asset,spec)
    for job,g in groups.items():
        update(db,job,g['day'],'execution','Streaming' if g['stream'] else 'Unknown',labels=g['labels'],
               evidence=output_evidence(g['replies'],cards))

def scan(db,home,baseline,meta,accumulate):
    now=time.time()
    p=home/SOURCE
    try:s=p.lstat()
    except FileNotFoundError:
        meta(db,'muse_status','absent')
        return
    if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_size>LIMIT or p.resolve()!=p):
        raise ValueError('invalid Muse source')
    version=f'v2:{s.st_ino}:{s.st_mtime_ns}:{s.st_size}'
    if not baseline and version==meta(db,'muse_version'):
        meta(db,'muse_status','ready')
        return
    with p.open('rb') as f:
        if not os.path.samestat(s,os.fstat(f.fileno())):raise ValueError('snapshot changed')
        raw=f.read(LIMIT+1)
    if len(raw)>LIMIT:raise ValueError('oversize')
    doc=json.loads(raw)
    consume(db,doc,float('inf') if baseline else float(meta(db,'muse_since')),now,accumulate)
    meta(db,'muse_status','ready')
    meta(db,'muse_version',version)
