"""On-device feedback classifier and delivery ledger. No prompts or media references retained."""
import hashlib,hmac,json,math,re,time,unicodedata
from datetime import datetime
from collections import Counter
import evidence
from task_schema import FLOW,ZONE,today,canonical

DDL=evidence.DDL+"""
CREATE TABLE IF NOT EXISTS flow_turns (
 id TEXT PRIMARY KEY, scope TEXT, day TEXT, stamp INTEGER, flow TEXT, step INTEGER);
CREATE INDEX IF NOT EXISTS by_scope ON flow_turns(scope,stamp);
CREATE TABLE IF NOT EXISTS flow_assets(id TEXT PRIMARY KEY,day TEXT);
CREATE TABLE IF NOT EXISTS flows (
 id TEXT PRIMARY KEY, day TEXT, state TEXT, body TEXT, rev INTEGER DEFAULT 0, sent INTEGER DEFAULT 0);
"""
# Chinese/English character n-gram nearest-prototype classifier. Only for defect categories.
# A learned match can never certify acceptance or infer an actual model/provider.
SAMPLES={
 'motion':'动作太假了|人物动作不自然|动作很僵硬|走路不协调|手指变形|人物变形|姿势很怪|动作不流畅|unnatural motion|stiff movements|distorted fingers',
 'physics':'水面不自然|水波很假|物理效果不真实|物体穿模|光影不合理|反射不对|unrealistic water|bad physics',
 'visual':'画面太暗|画面模糊|太模糊了|画质很差|色彩不对|画面闪烁|图像不清晰|too blurry|too dark|flickering',
 'continuity':'前后不一致|人物变脸了|人物不一致|镜头不连贯|衣服变了|inconsistent face|continuity error',
 'audio':'配音不对|声音太小|没有声音|口型对不上|音画不同步|字幕错了|no audio|audio out of sync',
 'accuracy':'数据不对|答案错了|内容不准确|计算有误|事实错误|数字不正确|逻辑不对|wrong numbers|incorrect answer',
 'execution':'运行失败|测试没过|代码有错误|执行报错|程序崩溃|打不开|test failed|does not work|crashes',
 'other':'不满意|不符合要求|效果不好|不合格|重新修复|有问题|not satisfied|please fix'}
def features(s):
    t=re.sub(r'[^a-z0-9\u3400-\u9fff]','',s.casefold())
    return {t[i:i+n] for n in (2,3) for i in range(len(t)-n+1)}
PROTOS=[(k,features(s)) for k,samples in SAMPLES.items() for s in samples.split('|')]

TOPIC={
    'audio':r'声音|配音|音轨|音乐|人声|字幕|口型|音画|audio|sound|voice|subtitles?',
    'continuity':r'前后|连续性|变脸|换脸|穿帮|连续镜头|continuity|inconsistent',
    'motion':r'动作|肢体|走路|人物|手指|脸部|面部|运动|手部|人体|手脚|motion|movement|fingers?|anatomy',
    'physics':r'反射|物理|水面|水花|水波|水纹|水流|反光|重力|穿模|光影|water|splash|physics|reflection',
    'accuracy':r'数据|答案|事实|逻辑|计算|数字|拼写|numbers?|facts?|answer',
    'execution':r'运行|执行|报错|测试|程序|崩溃|代码|test|crash|code',
    'visual':r'亮度|画面|清晰|色彩|曝光|画质|分辨率|镜头|模糊|flicker|blurry'}
