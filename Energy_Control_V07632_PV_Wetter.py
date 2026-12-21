#!/usr/bin/env python3
"""Hash-guarded PV/weather patch. Run from project directory."""
import hashlib,json,os,shutil,tempfile,sys
from pathlib import Path
from datetime import datetime
HASHES={'pv_forecast.py':'02b8d2570b9093896d7dca3f02f070a586cd6cfd61bbee56631006069ce495f4','dwd_weather.py':'463315138c36b949e0975ad25c39ac030568e0e0fdd2270e94da5a48d562811c','consumption_plan.py':'c4823185d367ffed281e2e139fd1a599239e21ff8abf3e400171553818e6d4fa','energy_validation.py':'90dac37c537280608d15f499837ad2b0391f58b35961c4260f6b6b63a62b026f'}
def replace(s,a,b):
    if s.count(a)!=1: raise ValueError('Patch anchor not unique: '+a)
    return s.replace(a,b,1)
def patch_pv(s):
    s=replace(s,'from dwd_weather import snapshot as weather_snapshot','from dwd_weather import snapshot as weather_snapshot, stamp, clean_hours\nfrom energy_validation import finite')
    s=replace(s,'def finite(v):return type(v) in (float,int) and math.isfinite(v)\n','')
    s=replace(s,'solar-geometry-erbs-isotropic-v1','solar-geometry-erbs-isotropic-v2')
    s=replace(s,'start=datetime.fromisoformat(row["start"]).astimezone(UTC)\n    end=datetime.fromisoformat(row["end"]).astimezone(UTC)','start=stamp(row["start"])\n    end=stamp(row["end"])')
    s=replace(s,'or ghi<0:return None','or not 0<=ghi<=6000/3.6:return None')
    s=replace(s,'if ghi==0:return','if ghi==0:return')
    s=replace(s,'    extra_h=sum','    if sun_sum<=1e-8:\n        return {"arrays_kwh":[0.0]*len(arrays),"total_kwh":0.0,"temperature_used":temp_known,"quarter_arrays_kwh":[[0.0]*len(arrays) for _ in range(4)]}\n    extra_h=sum')
    s=replace(s,'for row in day.get("hours",[]):','for row in clean_hours(day.get("hours",[]),stamp(day["start"]),stamp(day["end"])):')
    s=replace(s,'complete=len(values)==expected and len(rows)==expected','complete=len(values)==expected and len(rows)==expected and {stamp(r["start"]) for r in values}=={stamp(day["start"])+timedelta(hours=i) for i in range(expected)}')
    s=replace(s,'if len(future)==count:remaining=','if len(future)==count and {stamp(r["start"]) for r in future}=={next_full+timedelta(hours=i) for i in range(count)}:remaining=')
    return s
HELPER='''# Reject ambiguous hours rather than silently selecting a conflicting value.
WEATHER_LIMITS={"radiation_wh_m2":(0,6000/3.6+1e-6),"radiation_kj_m2":(0,6000),"temp_c_at_end":(-93.15,66.85),"cloud_pct_at_end":(0,100),"wind_kmh_at_end":(0,360),"rain_mm":(0,200),"sunshine_h":(0,1)}
def clean_hours(rows,a,b):
    found={}; conflicts=set()
    for r in rows:
        try:
            t,z=stamp(r["start"]),stamp(r["end"])
            if not a<=t<b or z!=t+timedelta(hours=1) or (t-a)%timedelta(hours=1):continue
            row=dict(r,start=t.isoformat(),end=z.isoformat())
            for k,(lo,hi) in WEATHER_LIMITS.items():
                v=row.get(k)
                if not finite(v) or not lo<=v<=hi:row[k]=None
            if t in found:conflicts.add(t)
            found[t]=row
        except (ValueError,TypeError,KeyError,OverflowError):continue
    return [found[t] for t in sorted(found) if t not in conflicts]

def cache_times_ok(c,now):
    try:
        return all(stamp(c[k])<=now+timedelta(minutes=5) for k in ("issued_at","fetched_at","attempted_at"))
    except (ValueError,TypeError,KeyError,OverflowError):return False

'''
def patch_dwd(s):
    s=replace(s,'import io','from energy_validation import finite\nimport io')
    s=replace(s,'    fields={}','    fields={}\n    seen_fields=set()')
    s=replace(s,'        if key not in wanted:continue','        if key not in wanted:continue\n        if key in seen_fields:raise ValueError("Doppeltes DWD Datenfeld: "+key)\n        seen_fields.add(key)')
    s=replace(s,'    if old.get("station")!=cfg["station"]:old={}','    if old.get("station")!=cfg["station"] or not cache_times_ok(old,now):old={}')
    s=replace(s,'issue>now+timedelta(hours=1)','issue>now+timedelta(minutes=5)')
    a=s.index('    bytime={}\n',s.index('def summarize(')); b=s.index('    def values(k):',a)
    s=s[:a]+'''    sorted_rows=clean_hours(rows,a,b)
    complete=len(sorted_rows)==expected
'''+s[b:]
    s=replace(s,'def summarize(day,rows):',HELPER+'def summarize(day,rows):')
    s=replace(s,'if c.get("station")==cfg["station"] and c.get("issued_at"):','if c.get("station")==cfg["station"] and cache_times_ok(c,now):')
    return s
def patch_cp(s):
    return replace(s,'if finite(v) and v>=0:out[t]=v','if finite(v) and 0<=v<=2.0:out[t]=v')
def atomic(p,data):
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.pvpatch-')
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def main():
    root=Path.cwd(); originals={}
    for name,h in HASHES.items():
        p=root/name;data=p.read_bytes()
        if hashlib.sha256(data).hexdigest()!=h:raise ValueError('Prüfsumme abweichend: '+name)
        originals[p]=data
    cfg=root/'config/pv_model.json'; originals[cfg]=cfg.read_bytes(); c=json.loads(originals[cfg]);
    if c['arrays']!=[dict(name='Ost',kwp=3.28,azimuth=83.,tilt=43.),dict(name='West',kwp=3.28,azimuth=263.,tilt=43.)]:raise ValueError('PV-Konfiguration abweichend')
    c['arrays']=[dict(name='Ost',kwp=3.28,azimuth=83.,tilt=44.),dict(name='West 1',kwp=1.64,azimuth=263.,tilt=44.),dict(name='West 2',kwp=1.64,azimuth=263.,tilt=24.)]
    changes={cfg:(json.dumps(c,indent=2,ensure_ascii=False)+'\n').encode()}
    for name,fn in [('pv_forecast.py',patch_pv),('dwd_weather.py',patch_dwd),('consumption_plan.py',patch_cp)]:
        p=root/name;s=fn(originals[p].decode());compile(s,name,'exec');changes[p]=s.encode()
    if '--check' in sys.argv:print('Prüfsummen, Patch-Anker und Syntax OK. Keine Änderungen.');return
    backup=root/('backup_v07632_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir(mode=0o700)
    for p in changes:
        dest=backup/p.relative_to(root);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
    done=[]
    try:
        for p,data in changes.items():atomic(p,data);done.append(p)
    except BaseException:
        for p in reversed(done):atomic(p,originals[p])
        raise
    print('V0.76.3.2 installiert. Sicherung:',backup,'\nKeine Datenbankänderung oder Steuerbefehle. Vor Neustart testen.')
if __name__=='__main__':main()
