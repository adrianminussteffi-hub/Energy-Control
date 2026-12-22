#!/usr/bin/env python3
"""Energy Control V0.76.3.4.6.3 – driftfreier Fronius-Messrhythmus.
Ausschließlich lokaler Fronius-Lesecollector; bestehende Datenbank und Konfiguration bleiben erhalten.
"""
import argparse
import ast
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing

# Original collector fingerprint supplied by the running installation;
# AST comparison ignores whitespace/comments but rejects unrelated code changes.
OLD_SOURCE = '''import json
import time
import sqlite3
import requests
from pathlib import Path
from datetime import datetime, timezone
from statistics import mean

BASE = Path(__file__).resolve().parent
config = json.loads(
    (BASE / "config/fronius.json").read_text()
)

url = (
    f"http://{config['host']}"
    "/solar_api/v1/GetPowerFlowRealtimeData.fcgi"
)

db = sqlite3.connect(BASE / "data/energy.db")

db.execute("""
CREATE TABLE IF NOT EXISTS fronius_minutes (
    timestamp TEXT PRIMARY KEY,
    pv_w REAL,
    house_w REAL,
    grid_w REAL,
    battery_w REAL,
    soc REAL,
    ohmpilot_w REAL,
    water_temp REAL,
    samples INTEGER
)
""")
db.commit()

samples = []
interval = config["poll_interval_seconds"]
storage = config["storage_interval_seconds"]
deadline = time.monotonic() + storage

def average(key):
    values = [
        s[key] for s in samples
        if s[key] is not None
    ]
    return mean(values) if values else None

while True:
    try:
        response = requests.get(
            url, timeout=config["timeout_seconds"]
        )
        response.raise_for_status()
        payload = response.json()

        if payload["Head"]["Status"]["Code"] != 0:
            raise ValueError("Fronius API error")

        data = payload["Body"]["Data"]
        site = data["Site"]
        inverter = next(
            iter(data.get("Inverters", {}).values()), {}
        )
        ohm = next(
            iter(data.get("Smartloads", {})
                .get("Ohmpilots", {}).values()), {}
        )

        load = site.get("P_Load")

        samples.append({
            "pv": site.get("P_PV"),
            "house": -load if load is not None else None,
            "grid": site.get("P_Grid"),
            "battery": site.get("P_Akku"),
            "soc": inverter.get("SOC"),
            "ohmpilot": ohm.get("P_AC_Total"),
            "temp": ohm.get("Temperature")
        })

    except Exception as error:
        print("Fronius:", error, flush=True)

    if time.monotonic() >= deadline:
        if samples:
            db.execute("""
                INSERT INTO fronius_minutes
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                datetime.now(timezone.utc).isoformat(),
                average("pv"),
                average("house"),
                average("grid"),
                average("battery"),
                average("soc"),
                average("ohmpilot"),
                average("temp"),
                len(samples)
            ))
            db.commit()
            print("Gespeichert:", len(samples),
                  "Messwerte", flush=True)
        samples.clear()
        deadline = time.monotonic() + storage

    time.sleep(interval)
'''