PROBLEM=r'错误|不对|不够|不自然|不真实|不协调|looks fake|too quiet|太小声|声音也很小|不一致|太假|很假|僵硬|闪烁|变形|不流畅|有误|不符合|未通过|没过|没声音|没有声音|太小|太暗|太亮|太糊|很糊|一直闪|很差|太差|不清晰|穿模|失败|崩溃|报错|not working|incorrect|unrealistic|wrong|stiff|blurry|too dark|no audio|missing|broken|distorted|unnatural'
def defect(s):
    if re.search(PROBLEM,s):
        for k,pattern in TOPIC.items():
            if re.search(pattern,s):return k
    f=features(s)
    if not f:return None
    scores=Counter()
    for k,p in PROTOS:
        scores[k]=max(scores[k],len(p&f)/math.sqrt(len(p)*len(f)))
    k,score=scores.most_common(1)[0]
    if score>=.48 and re.search(r'错|差|不|假|僵|太|怪|失|糊|没|闪|崩|误|穿模|变形|问题|变脸|变了|修复|[a-z]',s):
        return k
    return None

def _base_intent(text):
    if not isinstance(text,str) or not 0<len(text)<=500:return 'new',None
    s=unicodedata.normalize('NFKC',text).strip().lower().rstrip('。!., ')
    if not s or re.search(r'[?「」“”"\n]|如果|例如|比如|假如|是否|要是|怎么|请说|他说|上一个任务|另一个|另外|新任务|另外一条|new task',s):
        return 'new',None
    if re.fullmatch(r'(?:(?:好|好的|可以了|满意|很满意|没问题|ok|looks good)[ ,]*)?(?:就用(?:这|此)(?:一)?(?:个|版|条|张|份)(?:了|吧)?|验收通过|确认采用|可以定稿了?|定稿|这版(?:通过|我很满意|可以了)|(?:这版|这个|这条视频)(?:非常|很)满意|别改了[, ]*就要这个|我确认这版|不用再改了|approved|use this (?:version|one)|accept this version|ship it)',s):
        return 'accept',None
    if re.fullmatch(r'(?:(?:这版)?(?:不合格|不满意|太差了)[ ,]*)?(?:不要了|不采纳|放弃这版|验收不通过|退回|reject(?:ed)?|discard this version)',s):
        return 'reject',None
    if re.fullmatch(r'算了|停止|取消(?:任务)?|别做了|不用做了|cancel|stop',s):return 'cancel',None
    if re.search(r'^(?:再做一个新|另外|帮我(?:生成|制作|查询)|看看最新|create a new|make another)',s):return 'new',None
    if re.search(r'修好了|已解决|没问题|没有问题|不需要修改|不必修改|看起来很好|已经好了|no issues|nothing wrong',s):
        return 'new',None
    reason=defect(s)
    if reason:return 'fix',reason
    if re.search(r'不对|不行|不好|不自然|有误|太假|不满意|修正|修复|报错|有问题|\bfix\b',s):return 'fix','other'
    if re.search(r'镜头拉远|镜头拉近|换成|改成|改为|再加|换个|换一个|调成|改一下|修改|调整|加上|change (?:it |the )|switch to|instead of',s):
        return 'change',None
    if re.fullmatch(r'(?:请|帮我)?(?:重新生成|重做|再跑|再试|再来|重试|重新做)(?:一遍|一次|一版|一个|下|吧)?|try again|regenerate|retry',s):
        return 'retry',None
    return 'new',None

def classify(text):
    return evidence.classify(text,_base_intent)

def intent(text):
    action=classify(text)
    return action['intent'],action['reason']

def mask(db,*parts):
    key=bytes.fromhex(db.execute("select v from meta where k='mask_key'").fetchone()[0])
    return hmac.new(key,json.dumps(parts,separators=(',',':')).encode(),'sha256').hexdigest()[:32]

