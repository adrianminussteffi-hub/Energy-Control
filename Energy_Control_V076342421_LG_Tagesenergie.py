import argparse, hashlib, pathlib, tempfile, os, shutil, datetime, ast
BASE=pathlib.Path.cwd()
EXPECTED={'lg_collector.py':'d30830392227067f66741689135ca3c90d8849d0890fdfe3737a653053c49a41','device_history.py':'0bd24ec62628055bbf327327cabd81662de152059b4f6f8b60fe2fa21b514ba9'}
HELPER='''"""Validated LG daily energy archive; no cloud requests."""
import hashlib, math, sqlite3
from datetime import datetime, timedelta, timezone
import device_history as h

def parse(payload, lo, hi):
    rows=payload.get("result",{}).get("dataList") if isinstance(payload,dict) and isinstance(payload.get("result"),dict) else None
    if not isinstance(rows,list): return {},0
    values={}; rejected=set(); seen=set()
    for row in rows:
        if not isinstance(row,dict): continue
        s=row.get("usedDate")
        if not isinstance(s,str) or len(s)!=8 or not s.isascii() or not s.isdigit(): continue
        try: day=datetime.strptime(s,"%Y%m%d").date()
        except ValueError: continue
        if not lo<=day<=hi: continue
        if day in seen: rejected.add(day)
        seen.add(day)
        v=row.get("energyUsage")
        if type(v) not in (int,float) or not 0<=v<=240000: rejected.add(day); continue
        values[day]=v
    for day in rejected: values.pop(day,None)
    return values,len(values)

def archive(did, values):
    if not isinstance(did,str) or not did.strip(): return
    key=hashlib.sha256(("lg:"+did).encode()).hexdigest()
    try:
        if not h.DB.is_file(): raise ValueError("archive missing")
        with sqlite3.connect(h.DB,timeout=3) as c:
            if c.execute("PRAGMA user_version").fetchone()[0]!=1: raise ValueError("archive version")
            stamp=datetime.now(timezone.utc).isoformat()
            for day,v in values.items(): h.daily(c,"lg",key,day.isoformat(),v,stamp)
    except (sqlite3.Error,OSError,ValueError,TypeError) as exc:
        print("LG archive warning:",type(exc).__name__)
'''
def selftest():
    # Test the parser without importing the production archive module.
    import sys,types
    old=sys.modules.get('device_history'); sys.modules['device_history']=types.ModuleType('device_history')
    ns={}
    try: exec(HELPER,ns)
    finally:
        if old is None: sys.modules.pop('device_history',None)
        else: sys.modules['device_history']=old
    d=datetime.date(2026,12,19); p=ns['parse']; row={'usedDate':'20261219','energyUsage':1444}
    cases=[([row],1),([row,row],0),([{**row,'energyUsage':0}],1),([{**row,'energyUsage':None}],0),([{**row,'energyUsage':True}],0),([{**row,'energyUsage':-1}],0),([{**row,'energyUsage':float('nan')}],0),([{**row,'energyUsage':float('inf')}],0),([{**row,'energyUsage':240001}],0),([{**row,'usedDate':'20261220'}],0),([{**row,'usedDate':'20260230'}],0),([],0)]
    for rows,n in cases: assert p({'result':{'dataList':rows}},d,d)[1]==n
    print('Parser selftests: 12/12')
def atomic(p,s):
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.lg-update-')
    try:
        with os.fdopen(fd,'w') as f: f.write(s); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--check',action='store_true'); ap.add_argument('--selftest',action='store_true'); args=ap.parse_args(); selftest()
    if args.selftest:return
    for name,digest in EXPECTED.items():
        if hashlib.sha256((BASE/name).read_bytes()).hexdigest()!=digest: raise SystemExit('SHA mismatch: '+name)
    target=BASE/'lg_collector.py'; helper=BASE/'lg_daily_archive.py'
    if helper.exists(): raise SystemExit('Helper already exists')
    if not (BASE/'data/device_history.db').is_file(): raise SystemExit('Archive missing')
    src=target.read_text(); anchor='value, count = extract_energy(usage, days)'
    if src.count(anchor)!=1: raise SystemExit('Anchor mismatch')
    src=src.replace(anchor,'from lg_daily_archive import parse, archive\n            values, count = parse(usage, lo, hi)\n            value = sum(values.values()) if count == days else None\n            archive(did, values)')
    compile(src,str(target),'exec'); compile(HELPER,str(helper),'exec'); print('SHA, anchor, syntax: OK')
    if args.check:return
    backup=BASE/('backup_v076342421_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')); backup.mkdir(mode=0o700); shutil.copy2(target,backup/target.name)
    try: atomic(helper,HELPER); atomic(target,src)
    except BaseException:
        atomic(target,(backup/target.name).read_text()); helper.unlink(missing_ok=True); raise
    print('Installed. Backup:',backup)
if __name__=='__main__':main()
