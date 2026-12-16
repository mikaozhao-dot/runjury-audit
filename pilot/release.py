"""Rebuild the public release from an explicit allow-list with stable ZIP metadata."""
import hashlib
from pathlib import Path
import zipfile
from build import render, S, HERE

root = HERE.parent
dist = root / 'local'
dist.mkdir(exist_ok=True)
assert render() == (S/'RunJury.html').read_text(encoding='utf-8')

def archive(name, files):
    path=dist/name
    with zipfile.ZipFile(path,'w') as z:
        for src,dst in files:
            item=zipfile.ZipInfo(dst,(2026,12,16,0,0,0))
            item.create_system=3
            item.external_attr=(0o100755 if dst.endswith('.command') else 0o100644) << 16
            z.writestr(item,src.read_bytes(),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
    return path

files = 'SKILL.md RunJury.html agents/openai.yaml assets/report.html assets/sample.csv references/events.md references/pilot.md scripts/audit.py scripts/compare_runs.py scripts/contribution.py scripts/sync.py'.split()
files += ['scripts/local_flow.py']
files += ['observer/'+n for n in ['README.md', 'ag_jobs.py', 'ag_signal.py', 'antigravity.py', 'journey.py', 'evidence.py', 'muse.py', 'catalog.py', 'models.json', 'litellm.LICENSE', 'models.dev.LICENSE', 'observe.py', 'task_schema.py', 'runner.py', 'view.py', 'install.py', '安装前请确认.command']]
skill=archive('runjury-audit-0.8.1.zip',[(S/x, 'runjury-audit/'+x) for x in files])
web=archive('RunJury-Web-0.8.1.zip',[(S/'RunJury.html','RunJury.html'),(S/'references/pilot.md','README.txt')])
(root/'docs/runjury-audit.zip').write_bytes(skill.read_bytes())
checks=''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in (skill,web))
(dist/'SHA256SUMS.txt').write_text(checks,encoding='ascii')
(root/'SHA256SUMS.txt').write_text(checks,encoding='ascii')
print(checks)