COLLECTOR = r'''#!/usr/bin/env python3
"""Energy Control Fronius-Collector: UTC-Minutenraster, V0.76.3.4.6.3.
Nur Solar-API-Lesezugriffe; ein Datensatz je abgeschlossener Minute.
Keine interpolierten Messwerte, keine Backfills und keine Steuerbefehle.
"""
import argparse
import json
import math
import signal
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

BASE=Path(__file__).resolve().parent
CADENCE=5
WINDOW=60
MAX_START_DELAY=1.0
CLOCK_STEP=2.0
KEYS=("pv","house","grid","battery","soc","ohmpilot","temp")
CORE=KEYS[:4]


def finite(v):return type(v) in (float,int) and math.isfinite(v)
def optional(v):return v if finite(v) else None
def iso(t):return datetime.fromtimestamp(t,timezone.utc).isoformat()
def epoch(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError("Missing timezone")
    return d.timestamp()
def next_boundary(t,step):return (math.floor(t/step)+1)*step


def extract(payload):
    if payload["Head"]["Status"]["Code"]!=0:raise ValueError("Fronius API error")
    data=payload["Body"]["Data"]
    site=data["Site"]
    inverter=next(iter((data.get("Inverters") or {}).values()),{})
    ohm=next(iter(((data.get("Smartloads") or {}).get("Ohmpilots") or {}).values()),{})
    load=site.get("P_Load")
    soc=optional(inverter.get("SOC"))
    sample={"pv":site.get("P_PV"),"house":-load if finite(load) else None,
            "grid":site.get("P_Grid"),"battery":site.get("P_Akku"),
            "soc":soc if soc is not None and 0<=soc<=100 else None,
            "ohmpilot":optional(ohm.get("P_AC_Total")),"temp":optional(ohm.get("Temperature"))}
    if not valid_core(sample):raise ValueError("Incomplete core power measurements")
    return sample


def valid_core(s):
    return isinstance(s,dict) and all(finite(s.get(k)) for k in CORE) and s["pv"]>=0 and s["house"]>=0


class MinuteGrid:
    """Fixed wall-time grid; overdue slots are skipped, not caught up."""
    def __init__(self,now,last_end=None):
        self.start=next_boundary(max(now,last_end if last_end is not None else now),WINDOW)
        self.next_poll=self.start
        self.samples={}
    @property
    def end(self):return self.start+WINDOW
    def advance(self,now):
        if now<self.end:return None
        result=(self.end,list(self.samples.values()))
        # If several whole windows passed, never fabricate records for them.
        self.start=math.floor(now/WINDOW)*WINDOW
        self.next_poll=max(self.next_poll,self.start)
        self.samples={}
        return result
    def due(self,now):
        if now<self.start or now<self.next_poll or now>=self.end:return None
        slot=math.floor(now/CADENCE)*CADENCE
        if slot<self.next_poll:return None
        self.next_poll=slot+CADENCE
        return slot if now-slot<=MAX_START_DELAY else None
    def accept(self,slot,sample,started,finished):
        if (slot in self.samples or not self.start<=slot<self.end or slot%CADENCE!=0
                or not slot<=started<=slot+MAX_START_DELAY or not started<=finished<self.end
                or not valid_core(sample)):
            return False
        self.samples[slot]=sample
        return True


def averages(samples):
    return tuple(math.fsum(v)/len(v) if (v:=[s[k] for s in samples if finite(s.get(k))]) else None for k in KEYS)


def persist(db,end,samples):
    if not samples:
        print("Keine Messwerte:",iso(end),flush=True);return False
    if len(samples)>WINDOW//CADENCE or not all(valid_core(s) for s in samples):
        raise ValueError("Invalid measurement bucket")
    cur=db.execute("""INSERT OR IGNORE INTO fronius_minutes
        (timestamp,pv_w,house_w,grid_w,battery_w,soc,ohmpilot_w,water_temp,samples)
        VALUES (?,?,?,?,?,?,?,?,?)""",(iso(end),*averages(samples),len(samples)))
    db.commit()
    if cur.rowcount:
        print("Gespeichert:",len(samples),"Messwerte | Minutenende:",iso(end),flush=True)
        return True
    print("Vorhandenen Minutenwert beibehalten:",iso(end),flush=True);return False


def last_timestamp(db):
    r=db.execute("SELECT timestamp FROM fronius_minutes ORDER BY timestamp DESC LIMIT 1").fetchone()
    return epoch(r[0]) if r else None


def clock_jump(wall,mono,prev_wall,prev_mono):
    return abs((wall-prev_wall)-(mono-prev_mono))>CLOCK_STEP


def validate_config(c):
    if c.get("poll_interval_seconds")!=CADENCE or c.get("storage_interval_seconds")!=WINDOW:
        raise ValueError("Expected existing 5 s / 60 s collector intervals")
    if not isinstance(c.get("host"),str) or not c["host"].strip() or not finite(c.get("timeout_seconds")) or c["timeout_seconds"]<=0:
        raise ValueError("Invalid existing collector configuration")


def run():
    import requests
    c=json.loads((BASE/"config/fronius.json").read_text())
    validate_config(c)
    url=f"http://{c['host']}/solar_api/v1/GetPowerFlowRealtimeData.fcgi"
    dbpath=(BASE/"data/energy.db").resolve().as_uri()+"?mode=rw"
    stopping=[False]
    def stop(signum,frame):stopping[0]=True
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    with closing(sqlite3.connect(dbpath,uri=True,timeout=5)) as db, requests.Session() as session:
        # Existing table and configuration are used unchanged.
        db.execute("SELECT timestamp,pv_w,house_w,grid_w,battery_w,soc,ohmpilot_w,water_temp,samples FROM fronius_minutes LIMIT 0")
        last_end=last_timestamp(db)
        wall_previous,mono_previous=time.time(),time.monotonic()
        scheduler=MinuteGrid(wall_previous,last_end)
        print("Fronius: UTC-Minutenraster | erster vollständiger Messbeginn:",iso(scheduler.start),flush=True)
        while not stopping[0]:
            wall,mono_now=time.time(),time.monotonic()
            if clock_jump(wall,mono_now,wall_previous,mono_previous):
                scheduler=MinuteGrid(wall,last_end)
                print("Fronius: Systemuhrsprung; laufende Minute verworfen, neues Raster.",flush=True)
            wall_previous,mono_previous=wall,mono_now
            done=scheduler.advance(wall)
            if done is not None:
                end,samples=done
                try:
                    if persist(db,end,samples):last_end=end
                except (sqlite3.Error,ValueError) as e:
                    db.rollback();print("Fronius: Minutenwert nicht gespeichert:",type(e).__name__,flush=True)
                # Writing may delay the next tick; use actual time, not the pre-write time.
                continue
            slot=scheduler.due(wall)
            if slot is not None:
                started=time.time();start_mono=time.monotonic()
                if slot<=started<=slot+MAX_START_DELAY and not stopping[0]:
                    try:
                        with session.get(url,timeout=c["timeout_seconds"]) as response:
                            response.raise_for_status();sample=extract(response.json())
                        finished=time.time();finish_mono=time.monotonic()
                        if clock_jump(finished,finish_mono,started,start_mono):
                            scheduler=MinuteGrid(finished,last_end)
                            print("Fronius: Uhrsprung während Abfrage; laufende Minute verworfen.",flush=True)
                        elif not scheduler.accept(slot,sample,started,finished):
                            print("Fronius: verspäteten Messwert verworfen.",flush=True)
                    except (requests.RequestException,ValueError,TypeError,KeyError,AttributeError) as e:
                        print("Fronius: Abfrage ohne gültigen Messwert:",type(e).__name__,flush=True)
                continue
            remaining=scheduler.next_poll-time.time()
            if remaining>0:time.sleep(min(remaining,1.0))
        print("Fronius: Collector beendet; unvollständige laufende Minute nicht gespeichert.",flush=True)


def self_test():
    s={"pv":100.0,"house":300.,"grid":200.,"battery":0.,"soc":50.,"ohmpilot":0.,"temp":40.}
    tests=[]
    def check(name,ok):tests.append((name,bool(ok)))
    g=MinuteGrid(1)
    check("Wait for first full window",g.start==60 and g.due(59.99) is None)
    for t in range(60,120,5):
        slot=g.due(t+.1);assert slot==t;assert g.accept(slot,s,t+.1,t+.25)
    end,data=g.advance(120.0);check("Exactly twelve measured samples",end==120 and len(data)==12)
    check("Next fixed UTC boundary",g.start==120 and g.due(120.1)==120)
    check("Missed ticks not caught up",g.due(131.5) is None and g.next_poll==135)
    a=g.due(135.1);check("One accepted sample per tick",g.accept(a,s,135.1,135.2) and not g.accept(a,s,135.1,135.2))
    a=g.due(175.1);check("Cross-boundary response rejected",not g.accept(a,s,175.1,180.1))
    end,data=g.advance(240.2);check("No synthetic missing windows",end==180 and len(data)==1 and g.start==240)
    check("Restart after last recorded timestamp",MinuteGrid(90,123.4).start==180)
    check("Clock jump detected",clock_jump(116,102,100,100) and not clock_jump(105.4,105.3,100,100))
    g2=MinuteGrid(1);complete=0
    for t in range(60,60+1440*60+1,5):
        done=g2.advance(t+.3)
        if done:
            assert done[0]==60+60*(complete+1) and len(done[1])==12;complete+=1
        slot=g2.due(t+.3)
        if slot is not None:assert g2.accept(slot,s,t+.31,t+.8)
    check("1440 stable minute boundaries with response delay",complete==1440)
    check("Incomplete core sample rejected",not valid_core({**s,"pv":None}))
    check("Optional sensor may be absent",averages([{**s,"temp":None}])[-1] is None)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE fronius_minutes(timestamp TEXT PRIMARY KEY,pv_w REAL,house_w REAL,grid_w REAL,battery_w REAL,soc REAL,ohmpilot_w REAL,water_temp REAL,samples INTEGER)")
        first=persist(db,120,[s]*12);dup=persist(db,120,[{**s,"pv":999.}]*8)
        check("Existing minute not overwritten",first and not dup and db.execute("SELECT pv_w,samples FROM fronius_minutes").fetchone()==(100.,12))
        check("Empty minute not invented",not persist(db,180,[]) and db.execute("SELECT COUNT(*) FROM fronius_minutes").fetchone()[0]==1)
    for name,ok in tests:print("OK" if ok else "FAIL","|",name)
    if not all(ok for _,ok in tests):raise AssertionError("Fronius scheduler self-test failed")
    print("Fronius-Messrhythmus:",len(tests),"von",len(tests),"Tests erfolgreich. Keine Netzabfrage oder Steuerung im Test.")


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");args=p.parse_args()
    if args.self_test:self_test()
    else:run()


if __name__=="__main__":main()
'''


