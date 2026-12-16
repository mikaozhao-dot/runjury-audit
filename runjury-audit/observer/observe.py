"""Incremental task metering. Only bounded labels and counters leave these parsers."""
import json, hashlib, sqlite3, time, os, stat
from pathlib import Path
import journey,muse, catalog, secrets, antigravity, ag_jobs, ag_signal
from task_schema import separate_replies,COUNTERS,MUSE_COUNTERS,AG_COUNTERS,today,SCHEMA,canonical

ROOTS = {
 'codex':('.codex/sessions','*/*/*/rollout-*.jsonl'),
 'claude-code':('.claude/projects','*/*.jsonl'),
 'openclaw':('.openclaw/agents','*/sessions/*.jsonl'),
 'deepseek-harness':('.dsh/storages','*/sessions/session-*.json'),
 **{x:('.gemini/'+x+'/conversations','*.db') for x in ('antigravity','antigravity-cli','antigravity-ide')}
}

def digest(key):
    return hashlib.sha256(str(key).encode('utf-8','replace')).hexdigest()

def model(key):
    return catalog.resolve(key)

def identifier(event):
    """Read structured ID fields only. Ignore free text and display names."""
    if not isinstance(event,dict):return None
    for field in ('model','model_id','modelId','gen_ai.response.model','gen_ai.request.model'):
        value=event.get(field)
        if isinstance(value,dict):value=value.get('id')
        if isinstance(value,str) and value.strip():return value
    return None

def number(x):
    return x if type(x) is int and 0<=x<=10**12 else 0

def record(m,stop,tokens=0,tools=0,n=1,resolved=False):
    return dict(model=(m or "other") if resolved else model(m),finished=n if stop=='finished' else 0,aborted=n if stop=='aborted' else 0,
                metered=int(tokens>0),tokens=tokens,tools=tools,activity=int(stop=='activity'))

def stream(app,e,state):
    kind=e.get('type')
    if app=='codex':
        p=e.get('payload')
        if not isinstance(p,dict):return
        typ=p.get('type')
        if kind=='turn_context':
            state['model']=model(identifier(p))
        elif kind=='response_item' and typ in ('function_call','custom_tool_call','web_search_call'):
            state['tools']=state.get('tools',0)+1
        elif kind=='event_msg' and typ=='task_started':
            state.update(started=True,tools=0,tokens=0,model='other')
        elif kind=='event_msg' and typ=='token_count':
            info=p.get('info') or {}
            total=number((info.get('total_token_usage') or {}).get('total_tokens'))
            last=number((info.get('last_token_usage') or {}).get('total_tokens'))
            previous=state.get('total',0)
            if total:
                if state.get('started'):
                    delta=total-previous if previous and total>=previous else last
                    state['tokens']+=max(0,delta)
                state['total']=total
        elif kind=='event_msg' and typ in ('task_complete','turn_aborted'):
            if not p.get('turn_id'):return
            key=digest(p['turn_id'])
            if key==state.get('last'):return
            result=record(state.get('model'),'finished' if typ=='task_complete' else 'aborted',
                          state.get('tokens',0),state.get('tools',0),resolved=True)
            state.update(last=key,tools=0,tokens=0,started=False)
            return key,result
    elif app in ('claude-code','openclaw'):
        if e.get('isSidechain') or e.get('isMeta'):return
        m=e.get('message')
        if kind not in ('assistant','message') or not isinstance(m,dict) or m.get('role')!='assistant':return
        usage=m.get('usage') or {}
        uid=m.get('id') or e.get('id') or e.get('uuid')
        if not uid:return
        stop=m.get('stop_reason') or m.get('stopReason')
        if e.get('isApiErrorMessage'):stop='error'
        tok=number(usage.get('totalTokens')) or sum(number(usage.get(k)) for k in
            ('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens','input','output','cacheRead','cacheWrite'))
        key=digest(uid)
        if key==state.get('last'):return
        if key!=state.get('prev'):
            state['tokens']=state.get('tokens',0)+tok
            state['prev']=key
            if stop in ('tool_use','toolUse'):state['tools']=state.get('tools',0)+1
        if stop not in ('end_turn','stop_sequence','stop','error','aborted','max_tokens','length','refusal'):return
        result=record(identifier(m) or identifier(e),'finished' if stop in ('end_turn','stop_sequence','stop') else 'aborted',
                      state.get('tokens',0),state.get('tools',0))
        state.update(tokens=0,tools=0,last=key)
        return key,result