def begin(db,app,scope,turn,text,at,tag=None):
    if turn is None or not scope:return
    uid=mask(db,'turn',app,scope,turn)
    if db.execute('select 1 from flow_turns where id=?',(uid,)).fetchone():return
    floor=db.execute("select v from meta where k='flow_since'").fetchone()
    if not floor or not float(floor[0])<=at<=time.time()+2:return
    stamp=int(at*1000000)
    day=datetime.fromtimestamp(at,ZONE).date().isoformat()
    bucket=mask(db,'scope',app,scope,floor[0])
    prev=db.execute('select flow,stamp from flow_turns where scope=? order by stamp desc,rowid desc limit 1',(bucket,)).fetchone()
    if prev and stamp<prev[1]:return
    action=classify(text)
    if tag:
        kind,reason=tag
        action.update(intent=kind,reason=reason,defects=[reason] if reason else [],change=kind=='change')
    kind,reason=action['intent'],action['reason']
    current=None
    if prev and prev[0] and kind!='new':
        row=db.execute('select state from flows where id=?',(prev[0],)).fetchone()
        if row:
            old=json.loads(row[0])
            if (kind=='cancel' and old['pending'] and not old['deliveries']
                    and 0<=stamp-old['last']<=3600*10**6):
                # No v1 summary until a delivery exists. Suppress its late completion.
                old.update(outcome='cancelled',pending=False,last=stamp)
                db.execute('UPDATE flows SET state=? WHERE id=?',(json.dumps(old),old['job']))
            if (old['deliveries'] and 0<=stamp-old['last']<=3600*10**6
                    and old['day']>db.execute("select date(?,'-30 days')",(today().isoformat(),)).fetchone()[0]):
                current=old
    flow=None
    step=0
    if current:
        flow=prev[0]
        if 'evidence' not in current:
            current['partial']=True
        local=current.setdefault('evidence',evidence.start(incomplete=True))
        if kind in ('accept','reject','cancel'):
            # Keep a link for reopening, but a reply to a verdict is not a delivery.
            step=-1
            ref=action['reference']
            target=current['deliveries']-1 if ref==-1 else ref or local['selected'] or current['deliveries']
            invalid=(ref is not None and (local['incomplete'] or not 1<=target<=current['deliveries']))
            action['resolved']=target
            repeat=local.get('repeat_step')==current['step']
            if invalid or (current['pending'] and kind!='cancel' and not (ref and repeat)) or (
                    current['outcome']=='cancelled' and kind=='accept' and ref is None):
                # Keep the root link for a correction, but suppress replies to this verdict.
                pass
            elif kind in ('reject','cancel') and ref and target!=(local['selected'] or current['deliveries']):
                # A negative verdict on a different version is local evidence, not rejection of the whole task.
                evidence.append(db,current,dict(event=kind,target=target,source='explicit',
                    defects=action['defects'],requirements=[],reopened=False,next_brief=None))
            elif (current['outcome']!={'accept':'accepted','reject':'rejected','cancel':'cancelled'}[kind]
                    or (kind=='accept' and target!=local['selected'])):
                evidence.record_feedback(db,current,action,target if kind=='accept' else None)
                current['outcome']={'accept':'accepted','reject':'rejected','cancel':'cancelled'}[kind]
                current.update(last=stamp,pending=False)
                save(db,current)
        elif current['pending']:
            if evidence.supplement(db,current,action):
                step=-1
            else:
                flow=None
        else:
            evidence.record_feedback(db,current,action)
            if reason:
                current['quality']+=1
                # The v1 wire contract requires exactly one primary reason per quality round.
                current['reasons'][reason]=current['reasons'].get(reason,0)+1
            if action['change']:current['changes']+=1
            if kind=='retry':current['retries']+=1
            current.update(pending=True,last=stamp,outcome='unknown')
            step=current['step']=current['step']+1
            save(db,current)
    elif kind not in ('accept','reject','cancel'):
        flow=mask(db,'flow',uid)
        state=dict(job=flow,app=app,day=day,start=stamp,last=stamp,step=0,pending=True,
                   deliveries=0,quality=0,changes=0,retries=0,reasons={},outcome='unknown',
                   medium='reply',partial=kind!='new',evidence=evidence.start(incomplete=kind!='new'))
        db.execute('insert into flows(id,day,state) values(?,?,?)',(flow,day,json.dumps(state)))
        evidence.append(db,state,dict(event='request',brief=state['evidence']['brief'],
                        source='local_rule',requirements=action['requirements']))
    db.execute('insert into flow_turns values(?,?,?,?,?,?)',(uid,bucket,day,stamp,flow,step))

