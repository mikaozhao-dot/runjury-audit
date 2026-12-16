"""Passive Antigravity lifecycle listener. Persist no payload or raw conversation ID."""
import hashlib,hmac,json,os,shlex,sqlite3,sys,tempfile,time,uuid
from pathlib import Path
from contextlib import closing
NAME='runjury-local-lifecycle'
DDL="""CREATE TABLE IF NOT EXISTS ag_signals(
    channel TEXT, turn INTEGER, seq INTEGER, stamp INTEGER, root TEXT,
    phase TEXT, PRIMARY KEY(channel,turn))"""

def identity(key,value):
    return hmac.new(key,str(uuid.UUID(str(value))).encode(),hashlib.sha256).hexdigest()[:32]

def phase(d):
    if d.get('hookEventName')=='PreInvocation':return 'running'
    if d.get('hookEventName')!='Stop':return None
    if d.get('fullyIdle') is False:return 'background'
    if d.get('fullyIdle') is not True:return 'unconfirmed'
    if d.get('terminationReason') in ('ERROR','USER_CANCELED','MAX_INVOCATIONS','MAX_FORCED_INVOCATIONS','MAX_TOKEN_BUDGET_EXCEEDED'):return 'interrupted'
    if d.get('terminationReason') in ('NO_TOOL_CALL','TERMINAL_STEP_TYPE') and not d.get('error'):return 'idle'
    return 'unconfirmed'

def capture(root,home,d):
    stamp=time.time_ns()
    status=phase(d)
    if not status or (root/'paused').exists():return
    cid=str(uuid.UUID(d['conversationId']))
    paths=[home/'.gemini'/app/'conversations'/(cid+'.db') for app in ('antigravity','antigravity-cli','antigravity-ide')]
    files=[p for p in paths if p.is_file() and p.resolve()==p and p.stat().st_uid==os.getuid()]
    if len(files)!=1:return
    with closing(sqlite3.connect(files[0].as_uri()+'?mode=ro',uri=True,timeout=.3)) as source:
        source.execute('PRAGMA trusted_schema=OFF')
        turn,seq=source.execute('SELECT max(CASE WHEN step_type=14 THEN idx END),max(idx) FROM steps').fetchone()
    if turn is None:return
    with closing(sqlite3.connect((root/'state.sqlite').as_uri()+'?mode=rw',uri=True,timeout=1.5)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        if (root/'paused').exists():return
        key=bytes.fromhex(db.execute("SELECT v FROM meta WHERE k='mask_key'").fetchone()[0])
        ch=identity(key,cid)
        parent=identity(key,d.get('rootConversationId') or cid)
        db.execute(DDL)
        db.execute("""INSERT INTO ag_signals VALUES(?,?,?,?,?,?)
            ON CONFLICT(channel,turn) DO UPDATE SET seq=excluded.seq,stamp=excluded.stamp,
            root=excluded.root,phase=excluded.phase WHERE excluded.stamp>ag_signals.stamp""",
            (ch,turn,seq,stamp,parent,status))
        if parent==ch and isinstance(d.get('lastUserInput'),str) and d['lastUserInput'].strip():
            if db.execute("select 1 from sqlite_master where name='flow_turns'").fetchone():
                sys.path.insert(0,str(Path(__file__).resolve().parent))
                import journey
                app=files[0].parent.parent.name
                journey.begin(db,app,ch,turn,d['lastUserInput'],stamp/1e9)

def bind(path,root,enable):
    if path.is_symlink() or path.resolve()!=path:raise ValueError('unsafe hook path')
    if not enable and not path.exists():return
    original=path.read_bytes() if path.exists() else None
    data=json.loads(original) if original is not None else {}
    cmd=shlex.join([sys.executable,'-I','-B',str(root/'ag_signal.py')])
    entry={event:[dict(type='command',command=cmd,timeout=4)] for event in ('PreInvocation','Stop')}
    if enable:
        if NAME in data and data[NAME]!=entry:raise ValueError('hook name in use')
        if NAME in data:return
        data[NAME]=entry
    else:
        if NAME not in data:return
        if any(data[NAME].get(k)!=v for k,v in entry.items()):raise ValueError('modified listener')
        del data[NAME]
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write((json.dumps(data,indent=2,ensure_ascii=False)+'\n').encode())
    try:
        if original!=(path.read_bytes() if path.exists() else None):raise ValueError('concurrent update')
        os.replace(f.name,path)
    finally:Path(f.name).unlink(missing_ok=True)

if __name__=='__main__':
    root=Path(__file__).resolve().parent
    if sys.argv[1:] in (['enable'],['disable']):
        bind(Path.home()/'.gemini/config/hooks.json',root,sys.argv[1]=='enable')
    else:
        try:
            if not (root/'paused').exists():capture(root,Path.home(),json.loads(sys.stdin.buffer.read(4194304)))
        except Exception:pass
        print('{}')
