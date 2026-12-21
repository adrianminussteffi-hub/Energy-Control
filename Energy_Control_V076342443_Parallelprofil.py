"""Guarded installation of optional LG filter and read-only comparison."""
from pathlib import Path
import hashlib, os, shutil, tempfile
ROOT=Path.cwd()
EXPECTED={'load_profile.py':'834edebdbddde665d1ba1dff9ddfdc48f21aaa9425dc90dcc3210d0f6a2a1a87','consumer_activity.py':'f4df48477a38bc723811a4648e2eac4491481cc4292188923b6a3949d9ffd0c0'}
COMPARISON='''"""Experimental parallel load profile; no control or persistent writes."""
from datetime import datetime, timezone
import json
import load_profile as lp
import consumer_activity as ca

def compare(now=None):
    now=now or datetime.now(timezone.utc)
    house,ev=lp.read_rows(now)
    raw=ca.read(now)
    profiles={k:ca.IntervalIndex(raw.get(k,[])) for k in ('washer','dryer')}
    a=lp.summarize(house,ev,now)
    b=lp.summarize(house,ev,now,activity_filter=lambda begin,end:ca.combined(profiles,begin,end))
    counts=b['stats']
    n=a['stats']['usable_minutes']
    assert n==sum(counts[k] for k in ('lg_inactive_minutes','lg_active_minutes','lg_unknown_minutes'))
    assert counts['usable_minutes']==counts['lg_inactive_minutes']
    counts['lg_coverage_pct']=round(100*(counts['lg_inactive_minutes']+counts['lg_active_minutes'])/n,2) if n else None
    for kind in ('weekday','weekend'):
        for x,y in zip(a['profiles'][kind]['quarters'],b['profiles'][kind]['quarters']):
            y['profile_difference_w']=round(y['w']-x['w'],1) if x['ready'] and y['ready'] else None
    return {'baseline':a,'filtered':b,'scope':'LG activity inferred; dishwasher unobserved; experimental only'}

if __name__=='__main__':
    d=compare()
    print(json.dumps({k:{'status':d[k]['status'],'stats':d[k]['stats'],'profiles':{p:{x:v for x,v in q.items() if x!='quarters'} for p,q in d[k]['profiles'].items()}} for k in ('baseline','filtered')},indent=2,allow_nan=False))
'''
def replace_once(s,a,b):
    if s.count(a)!=1: raise ValueError('anchor mismatch: '+a)
    return s.replace(a,b,1)
def main():
    for name,digest in EXPECTED.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest: raise SystemExit('SHA mismatch: '+name)
    p=ROOT/'load_profile.py'; target=ROOT/'load_profile_comparison.py'; backup=ROOT/'load_profile_pre_parallel.py'
    if target.exists() or backup.exists(): raise SystemExit('Existing target or backup; no changes')
    s=p.read_text()
    s=replace_once(s,'def summarize(house,ev,now):','def summarize(house,ev,now,*,activity_filter=None):')
    s=replace_once(s,'    values=[]\n    buckets=defaultdict(list)','    if activity_filter is not None:\n        stats.update(lg_inactive_minutes=0,lg_active_minutes=0,lg_unknown_minutes=0)\n    values=[]\n    buckets=defaultdict(list)')
    s=replace_once(s,'        values.append(float(h))','        if activity_filter is not None:\n            state=activity_filter(t-timedelta(seconds=60),t)\n            if state not in ("inactive","active","unknown"):state="unknown"\n            stats["lg_"+state+"_minutes"]+=1\n            if state!="inactive":continue\n        values.append(float(h))')
    compile(s,str(p),'exec'); compile(COMPARISON,str(target),'exec')
    import sys
    if '--check' in sys.argv: print('SHA, anchors and syntax OK; no changes'); return
    shutil.copy2(p,backup)
    def atomic(path,content,mode):
        fd,tmp=tempfile.mkstemp(dir=ROOT)
        try:
            with os.fdopen(fd,'w') as f:f.write(content);f.flush();os.fsync(f.fileno())
            os.chmod(tmp,mode);os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    try:
        atomic(target,COMPARISON,0o644)
        atomic(p,s,backup.stat().st_mode & 0o777)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    print('Installed; backup:',backup.name)
if __name__=='__main__':main()
