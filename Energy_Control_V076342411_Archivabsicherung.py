#!/usr/bin/env python3
import argparse, hashlib, os, sqlite3, tempfile, shutil
from pathlib import Path
from datetime import datetime, timezone, timedelta
EXPECTED='cf06f1d048574673d8ccea94ea5ad22adb3c0fba41a5963fbbd8f3e7462fbc8e'
MODULE='"""Device archive schema v1; no automatic collection or control."""\nimport sqlite3, math, os\nfrom pathlib import Path\nfrom datetime import datetime, date, timezone, timedelta\nDB=Path(__file__).resolve().parent/\'data/device_history.db\'\nSCHEMA="""\nCREATE TABLE device_measurements(source TEXT NOT NULL, device_id TEXT NOT NULL, timestamp TEXT NOT NULL, power_w REAL CHECK(power_w BETWEEN 0 AND 10000), today_kwh REAL CHECK(today_kwh BETWEEN 0 AND 240), state TEXT, quality TEXT NOT NULL CHECK(quality IN (\'valid\',\'unknown\',\'unsupported\')), PRIMARY KEY(source,device_id,timestamp));\nCREATE TABLE device_daily_energy(source TEXT NOT NULL, device_id TEXT NOT NULL, day TEXT NOT NULL, energy_wh REAL CHECK(energy_wh BETWEEN 0 AND 240000), observed_at TEXT NOT NULL, PRIMARY KEY(source,device_id,day));\nCREATE TABLE device_cycles(source TEXT NOT NULL, device_id TEXT NOT NULL, cycle_id TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL CHECK(end>=start), PRIMARY KEY(source,device_id,cycle_id));\nPRAGMA user_version=1;\n"""\ndef utc(s):\n    t=datetime.fromisoformat(s)\n    if t.tzinfo is None or t.utcoffset() is None: raise ValueError(\'timezone required\')\n    return t.astimezone(timezone.utc).isoformat(timespec=\'microseconds\')\ndef number(v,limit):\n    if v is None:return None\n    if type(v) not in (int,float) or not 0<=v<=limit or not math.isfinite(v):raise ValueError(\'invalid measurement\')\n    return v\ndef identity(v):\n    if not isinstance(v,str) or not v.strip() or len(v)>128:raise ValueError(\'invalid identity\')\n    return v\ndef init(path=DB):\n    path=Path(path)\n    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)\n    try:\n        with sqlite3.connect(path) as c:c.executescript(\'BEGIN;\'+SCHEMA+\'COMMIT;\')\n    except BaseException:\n        path.unlink(missing_ok=True);raise\ndef checked_time(s):\n    t=utc(s)\n    if datetime.fromisoformat(t)>datetime.now(timezone.utc)+timedelta(seconds=60):raise ValueError(\'future timestamp\')\n    return t\n\ndef insert_unique(c,table,row,key_count):\n    marks=\',\'.join(\'?\' for _ in row)\n    cur=c.execute(f\'INSERT INTO {table} VALUES ({marks}) ON CONFLICT DO NOTHING\',row)\n    if cur.rowcount==0:\n        keys={\'device_measurements\':(\'source\',\'device_id\',\'timestamp\'),\'device_cycles\':(\'source\',\'device_id\',\'cycle_id\')}[table]\n        where=\' AND \'.join(k+\'=?\' for k in keys)\n        existing=c.execute(f\'SELECT * FROM {table} WHERE {where}\',row[:key_count]).fetchone()\n        if existing is None or tuple(existing)!=row:raise ValueError(\'conflicting duplicate\')\n\ndef measurement(c,source,device_id,timestamp,power_w=None,today_kwh=None,state=None,quality=\'unknown\'):\n    if quality not in (\'valid\',\'unknown\',\'unsupported\'):raise ValueError(\'quality\')\n    if quality!=\'valid\' and (power_w is not None or today_kwh is not None):raise ValueError(\'quality conflict\')\n    if state is not None:identity(state)\n    if quality==\'valid\' and power_w is None and today_kwh is None and (state is None or state.strip().upper() in (\'\',\'UNKNOWN\',\'OFFLINE\',\'UNAVAILABLE\')):raise ValueError(\'no valid data\')\n    row=(identity(source),identity(device_id),checked_time(timestamp),number(power_w,10000),number(today_kwh,240),None if state is None else identity(state),quality)\n    insert_unique(c,\'device_measurements\',row,3)\n\ndef daily(c,source,device_id,day,energy_wh,observed_at):\n    day=date.fromisoformat(day).isoformat()\n    row=(identity(source),identity(device_id),day,number(energy_wh,240000),checked_time(observed_at))\n    c.execute(\'INSERT INTO device_daily_energy VALUES (?,?,?,?,?) ON CONFLICT(source,device_id,day) DO UPDATE SET energy_wh=excluded.energy_wh, observed_at=excluded.observed_at WHERE excluded.energy_wh IS NOT NULL AND (device_daily_energy.energy_wh IS NULL OR excluded.observed_at>device_daily_energy.observed_at)\',row)\n    existing=c.execute(\'SELECT energy_wh,observed_at FROM device_daily_energy WHERE source=? AND device_id=? AND day=?\',row[:3]).fetchone()\n    if row[3] is not None and existing[1]==row[4] and existing[0]!=row[3]:raise ValueError(\'conflicting daily energy\')\n\ndef cycle(c,source,device_id,cycle_id,start,end):\n    a,b=checked_time(start),checked_time(end)\n    if not timedelta(0)<datetime.fromisoformat(b)-datetime.fromisoformat(a)<=timedelta(hours=48):raise ValueError(\'cycle duration\')\n    insert_unique(c,\'device_cycles\',(identity(source),identity(device_id),identity(cycle_id),a,b),3)\n'