def deliver(db,app,scope,turn,at,medium='reply',asset=None,metadata=None):
    if turn is None or not scope:return
    uid=mask(db,'turn',app,scope,turn)
    row=db.execute("""select t.step,t.stamp,f.state from flow_turns t join flows f on f.id=t.flow
                      where t.id=?""",(uid,)).fetchone()
    if not row:return
    step,stamp,raw=row
    state=json.loads(raw)
    end=int(at*1000000)
    if state['step']!=step or end<stamp or at>time.time()+2:return
    if state['outcome']!='unknown':
        # A verdict on a text response must not become a verdict on an unseen video.
        # Preserve the original local decision, and withhold the new medium from adoption metrics.
        if not (state['outcome']=='accepted' and state['medium']=='reply' and
                medium=='video' and asset and end>state['last'] and
                state.get('evidence',{}).get('selected')==state['deliveries']):return
        fp=mask(db,'asset',state['job'],asset)
        if not db.execute('insert or ignore into flow_assets values(?,?)',(fp,state['day'])).rowcount:return
        marker=evidence.delivery(state,'video',metadata)
        prior=db.execute("SELECT seq FROM flow_evidence WHERE job=? AND json_extract(body,'$.event')='delivery' AND json_extract(body,'$.version')=?",(state['job'],state['deliveries'])).fetchone()
        if not prior:return
        marker.update(late_after_reply_decision=True,previous_medium='reply')
        db.execute("UPDATE flow_evidence SET body=? WHERE job=? AND seq=?",(json.dumps(marker),state['job'],prior[0]))
        state.update(medium='video',active_asset=fp,outcome='unknown',last=end)
        state['evidence']['selected']=None
        save(db,state)
        return
    if state['medium']=='video' and medium!='video':return
    if 'evidence' not in state and state['pending']:
        state['partial']=True
        # A legacy summary with an incomplete reason count has no recoverable detail.
        missing=state['quality']-sum(state['reasons'].values())
        if missing>0:
            state['reasons']['other']=state['reasons'].get('other',0)+missing
    state.setdefault('evidence',evidence.start(incomplete=True))
    if not state['pending']:
        if medium=='video':
            # Never attach dimensions from a second resource to the first asset.
            if state['medium']=='video' and (not asset or state.get('active_asset')!=mask(db,'asset',state['job'],asset)):
                return
            if state['medium']!='video' and asset:
                fingerprint=mask(db,'asset',state['job'],asset)
                if not db.execute('insert or ignore into flow_assets values(?,?)',(fingerprint,state['day'])).rowcount:return
            if evidence.enrich(db,state,evidence.delivery(state,medium,metadata)) and state['medium']!='video':
                state['medium']='video'
                state['active_asset']=mask(db,'asset',state['job'],asset) if asset else None
                save(db,state)
        return
    if medium=='video' and asset:
        fingerprint=mask(db,'asset',state['job'],asset)
        if not db.execute('insert or ignore into flow_assets values(?,?)',(fingerprint,state['day'])).rowcount:
            # The same file on another turn may be a redisplay or an unchanged reference.
            # Track the observation once. No proof of a new version or another charge.
            local=state['evidence']
            if local.get('repeat_step')!=step:
                local.update(repeat_step=step,repeat_count=local.get('repeat_count',0)+1)
                db.execute('UPDATE flows SET state=? WHERE id=?',(json.dumps(state),state['job']))
            return
    state['active_asset']=mask(db,'asset',state['job'],asset) if medium=='video' and asset else None
    state.update(deliveries=state['deliveries']+1,pending=False,last=end,medium=medium)
    evidence.append(db,state,evidence.delivery(state,medium,metadata))
    save(db,state)

def save(db,state):
    db.execute("update flows set state=?,rev=rev+1 where id=?",(json.dumps(state),state['job']))

