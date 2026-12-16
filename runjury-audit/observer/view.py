"""Offline view made from local counters only."""
from pathlib import Path
import os,datetime,html,json
from task_schema import separate_replies

def timestamp(value):
    if not value:return '尚无'
    return datetime.datetime.fromtimestamp(int(value)).astimezone().strftime('%m-%d %H:%M:%S')

def job_panel(data):
    phase={'running':'执行中','idle':'执行已停止','background':'后台处理中',
           'interrupted':'执行中断','unconfirmed':'未收到完整停止信号','incomplete':'记录不完整'}
    reviews={'unreviewed':'待验收','direct':'验收通过','edited':'修改后通过','reject':'未通过'}
    rows=[]
    for j in data.get('jobs',[]):
        video=j['media']
        media=('已解码 · '+str(video['duration_ms']/1000)+' 秒 · '+str(video['width'])+' × '+str(video['height'])+
               (' · 有音轨' if video['audio'] else ' · 无音轨')) if video else '未验证成片'
        fields=(j['job'][:10],j['parent'][:10] if j['parent'] else '—',j['app'],phase[j['phase']],
                media,reviews[j['review']] if video else '未验收',
                str(j['background_total']-j['background_open'])+' / '+str(j['background_total']),
                ', '.join(j['models']) or '—',j['calls'],j['tools'],j['tool_errors'],j['retries'],f"{j['tokens']:,}",
                '已送达' if j['sent'] else '待同步')
        if j['app']=='muse':
            detail=j['muse']
            browser=detail['kind']=='browser'
            state={'Running':'浏览器执行中','Completed':'浏览器步骤完成','Superseded':'已被替代',
                   'Cancelled':'已取消','Failed':'浏览器执行失败','Streaming':'回复生成中',
                   'Unknown':'结束未确认'}[detail['state']]
            output={'text_reply':'文字回复','video_attachment':'视频附件','video_card':'视频卡片'}.get(detail.get('output'),'—')
            card=j.get('card')
            if card and detail.get('output')=='video_card':
                output+=f" · {card['durationMs']/1000:g} 秒 · {card['width']} × {card['height']}"
            fields=(j['job'][:10],'—','Muse · 浏览器' if browser else 'Muse · 执行',state,
                    output,'—' if browser else '未验收','—',', '.join(j['models']).replace('muse-spark','Muse Spark') or '—',
                    '—' if browser else j['calls'],'—','—','—','—',fields[-1])
            if browser:fields=fields[:3]+(state+' · '+str(detail['steps'])+' 步',)+fields[4:]
        rows.append('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in fields)+'</tr>')
    heads=('任务编号','父任务','应用','执行状态','交付记录','质量验收','后台返回 / 发起','模型','响应','工具请求','工具异常','显式重试','Token','记录同步')
    if not rows:return '<p>等待 Muse 或反重力新增记录。</p>'
    return ('<h2>最近执行记录 · Muse 与反重力</h2><section><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in heads)+
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table></section>'+
            '<p>Muse 按执行编号分组，浏览器单独列出。视频时长和尺寸来自卡片，尚未解码。模型列显示回复模型，视频生成模型未知。反重力按用户输入分组。每行仅含本任务直接用量。未找到明确关联的独立会话分开列出。后台返回只代表收到了通知。解码通过后仍需质量验收。</p>')

def history_panel(info,names):
    labels={'swim':'游泳','water':'水体交互','motion':'动作','dialogue':'对白','lip_sync':'口型',
            'continuity':'连续性','camera':'运镜','audio':'音频','portrait':'竖屏','landscape':'横屏',
            'sunset':'夕阳','night':'夜景'}
    decisions={'accept':'明确采用','reject':'明确拒绝','cancel':'取消','retry':'重试',
               'change':'变更需求','fix':'反馈问题','request':'初始需求'}
    cards=[]
    for item in info.get('recent',[]):
        e=item.get('evidence')
        if not e:continue
        d=item['data']
        chosen='当前采用第 %s 版'%e['selected'] if e['selected'] else '尚无当前采用版本'
        flags=[chosen]
        if e['incomplete']:flags.append('早期记录不完整')
        if e['reopened']:flags.append('重开 %d 次'%e['reopened'])
        label='　·　'.join([d['app'],d['job'][:8],*flags])
        timeline=[]
        for ev in e['events']:
            parts=[]
            if ev['event']=='delivery':
                parts=['第 %d 版'%ev['version'],'需求 %s'%(ev['brief'] or '未知'),
                       '视频' if ev['medium']=='video' else '回复']
                if ev['spec']:
                    spec=ev['spec']
                    parts.append('卡片标称' if ev['source']=='claimed' else '本机解码')
                    if 'width' in spec and 'height' in spec:parts.append('%d × %d'%(spec['width'],spec['height']))
                    if 'duration_ms' in spec:parts.append('%g 秒'%(spec['duration_ms']/1000))
                    if 'audio' in spec:parts.append('有音轨' if spec['audio'] else '无音轨')
            else:
                if ev.get('reopened'):parts.append('重新打开')
                parts.append(decisions[ev['event']])
                if ev.get('target'):parts.append('针对第 %d 版'%ev['target'])
                if ev.get('defects'):parts.append('、'.join(names[k] for k in ev['defects']))
                if ev.get('next_brief'):parts.append('改为需求 %d'%ev['next_brief'])
                if ev.get('requirements'):parts.append('、'.join(labels.get(k,'其他') for k in ev['requirements']))
            timeline.append('<li>'+html.escape(' · '.join(parts))+'</li>')
        cards.append('<details><summary>'+html.escape(label)+'</summary><ol>'+''.join(timeline)+'</ol></details>')
    return ('<h2>本机版本记录 · 0.8.1</h2><p>仅本机可见。新交付按版编号，反馈指向对应版本。'
            '多项问题可来自同一轮，原有汇总只统计一个主要原因。视频生成模型、调用次数和实扣缺少凭据时均为未知。</p>'
            +('<section>'+''.join(cards)+'</section>' if cards else '<p>等待新增交付，旧版汇总不补造版本记录。</p>'))

def flow_panel(info):
    names={'motion':'动作与形体','physics':'物理表现','audio':'声音与字幕','visual':'画面',
           'continuity':'连贯性','accuracy':'准确性','execution':'执行错误','other':'其他'}
    outcomes={'accepted':'用户明确采用','rejected':'用户明确拒绝','unknown':'待确认','cancelled':'用户取消'}
    t=info.get('totals',{})
    assessed=t.get('assessed',0)
    rate=f"{t.get('first_pass',0)} / {assessed}" if assessed else '—'
    top=f"""<h2>多轮任务分析 · 最近 30 天</h2>
    <section style="padding:16px"><b>{t.get('tasks',0)} 个任务</b>　明确采用 {t.get('accepted',0)}　明确拒绝 {t.get('rejected',0)}　取消 {t.get('cancelled',0)}　待确认 {t.get('unknown',0)}
    <br>质量返工 {t.get('quality',0)} 次　需求变更 {t.get('changes',0)} 次　重新生成 {t.get('retries',0)} 次　首版通过 / 可判断 {rate}</section>"""
    rows=[]
    for item in info.get('recent',[]):
        d=item['data']
        reasons='、'.join(names[k]+' × '+str(n) for k,n in d['reasons'].items())
        status=outcomes[d['outcome']]
        if d['pending'] and d['outcome']=='unknown':status='等待新交付'
        fields=(d['day'],d['job'][:10],d['app'],'视频' if d['medium']=='video' else '回复',
                d['deliveries'],reasons or '—',d['changes'],d['retries'],status,
                '—' if d['first_pass'] is None else ('是' if d['first_pass'] else '否'),
                str(d['elapsed_s'])+' 秒','已送达' if item['sent'] else '待同步')
        rows.append('<tr>'+''.join('<td>'+html.escape(str(x))+'</td>' for x in fields)+'</tr>')
    headings=('起始日期','任务','应用','产出','交付次数','返工原因推测','改需求','重试','用户表态','首版通过','观测跨度','汇总')
    note='<p>本地自动归类，原因和关联可能有误。用户沉默、回复结束、单纯称赞均不算验收。跨度包含用户等待时间。首版统计排除缺失开头、未确认、取消及仅变更需求的任务。交付次数不等于模型调用次数。</p>'
    if not rows:return top+history_panel(info,names)
    return top+'<section><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in headings)+'</tr></thead><tbody>'+''.join(rows)+'</tbody></table></section>'+note+history_panel(info,names)

def render(root,data):
    muse=[r for r in data['today']['rows'] if r['app']=='muse']
    source={'ready':'已连接主对话缓存','absent':'等待主对话缓存','error':'读取异常，等待重试'}.get(data.get('muse_status'),'等待首次扫描')
    count=sum(r['replies'] for r in muse)
    timed=sum(r['timed_replies'] for r in muse)
    avg=('{:.2f} 秒'.format(sum(r['server_ms'] for r in muse)/timed/1000)) if timed else '—'
    models='、'.join(html.escape(r['model'].replace('muse-spark','Muse Spark'))+' × '+str(r['replies']) for r in muse) or '等待新回复'
    names={'codex':'Codex','claude-code':'Claude Code','deepseek-harness':'DeepSeek Harness',
           'openclaw':'OpenClaw','antigravity':'Antigravity','antigravity-cli':'Antigravity CLI','antigravity-ide':'Antigravity IDE'}
    rows=[separate_replies(row) for row in data['today']['rows']]
    masked=len({r['model'] for r in rows if r['model'].startswith('pending-')})
    fields=('finished','aborted','calls','text_replies','interrupted_replies','metered','tokens','input_tokens','output_tokens','cache_read','cache_write','tools','activity')
    total={k:sum(row.get(k,0) for row in rows) for k in fields}
    table=''
    for r in rows:
        if r['app']=='muse':continue
        table+='<tr><th>'+html.escape(names[r['app']])+'</th><td>'+html.escape(r['model'])+'</td>'+''.join(
            '<td>'+('—' if k not in r or (r['app'].startswith('antigravity') and k in ('finished','aborted')) or (k in ('tokens','input_tokens','output_tokens','cache_read','cache_write') and not r['metered']) or (k!='activity' and r['activity'] and not r.get('calls')) else f'{r[k]:,}')+'</td>' for k in fields)+'</tr>'
    if not table:table='<tr><td colspan="15" style="padding:28px;text-align:center">其他应用暂无新增用量。无需打开本页面或手动填写。</td></tr>'
    label='已暂停' if data['paused'] else '等待网络重试' if data['consecutive_failures'] else '有汇总待提交' if data['pending'] else '等待新任务' if not data['confirmed_at'] else '用量汇总已送达'
    page=f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><meta http-equiv="refresh" content="10"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RunJury · 自动回传</title>
<style>*{{box-sizing:border-box}}body{{background:#f5f6f1;color:#122f2a;font:15px/1.6 -apple-system,BlinkMacSystemFont,sans-serif;margin:4% auto;width:min(94%,1120px)}}header,article{{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}}header{{border-bottom:1px solid #b8cdc5;padding-bottom:16px}}b{{font-size:21px}}article{{background:#103e33;color:#f9fffb;padding:25px;border-radius:18px;margin:22px auto}}strong{{font-size:32px;color:#bceb9f;display:block}}article div{{min-width:125px}}section{{background:white;overflow:auto;border:1px solid #dfe7df;border-radius:15px}}table{{width:100%;border-collapse:collapse;white-space:nowrap;text-align:right}}td,th{{padding:13px 14px;border-bottom:1px solid #e3ebe4}}th:first-child{{text-align:left}}p{{color:#446357}}small{{font-size:13px}}h2{{font-size:18px;margin-top:25px}}footer{{padding:15px 0}}details{{padding:12px 16px;border-bottom:1px solid #dae5e0}}summary{{cursor:pointer;font-weight:600}}ol{{color:#29564a;line-height:2}}li::marker{{color:#648c79}}</style>
<header><b>RunJury　任务观察</b><span>{data['today']['day']}　北京时间　·　{label}</span></header>
<article><div>其他应用回合结束<strong>{total['finished']}</strong></div><div>其他应用回合中止<strong>{total['aborted']}</strong></div><div>观测到的 Token<strong>{format(total['tokens'],',') if total['metered'] else '—'}</strong></div><div>工具调用记录<strong>{total['tools']}</strong></div><div>待上传天数<strong>{data['pending']}</strong></div></article>
<p>最后扫描 {timestamp(data['observed_at'])}　 · 　最后回执 {timestamp(data['confirmed_at'])}　 · 　本轮读取异常 {int(data['scan_errors'] or 0)} 份　 · 　反重力累计格式异常 {data['ag_skipped']} 条</p>
<h2>Muse 桌面端 · {source}</h2>
<section style="padding:15px"><b>今日 {count} 条回复</b>　{models}<br>服务端平均处理时间 {avg}（有计时的回复 {timed} 条）　·　Token 与费用未知</section>
<p>回复送达和浏览器步骤完成都不能确认整个任务结束。缓存仅保留近期记录，可能漏记未落盘的活动。</p>
{flow_panel(data.get('journeys',{}))}
{job_panel(data)}
<p>待同步任务 {data.get('job_pending',0)}　 · 　任务回执 {html.escape(data.get('job_receipt') or '尚无')}　 · 　回执仅确认记录送达</p>
<h2>其他应用 · 今日用量</h2>
<p>Antigravity 今日模型响应 <b>{total['calls']:,}</b> 次　 · 　输入 {total['input_tokens']:,}　 · 　输出 {total['output_tokens']:,}　 · 　缓存读写 {total['cache_read']+total['cache_write']:,}</p>
<p>公开模型标识 {data['public_ids']:,} 个　 · 　今日待识别 {masked} 个　 · 　目录同步 {timestamp(data['catalog_synced'])}</p>
<section><table><thead><tr><th>应用</th><th>模型标签</th><th>回合结束</th><th>回合中止</th><th>模型响应</th><th>纯文字回复</th><th>响应中断</th><th>有用量</th><th>Token</th><th>输入</th><th>输出</th><th>缓存读</th><th>缓存写</th><th>工具记录</th><th>活动段</th></tr></thead><tbody>{table}</tbody></table></section>
<h2>数据范围</h2><p>只从启用后的新增记录提取计数。Codex、Claude Code、DeepSeek Harness、OpenClaw 按客户端可识别的回合结束标记统计。Antigravity 桌面、CLI 与 IDE 分开统计模型响应，纯文字回复和中断均只计入响应统计。回合结束和中止栏的横线表示未知。Token 合计包含缓存读写，思考量已包含在输出中。旧版活动段保留。Muse 取主对话中已停止输出且有服务端完成时间的回复，按最终模型标识统计。公开目录外的标识按本机匿名编号 pending 分开统计，目录收录后自动补全。无可用标识时显示 other。</p>
<p>任务结束不代表用户验收通过。未记录的用量无法核实。本页不推算价格或成品质量。每日汇总会更新到 api.runjury.com，按客户端分开，最多保留 30 天。不会发送原文、命令、账本、路径或密钥。</p>
<footer>每 10 秒刷新。暂停、继续、撤回和卸载请使用同目录的快捷命令。暂停后历史数据保持不变。若扫描时间长时间不更新，请检查后台服务状态。</footer></html>"""
    tmp=root/'status.tmp'
    tmp.write_text(page,encoding='utf8')
    os.replace(tmp,root/'回传状态.html')
