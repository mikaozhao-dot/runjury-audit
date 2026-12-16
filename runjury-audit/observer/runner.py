"""RunJury task observer for macOS, controlled by the logged-in user."""
import argparse, http.client, os, time, sys, json, sqlite3, secrets, signal, fcntl
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import catalog, hashlib, ag_jobs, journey
from task_schema import frames,receipt,today,ensure
from view import render
from observe import scan,init,meta,snapshot,configure

HOST='api.runjury.com'
ROUTE='/v1/contributions'
os.umask(0o077)

def send(root,body,test=False):
    path=root/'capability'
    if not path.exists():
        with path.open('x') as out:out.write(secrets.token_hex(32))
    ensure(not path.is_symlink() and path.stat().st_mode & 0o077==0)
    cap=path.read_text()
    expected=receipt(body) if body else None
    for raw in frames(body) if body else [None]:
        if body:ensure(not (root/'paused').exists())
        conn=http.client.HTTPSConnection(HOST,timeout=15)
        try:
            conn.request('POST' if body else 'DELETE',ROUTE,raw,
              {'Content-Type':'application/json','Authorization':('RunJuryTest ' if test else 'RunJuryTask ')+cap})
            reply=conn.getresponse()
            ensure(reply.status==200)
            obj=json.loads(reply.read(512))
            if not body:
                ensure(obj.get('withdrawn') is True)
            elif obj.get('part'):
                ensure(obj['part']==hashlib.sha256(raw).hexdigest())
            else:
                ensure(obj.get('receipt')==expected)
                expected=None
        finally:conn.close()
    ensure(expected is None)

def refresh_catalog(db,root):
    now=int(time.time())
    if now<int(meta(db,'catalog_next') or 0):return
    conn=http.client.HTTPSConnection(HOST,timeout=8)
    try:
        conn.request('GET',ROUTE+'?catalog=models')
        reply=conn.getresponse()
        ensure(reply.status==200)
        raw=reply.read(catalog.LIMIT+1)
        ensure(len(raw)<=catalog.LIMIT)
        catalog.install(json.loads(raw),root)
    except (OSError,ValueError,TypeError,RecursionError,http.client.HTTPException):
        with db:meta(db,'catalog_next',now+1800)
    else:
        with db:
            configure(db)
            meta(db,'catalog_synced',now)
            meta(db,'catalog_next',now+6*3600)
    finally:conn.close()

def deliver(db,root,test):
    now=int(time.time())
    if int(meta(db,'next') or 0)>now:return
    for day, in list(db.execute('SELECT day FROM dirty ORDER BY day LIMIT 3')):
        if (root/'paused').exists():break
        body=snapshot(db,day)
        try:
            send(root,body,test)
        except (OSError,ValueError,http.client.HTTPException,AttributeError):
            retries=min(8,int(meta(db,'failures') or 0)+1)
            with db:
                meta(db,'failures',retries)
                meta(db,'next',now+min(900,5*2**retries))
            break
        with db:
            db.execute('DELETE FROM dirty WHERE day=?',(day,))
            meta(db,'delivered',int(time.time()))
            meta(db,'receipt',receipt(body)[:12])
            meta(db,'failures',0)
            meta(db,'next',0)

def deliver_jobs(db,root,test):
    if int(meta(db,'job_next') or 0)>time.time():return
    for ch,turn,rev,raw in list(db.execute('SELECT channel,turn,rev,body FROM ag_jobs WHERE sent<rev ORDER BY rowid LIMIT 4')):
        if (root/'paused').exists():return
        try:
            body=json.loads(raw)
            send(root,body,test)
        except (OSError,ValueError,http.client.HTTPException,AttributeError):
            with db:meta(db,'job_next',int(time.time())+60)
            return
        with db:
            db.execute('UPDATE ag_jobs SET sent=? WHERE channel=? AND turn=? AND rev=?',(rev,ch,turn,rev))
            meta(db,'job_receipt',receipt(body)[:12])
            meta(db,'job_next',0)