def deepseek(path,state,first):
    if path.stat().st_size>4*1024*1024:raise ValueError('oversized')
    obj=json.loads(path.read_bytes())['record']['rows']
    turn=obj['turnBoundary']['val'] or {}
    usage=obj['tokenUsage']['val'] or {}
    last=number(turn.get('lastTurn'))
    if not last or turn.get('openTurnStartSeq') is not None or (turn.get('lastStepBoundary') or {}).get('kind')!='end':return
    total=sum(number((usage.get('totals') or {}).get(k)) for k in ('uncachedInputTokens','outputTokens','cacheReadTokens','cacheWriteTokens'))
    previous=state.get('turn',0)
    delta=last-previous
    tokens=max(0,total-state.get('total',0)) if delta==1 else 0
    state.update(turn=last,total=total)
    if not first and 0<delta<=500:
        label=identifier(((obj.get('modelSelection') or {}).get('val') or {}).get('lastUsed'))
        yield str(last),record(label if delta==1 else 'other','finished',tokens,n=delta)

def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS files(k TEXT PRIMARY KEY, stamp INTEGER, size INTEGER, state TEXT);
      CREATE TABLE IF NOT EXISTS seen(k TEXT PRIMARY KEY, day TEXT);
      CREATE TABLE IF NOT EXISTS rollups(day TEXT,app TEXT,model TEXT,body TEXT,PRIMARY KEY(day,app,model));
      CREATE TABLE IF NOT EXISTS dirty(day TEXT PRIMARY KEY);
      CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT);
    """)
    db.executescript(journey.DDL + ag_jobs.DDL + ag_signal.DDL + ";")
    db.execute("PRAGMA secure_delete=on")

def meta(db,k,v=None):
    if v is not None:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)",(k,str(v)))
    row=db.execute("SELECT v FROM meta WHERE k=?",(k,)).fetchone()
    return row[0] if row else ''

def add(db,day,app,key,row):
    if not db.execute('INSERT OR IGNORE INTO seen VALUES(?,?)',(digest(app+key),day)).rowcount:return
    accumulate(db,day,app,row)

def accumulate(db,day,app,row):
    label=row['model']
    old=db.execute('SELECT body FROM rollups WHERE day=? AND app=? AND model=?',(day,app,label)).fetchone()
    if old:
        prev=json.loads(old[0])
        fields=COUNTERS+AG_COUNTERS if 'calls' in row or 'calls' in prev else COUNTERS
        if app=='muse':fields=COUNTERS+MUSE_COUNTERS
        for k in fields:row[k]=row.get(k,0)+prev.get(k,0)
    row['app']=app
    canonical(dict(schema=SCHEMA,day=day,rows=[row]))
    db.execute('INSERT OR REPLACE INTO rollups VALUES(?,?,?,?)',(day,app,label,json.dumps(row)))
    db.execute('INSERT OR IGNORE INTO dirty VALUES(?)',(day,))

def migrate_replies(db):
    if meta(db,'ag_reply_schema')=='1':return
    for day,app,label,body in list(db.execute(
            "SELECT * FROM rollups WHERE app LIKE 'antigravity%' AND day>date(?,'-30 days')",
            (today().isoformat(),))):
        previous=json.loads(body)
        updated=separate_replies(previous)
        if previous==updated:continue
        canonical(dict(schema=SCHEMA,day=day,rows=[updated]))
        db.execute('UPDATE rollups SET body=? WHERE day=? AND app=? AND model=?',
                   (json.dumps(updated),day,app,label))
        db.execute('INSERT OR IGNORE INTO dirty VALUES(?)',(day,))
    meta(db,'ag_reply_schema',1)

def configure(db):
    key=meta(db,'mask_key')
    if not key:
        key=meta(db,'mask_key',secrets.token_hex(32))
    catalog.use_key(bytes.fromhex(key))
    migrate_replies(db)
    # Revisit only local pseudonyms, never historical log text.
    version=digest(' '.join(sorted(catalog.PUBLIC)))
    if meta(db,'catalog_version')==version:
        return
    labels={catalog.mask(name):name for name in catalog.PUBLIC}
    for day,app,label,raw in list(db.execute("SELECT * FROM rollups WHERE model LIKE 'pending-%'")):
        if label in labels:
            db.execute("DELETE FROM rollups WHERE day=? AND app=? AND model=?",(day,app,label))
            accumulate(db,day,app,dict(json.loads(raw),model=labels[label]))
    for k,raw in list(db.execute("SELECT k,state FROM files WHERE state LIKE '%pending-%'")):
        state=json.loads(raw)
        if state.get('model') in labels:
            state['model']=labels[state['model']]
            db.execute("UPDATE files SET state=? WHERE k=?",(json.dumps(state),k))
    meta(db,'catalog_version',version)

def snapshot(db,day):
    return dict(schema=SCHEMA,day=day,rows=[json.loads(r[0]) for r in db.execute(
      "SELECT body FROM rollups WHERE day=? ORDER BY app,model",(day,))])

def read_lines(p,s,app,db=None,scope=None):
    with p.open('rb') as f:
        f.seek(s.get('offset',0))
        while True:
            raw=f.readline(8*1024*1024)
            if not raw:break
            if not raw.endswith(b'\n'):
                if len(raw)<8*1024*1024:break
                while raw and not raw.endswith(b'\n'):raw=f.readline(65536)
                s['offset']=f.tell()
                continue
            s['offset']=f.tell()
            try:
                doc=json.loads(raw)
                if isinstance(doc,dict):
                    result=stream(app,doc,s)
                    if db is not None:journey.stream_event(db,app,scope,s,doc,result)
                    if result:yield result
            except (KeyError,ValueError,TypeError,AttributeError,RecursionError):continue

def scan(db,home,baseline=False,clock=None):
    if not meta(db,'mask_key'):
        configure(db)
    else:
        catalog.use_key(bytes.fromhex(meta(db,'mask_key')))
    now=int(time.time()) if clock is None else clock
    day=today().isoformat()
    files={r[0]:r[1:] for r in db.execute('SELECT k,stamp,size,state FROM files')}
    errors=0
    invalid=0
    if baseline:
        db.execute('DELETE FROM files')
        files={}
        meta(db,'since',now)
    if baseline or not meta(db,'flow_since'):meta(db,'flow_since',time.time())
    since=int(meta(db,'since') or now)
    for app,(root,pattern) in ROOTS.items():
        base=home/root
        if not base.is_dir() or base.is_symlink():continue
        for p in base.glob(pattern):
            try:
                st=p.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid():continue
                k=digest(app+str(p))
                old=files.get(k)
                ag=app.startswith('antigravity')
                stamp=st.st_mtime_ns
                if ag:
                    wal=p.with_name(p.name+'-wal')
                    if wal.exists():
                        w=wal.lstat()
                        if w.st_uid!=os.getuid() or not stat.S_ISREG(w.st_mode):continue
                        stamp=max(stamp,w.st_mtime_ns)
                if old and old[:2]==(stamp,st.st_size) and not baseline:
                    if not ag or ('"cursor"' in old[2] and not any(x in old[2] for x in ('"until"','"waiting"','"backlog"'))):continue
                if p.resolve()!=p:continue
                s=json.loads(old[2]) if old and (ag or old[1]<=st.st_size) else {}
                if old and (old[1]>st.st_size or s.get('ino')!=st.st_ino) and not ag and app!='deepseek-harness':
                    s={'offset':st.st_size}
                first=baseline or (not old and st.st_mtime<since)
                if ag:
                    # Migration and resume start at the tip, including previously observed files.
                    first=first or (old and ('cursor' not in s or s.get('ino')!=st.st_ino))
                    if not old and getattr(st,'st_birthtime',now)<since-2:first=True
                    last_cursor=s.get('cursor',-1)
                    floor=s.get('task_floor',last_cursor)
                    for idx,row in antigravity.scan(p,s,first,now):
                        add(db,day,app,k+':'+idx,row or record('other','activity'))
                    invalid+=s.pop('invalid',0)
                    s['task_floor']=s.get('cursor',-1) if first else floor
                    if not first:
                        ag_jobs.collect(db,p,app,home,floor,last_cursor)
                elif app=='deepseek-harness':
                    for turn,row in deepseek(p,s,first): add(db,day,app,k+turn,row)
                elif first:
                    s={'offset':st.st_size}
                else:
                    if not old and getattr(st,'st_birthtime',now)<since-2:s['offset']=st.st_size
                    for key,row in read_lines(p,s,app,db,k):add(db,day,app,key,row)
                s['ino']=st.st_ino
                db.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?)',(k,stamp,st.st_size,json.dumps(s)))
            except (ValueError,OSError,TypeError,KeyError,AttributeError,sqlite3.Error,RecursionError):
                errors+=1
    # A failed/partial snapshot on resume must not reopen the paused interval.
    if baseline or not meta(db,'muse_since'):
        meta(db,'muse_since',time.time())
        meta(db,'muse_version','')
        baseline=True
    db.execute('SAVEPOINT muse_scan')
    try:
        muse.scan(db,home,baseline,meta,accumulate)
    except (ValueError,TypeError,AttributeError,KeyError,OSError,OverflowError,RecursionError,sqlite3.Error):
        db.execute('ROLLBACK TO muse_scan')
        meta(db,'muse_status','error')
        errors+=1
    finally:
        db.execute('RELEASE muse_scan')
    if invalid:meta(db,'ag_skipped',int(meta(db,'ag_skipped') or 0)+invalid)
    meta(db,'errors',errors)
    meta(db,'checked',now)
    db.execute("DELETE FROM seen WHERE day<=date(?,'-30 days')",(day,))
    db.execute("DELETE FROM dirty WHERE day<=date(?,'-30 days')",(day,))
    db.execute("DELETE FROM rollups WHERE day<=date(?,'-30 days')",(day,))
