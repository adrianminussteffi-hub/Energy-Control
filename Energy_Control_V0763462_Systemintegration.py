#!/usr/bin/env python3
"""Energy Control V0.76.3.4.6.2: EV-Speicherbeobachtung in Systemstatus und Backup.
Keine Änderung an API-Routen, Dashboard, Datenbank oder Steuerungslogik.
"""
from pathlib import Path
import argparse
from datetime import datetime
import os
import shutil
import stat
import tempfile

HEALTH_NAME='system_health.py'
BACKUP_NAME='backup_manager.py'
HEALTH_FN='ev_storage_observation_health'
UNIT='ev-storage-observation'
HEALTH_CODE='''def ev_storage_observation_health(now):
    key,label="ev_storage_observation","EV-Speicherbeobachtung"
    try:
        d=read_json(DATA/"ev_storage_observation.json")
    except (OSError,ValueError,TypeError):
        return row(key,label,"error","Beobachtungsbericht fehlt oder ist nicht lesbar.")
    stamp=d.get("computed_at")
    if (type(d.get("schema_version")) is not int or d["schema_version"]!=1
            or d.get("automatic_control") is not False
            or d.get("physical_safety_verified") is not False
            or d.get("physical_energy_allocation_verified") is not False):
        return row(key,label,"error","Beobachtungsbericht hat unerwartete Modellkennzeichen.",stamp)
    fresh=check_recent(key,label,stamp,now,warn=450,limit=900)
    if fresh["state"]!="ok":return fresh
    current=d.get("current");history=d.get("history")
    if not isinstance(current,dict) or not isinstance(history,dict):
        return row(key,label,"error","Beobachtungsbericht unvollständig.",stamp)
    state=current.get("status");history_state=history.get("status")
    fields=("active_samples","valid_active_samples","possible_excess_samples")
    if any(type(history.get(k)) is not int or history[k]<0 for k in fields):
        return row(key,label,"error","Beobachtungsstatistik nicht plausibel.",stamp)
    active,valid_count,indicators=(history[k] for k in fields)
    if indicators>valid_count or valid_count>active or history_state not in ("no_charging_data","available","incomplete","data_unavailable"):
        return row(key,label,"error","Beobachtungsstatistik nicht plausibel.",stamp)
    if ((history_state=="no_charging_data" and active!=0)
            or (history_state=="available" and (active==0 or valid_count!=active))):
        return row(key,label,"error","Beobachtungsstatistik widersprüchlich.",stamp)
    tail=f" · 7 Tage: {valid_count}/{active} vergleichbar, {indicators} Modellindikatoren."
    if state=="unavailable" or history_state=="data_unavailable":
        return row(key,label,"error","Messdaten für Speicherbeobachtung nicht verfügbar.",stamp)
    if state=="stale":
        return row(key,label,"warn","Beobachtungsdienst läuft, Messdaten sind veraltet.",stamp)
    if state=="uncertain":
        return row(key,label,"warn","Messwerte derzeit nicht ausreichend vergleichbar."+tail,stamp)
    if state=="possible_excess":
        return row(key,label,"warn","Aktueller Modellindikator für erhöhte Speicherentladung; kein physischer Strompfadnachweis."+tail,stamp)
    if state not in ("idle","observing"):
        return row(key,label,"error","Unbekannter Beobachtungszustand.",stamp)
    if history_state=="incomplete":
        return row(key,label,"warn","Beobachtung aktuell, Messwertabdeckung unvollständig."+tail,stamp)
    if state=="idle":
        detail="Keine Fahrzeugladung oberhalb der Beobachtungsschwelle; Beobachtung bereit."
    else:
        detail="Fahrzeugladung beobachtet; aktuell kein auffälliger Modellindikator."
    return row(key,label,"ok",detail+tail,stamp)

'''


def one(src,old,new):
    if src.count(old)!=1:raise ValueError('Einfügeposition nicht eindeutig: '+old[:90])
    return src.replace(old,new,1)


def patch_health(s):
    if HEALTH_FN in s or '"'+UNIT+'"' in s:
        if (s.count('def '+HEALTH_FN+'(')==1 and '"'+UNIT+'":"EV-Speicherbeobachtung"' in s
                and 'soc_audit_health,'+HEALTH_FN+'):' in s
                and HEALTH_FN+':("ev_storage_observation","EV-Speicherbeobachtung")' in s):return s
        raise ValueError('Vorhandene Systemintegration nicht eindeutig; keine Überschreibung.')
    s=one(s,'"decision-history":"Entscheidungshistorie"}', '"decision-history":"Entscheidungshistorie","'+UNIT+'":"EV-Speicherbeobachtung"}')
    s=one(s,'def safe_check(fn,*args):', HEALTH_CODE+'def safe_check(fn,*args):')
    s=one(s,'soc_audit_health:("soc_forecast_audit","Batterie-Prognoseprüfung")}',
          'soc_audit_health:("soc_forecast_audit","Batterie-Prognoseprüfung"),'+HEALTH_FN+':("ev_storage_observation","EV-Speicherbeobachtung")}')
    return one(s,'decision_history_health,soc_audit_health):','decision_history_health,soc_audit_health,'+HEALTH_FN+'):')


