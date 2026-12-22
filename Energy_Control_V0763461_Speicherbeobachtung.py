#!/usr/bin/env python3
"""Energy Control: technische Erweiterung V0.76.3.4.6.1.
Installiert ausschließlich einen lesenden Speicher-/Fahrzeug-Beobachter und
seine systemd-Vorlagen. Die Dashboard-Version und API bleiben unverändert.
"""
from pathlib import Path
import argparse
import os
import pwd
import re
import sqlite3
import tempfile
from contextlib import closing

MODULE = r'''#!/usr/bin/env python3
"""EV-Speicherbeobachtung: Minutenmittelwerte, keine Steuerung, kein Ist-Strompfadnachweis."""
import argparse
import bisect
from datetime import datetime, timezone, timedelta
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing

BASE = Path(__file__).resolve().parent
DB = BASE / "data/energy.db"
REPORT = BASE / "data/ev_storage_observation.json"
ACTIVE_W = 500.0
DISCHARGE_W = 100.0
EXCESS_MARGIN_W = 200.0
MATCH_SEC = 45.0
FRESH_SEC = 180.0
FUTURE_SEC = 15.0
WINDOW_DAYS = 7


def finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def epoch(value):
    d = datetime.fromisoformat(value)
    if d.tzinfo is None:
        raise ValueError("Naive measurement timestamp")
    return d.timestamp()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def timed(rows, now):
    result = []
    skipped = 0
    for row in rows:
        try:
            t = epoch(row[0])
            if not now-WINDOW_DAYS*86400 <= t <= now+FUTURE_SEC:
                raise ValueError("Outside observation window")
            result.append((t, *row[1:]))
        except (ValueError, TypeError, IndexError, OverflowError):
            skipped += 1
    result.sort(key=lambda r:r[0])
    return result, skipped


def assess(fr, wp):
    """The residual is a hypothetical AC house demand, not a Modbus setpoint.
    Fronius storage measurements can differ from AC output due to conversion loss.
    No result establishes the actual source of EV energy.
    """
    out = {"status":"uncertain", "reason":"Messwerte nicht vergleichbar", "timestamp":iso(wp[0]),
           "match_seconds":round(abs(fr[0]-wp[0]),2), "simultaneous_discharge":None,
           "possible_excess":None, "vehicle_w":None, "house_total_w":None,
           "house_without_vehicle_w":None, "pv_w":None, "grid_w":None,
           "storage_w":None, "soc_pct":None, "house_after_pv_model_w":None}
    _, pv, house, grid, battery, soc, samples = fr
    _, ev = wp
    if out["match_seconds"] > MATCH_SEC:
        out["reason"] = "Zeitversatz zu groß"; return out
    if not all(finite(v) for v in (pv, house, grid, battery, soc, samples, ev)) or min(pv, house, ev)<0 or not 0<=soc<=100 or samples<8:
        out["reason"] = "Unvollständige oder unplausible Messwerte"; return out
    out.update(vehicle_w=round(ev,2), house_total_w=round(house,2), pv_w=round(pv,2),
               grid_w=round(grid,2), storage_w=round(battery,2), soc_pct=round(soc,2))
    if ev <= ACTIVE_W:
        out.update(status="idle", reason="Keine Fahrzeugladung oberhalb der Beobachtungsschwelle",
                   simultaneous_discharge=False, possible_excess=False)
        return out
    if ev>13000 or house+max(180.,.18*ev)<ev:
        out["reason"]="Wattpilot- und Hausmessung passen zeitlich oder energetisch nicht zusammen"; return out
    supply=pv+max(0.,grid)+max(0.,battery)
    demand=house+max(0.,-grid)+max(0.,-battery)
    if abs(supply-demand)>max(180.,.18*max(supply,demand)):
        out["reason"]="Energiebilanz außerhalb der Beobachtungstoleranz"; return out
    residual=max(0.,house-ev)
    after_pv=max(0.,residual-pv)
    simultaneous=battery>DISCHARGE_W
    excess=simultaneous and battery>after_pv+EXCESS_MARGIN_W
    out.update(status="possible_excess" if excess else "observing",
               reason="Batterieentladung oberhalb des modellierten Restbedarfs; kein Strompfadnachweis" if excess else "Keine auffällige Entladung nach diesem Beobachtungsmodell",
               house_without_vehicle_w=round(residual,2), house_after_pv_model_w=round(after_pv,2),
               simultaneous_discharge=simultaneous, possible_excess=excess)
    return out


def nearest(fr, times, stamp, used=None):
    lo=bisect.bisect_left(times,stamp-MATCH_SEC)
    hi=bisect.bisect_right(times,stamp+MATCH_SEC)
    choices=[i for i in range(lo,hi) if used is None or i not in used]
    return min(choices,key=lambda i:(abs(times[i]-stamp),i)) if choices else None


def summarize(fr_raw, wp_raw, now):
    fr, bad_fr = timed(fr_raw,now)
    wp, bad_wp = timed(wp_raw,now)
    times=[x[0] for x in fr]
    active=[x for x in wp if finite(x[1]) and x[1]>ACTIVE_W]
    invalid_wp=sum(not finite(x[1]) or x[1]<0 for x in wp)
    history={"status":"no_charging_data", "days":WINDOW_DAYS,"fronius_samples":len(fr),"wattpilot_samples":len(wp),
             "active_samples":len(active),"matched_samples":0,"valid_active_samples":0,"unmatched_samples":0,
             "uncertain_samples":0,"simultaneous_discharge_samples":0,"possible_excess_samples":0,
             "invalid_timestamps":bad_fr+bad_wp,"invalid_wattpilot_values":invalid_wp,
             "last_indicator_at":None}
    used=set()
    for w in active:
        i=nearest(fr,times,w[0],used)
        if i is None:
            history["unmatched_samples"]+=1; continue
        used.add(i); history["matched_samples"]+=1
        m=assess(fr[i],w)
        if m["status"]=="uncertain":
            history["uncertain_samples"]+=1; continue
        history["valid_active_samples"]+=1
        if m["simultaneous_discharge"]:history["simultaneous_discharge_samples"]+=1
        if m["possible_excess"]:
            history["possible_excess_samples"]+=1;history["last_indicator_at"]=m["timestamp"]
    if not wp or not fr or (invalid_wp and invalid_wp==len(wp)):
        history["status"]="data_unavailable"
    elif active:
        history["status"]="available" if history["valid_active_samples"]==len(active) and not invalid_wp and not bad_wp else "incomplete"
    elif invalid_wp or bad_wp:
        history["status"]="incomplete"
    history["active_coverage_pct"]=round(100*history["valid_active_samples"]/len(active),2) if active else None
    if not fr or not wp:
        current={"status":"unavailable","reason":"Messdaten fehlen"}
    elif now-fr[-1][0]>FRESH_SEC or now-wp[-1][0]>FRESH_SEC:
        current={"status":"stale","reason":"Fronius- oder Wattpilot-Messwerte älter als 180 Sekunden"}
    else:
        w=wp[-1];i=nearest(fr,times,w[0]);current=assess(fr[i],w) if i is not None else {"status":"uncertain","reason":"Keine zeitlich passende Fronius-Messung"}
    return {"schema_version":1,"computed_at":iso(now),"current":current,"history":history,
            "thresholds":{"active_w":ACTIVE_W,"discharge_w":DISCHARGE_W,"indicator_margin_w":EXCESS_MARGIN_W,"alignment_seconds":MATCH_SEC,"fresh_seconds":FRESH_SEC},
            "household_residual_is_ac_model":True,"physical_energy_allocation_verified":False,
            "physical_safety_verified":False,"automatic_control":False}


def read_db(path, now):
    uri=Path(path).resolve().as_uri()+"?mode=ro"
    a,b=iso(now-WINDOW_DAYS*86400),iso(now+FUTURE_SEC)
    with closing(sqlite3.connect(uri,uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        # One consistent SQLite read snapshot of both tables.
        db.execute("BEGIN")
        fr=db.execute("SELECT timestamp,pv_w,house_w,grid_w,battery_w,soc,samples FROM fronius_minutes WHERE timestamp>=? AND timestamp<=? ORDER BY timestamp",(a,b)).fetchall()
        wp=db.execute("SELECT timestamp,power_w FROM wattpilot_minutes WHERE timestamp>=? AND timestamp<=? ORDER BY timestamp",(a,b)).fetchall()
    return fr,wp


def save_report(report,path):
    p=Path(path)
    if not p.parent.is_dir():raise OSError("Data directory missing")
    fd,tmp=tempfile.mkstemp(prefix=".ev_storage_observation.",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(report,f,ensure_ascii=False,allow_nan=False,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
        os.chmod(tmp,0o600);os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)


def sample_report(db_path=DB, output=REPORT, now=None):
    t=datetime.now(timezone.utc).timestamp() if now is None else now
    try:fr,wp=read_db(db_path,t);report=summarize(fr,wp,t)
    except (sqlite3.Error,OSError,ValueError):
        report=summarize([],[],t);report["current"]={"status":"unavailable","reason":"Messdatenbank zurzeit nicht lesbar"}
    save_report(report,output)
    return report


def self_test():
    t=1760000000.0
    f=lambda pv=0,house=5300,grid=5000,bat=300,soc=50,samples=12,shift=0:(t+shift,pv,house,grid,bat,soc,samples)
    w=lambda power=5000,shift=0:(t+shift,power)
    tests=[
        ("Wallbox idle",assess(f(house=300,grid=300,bat=0),w(0))["status"]=="idle"),
        ("Household residual",assess(f(),w())["possible_excess"] is False),
        ("Discharge exceeds residual",assess(f(grid=3300,bat=2000),w())["possible_excess"] is True),
        ("PV allocated to house first",assess(f(pv=300,grid=4000,bat=1000),w())["house_after_pv_model_w"]==0),
        ("EV/house mismatch",assess(f(house=500),w())["status"]=="uncertain"),
        ("Power balance mismatch",assess(f(grid=0,bat=0),w())["status"]=="uncertain"),
        ("Low sample count",assess(f(samples=2),w())["status"]=="uncertain"),
        ("Timestamp mismatch",assess(f(shift=-60),w())["status"]=="uncertain"),
        ("No matching minutes reused",nearest([f()],[t],t,{0}) is None),
    ]
    raw_f=lambda stamp,**kw:(iso(stamp),*f(**kw)[1:])
    raw_w=lambda stamp,power:(iso(stamp),power)
    ready=summarize([raw_f(t)],[raw_w(t,5000)],t)
    stale=summarize([raw_f(t-400)],[raw_w(t-400,5000)],t)
    empty=summarize([raw_f(t)],[raw_w(t,0)],t)
    tests += [("Active history valid",ready["history"]["valid_active_samples"]==1),
              ("Stale measurements",stale["current"]["status"]=="stale"),
              ("No charging distinguished from zero excess",empty["history"]["active_coverage_pct"] is None and empty["history"]["status"]=="no_charging_data"),
              ("No data unavailable",summarize([],[],t)["current"]["status"]=="unavailable"),
              ("No control or physical safety assertion",ready["automatic_control"] is False and ready["physical_safety_verified"] is False)]
    for name,ok in tests:print("OK" if ok else "FAIL","|",name)
    if not all(ok for _,ok in tests):raise AssertionError("Observation self-test failed")
    print("Speicherbeobachtung: "+str(len(tests))+" von "+str(len(tests))+" Tests erfolgreich. Keine Steuerbefehle.")


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");args=p.parse_args()
    if args.self_test:self_test();return
    d=sample_report();h=d["history"];cur=d["current"]
    print("EV-Speicherbeobachtung:",cur["status"],"|",cur["reason"])
    print("7 Tage | Lade-Messwerte:",h["active_samples"],"| vergleichbar:",h["valid_active_samples"],"| zeitgleich entladen:",h["simultaneous_discharge_samples"],"| Modellindikatoren:",h["possible_excess_samples"],"| Datenstatus:",h["status"])
    print("Nur Beobachtung aus Minutenmittelwerten. Keine Steuerbefehle.")


if __name__=="__main__":main()
'''