def tick(db,root,home,test=False):
    if (root/'paused').exists():return
    if not test:refresh_catalog(db,root)
    if (root/'paused').exists():return
    with db:
        scan(db,home,meta(db,'initialized')!='yes')
        meta(db,'initialized','yes')
    if (root/'paused').exists():return
    deliver(db,root,test)
    if (root/'paused').exists():return
    with db:ag_jobs.refresh(db,home)
    deliver_jobs(db,root,test)
    with db:journey.refresh(db)
    if int(meta(db,'flow_next') or 0)>time.time():return
    for key,rev,raw in list(db.execute('SELECT id,rev,body FROM flows WHERE sent<rev AND body IS NOT NULL ORDER BY rowid LIMIT 4')):
        if (root/'paused').exists():return
        try:
            send(root,json.loads(raw),test)
        except (OSError,ValueError,http.client.HTTPException,AttributeError):
            with db:meta(db,'flow_next',int(time.time())+60)
            return
        with db:
            db.execute('UPDATE flows SET sent=? WHERE id=? AND rev=?',(rev,key,rev))
            meta(db,'flow_next',0)

def status(db,root):
    return dict(journeys=journey.report(db),muse_status=meta(db,'muse_status'),jobs=ag_jobs.recent(db),job_receipt=meta(db,'job_receipt'),
                job_pending=db.execute('SELECT count(*) FROM ag_jobs WHERE sent<rev').fetchone()[0],
                ag_skipped=int(meta(db,'ag_skipped') or 0),public_ids=len(catalog.PUBLIC),catalog_synced=meta(db,'catalog_synced'),
                paused=(root/'paused').exists(),observed_at=meta(db,'checked'),
                confirmed_at=meta(db,'delivered'),receipt=meta(db,'receipt'),
                pending=db.execute('SELECT count(*) FROM dirty').fetchone()[0],
                scan_errors=meta(db,'errors'),consecutive_failures=int(meta(db,'failures') or 0),
                today=snapshot(db,today().isoformat()))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['start','watch','status','pause','resume','withdraw'])
    parser.add_argument('--fixture',type=Path)
    a=parser.parse_args()
    home=Path.home() if not a.fixture else a.fixture.resolve()
    root=home/'.local/share/runjury-audit/task-observer'
    if a.fixture:ensure((home/'.fixture-only').is_file() and home!=Path.home())
    if a.command=='start':root.mkdir(parents=True,exist_ok=True,mode=0o700)
    ensure(root.is_dir() and root.resolve()==root and root.stat().st_uid==os.getuid())
    db=sqlite3.connect(root/'state.sqlite',timeout=12)
    init(db)
    catalog.restore(root)
    paused=root/'paused'
    if a.command=='status':
        print(json.dumps(status(db,root),ensure_ascii=False,indent=2))
        return
    if a.command in ('pause','withdraw','resume'):paused.touch(mode=0o600)
    lock=(root/'observe.lock').open('a+')
    if a.command!='watch':
        fcntl.flock(lock,fcntl.LOCK_EX)
        if a.command=='withdraw':
            if (root/'capability').exists():
                send(root,None,bool(a.fixture))
                (root/'capability').unlink()
            with db:
                for table in ('files','seen','rollups','dirty','meta','ag_jobs','ag_signals','flow_turns','flow_assets','flow_evidence','flows'):
                    db.execute('DELETE FROM '+table)
            print('已停止并撤回本端任务汇总。')
        elif a.command in ('start','resume'):
            if a.command=='start' and meta(db,'initialized')=='yes':
                print('已初始化，若需继续请用 resume。')
                return
            with db:
                configure(db)
                scan(db,home,True)
                meta(db,'initialized','yes')
            paused.unlink(missing_ok=True)
            print('已就绪，仅处理接下来新增的任务。')
        else:print('已暂停采集与上传。')
        render(root,status(db,root))
        return
    ensure(meta(db,'initialized')=='yes' or paused.exists())
    flag=(root/'running.lock').open('a+')
    fcntl.flock(flag,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with db:
        if not paused.exists():configure(db)
    while True:
        if not paused.exists():
            fcntl.flock(lock,fcntl.LOCK_EX)
            try:
                tick(db,root,home,bool(a.fixture))
                render(root,status(db,root))
            finally:fcntl.flock(lock,fcntl.LOCK_UN)
        time.sleep(1 if a.fixture else 8)
if __name__=='__main__':
    try:main()
    except Exception as err:
        print('RunJury observer:',type(err).__name__,file=sys.stderr)
        sys.exit(1)
