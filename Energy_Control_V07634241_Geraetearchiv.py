#!/usr/bin/env python3
"""Additive archive installation; no collector or control changes."""
import argparse, hashlib, os, sqlite3, tempfile
from pathlib import Path
EXPECTED={'lg_collector.py':'d30830392227067f66741689135ca3c90d8849d0890fdfe3737a653053c49a41','lg_cycles.py':'d5c2a432d7aab1c1018b46c15453ed75fc15387749d97186874f860766db4341','tapo_collector.py':'25dcbf6bff4124d982d662d47d06befb91a213f505c42794867a5450d0620120','load_profile.py':'834edebdbddde665d1ba1dff9ddfdc48f21aaa9425dc90dcc3210d0f6a2a1a87'}
MODULE='''"""Device archive schema v1; no automatic collection or control."""
import sqlite3, math, os
from pathlib import Path
from datetime import datetime, date, timezone
DB=Path(__file__).resolve().parent/'data/device_history.db'
SCHEMA="""
CREATE TABLE device_measurements(source TEXT NOT NULL, device_id TEXT NOT NULL, timestamp TEXT NOT NULL, power_w REAL CHECK(power_w BETWEEN 0 AND 10000), today_kwh REAL CHECK(today_kwh BETWEEN 0 AND 240), state TEXT, quality TEXT NOT NULL CHECK(quality IN ('valid','unknown','unsupported')), PRIMARY KEY(source,device_id,timestamp));
CREATE TABLE device_daily_energy(source TEXT NOT NULL, device_id TEXT NOT NULL, day TEXT NOT NULL, energy_wh REAL CHECK(energy_wh BETWEEN 0 AND 240000), observed_at TEXT NOT NULL, PRIMARY KEY(source,device_id,day));
CREATE TABLE device_cycles(source TEXT NOT NULL, device_id TEXT NOT NULL, cycle_id TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL CHECK(end>=start), PRIMARY KEY(source,device_id,cycle_id));
PRAGMA user_version=1;
"""
def utc(s):
    t=datetime.fromisoformat(s)
    if t.tzinfo is None or t.utcoffset() is None: raise ValueError('timezone required')
    return t.astimezone(timezone.utc).isoformat(timespec='microseconds')
def number(v,limit):
    if v is None:return None
    if type(v) not in (int,float) or not 0<=v<=limit or not math.isfinite(v):raise ValueError('invalid measurement')
    return v
def identity(v):
    if not isinstance(v,str) or not v.strip() or len(v)>128:raise ValueError('invalid identity')
    return v
def init(path=DB):
    path=Path(path)
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        with sqlite3.connect(path) as c:c.executescript('BEGIN;'+SCHEMA+'COMMIT;')
    except BaseException:
        path.unlink(missing_ok=True);raise
def measurement(c,source,device_id,timestamp,power_w=None,today_kwh=None,state=None,quality='unknown'):
    if quality not in ('valid','unknown','unsupported'):raise ValueError('quality')
    if quality!='valid' and (power_w is not None or today_kwh is not None):raise ValueError('quality conflict')
    c.execute('INSERT INTO device_measurements VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',(identity(source),identity(device_id),utc(timestamp),number(power_w,10000),number(today_kwh,240),None if state is None else identity(state),quality))
def daily(c,source,device_id,day,energy_wh,observed_at):
    day=date.fromisoformat(day).isoformat()
    c.execute('INSERT INTO device_daily_energy VALUES (?,?,?,?,?) ON CONFLICT(source,device_id,day) DO UPDATE SET energy_wh=excluded.energy_wh, observed_at=excluded.observed_at WHERE excluded.energy_wh IS NOT NULL AND excluded.observed_at>device_daily_energy.observed_at',(identity(source),identity(device_id),day,number(energy_wh,240000),utc(observed_at)))
def cycle(c,source,device_id,cycle_id,start,end):
    a,b=utc(start),utc(end)
    if b<a:raise ValueError('cycle order')
    c.execute('INSERT INTO device_cycles VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING',(identity(source),identity(device_id),identity(cycle_id),a,b))
'''
def test():
    ns={'__file__':str(Path.cwd()/'device_history.py')};exec(compile(MODULE,'device_history.py','exec'),ns)
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'test.db';ns['init'](p)
        with sqlite3.connect(p) as c:
            t='2026-12-21T12:00:00+00:00';m=ns['measurement'];d=ns['daily'];cy=ns['cycle']
            m(c,'tapo','a',t,0,0,'on','valid');m(c,'tapo','a','2026-12-21T13:00:00+01:00',0,0,'on','valid');assert c.execute('SELECT count(*) FROM device_measurements').fetchone()[0]==1
            m(c,'tapo','b',t,state='on',quality='unsupported');assert c.execute('SELECT power_w FROM device_measurements WHERE device_id="b"').fetchone()[0] is None
            for v in (-1,10001,float('nan'),float('inf'),True):
                try:m(c,'tapo','a',t,v,quality='valid')
                except ValueError:pass
                else:raise AssertionError(v)
            d(c,'lg','a','2026-12-20',0,t);d(c,'lg','a','2026-12-20',None,'2026-12-21T13:00:00+00:00');assert c.execute('SELECT energy_wh FROM device_daily_energy').fetchone()[0]==0
            cy(c,'lg','a','1',t,t);cy(c,'lg','a','1',t,t);assert c.execute('SELECT count(*) FROM device_cycles').fetchone()[0]==1
            assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    print('Archiv-Selbsttests bestanden')
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');ap.add_argument('--selftest',action='store_true');a=ap.parse_args();test()
    if a.selftest:return
    for name,digest in EXPECTED.items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=digest:raise SystemExit('Abbruch: SHA256 '+name)
    module=Path('device_history.py');db=Path('data/device_history.db')
    if module.exists() or db.exists() or module.is_symlink() or db.is_symlink():raise SystemExit('Abbruch: Archiv bereits vorhanden')
    print('SHA256 und Zielpfade OK')
    if a.check:return
    os.umask(0o077);ns={'__file__':str(module.resolve())};exec(compile(MODULE,str(module),'exec'),ns)
    with module.open('x') as f:f.write(MODULE)
    try:ns['init'](db)
    except BaseException:module.unlink();raise
    print('Archiv angelegt. Keine Collector- oder Steuerungsänderungen.')
if __name__=='__main__':main()
