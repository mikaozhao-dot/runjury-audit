"""A task begins at a user input. Tool notifications and Stop signals are independent."""
from pathlib import Path
import os,sqlite3,hashlib,hmac,time,json,re,subprocess,stat
from urllib.parse import unquote
from contextlib import closing
from datetime import datetime
from collections import Counter
import sys
if __name__=='__main__':sys.path.insert(0,str(Path(__file__).resolve().parent))
import antigravity as ag
import ag_signal,journey
from task_schema import today,ZONE

DDL="""
CREATE TABLE IF NOT EXISTS ag_jobs(
 channel TEXT,turn INTEGER,day TEXT,context TEXT,body TEXT,rev INTEGER DEFAULT 0,
 sent INTEGER DEFAULT 0,PRIMARY KEY(channel,turn));
"""
def ident(key,value):
    return hmac.new(key,value.encode(),'sha256').hexdigest()[:32]

def readkey(db):
    return bytes.fromhex(db.execute("SELECT v FROM meta WHERE k='mask_key'").fetchone()[0])

def video(home,link,started,ended,*,selected=None):
    """Only a local Downloads MP4 explicitly linked from a response can qualify."""
    target=selected if selected is not None else Path(unquote(link.decode('utf-8')))
    downloads=target.parent if selected is not None else home/'Downloads'
    if target.parent!=downloads or target.resolve()!=target or target.suffix.lower()!='.mp4':return
    st=target.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or not 0<st.st_size<=512*1024**2:return
    if not started or not ended or not started-1<=st.st_mtime<=ended+2:return
    binpath=next((Path(k) for k in ('/opt/homebrew/bin','/usr/local/bin','/usr/bin') if (Path(k)/'ffprobe').is_file() and (Path(k)/'ffmpeg').is_file()),None)
    if not binpath:return
    common=['-v','error','-protocol_whitelist','file','-f','mov','-enable_drefs','0']
    with target.open('rb') as stream:
        if os.fstat(stream.fileno())!=st:return
        fd=stream.fileno()
        source='/dev/fd/'+str(fd)
        def run(args):
            stream.seek(0)
            return subprocess.run(args,pass_fds=(fd,),capture_output=True,timeout=12,check=True).stdout
        info=json.loads(run([binpath/'ffprobe',*common,'-show_entries','stream=codec_type,width,height,duration,nb_frames','-of','json',source]))
        v=next((s for s in info['streams'] if s['codec_type']=='video'),None)
        if not v or not (0<float(v.get('duration',0))<=120) or not 0<int(v['width'])*int(v['height'])<=9000000:return
        run([binpath/'ffmpeg','-nostdin','-xerror',*common,'-threads','2','-i',source,'-map','0:v:0','-map','0:a:0?','-f','null','-'])
        digest=hashlib.sha256()
        stream.seek(0)
        for buf in iter(lambda:stream.read(1024**2),b''):digest.update(buf)
        if os.fstat(fd).st_mtime_ns!=st.st_mtime_ns or target.stat()!=st:return
    return dict(digest=digest.hexdigest(),duration_ms=round(1000*float(v['duration'])),width=int(v['width']),height=int(v['height']),
                audio=any(s['codec_type']=='audio' for s in info['streams']))

def bounded(op,args):
    # Keep blocked filesystem reads outside the observer process. Paths only travel via stdin.
    try:
        result=subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve()),op],
            input=json.dumps(args).encode(),capture_output=True,check=True,timeout=6 if op=='probe' else 2)
        return json.loads(result.stdout)
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):return None

def evidence(f,response,home,start,end):
    text=ag.short(f,response,1,131072)
    links=re.findall(rb'\]\((?:file://)?(/[^\r\n)]{1,768}\.mp4)\)',text,re.I)
    if len(set(links))!=1:return
    try:return bounded("probe",[str(home),links[0].decode("utf-8"),start,end])
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):return None

def source_links(src,key):
    try:
        row=src.execute("SELECT rowid FROM trajectory_metadata_blob LIMIT 1").fetchone()
        if not row or not hasattr(src,'blobopen'):return
        with src.blobopen('trajectory_metadata_blob','data',row[0],readonly=True) as f:
            data=ag.fields(f,(0,len(f)))
            parent=ag.child(f,data,12)
            tool=ag.child(f,parent,1)
            cid=ag.short(f,tool,1,64) or ag.short(f,parent,4,64)
            idx=ag.one(tool,2,ag.one(parent,5))
            if cid and type(idx)==int:return [ag_signal.identity(key,cid.decode('ascii')),idx]
    except (sqlite3.Error,ValueError,TypeError):return

