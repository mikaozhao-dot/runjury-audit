"""On-device only. Closed vocabulary, no file identifiers or customer text in events."""
import json
import re
import unicodedata

DDL = """
CREATE TABLE IF NOT EXISTS flow_evidence(
    job TEXT NOT NULL, seq INTEGER NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY(job,seq)
) WITHOUT ROWID;
"""
VERSION='0.8.1'
# A mention is an intent marker, never a verified property of an output.
REQUIREMENTS={
    'swim': r'游泳|游水|自由泳|蛙泳|swimm?\w*',
    'water': r'水花|水面|水波|溅水|splash|water',
    'motion': r'动作|运动|motion|movement',
    'dialogue': r'对白|对话|台词|dialogue',
    'lip_sync': r'口型|口形|lip.sync',
    'continuity': r'连续性|人物一致|continuity|consistent character',
    'camera': r'运镜|推镜|长镜头|camera movement',
    'audio': r'音轨|配音|旁白|voiceover|audio',
    'portrait': r'竖屏|竖版|portrait|9\s*:\s*16',
    'landscape': r'横屏|横版|landscape|16\s*:\s*9',
    'sunset': r'日落|夕阳|sunset',
    'night': r'夜景|夜晚|night scene',
}
CHANGE=re.compile(r'换成|改成|改为|再加|换个|换一个|调成|加上|\b(?:change (?:it |the )|switch to |instead of )')
GUARD=re.compile(r"""[?「」“”"\n]|如果|例如|比如|假如|是否|要是|怎么|请说|他说|上一个任务|另一个|另外|新任务|换个话题|换话题|说点别的|\b(?:new task|if|example|said|suppose|whether)\b""")
NUMBER={'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10,
        'first':1,'second':2,'third':3,'fourth':4,'previous':-1,'上':-1}
PICK=re.compile(r'(?:对比下来|比较下来)?(?:(?:还是)?第[一二三四五六七八九十0-9]+版(?:更)?好[, ]*)?(?:还是)?(?:就用|选用|采用|确定用|用回|选|用)(?:第([一二三四五六七八九十]|[1-9][0-9]{0,2})版|(上)一版)(?:吧|了)?|(?:use|choose|accept) (?:the )?(?:(first|second|third|fourth|previous) version|version ([1-9][0-9]{0,2}))')
REFERENCE=re.compile(r'第[一二三四五六七八九十0-9]+版|上一版|\b(?:first|second|third|fourth|previous) version\b|\bversion \d+')

def classify(text,base):
    result=dict(intent='new',reason=None,defects=[],change=False,reference=None,requirements=[])
    if not isinstance(text,str) or not 0<len(text)<=500:
        return result
    s=unicodedata.normalize('NFKC',text).strip().casefold().rstrip('。!., ')
    # Only an explicit edit outside quoted copy is actionable.
    if re.fullmatch(r'(?:把)?(?:片尾|片头)?(?:字幕|标题|文案|台词)(?:改成|改为|换成)(?:“[^”]+”|「[^」]+」|"[^"]+")',s):
        result.update(intent='change',change=True)
        return result
    if not s or GUARD.search(s) or re.search(r'(?:分析|查看|核对)(?:一下)?(?:报表|财报|账单|后台数据)',s):
        return result
    if re.fullmatch(r'(?:太完美了|(?:夜景)?这版很棒|非常满意)[, ]+(?:就用这版了?|定稿用这版)',s):
        result.update(intent='accept')
        return result
    no=re.fullmatch(r'第([一二三四五六七八九十]|[1-9][0-9]{0,2})版(?:不行|不要了|不合格|不采纳)',s)
    if no:
        n=no[1]
        result.update(intent='reject',reference=int(n) if n.isdigit() else NUMBER[n])
        return result
    m=PICK.fullmatch(s)
    if m:
        n=next(part for part in m.groups() if part)
        result.update(intent='accept',reference=int(n) if n.isdigit() else NUMBER[n])
        return result
    # Unknown references and quoted/conditional decisions never silently bind to latest.
    if REFERENCE.search(s) or re.search(r"不要用|别用|不采用|不要改|不用改|不要修改|别改成|没有问题|没问题了|无需修改|不需要改|\b(?:not approved|do not|don't|no issues|nothing wrong)\b",s):
        return result
    s=re.sub(r'(?:这次)?(?:动作|水花|画面)?(?:不假了|不闪了|不糊了)|\bno (?:flicker|stiffness|distortion)\b','',s)
    # A new creative brief can contain negative examples, not complaints about the previous work.
    if re.match(r'^(?:(?:帮我|请|麻烦)?(?:制作|生成|做|写|创建)(?:一|个|条|段|份|视频|短片)|(?:please )?(?:make|create|generate|write) (?:me )?(?:a |an |one ))',s):
        kind,reason='new',None
    else:
        kind,reason=base(s)
    if kind in ('accept','reject','cancel','retry'):
        result.update(intent=kind)
        return result
    if kind=='new':
        result['requirements']=[key for key,rule in REQUIREMENTS.items() if re.search(rule,s)]
        return result
    clauses=re.split(r'[,;。!、]|(?:顺便|同时|并且|而且)|\band\b',s)
    defects=[]
    for clause in clauses:
        action,label=base(clause.strip())
        if action=='fix' and label not in defects:
            defects.append(label)
    if not defects and reason:
        defects.append(reason)
    change=kind=='change' or bool(CHANGE.search(s))
    if change:
        # Only annotate the request clause, not a complaint about the old output.
        tail=' '.join(CHANGE.split(part)[-1] for part in clauses if CHANGE.search(part))
        result['requirements']=[key for key,rule in REQUIREMENTS.items() if re.search(rule,tail)]
    if defects and re.match(r'^(?:而且|还有|另外还|并且|also |and )',s):
        result['continuation']=True
    result.update(intent='fix' if defects else kind,reason=defects[0] if defects else None,
                  defects=defects,change=change)
    return result

