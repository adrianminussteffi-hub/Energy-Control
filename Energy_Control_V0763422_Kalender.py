#!/usr/bin/env python3
import argparse, hashlib, os, shutil, tempfile
from pathlib import Path
from datetime import datetime, date, timedelta
p=Path(__file__).resolve().parent/'load_profile.py'
expected='ea9991e57c3e7153edc5f26b23b25dad57fcf100b16781cf4b20464f0941aa6f'
old='def bucket_day(d):return "weekend" if d.weekday()>=5 else"weekday"'
new='''def easter_sunday(year):
    # Gregorian computus (Meeus/Jones/Butcher).
    a=year%19; b,c=divmod(year,100); d,e=divmod(b,4)
    f=(b+8)//25; g=(b-f+1)//3
    h=(19*a+b-d-g+15)%30; i,k=divmod(c,4)
    l=(32+2*e+2*i-h-k)%7; m=(a+11*h+22*l)//451
    month,day=divmod(h+l-7*m+114,31)
    return date(year,month,day+1)

def holiday_name(d):
    fixed={(1,1):"Neujahr",(5,1):"Tag der Arbeit",(10,3):"Tag der Deutschen Einheit",(10,31):"Reformationstag",(12,25):"1. Weihnachtsfeiertag",(12,26):"2. Weihnachtsfeiertag"}
    if d.year>=2023:fixed[(3,8)]="Internationaler Frauentag"
    name=fixed.get((d.month,d.day))
    if name:return name
    offset=(d-easter_sunday(d.year)).days
    return {-2:"Karfreitag",1:"Ostermontag",39:"Christi Himmelfahrt",50:"Pfingstmontag"}.get(offset)

def bucket_day(d):return "weekend" if d.weekday()>=5 or holiday_name(d) else "weekday"'''
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--check',action='store_true'); args=parser.parse_args()
    raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected:raise SystemExit('SHA256 mismatch; no files changed.')
    s=raw.decode('utf-8')
    if s.count(old)!=1:raise SystemExit('Patch anchor mismatch; no files changed.')
    s=s.replace(old,new)
    anchor='"kind":kind,"expected_quarters":n'
    if s.count(anchor)!=1:raise SystemExit('Forecast anchor mismatch; no files changed.')
    s=s.replace(anchor,'"kind":kind,"holiday":holiday_name(d),"expected_quarters":n')
    compile(s,str(p),'exec')
    ns={'date':date,'timedelta':timedelta}; exec(new,ns)
    holidays=['01-01','03-08','03-26','03-29','05-01','05-06','05-17','10-03','10-31','12-25','12-26']
    start=date(2027,1,1); actual=[(start+timedelta(days=i)).isoformat()[5:] for i in range(365) if ns['holiday_name'](start+timedelta(days=i))]
    if actual!=holidays:raise SystemExit('Calendar self-test failed.')
    print('SHA256, patch anchors, syntax and 2027 calendar: OK')
    if args.check:print('Check only; no files changed.');return
    backup=p.parent/('backup_v0763422_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir();shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.load_profile_')
    try:
        with os.fdopen(fd,'wb') as f:f.write(s.encode('utf-8'));f.flush();os.fsync(f.fileno())
        shutil.copymode(p,tmp);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Installed:',p);print('Backup:',backup)
if __name__=='__main__':main()