def turn_data(src,app,key,ch,turn,last,home,has_gen):
    models={}
    background={};notices=set();children=set()
    pending=errors=tool_errors=0
    first_ts=0;last_ts=0;last_response=-1;artifact=None
    tag=ident(key,'job/'+ch+'/'+str(turn))
    for i,t,status in src.execute('SELECT idx,step_type,status FROM steps WHERE idx BETWEEN ? AND ? ORDER BY idx',(turn,last)):
        if status in ag.BUSY:pending+=1
        if status in ag.STOPPED and t not in (14,15,101):tool_errors+=1
        if t not in (14,15,101,127,132):continue
        try:
            with ag.binary(src,'steps','metadata',i) as f:
                d=ag.fields(f,(0,len(f)))
                created=ag.one(ag.child(f,d,1),1,0)
                completed=ag.one(ag.child(f,d,8),1,0)
                if type(created)!=int or type(completed)!=int:raise ValueError()
                if i==turn:first_ts=created
                last_ts=max(last_ts,completed,created)
                gen=ag.one(ag.child(f,d,20),3,0)
                exec_id=ag.short(f,d,12,128)
                retries=len(d.get(28,()))
            if t==14:continue
            if t==15 and status in (ag.DONE,*ag.STOPPED):
                r=ag.decode(src,i,status,has_gen)
                if has_gen and exec_id and type(gen)==int:
                    with ag.binary(src,'gen_metadata','data',gen) as f:
                        g=ag.fields(f,(0,len(f)))
                        if ag.short(f,g,4,128)==exec_id:
                            chat=ag.child(f,g,1)
                            count=ag.one(chat,14,0)
                            if type(count)==int and count<10000:retries=max(retries,count)
                counter=models.setdefault(r['model'],Counter())
                counter.update(calls=1,tokens=r['tokens'],tools=r['tools'],retries=retries,
                               metered=r['metered'],text_replies=r['text_replies'],interrupted_replies=r['interrupted_replies'])
                last_response=i
                artifact=None
                if i==last and r['text_replies'] and first_ts and completed:
                    with ag.binary(src,'steps','step_payload',i) as f:
                        reply=ag.child(f,ag.fields(f,(0,len(f))),20)
                        artifact=evidence(f,reply,home,first_ts,completed)
            if t not in (101,127,132):continue
            with ag.binary(src,'steps','step_payload',i) as f:
                d=ag.fields(f,(0,len(f)))
                task=ag.short(f,ag.child(f,d,148),1,160)
                if task:background[task]=i
                if t==101:
                    msg=ag.child(f,d,114)
                    if ag.short(f,msg,3,64)==b'task_notification':
                        sender=ag.short(f,ag.child(f,msg,4),3,160)
                        if sender:notices.add(sender)
                if 143 in d:
                    agent=ag.child(f,d,143)
                    ids=[ag.short(f,agent,5,64)]+[ag.short(f,ag.fields(f,rng),1,64) for rng in agent.get(10,()) if isinstance(rng,tuple)]
                    for child in ids:
                        if child:children.add(ag_signal.identity(key,child.decode('ascii')))
        except (ValueError,TypeError,sqlite3.Error,OverflowError):errors+=1
    return dict(app=app,job=tag,last=last,start=first_ts,end=last_ts,models=models,children=sorted(children),
                parent=source_links(src,key),background_total=len(background),background_open=len(set(background)-notices),
                pending=pending,errors=errors,tool_errors=tool_errors,artifact=artifact if last_response==last else None)

def collect(db,path,app,home,floor,previous,force=False):
    key=readkey(db)
    try:ch=ag_signal.identity(key,path.stem)
    except ValueError:return
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.3)) as src:
        src.execute('PRAGMA trusted_schema=OFF')
        src.execute('BEGIN')
        cols={r[1] for r in src.execute('PRAGMA table_info(steps)')}
        if not {'idx','step_type','status','metadata','step_payload'}<=cols:return
        has_gen=bool(src.execute("SELECT 1 FROM sqlite_master WHERE name='gen_metadata'").fetchone())
        top=src.execute('SELECT max(idx) FROM steps').fetchone()[0]
        if top is None or top<=floor:return
        lower=src.execute('SELECT max(idx) FROM steps WHERE step_type=14 AND idx>? AND idx<=?',(floor,previous)).fetchone()[0]
        turns=[r[0] for r in src.execute('SELECT idx FROM steps WHERE step_type=14 AND idx>=? ORDER BY idx',(lower if lower is not None else floor+1,))]
        for turn,last in zip(turns,turns[1:]+[top+1]):
            old=db.execute("SELECT context FROM ag_jobs WHERE channel=? AND turn=?",(ch,turn)).fetchone()
            if old and not force:
                snapshot=json.loads(old[0])
                if (snapshot['last']==last-1 and snapshot['artifact'] and
                        not snapshot['pending'] and not snapshot['errors']):continue
            c=turn_data(src,app,key,ch,turn,last-1,home,has_gen)
            if c['start'] and not 0<=time.time()-c['start']<30*86400:continue
            db.execute("""INSERT INTO ag_jobs(channel,turn,day,context) VALUES(?,?,?,?)
                          ON CONFLICT(channel,turn) DO UPDATE SET context=excluded.context""",
                       (ch,turn,today().isoformat(),json.dumps(c,separators=(',',':'))))