def start(incomplete=False):
    return dict(schema=VERSION,brief=None if incomplete else 1,selected=None,reopened=0,
                incomplete=incomplete,video_model=None,charged_calls=None,net_cost=None)

def append(db,state,event):
    job=state['job']
    db.execute('''INSERT INTO flow_evidence(job,seq,body)
        SELECT ?,COALESCE(max(seq),0)+1,? FROM flow_evidence WHERE job=?''',
        (job,json.dumps(event,separators=(',',':')),job))

def record_feedback(db,state,action,selected=None):
    e=state['evidence']
    target=action.get('resolved') or selected or e['selected'] or state['deliveries']
    prior=e['brief']
    e.setdefault('last_brief',prior)
    if not e['incomplete'] and not state['pending']:
        # Retrieve the brief that actually produced the version the customer picked.
        row=db.execute('''SELECT json_extract(body,'$.brief') FROM flow_evidence
             WHERE job=? AND json_extract(body,'$.event')='delivery'
             AND json_extract(body,'$.version')=?''',(state['job'],target)).fetchone()
        prior=row[0] if row else None
    e['brief']=prior
    terminal=action['intent'] in ('accept','reject','cancel')
    reopened=not terminal and state['outcome']!='unknown'
    if reopened:
        e['reopened']+=1
    e['selected']=selected
    if action['change'] and prior is not None:
        e['last_brief']+=1
        e['brief']=e['last_brief']
    append(db,state,dict(event=action['intent'],target=target,base_brief=prior,
            source='explicit' if terminal else 'local_rule',reopened=reopened,
            defects=action['defects'],next_brief=e['brief'] if action['change'] else None,
            requirements=action['requirements']))

def delivery(state,medium,metadata):
    spec={}
    if medium=='video' and isinstance(metadata,dict):
        for field,limit in [('width',65536),('height',65536),('duration_ms',86400000)]:
            n=metadata.get(field,metadata.get('durationMs') if field=='duration_ms' else None)
            if type(n) is int and 0<n<=limit:
                spec[field]=n
        if state['app'].startswith('antigravity') and type(metadata.get('audio')) is bool:
            spec['audio']=metadata['audio']
    source='observed'
    if spec:
        source='claimed' if state['app']=='muse' else 'probed'
    return dict(event='delivery',version=state['deliveries'],brief=state['evidence']['brief'],
                medium=medium,source=source,spec=spec)

def enrich(db,state,event):
    # A text acknowledgement followed by a video in the same turn is one delivery.
    job=state['job']
    last=db.execute('SELECT seq,body FROM flow_evidence WHERE job=? ORDER BY seq DESC LIMIT 1',(job,)).fetchone()
    if not last:return False
    seq,raw=last
    old=json.loads(raw)
    if old['event']!='delivery' or old['version']!=event['version']:return False
    if old['medium']=='video' and (old['spec'] or not event['spec']):return False
    db.execute('UPDATE flow_evidence SET body=? WHERE job=? AND seq=?',(json.dumps(event),job,seq))
    return True

def read(db,state):
    evidence=state.get('evidence')
    if evidence is None:return None
    rows=db.execute('SELECT body FROM flow_evidence WHERE job=? ORDER BY seq',(state['job'],))
    return dict(evidence,events=[json.loads(row[0]) for row in rows])

def supplement(db,state,action):
    # A second complaint about the same visible delivery is not another failed attempt.
    if not action.get('continuation') or action['change']:
        return False
    job=state['job']
    row=db.execute('SELECT seq,body FROM flow_evidence WHERE job=? ORDER BY seq DESC LIMIT 1',(job,)).fetchone()
    if not row:return False
    seq,raw=row
    prior=json.loads(raw)
    if prior.get('event')!='fix' or prior['target']!=state['deliveries']:
        return False
    prior['defects']=list(dict.fromkeys(prior['defects']+action['defects']))
    db.execute('UPDATE flow_evidence SET body=? WHERE job=? AND seq=?',(json.dumps(prior),job,seq))
    return True
