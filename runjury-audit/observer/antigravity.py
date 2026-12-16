"""Read-only native SQLite adapter. Skip all text and tool arguments by wire length."""

import re
import sqlite3
from contextlib import contextmanager, closing
import catalog

BREAKDOWN=('input_tokens','output_tokens','cache_write','cache_read')
DONE=3
STOPPED=(6,7,12)
BUSY=(0,1,2,8,9,11)
BATCH=256

def integer(f,end):
    value=0
    for shift in range(0,64,7):
        if f.tell()>=end:raise ValueError('truncated integer')
        x=f.read(1)
        if not x:raise ValueError('truncated integer')
        value|=(x[0]&127)<<shift
        if x[0]<128:return value
    raise ValueError('invalid integer')

def fields(f,bounds):
    """Return numeric scalars and byte ranges. Never unpack an unrequested message."""
    start,end=bounds
    f.seek(start)
    result={}
    for _ in range(4096):
        if f.tell()==end:return result
        key=integer(f,end)
        tag,wire=key>>3,key&7
        if not 0<tag<2**29 or wire not in (0,1,2,5):raise ValueError('unknown wire')
        if wire==0:
            value=integer(f,end)
        else:
            size=integer(f,end) if wire==2 else (4 if wire==5 else 8)
            pos=f.tell()
            if size>end-pos:raise ValueError('invalid length')
            value=(pos,pos+size)
            f.seek(pos+size)
        result.setdefault(tag,[]).append(value)
    raise ValueError('too many fields')

def one(d,k,default=None):
    return d[k][-1] if k in d else default

def child(f,d,k):
    bounds=one(d,k)
    return fields(f,bounds) if isinstance(bounds,tuple) else {}

def short(f,d,k,limit):
    bounds=one(d,k)
    if not isinstance(bounds,tuple):return b''
    start,end=bounds
    if end-start>limit:return b''
    f.seek(start)
    return f.read(end-start)

class Slice:
    """Python 3.9/3.10 fallback when Connection.blobopen is unavailable."""
    def __init__(self,db,table,col,idx):
        self.db,self.idx,self.pos=db,idx,0
        self.size=db.execute(f'SELECT length({col}) FROM {table} WHERE idx=?',(idx,)).fetchone()[0]
        self.sql=f'SELECT substr({col},?,?) FROM {table} WHERE idx=?'
    def __len__(self):return self.size or 0
    def seek(self,p):self.pos=p
    def tell(self):return self.pos
    def read(self,n):
        data=self.db.execute(self.sql,(self.pos+1,n,self.idx)).fetchone()[0]
        self.pos+=len(data)
        return data

@contextmanager
def binary(db,table,col,idx):
    if hasattr(db,'blobopen'):
        with db.blobopen(table,col,idx,readonly=True) as f:yield f
    else:
        yield Slice(db,table,col,idx)

def usage(f,d,k):
    u=child(f,d,k)
    values=tuple(one(u,n,0) for n in (2,3,4,5))
    if any(type(v)!=int or not 0<=v<=10**12 for v in values):raise ValueError('invalid usage')
    # Output already includes thinking and visible response tokens.
    return values

def generation(db,idx,execution):
    if not execution or type(idx)!=int or not 0<=idx<2**63:return None
    if not db.execute('SELECT 1 FROM gen_metadata WHERE idx=? AND length(data)>0',(idx,)).fetchone():return None
    with binary(db,'gen_metadata','data',idx) as f:
        d=fields(f,(0,len(f)))
        if short(f,d,4,128)!=execution:return None
        chat=child(f,d,1)
        model=short(f,chat,19,128)
        raw=model.decode('ascii') if model.isascii() else ''
        return raw,usage(f,chat,4)

def label(raw):
    name=catalog.normalize(raw)
    if name and name not in catalog.PUBLIC:
        base=re.sub(r'-(?:tiered-)?(?:low|medium|high|xhigh|max)$','',name)
        if base in catalog.PUBLIC and base.startswith(('gemini-','claude-','gpt-')):return base
    return catalog.resolve(name)

def decode(db,idx,status,has_generation=True):
    with binary(db,'steps','metadata',idx) as f:
        meta=fields(f,(0,len(f)))
        info=child(f,meta,20)
        gen=one(info,3,0) if info else None
        execution=short(f,meta,12,128)
        counts=usage(f,meta,9)
    match=generation(db,gen,execution) if has_generation else None
    model='other'
    if match:
        raw,gen_counts=match
        if not sum(counts):counts=gen_counts
        if not sum(gen_counts) or gen_counts==counts:model=label(raw)
    stop=None
    tools=0
    text=False
    if db.execute('SELECT 1 FROM steps WHERE idx=? AND length(step_payload)>0',(idx,)).fetchone():
        with binary(db,'steps','step_payload',idx) as f:
            outer=fields(f,(0,len(f)))
            if one(outer,1)==15:
                response=child(f,outer,20)
                stop=one(response,12)
                tools=len(response.get(7,()))
                text=any(isinstance(r,tuple) and r[1]>r[0] for r in response.get(1,()))
    interrupted=status in STOPPED or stop in (3,11,13,14,16,17,18,19,20)
    text_reply=status==DONE and stop==2 and text and not tools
    # A planner response is a generation, often one of many in a single user task.
    total=sum(counts)
    # A text-only progress update can precede more tool calls and delegated work.
    # These records do not establish a parent task outcome.
    return dict(model=model,calls=1,finished=0,aborted=0,
                text_replies=int(text_reply),interrupted_replies=int(interrupted),
                metered=int(total>0),tokens=total,tools=tools,activity=0,**dict(zip(BREAKDOWN,counts)))

def scan(path,state,first,now):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'steps' not in tables:
            state.setdefault('cursor',-1)
            return
        columns={r[1] for r in db.execute('PRAGMA table_info(steps)')}
        if 'idx' not in columns:
            state.setdefault('cursor',-1)
            return
        top=db.execute('SELECT max(idx) FROM steps').fetchone()[0]
        top=top if type(top)==int else -1
        if first:
            state.clear()
            state['cursor']=top
            return
        cursor=state.get('cursor',-1)
        if not {'metadata','step_type','status','step_payload'}<=columns:
            if top>cursor:state.update(cursor=top,until=now+60)
            if state.get('until') and now>=state['until']:
                state.pop('until')
                yield str(top),None
            return
        pending=state.pop('waiting',{})
        state.pop('backlog',None)
        rows=[]
        for key in pending:
            row=db.execute('SELECT idx,status FROM steps WHERE idx=? AND step_type=15',(int(key),)).fetchone()
            if row:rows.append(row)
        more=db.execute('SELECT idx,status FROM steps WHERE idx>? AND step_type=15 ORDER BY idx LIMIT ?',
                        (cursor,BATCH+1)).fetchall()
        if len(more)>BATCH:
            state['backlog']=True
            state['cursor']=more[BATCH-1][0]
        else:state['cursor']=max(top,cursor)
        for idx,status in rows+more[:BATCH]:
            key=str(idx)
            tries=pending.get(key,0)
            if status in BUSY:
                if tries<10800:state.setdefault('waiting',{})[key]=tries+1
                continue
            if status not in (DONE,*STOPPED):continue
            try:
                row=decode(db,idx,status,'gen_metadata' in tables)
            except (ValueError,TypeError,OverflowError):
                state['invalid']=state.get('invalid',0)+1
                continue
            if (row['model']=='other' or not row['metered']) and tries<3:
                state.setdefault('waiting',{})[key]=tries+1
                continue
            yield 'planner:'+key,row