def fingerprint(source):return hashlib.sha256(ast.dump(ast.parse(source),include_attributes=False).encode()).hexdigest()


def install(base,check=False):
    p=base/'fronius_collector.py'
    data=base/'data/energy.db';config=base/'config/fronius.json'
    if p.is_symlink() or not p.is_file() or not data.is_file() or not config.is_file():raise ValueError('Erwartete Energy-Control-Dateien fehlen.')
    previous=p.read_bytes();new=COLLECTOR.encode('utf-8')
    compile(new,p.name,'exec')
    if previous==new:print('Driftfreier Messrhythmus bereits installiert. Keine Änderungen.');return
    if fingerprint(previous.decode('utf-8'))!=fingerprint(OLD_SOURCE):raise ValueError('Ausgangscollector weicht von geprüftem Stand ab; nichts ersetzt.')
    c=json.loads(config.read_text())
    if c.get('poll_interval_seconds')!=5 or c.get('storage_interval_seconds')!=60:raise ValueError('Messintervalle weichen von 5/60 Sekunden ab.')
    with closing(sqlite3.connect(data.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('SELECT timestamp,pv_w,house_w,grid_w,battery_w,soc,ohmpilot_w,water_temp,samples FROM fronius_minutes LIMIT 0')
    if check:print('Ausgangscollector, Konfiguration und Datenbankschema bestätigt. Keine Änderungen.');return
    mode=stat.S_IMODE(p.stat().st_mode)
    backup=p.with_name(p.name+'.pre_v0763463_'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    fd,tmp=tempfile.mkstemp(prefix='.'+p.name+'.',dir=base)
    try:
        with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode)
        if p.read_bytes()!=previous:raise RuntimeError('Collector parallel geändert.')
        shutil.copy2(p,backup)
        if backup.read_bytes()!=previous or p.read_bytes()!=previous:raise RuntimeError('Sicherungsprüfung fehlgeschlagen oder parallele Änderung.')
        os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)
    print('Energy Control V0.76.3.4.6.3 – Fronius-Messrhythmus vorbereitet.')
    print('Sicherung:',backup)
    print('Keine Änderung an Messdatenbank, Konfiguration, API oder anderen Diensten.')
    print('Selbsttest und gezielter Fronius-Collector-Neustart folgen separat.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true');args=p.parse_args()
    try:install(Path.cwd(),args.check)
    except (OSError,ValueError,RuntimeError,SyntaxError,sqlite3.Error) as e:p.exit(1,'Abbruch: '+str(e)+'\n')


if __name__=='__main__':main()
