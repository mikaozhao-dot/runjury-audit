"""Synthetic observation sequences. No imported customer records or I/O outside test outputs."""
import sys, sqlite3, json,time
from pathlib import Path
base=Path(__file__).resolve().parents[1]/'runjury-audit'
sys.path.insert(0,str(base/'observer'))
import observe,journey,task_schema,ag_jobs
def session():
    global db,now,turn
    if 'db' in globals():db.close()
    db=sqlite3.connect(':memory:')
    observe.init(db);observe.configure(db)
    now=time.time()-1800;turn=0
    observe.meta(db,'flow_since',now-1)
def ask(t,asset=None):
    global turn,now
    now+=5;turn+=1
    journey.begin(db,'muse','room',turn,t,now)
    if asset:give(turn,asset)
    return turn
def give(n,asset=None,meta=None):
    global now
    now+=1
    journey.deliver(db,'muse','room',n,now,'video' if asset else 'reply',asset,meta)
def row():
    journey.refresh(db)
    rows=journey.report(db)['recent']
    for r in rows:task_schema.validate(r['data'])
    return rows[-1]
def ev():return row()['evidence']
def d():return row()['data']
checks=[]
def check(label,observed,expected):
    checks.append({'scenario':label,'observed':observed,'expected':expected,'ok':observed==expected})
def run():
    session()
    ask('做一个视频','a');ask('换成夜景','b');ask('就用第一版');ask('动作太假','c')
    check('回选第一版再修改，反馈对象',ev()['events'][-2]['target'],1)
    check('回选后沿用的需求版本',ev()['events'][-1]['brief'],1)
    session()
    ask('做视频','a');ask('换成夜景','b');ask('就用第一版');ask('就用这版')
    check('回选第一版再说就用这版',ev()['selected'],1)
    session()
    ask('做视频','a');ask('换成夜景','b');ask('就用第一版');ask('换成海边','c')
    check('从第一版分支的新需求有独立序号',ev()['events'][-1]['brief'],3)
    session()
    n=ask('做视频');give(n);ask('就用这版');give(n,'a',dict(durationMs=10000))
    check('明确采用后迟到的视频卡是否归为视频',d()['medium'],'video')
    check('先确认回复后收到卡片，视频验收应保持未知',d()['outcome'] if d()['medium']=='video' else 'no video','unknown')
    session()
    n=ask('做视频');give(n,'a');give(n,'b',dict(durationMs=1234))
    check('同一轮第二个附件不能给首个附件补规格',ev()['events'][-1]['spec'],{})
    session()
    n=ask('做视频');give(n,'a');give(n,'a',dict(durationMs=1234))
    check('同一附件迟到的卡片能补规格',ev()['events'][-1]['spec'],{'duration_ms':1234})
    session()
    ask('做视频','a');ask('换成夕阳','b');ask('还是穿红裙子有海鸥那版好，就用那个')
    check('模糊版本拒绝猜测',d()['outcome'],'unknown')
    session()
    ask('做视频','a');ask('动作太假，顺便换成夕阳','b');ask('就用第一版')
    check('跨版回选不算首次通过',d()['first_pass'],False)
    session()
    ask('做视频','a');m=ask('重试');ask('就用这版');give(m,'b');ask('就用这版')
    check('等待时的无效确认不应丢失下一次确认',d()['outcome'],'accepted')
    session()
    ask('做视频','a');ask('重试','b');ask('就用第三版');ask('就用第一版')
    check('明确更正越界版号后可回选',ev()['selected'],1)
    session()
    ask('做视频','a');ask('就用这版');ask('不用再改了')
    check('已通过后重复表态不重开',d()['outcome'],'accepted')
    session()
    ask('做视频','a');ask('改成夜景','b');ask('算了');ask('就用这版')
    check('撤销任务后泛指不能覆盖取消',d()['outcome'],'cancelled')
    session()
    ask('做视频','a');ask('动作太假','b');ask('电商数据不对，帮我分析报表')
    check('新领域问题避免自动挂到上一条视频',d()['quality'],1)
    session()
    ask('做视频','a');ask('画面太暗，水面不自然，顺便换成夕阳','b')
    check('一条反馈多问题与变更分开计数',[d()['quality'],d()['changes'],sum(d()['reasons'].values())],[1,1,1])
    session()
    ask('做视频','a');ask('动作不自然','b');ask('换成夜景','c');ask('就用第一版')
    check('历史回选保留证据序列',ev()['selected'],1)
    session()
    ask('做视频','a');ask('动作太假','b');ask('就用第一版')
    d()
    # a local reader can race a scan between state commit and projection
    ask('重新生成')
    item=journey.report(db)['recent'][0]
    check('刷新前同一报告的汇总与选中版本相符',item['data']['outcome']=='accepted' and item['evidence']['selected'] is None,False)
    session()
    n=ask('请制作视频')
    journey.begin(db,'muse','room',500,'取消',now+1)
    now_increment(2)
    give(n,'a')
    check('首版交付前取消，迟到卡片不能成为正常未决单',db.execute("select count(*) from flows where json_extract(state,'$.outcome')='unknown' and json_extract(state,'$.deliveries')>0").fetchone()[0],0)
def now_increment(t):
    global now
    now+=t

import unittest
class JourneyChecks(unittest.TestCase):
    def test_feedback(self):
        checks.clear()
        try:
            run()
            self.assertEqual(len(checks), 19)
            for case in checks:
                with self.subTest(case=case['scenario']):
                    self.assertEqual(case['observed'],case['expected'])
        finally:
            db.close()

    def test_unseen_descendant_delays_root_delivery(self):
        from unittest.mock import patch
        from contextlib import closing
        with closing(sqlite3.connect(":memory:")) as db:
            observe.init(db)
            def add(channel, children):
                ctx = dict(job=channel, app="antigravity", last=1, children=children, parent=None,
                           pending=False, background_open=0, background_total=0, errors=0,
                           tool_errors=0, artifact=None,
                           models={"demo":dict(calls=1, tools=0, tokens=0, retries=0, text_replies=1)})
                db.execute("INSERT INTO ag_jobs(channel,turn,day,context) VALUES(?,0,?,?)",
                           (channel,task_schema.today().isoformat(),json.dumps(ctx)))
                db.execute("INSERT INTO ag_signals VALUES(?,0,1,?,'root','idle')",(channel,time.time_ns()))
            add("root",["child"])
            add("child",["pending"])
            with patch.object(journey,"deliver") as deliver:
                ag_jobs.refresh(db,Path("."))
                deliver.assert_not_called()
                phases=[json.loads(row[0])["phase"] for row in db.execute("SELECT body FROM ag_jobs")]
                self.assertEqual(phases,["unconfirmed","unconfirmed"])
                add("pending",[])
                ag_jobs.refresh(db,Path("."))
                deliver.assert_called_once()
