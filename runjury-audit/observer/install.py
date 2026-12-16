"""Install only after explicit local consent. No elevated privileges needed."""
import os,sys,shlex,shutil,plistlib,subprocess,tempfile,hashlib,json
from pathlib import Path
os.umask(0o077)
home=Path.home()
base=Path(__file__).resolve().parent
root=home/'.local/share/runjury-audit/task-observer'
agent='com.runjury.audit.monitor'
domain='gui/'+str(os.getuid())
plist=home/'Library/LaunchAgents'/(agent+'.plist')
python=Path(sys.executable)
assert sys.version_info >= (3,9) and sys.platform=='darwin'
print('启用后自动读取指定 AI 客户端新增记录，按天向 api.runjury.com 上传模型和应用标签、任务、模型响应与工具计数、Token 和缓存统计、日期和随机客户端标识。最多保留 30 天，可随时暂停和撤回。详见 README.md。')
print('反重力会添加独立的 PreInvocation 与 Stop 监听。提取回复中直接链接到 Downloads 的 MP4，在本机检查视频，不上传文件、路径或正文。按匿名任务编号同步执行阶段、父任务关联、模型用量、重试数、视频验证和验收状态。')
print('Muse 读取主对话缓存中的结构化记录，上传匿名执行编号、回复次数、交付类别、模型、服务端耗时汇总和独立浏览器子任务的状态与步数。不会上传聊天内容或网址。')
print('0.8 在本地分析新增用户反馈，自动关联同一会话的修改和验收。同步匿名任务交付次数、返工原因类别、需求变更、重试、耗时及用户表态。不会同步原文、文件或链接。')
if not sys.stdin.isatty() or input('同意本机自动采集和上传请输入 YES，直接回车退出。 ').strip()!='YES':
    sys.exit('未安装。')
if root.exists() or plist.exists():sys.exit('已有安装，未覆盖。')
assert root.resolve()==root and plist.resolve()==plist
root.mkdir(mode=0o700,parents=True)
plist.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
for name in ['ag_jobs.py','journey.py','evidence.py','muse.py','ag_signal.py','antigravity.py','catalog.py','models.json','litellm.LICENSE','models.dev.LICENSE','observe.py','task_schema.py','runner.py','view.py']:
    shutil.copyfile(base/name,root/name)
    assert (base/name).read_bytes()==(root/name).read_bytes()
cmd=[str(python),'-I','-B',str(root/'runner.py')]
listener=[str(python),'-I','-B',str(root/'ag_signal.py')]
subprocess.run(cmd+['start'],check=True)
subprocess.run(listener+['enable'],check=True)
for label,action in [('暂停上传和采集','pause'),('继续采集','resume'),('查看状态','status'),('停止并撤回任务汇总','withdraw')]:
    dest=root/(label+'.command')
    text='#!/bin/zsh\nset -e\n'
    if action=='withdraw':text+='read -q "answer?确认撤回此客户端全部自动采集汇总？[y/N] " || exit 0\necho\n'
    text+=shlex.join(cmd+[action])+'\n'
    dest.write_text(text)
    dest.chmod(0o700)
uninstall=root/'卸载并撤回.command'
remove_files = """from pathlib import Path
import sys
root=Path(sys.argv[1])
Path(sys.argv[2]).unlink()
for name in ('engine.sqlite','ag_jobs.py','journey.py','evidence.py','muse.py','ag_signal.py','antigravity.py','catalog.py','models.json','litellm.LICENSE','models.dev.LICENSE','models-cache.json','models-cache.json.tmp','runner.py','view.py','task_schema.py','observe.py','observe.lock','running.lock','paused','state.sqlite','state.sqlite-shm','state.sqlite-wal','service.log','回传状态.html','暂停上传和采集.command','继续采集.command','查看状态.command','停止并撤回任务汇总.command','卸载并撤回.command'):
    if name!='engine.sqlite' or (root/name).is_symlink():(root/name).unlink(missing_ok=True)
if not any(root.iterdir()):root.rmdir()
"""
uninstall.write_text('#!/bin/zsh\nset -e\nread -q "answer?确认卸载并撤回此客户端自动采集的汇总？[y/N] " || exit 0\necho\n'+shlex.join(cmd+['withdraw'])+'\n'+shlex.join(listener+['disable'])+'\n'+shlex.join(['/bin/launchctl','bootout',domain,str(plist)])+'\n'+shlex.join([str(python),'-I','-c',remove_files,str(root),str(plist)])+'\n')
uninstall.chmod(0o700)
with plist.open('xb') as f:
    plistlib.dump(dict(Label=agent,ProgramArguments=cmd+['watch'],RunAtLoad=True,KeepAlive=True,
                       ProcessType='Background',ThrottleInterval=20,StandardErrorPath=str(root/'service.log'),
                       StandardOutPath='/dev/null',Umask=0o077),f)
subprocess.run(['/usr/bin/plutil','-lint',str(plist)],check=True)
subprocess.run(['/bin/launchctl','bootstrap',domain,str(plist)],check=True)
print('安装完成',root)