def refresh(db):
    for table in ('flow_turns','flow_assets','flows'):
        db.execute("delete from "+table+" where day<=date(?,'-30 days')",(today().isoformat(),))
    db.execute("DELETE FROM flow_evidence WHERE job NOT IN (SELECT id FROM flows)")
    for key,raw,rev in list(db.execute("select id,state,rev from flows where rev>0 and (body is null or json_extract(body,'$.revision')!=rev)")):
        s=json.loads(raw)
        result=project(s,rev)
        db.execute('update flows set body=? where id=?',(canonical(result).decode(),key))

def project(s,rev):
    result={k:s[k] for k in ('app','job','day','medium','deliveries','quality','changes','retries','reasons','outcome','partial','pending')}
    result.update(schema=FLOW,revision=rev,elapsed_s=(s['last']-s['start'])//1000000,first_pass=first_pass(s))
    return result

def first_pass(s):
    if s['partial'] or s['outcome'] in ('unknown','cancelled') or (s['changes'] and not s['quality']):return None
    return s['outcome']=='accepted' and s['deliveries']==1 and not (s['quality'] or s['retries'])

def report(db):
    recent=[]
    totals=Counter()
    reasons=Counter()
    for raw,rev,sent,state in db.execute('select body,rev,sent,state from flows where body is not null order by rowid desc'):
        d=json.loads(raw)
        # Do not pair a buffered projection with newer local evidence or mark it sent.
        if d['revision']!=rev:d=project(json.loads(state),rev)
        totals['tasks']+=1
        for k in ('deliveries','quality','changes','retries'):totals[k]+=d[k]
        totals[d['outcome']]+=1
        if d['first_pass'] is not None:
            totals['assessed']+=1
            totals['first_pass']+=int(d['first_pass'])
        reasons.update(d['reasons'])
        if len(recent)<15:recent.append(dict(data=d,sent=rev==sent,evidence=evidence.read(db,json.loads(state))))
    return dict(engine=evidence.VERSION,recent=recent,totals=dict(totals),reasons=dict(reasons))

def stream_event(db,app,scope,state,e,record):
    """Supported structured JSONL clients. Never treat tool outputs as user feedback."""
    user=None
    content=None
    event_id=e.get('uuid') or e.get('id')
    if app=='codex':
        p=e.get('payload')
        if e.get('type')!='event_msg' or not isinstance(p,dict):return
        if p.get('type')=='task_started':
            state.pop('flow_id',None)
            state['flow_turn']=mask(db,'codex',p.get('turn_id') or state['offset'])
        elif p.get('type')=='user_message':
            user=p.get('message')
            event_id=state.get('flow_turn')
        elif p.get('type')=='task_complete' and record:
            content=p.get('last_agent_message')
    elif app in ('claude-code','openclaw') and not (e.get('isSidechain') or e.get('isMeta')):
        m=e.get('message')
        if not isinstance(m,dict):return
        c=m.get('content')
        if isinstance(c,list):
            if any(not isinstance(x,dict) or x.get('type')!='text' for x in c):return
            c=' '.join(x.get('text','') for x in c if isinstance(x.get('text'),str))
        if m.get('role')=='user' and e.get('type') in ('user','message'):user=c
        if m.get('role')=='assistant' and record and record[1]['finished']:content=c
    else:return
    at=time.time()
    timestamp=e.get('timestamp')
    if isinstance(timestamp,str):
        try:
            dt=datetime.fromisoformat(timestamp.replace('Z','+00:00'))
            if dt.tzinfo:at=dt.timestamp()
        except (ValueError,OverflowError,OSError):return
    if isinstance(user,str) and user.strip():
        state['flow_id']=mask(db,scope,event_id or state['offset'])
        begin(db,app,scope,state['flow_id'],user,at)
    elif isinstance(content,str) and content.strip() and state.get('flow_id'):
        deliver(db,app,scope,state.pop('flow_id'),at)