def test():
    ns={'__file__':str(Path.cwd()/'device_history.py')};exec(compile(MODULE,'device_history.py','exec'),ns)
    n=0
    def check(v):
        nonlocal n
        if not v:raise AssertionError('Test '+str(n+1))
        n+=1
    def reject(fn,*args,**kw):
        try:fn(*args,**kw)
        except ValueError:check(True)
        else:check(False)
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'test.db';ns['init'](p)
        with sqlite3.connect(p) as c:
            m,d,cy=(ns[k] for k in ('measurement','daily','cycle'))
            t='2020-01-02T12:00:00Z';later='2020-01-02T13:00:00Z';earlier='2020-01-02T11:00:00Z'
            for v in (None,0,10000):check(ns['number'](v,10000)==v)
            for v in (-1,10001,float('nan'),float('inf'),float('-inf'),True,'100',10**500):reject(ns['number'],v,10000)
            check(ns['utc'](t)==ns['utc']('2020-01-02T13:00:00+01:00'))
            reject(ns['utc'],'2020-01-02T12:00:00')
            m(c,'tapo','a',t,0,0,'on','valid');m(c,'tapo','a','2020-01-02T13:00:00+01:00',0,0,'on','valid')
            check(c.execute('SELECT count(*) FROM device_measurements').fetchone()[0]==1)
            reject(m,c,'tapo','a',t,1,0,'on','valid')
            check(c.execute('SELECT power_w FROM device_measurements').fetchone()[0]==0)
            reject(m,c,'tapo','b',t,quality='valid');reject(m,c,'tapo','b',t,state='UNKNOWN',quality='valid')
            m(c,'tapo','b',t,state='on',quality='unsupported');check(c.execute('SELECT power_w FROM device_measurements WHERE device_id="b"').fetchone()[0] is None)
            m(c,'lg','c',t,state='RUNNING',quality='valid');check(True)
            future=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
            reject(m,c,'lg','c',future,state='RUNNING',quality='valid');reject(d,c,'lg','a','2020-01-01',1,future);reject(cy,c,'lg','a','future',t,future)
            for val,stamp,want in [(None,t,None),(1500,earlier,1500),(500,'2020-01-02T10:00:00Z',1500),(None,later,1500),(0,later,0)]:
                d(c,'lg','a','2020-01-01',val,stamp);check(c.execute('SELECT energy_wh FROM device_daily_energy').fetchone()[0]==want)
            reject(d,c,'lg','a','2020-01-01',2,later)
            cy(c,'lg','a','1',t,later);cy(c,'lg','a','1',t,later);check(c.execute('SELECT count(*) FROM device_cycles').fetchone()[0]==1)
            reject(cy,c,'lg','a','1',earlier,later);reject(cy,c,'lg','a','2',t,t);reject(cy,c,'lg','a','2',t,earlier);reject(cy,c,'lg','a','2',t,'2020-01-04T12:00:01Z')
            cy(c,'lg','a','2',t,'2020-01-04T12:00:00Z');check(c.execute('SELECT count(*) FROM device_cycles').fetchone()[0]==2)
            check(c.execute('PRAGMA integrity_check').fetchone()[0]=='ok')
    print(f'Archiv-Regression: {n}/{n} bestanden')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');ap.add_argument('--selftest',action='store_true');a=ap.parse_args();test()
    if a.selftest:return
    p=Path('device_history.py');db=Path('data/device_history.db')
    if p.is_symlink() or db.is_symlink() or not p.is_file() or not db.is_file():raise SystemExit('Abbruch: Zielpfade')
    if hashlib.sha256(p.read_bytes()).hexdigest()!=EXPECTED:raise SystemExit('Abbruch: SHA256 device_history.py')
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as c:
        if c.execute('PRAGMA user_version').fetchone()[0]!=1 or c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise SystemExit('Abbruch: Datenbank')
    print('SHA256, Syntax und Datenbank OK')
    if a.check:return
    os.umask(0o077)
    backup=Path('backup_v076342411_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir(mode=0o700);shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(prefix='.device_history_',dir=p.parent)
    try:
        with os.fdopen(fd,'w') as f:f.write(MODULE);f.flush();os.fsync(f.fileno())
        if hashlib.sha256(p.read_bytes()).hexdigest()!=EXPECTED:raise SystemExit('Abbruch: Datei zwischenzeitlich geändert')
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Archivmodul aktualisiert. Backup:',backup,'| Datenbank unverändert.')
if __name__=='__main__':main()