def verdict(home,job,artifact):
    if not artifact:return 'unreviewed'
    path=home/'.local/share/runjury-audit/task-observer/engine.sqlite'
    if not path.is_file():return 'unreviewed'
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            rows=db.execute("""SELECT a.verdict FROM acceptance_reviews a JOIN execution_runs e ON e.run_id=a.run_id
                               WHERE e.task_id=? AND a.evidence_ref=? AND e.status='ok' AND e.exported=1""",
                            (job,'sha256:'+artifact['digest'])).fetchall()
        if len(rows)==1 and rows[0][0] in ('direct','edited','reject'):return rows[0][0]
    except sqlite3.Error:pass
    return 'unreviewed'

def refresh(db,home):
    db.execute("DELETE FROM ag_jobs WHERE day<=date(?,'-30 days')",(today().isoformat(),))
    db.execute('DELETE FROM ag_signals WHERE stamp<?',(time.time_ns()-30*86400*10**9,))
    signals={(ch,turn):(seq,root,phase) for ch,turn,seq,root,phase in db.execute('SELECT channel,turn,seq,root,phase FROM ag_signals')}
    jobs={(ch,t):(day,json.loads(ctx),body,rev) for ch,t,day,ctx,body,rev in db.execute('SELECT channel,turn,day,context,body,rev FROM ag_jobs WHERE turn>=0')}
    parents={};phases={}
    by_channel={}
    for k,(_,c,_,_) in jobs.items():by_channel.setdefault(k[0],[]).append(k)
    for k,(_,c,_,_) in jobs.items():
        seq,root,status=signals.get(k,(-1,k[0],'unconfirmed'))
        if seq<c['last']:status='unconfirmed'
        if c['pending'] or c['background_open']:status='background'
        elif c['errors']:status='incomplete'
        phases[k]=status
        # Bind only an explicit parent edge, never two conversations close in time.
        if c['parent']:
            channel,index=c['parent']
            for parent in by_channel.get(channel,()):
                if parent[1]<=index<=jobs[parent][1]['last'] and parent!=k:parents[k]=parent
        for cid in c['children']:
            if len(by_channel.get(cid,()))==1 and cid!=k[0]:parents[by_channel[cid][0]]=k
        if root!=k[0] and len(by_channel.get(root,()))==1:parents.setdefault(k,by_channel[root][0])
    # Resolve missing/ambiguous child channels BEFORE propagating uncertainty to ancestors.
    # Each idle parent can transition at most once, independent of nesting depth.
    for k,(_,c,_,_) in jobs.items():
        if phases[k]=='idle' and any(len(by_channel.get(cid,()))!=1 for cid in c['children']):
            phases[k]='unconfirmed'
    blocked=[k for k,v in phases.items() if v not in ('idle','interrupted')]
    while blocked:
        parent=parents.get(blocked.pop())
        if parent is not None and phases[parent]=='idle':
            phases[parent]='unconfirmed'
            blocked.append(parent)
    for k,(day,c,old,rev) in jobs.items():
        phase=phases[k]
        m=c['models']
        artifact=c['artifact']
        parent=jobs[parents[k]][1]['job'] if k in parents else None
        body=dict(schema='runjury.job.v1',job=c['job'],day=day,app=c['app'],parent=parent,phase=phase,models=m,
                  background_total=c['background_total'],background_open=c['background_open'],tool_errors=c['tool_errors'],
                  video=bool(artifact),review=(bounded('review',[str(home),c['job'],artifact]) or 'unreviewed') if phase=='idle' and artifact else 'unreviewed',
                  **{field:sum(v[field] for v in m.values()) for field in ('calls','tools','tokens','retries')})
        if phase=='idle' and not parent and (artifact or any(v['text_replies'] for v in m.values())):
            journey.deliver(db,c['app'],k[0],k[1],time.time(),'video' if artifact else 'reply',artifact and artifact['digest'],artifact)
        if old and json.loads(old)==dict(body,revision=rev):continue
        db.execute('UPDATE ag_jobs SET rev=?,body=? WHERE channel=? AND turn=?',
                   (rev+1,json.dumps(dict(body,revision=rev+1)),*k))

def recent(db):
    result=[]
    for raw,ctx,rev,sent in db.execute("SELECT body,context,rev,sent FROM ag_jobs WHERE body IS NOT NULL ORDER BY rowid DESC LIMIT 12"):
        c=json.loads(ctx);a=c['artifact']
        result.append(dict(json.loads(raw),sent=rev==sent,card=c.get('card'),media={k:v for k,v in a.items() if k!='digest'} if a else {}))
    return result

if __name__=='__main__':
    try:
        if sys.argv[1]=='probe':
            home,link,start,end=json.load(sys.stdin)
            result=video(Path(home),link.encode('utf8'),start,end)
        elif sys.argv[1]=='review':
            home,job,artifact=json.load(sys.stdin)
            result=verdict(Path(home),job,artifact)
        else:result=None
        print(json.dumps(result))
    except Exception:print('null')