def preflight(base):
    if os.getuid()==0:
        raise ValueError('Installer als energymanagement ausführen, nicht mit sudo.')
    username=pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',username) or not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(base)):
        raise ValueError('Nicht unterstützter Dienstpfad oder Benutzername.')
    if not (base/'.venv/bin/python').is_file() or not (base/'data/energy.db').is_file() or not (base/'energy_api.py').is_file():
        raise ValueError('Erwartetes Energy-Control-Verzeichnis nicht gefunden.')
    with closing(sqlite3.connect((base/'data/energy.db').as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('SELECT timestamp,pv_w,house_w,grid_w,battery_w,soc,samples FROM fronius_minutes LIMIT 0')
        db.execute('SELECT timestamp,power_w FROM wattpilot_minutes LIMIT 0')
    compile(MODULE,'ev_storage_observation.py','exec')
    service=f'''[Unit]
Description=Energy Control EV storage observation (read-only measurement analysis)
After=local-fs.target

[Service]
Type=oneshot
User={username}
WorkingDirectory={base}
ExecStart={base}/.venv/bin/python {base}/ev_storage_observation.py
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
TimeoutStartSec=60
'''
    timer='''[Unit]
Description=Energy Control EV storage observation every five minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
AccuracySec=15s
Unit=ev-storage-observation.service

[Install]
WantedBy=timers.target
'''
    parts={'ev_storage_observation.py':MODULE,'ev-storage-observation.service':service,'ev-storage-observation.timer':timer}
    for name,content in parts.items():
        p=base/name
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.read_bytes()!=content.encode('utf-8'))):
            raise ValueError('Abweichende vorhandene Datei: '+name+' – keine Überschreibung.')
    return parts


def install(base,check=False):
    parts=preflight(base)
    if check:print('Kompatibilität geprüft: vorhandene Messdatenbank lesbar, keine Änderungen.');return
    for name,content in parts.items():
        p=base/name
        if p.exists():continue
        fd,tmp=tempfile.mkstemp(prefix='.'+name+'.',dir=base)
        try:
            with os.fdopen(fd,'wb') as f:f.write(content.encode('utf-8'));f.flush();os.fsync(f.fileno())
            os.chmod(tmp,0o644)
            os.link(tmp,p) # atomic, refuses to replace an existing target
        finally:Path(tmp).unlink(missing_ok=True)
    print('Energy Control V0.76.3.4.6.1 – EV-Speicherbeobachtung vorbereitet.')
    print('Drei neue Dateien vorhanden. Keine Änderung an Dashboard, API, Datenbank oder Steuerung.')
    print('Timer-Aktivierung und erster Lauf separat.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true');args=p.parse_args()
    try:install(Path.cwd(),args.check)
    except (OSError,ValueError,sqlite3.Error) as e:p.exit(1,'Abbruch: '+str(e)+'\n')


if __name__=='__main__':main()
