"""Generate the separately distributed, opt-in network-enabled pilot."""
from build import HERE,render
from zipfile import ZipFile, ZIP_DEFLATED
prompt = """<hr><h3>受邀提交给 RunJury</h3>
<p>仅向 https://api.runjury.com 发送上方 JSON 和试用码，用于内部评测。网络服务可见 IP。每个码只接收一份汇总，自发码日起最多保留 30 天。请保存试用码及回执以便撤回。无需发送原始文件。</p>
<label>试用码　<input id="invite" type="password" autocomplete="off" placeholder="邀请人私发的试用码"></label>
<label><input id="agree" type="checkbox"> 我有权分享并自愿提交以上汇总。</label>
<button id="send" class="primary">确认提交一次</button><p id="sent" style="overflow-wrap:anywhere" role="status"></p>"""
withdraw="""<details><summary>凭试用码和回执撤回已提交的数据</summary>
<p>撤回会删除接收库里的这份汇总，并使试用码失效。单独私发的聊天附件和已导出的副本需要联系邀请人清理。</p>
<div class="controls"><input type="password" autocomplete="off" id="deleteCode" aria-label="原试用码" placeholder="原试用码"><input id="receipt" aria-label="回执" placeholder="64 位回执"></div>
<p><label><input type="checkbox" id="allowDelete"> 确认撤回，操作无法撤销</label></p>
<button id="withdraw">撤回这份汇总</button><p role="status" id="deleted"></p></details>"""
page=render().replace("connect-src 'none'", "connect-src https://api.runjury.com")
page=page.replace('本地体验版','受邀体验版').replace('本地运行　不联网','本地分析　自愿提交')
page=page.replace('页面不发送网络请求，不写入本地存储。','分析在本地进行，只有你确认提交或撤回时才向 RunJury 接口发送请求。').replace('工具不会替你发送。若愿意参与试用，请仅将汇总文件私发给邀请人，供 RunJury 内部验证成本与效果。','你可以仅保存到电脑，也可以在下方自愿提交给 RunJury。')
page=page.replace('聊天附件需单独清理。</p>','聊天附件需单独清理。</p>'+prompt)
page=page.replace('<details id="manualBox">',withdraw+'<details id="manualBox">')
page=page.replace('function preview(){',"""function preview(){
  $('agree').checked=false;$('sent').textContent='';""")
page=page.replace("generation++;state=null;","$('agree').checked=false;$('invite').value='';$('sent').textContent='';generation++;state=null;")
page=page.replace('</script></body>', (HERE/'invite.js').read_text(encoding='utf8')+'\n</script></body>')
out=HERE.parent/'local'
out.mkdir(exist_ok=True)
name='RunJury-Invite-0.3.1.html'
(out/name).write_text(page,encoding='utf8')
with ZipFile(out/'RunJury-Invite-0.3.1.zip','w',ZIP_DEFLATED) as z:
    z.write(out/name,name)
