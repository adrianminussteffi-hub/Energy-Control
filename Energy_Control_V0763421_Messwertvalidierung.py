#!/usr/bin/env python3
import hashlib, pathlib, sys, shutil, tempfile, os
from datetime import datetime
p=pathlib.Path('load_profile.py'); raw=p.read_bytes()
assert hashlib.sha256(raw).hexdigest()=='70c4033df8ac585cf0b61f74bc62b80394b223d1f041764a82f22191091cb585', 'SHA256 mismatch'
s=raw.decode()
def replace(a,b):
 global s
 if s.count(a)!=1: raise RuntimeError('Patch anchor mismatch: '+a[:80])
 s=s.replace(a,b)
replace('    evs=[]\n','''    ev_groups=defaultdict(list)
    oh_active=[]
    oh_invalid=[]
    for stamp,h,oh,samples in house:
        try:
            t=instant(stamp)
            if not start<=t<=now:continue
            if not valid(oh) or oh>10000:oh_invalid.append(t.timestamp())
            elif oh>ACTIVE_W:oh_active.append(t.timestamp())
        except (ValueError,TypeError,OverflowError):continue
    oh_active.sort();oh_invalid.sort()
''')
replace('            if t<=now and valid(p):evs.append((t.timestamp(),float(p)))','''            if t<=now:ev_groups[t.timestamp()].append(p)''')
replace('    evs.sort()','''    evs=[];ev_invalid=[]
    for t,ps in ev_groups.items():
        if all(valid(p) and p<=12000 for p in ps) and all(p==ps[0] for p in ps):
            evs.append((t,float(ps[0])))
        else:ev_invalid.append(t)
    evs.sort();ev_invalid.sort()''')
replace('    valid_stamps=[]','    valid_stamps=[]\n    conflicts=set()')
replace('        if prev is None or rating>prev[3]:\n            unique[center]=(t,h,oh,rating)','''        if prev is not None and (prev[1:]!=(h,oh,rating) or type(samples) is not int):
            conflicts.add(center)
        if prev is None or rating>prev[3]:
            unique[center]=(t,h,oh,rating)''')
replace('        if not valid(h) or not valid(oh) or samples<MIN_SAMPLES:','''        if center in conflicts or not valid(h) or h>30000 or not valid(oh) or oh>10000 or not MIN_SAMPLES<=samples<=60:''')
replace('        if oh>ACTIVE_W:\n','''        x=t.timestamp()
        def nearby(seq):
            return bisect.bisect_left(seq,x-90)<bisect.bisect_right(seq,x+90)
        if nearby(oh_invalid) or nearby(ev_invalid):
            stats["excluded_missing"]+=1;continue
        if oh>ACTIVE_W or nearby(oh_active):
''')
replace('    return type(v) in (float,int) and math.isfinite(v) and v>=0','''    try:return type(v) in (float,int) and math.isfinite(v) and v>=0
    except OverflowError:return False''')
compile(s,str(p),'exec')
print('SHA256, patch anchors and syntax: OK')
if '--check' in sys.argv:
 print('Check only; no files changed.');sys.exit(0)
b=pathlib.Path('backup_v0763421_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));b.mkdir();shutil.copy2(p,b/p.name)
fd,tmp=tempfile.mkstemp(dir='.',prefix='.load-profile-')
try:
 with os.fdopen(fd,'w') as f:f.write(s);f.flush();os.fsync(f.fileno())
 os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
finally:
 if os.path.exists(tmp):os.unlink(tmp)
print('Installed. Backup:',b.resolve())