def patch_backup(s):
    if '"'+UNIT+'"' in s:
        if '"decision-history", "'+UNIT+'")' in s:return s
        raise ValueError('Vorhandene Backup-Integration nicht eindeutig.')
    return one(s,'"plan-monitor", "daily-close", "decision-history")','"plan-monitor", "daily-close", "decision-history", "'+UNIT+'")')


def atomic_write(p,data,mode):
    fd,tmp=tempfile.mkstemp(prefix='.'+p.name+'.',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)


def install(base,check=False):
    for name in ('ev_storage_observation.py',UNIT+'.service',UNIT+'.timer','data/ev_storage_observation.json'):
        if not (base/name).is_file():raise ValueError('Speicherbeobachtung noch nicht vollständig vorbereitet: '+name)
    entries=[]
    for name,fn in ((HEALTH_NAME,patch_health),(BACKUP_NAME,patch_backup)):
        p=base/name
        if p.is_symlink() or not p.is_file():raise ValueError('Erwartete Datei fehlt oder ist ein Symlink: '+name)
        old=p.read_bytes();s=old.decode('utf-8');new=fn(s).encode('utf-8')
        compile(new,name,'exec')
        if new!=old:entries.append((p,old,new,stat.S_IMODE(p.stat().st_mode)))
    if not entries:print('Systemintegration bereits vorhanden. Keine Änderungen.');return
    if check:print('Kompatibilität und Python-Syntax geprüft. Keine Änderungen.');return
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backups=[]
    # All checks and backups are complete before replacing either source file.
    for p,old,new,mode in entries:
        if p.read_bytes()!=old:raise RuntimeError('Parallele Änderung erkannt: '+p.name)
        b=p.with_name(p.name+'.pre_v0763462_'+stamp)
        shutil.copy2(p,b)
        if b.read_bytes()!=old:raise RuntimeError('Sicherungsprüfung fehlgeschlagen: '+p.name)
        backups.append(b)
    changed=[]
    try:
        for p,old,new,mode in entries:
            if p.read_bytes()!=old:raise RuntimeError('Parallele Änderung erkannt: '+p.name)
            atomic_write(p,new,mode);changed.append((p,old,new,mode))
    except Exception:
        for p,old,new,mode in reversed(changed):
            if p.read_bytes()==new:atomic_write(p,old,mode)
        raise
    print('Energy Control V0.76.3.4.6.2 – Systemintegration vorbereitet.')
    for b in backups:print('Sicherung:',b)
    print('Systemstatus und Backup-Liste erweitert. Dashboard, Datenbank und Steuerung unverändert.')
    print('Systemüberwachung einmal starten; nächste reguläre Datensicherung erfasst die Dienstdateien.')


def self_test():
    # Execute only the new read-only health function against synthetic reports.
    ts='2026-12-22T13:00:00+00:00'
    base={'schema_version':1,'computed_at':ts,'automatic_control':False,'physical_safety_verified':False,
          'physical_energy_allocation_verified':False,'current':{'status':'idle'},
          'history':{'status':'no_charging_data','active_samples':0,'valid_active_samples':0,'possible_excess_samples':0}}
    import copy
    case=copy.deepcopy(base); freshness='ok'
    def row(k,label,state,detail,stamp=None):return {'id':k,'state':state,'detail':detail}
    def read_json(path):
        if case is None:raise FileNotFoundError()
        return case
    def check_recent(k,label,stamp,now,warn,limit):return row(k,label,freshness,'freshness')
    ctx={'DATA':Path('.'),'row':row,'read_json':read_json,'check_recent':check_recent}
    exec(HEALTH_CODE,ctx);fn=ctx[HEALTH_FN]
    tests=[]
    def run(name,expected):tests.append((name,fn(None)['state']==expected))
    run('idle without charging is OK','ok')
    freshness='warn';run('late report warning','warn');freshness='error';run('stale report error','error');freshness='ok'
    case=None;run('missing report error','error');case=copy.deepcopy(base)
    case['current']['status']='stale';run('stale measurements warning','warn')
    case['current']['status']='uncertain';run('uncertain measurements warning','warn')
    case['history'].update(status='available',active_samples=2,valid_active_samples=2,possible_excess_samples=1)
    case['current']['status']='possible_excess';run('current model indicator warning','warn')
    case['current']['status']='idle';run('historic indicator not permanent alarm','ok')
    case['history'].update(status='incomplete',valid_active_samples=1);run('incomplete history warning','warn')
    case['automatic_control']=True;run('unexpected control flag error','error');case=copy.deepcopy(base)
    case['history']['possible_excess_samples']=1;run('impossible statistics error','error')
    case=copy.deepcopy(base);case['current']['status']='unavailable';run('missing meter data error','error')
    for name,ok in tests:print('OK' if ok else 'FAIL','|',name)
    if not all(ok for _,ok in tests):raise AssertionError('Health self-test failed')
    print('Systemintegration:',len(tests),'von',len(tests),'Tests erfolgreich.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true');p.add_argument('--self-test',action='store_true');args=p.parse_args()
    if args.self_test:self_test();return
    try:install(Path.cwd(),args.check)
    except (OSError,ValueError,RuntimeError,SyntaxError) as e:p.exit(1,'Abbruch: '+str(e)+'\n')


if __name__=='__main__':main()
