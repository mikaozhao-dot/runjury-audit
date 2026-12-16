"""Only reviewed public feeds define literal labels. Private IDs never leave the device."""
import hashlib, hmac, json, os, re, secrets
from pathlib import Path

ID = re.compile(r'[a-z0-9][a-z0-9._:+/~-]{1,127}')
MASK = re.compile(r'pending-[0-9a-f]{32}')
BAD = re.compile(r'//|\.\.|:/(?:/)?|(?:^|/)(?:sk-|ghp_|github_pat_|akia|xox[baprs]-|pending-)|[a-z0-9]{40,}')
CACHE = 'models-cache.json'
LIMIT = 5_000_000
PUBLIC = frozenset()
_key = secrets.token_bytes(32)

def normalize(value):
    if not isinstance(value,str) or not 2<=len(value)<=132 or not value.isascii():
        return None
    value=value.strip().lower()
    if not ID.fullmatch(value) or BAD.search(value):
        return None
    return value

def checked(values):
    if (not isinstance(values,list) or not 1000<=len(values)<=50000 or
            any(normalize(v)!=v or not v or v=='other' for v in values) or len(set(values))!=len(values)):
        raise ValueError('invalid model catalog')
    return frozenset(values)

def load(path):
    if path.is_symlink() or path.stat().st_size>LIMIT:
        raise ValueError('invalid catalog file')
    return checked(json.loads(path.read_bytes()))

def install(values,root):
    global PUBLIC
    merged=PUBLIC | checked(values)
    data=json.dumps(sorted(merged),separators=(',',':')).encode()
    if len(merged)>50000 or len(data)>LIMIT:
        raise ValueError('catalog too large')
    temp=root/(CACHE+'.tmp')
    temp.unlink(missing_ok=True)
    with temp.open('xb') as f:
        f.write(data)
    os.replace(temp,root/CACHE)
    PUBLIC=merged

def restore(root):
    global PUBLIC
    try:
        PUBLIC=PUBLIC | load(root/CACHE)
    except (OSError,ValueError,TypeError,RecursionError):
        pass

def use_key(key):
    global _key
    _key=key

def mask(value):
    return 'pending-'+hmac.new(_key,value.encode(),'sha256').hexdigest()[:32]

def resolve(value):
    name=normalize(value)
    if not name or name=='other':
        return 'other'
    return name if name in PUBLIC else mask(name)

def allowed(name):
    return isinstance(name,str) and (name=='other' or name in PUBLIC or bool(MASK.fullmatch(name)))

seed=Path(__file__).with_name('models.json')
if seed.exists():
    PUBLIC=load(seed)
