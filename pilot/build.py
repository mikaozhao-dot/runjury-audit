"""Rebuild the standalone offline file using only bundled, redacted input."""
import json
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
S = HERE.parent / 'runjury-audit'
sys.path.insert(0, str(S / 'scripts'))
from contribution import COUNTS, MODELS

def render():
    sample = (S/'assets/sample.csv').read_text(encoding='utf8')
    assert len(sample.splitlines()) == 105 and all(',Gateway,' in s and ',0.01,' in s for s in sample.splitlines()[1:])
    js = (HERE/'app.js').read_text(encoding='utf8').replace('__MODELS__', json.dumps(MODELS)).replace('__DEMO__', json.dumps(sample).replace('<', r'\u003c'))
    js += "\n" + (HERE/"sync.js").read_text(encoding="utf8")
    inputs = ''.join(f'<label>{name}<input type="number" min="0" value="0" required id="{key}Input"></label>' for key,name in zip(COUNTS, ['调用总数','通过','未通过','待评或存疑','失败','其中重试']))
    return (HERE/'page.html').read_text(encoding='utf8').replace('__CONSENT__',(HERE/'consent.html').read_text(encoding='utf8')).replace('__ENABLE__',(HERE/'enable.html').read_text(encoding='utf8')).replace('__SCRIPT__',js).replace('__INPUTS__',inputs)

if __name__ == '__main__':
    (S/'RunJury.html').write_text(render(),encoding='utf8')
