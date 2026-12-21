from pathlib import Path
import hashlib, ast, sys, shutil, tempfile, os
from datetime import datetime
ROOT=Path.cwd()
EXPECTED={'battery_simulation.py':'a8a6771c48e77c124c58ee1113a8c3373b7f0feecc12e2374e7650286356ca23','automatic_plan.py':'a21fe61ff314767b172bb04032b8fa44a7a5aaa552c85ddf5be1522c97511bbb','day_plan.py':'f30bb1747ab8b4c30a0bc49f04612e92875b9a29ff17d751175dd2891645a6f3','modbus_storage.py':'21386da212c9143404012c5a0daee39d9ca33c990771acf5116180aa025ca68b'}
MODULE='''"""Conservative read-only model permission; never authorizes hardware control."""
from datetime import datetime, timezone

def evaluate(d, now):
    unknown={"state":"unknown","model_allowed":False,"permission_verified":False}
    try:
        if not isinstance(d,dict) or d.get("status")!="online":return unknown
        t=datetime.fromisoformat(d["timestamp"])
        if t.utcoffset() is None or now.utcoffset() is None:return unknown
        if not 0 <= (now-t).total_seconds() <= 150:return unknown
        v=d["values"]
        flag=v.get("grid_charge_flag"); mode=v.get("control_mode")
        if type(flag) is not int or flag not in (0,1):return unknown
        if type(mode) is not int or mode!=0:return unknown
        return {"state":"reported_allowed" if flag==1 else "reported_blocked","model_allowed":flag==1,"permission_verified":False}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return unknown

def read(now):
    import modbus_storage
    try:return evaluate(modbus_storage.snapshot(now),now)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):return evaluate(None,now)
'''
def replace(s,a,b):
    if s.count(a)!=1:raise SystemExit('Unexpected anchor: '+a)
    return s.replace(a,b,1)
for name,digest in EXPECTED.items():
    if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise SystemExit('SHA256 mismatch: '+name)
if (ROOT/'grid_charge_permission.py').exists():raise SystemExit('New module already exists')
b=(ROOT/'battery_simulation.py').read_text(); a=(ROOT/'automatic_plan.py').read_text(); d=(ROOT/'day_plan.py').read_text()
b=replace(b,'from energy_validation import finite, number','from energy_validation import finite, number\nimport grid_charge_permission as grid_permission')
b=replace(b,'        result=solve_rows(ctx["rows"],soc["pct"],settings)','        permission=grid_permission.read(now)\n        base.update(grid_charge_permission=permission,grid_charge_model_allowed=permission["model_allowed"],grid_charge_permission_verified=False)\n        result=solve_rows(ctx["rows"],soc["pct"],settings,allow_grid_charge=permission["model_allowed"])')
a=replace(a,'import modbus_storage as modbus','import modbus_storage as modbus\nimport grid_charge_permission as grid_permission')
a=replace(a,'"grid_flag":v.get("grid_charge_flag"),"timestamp":d["timestamp"]','"grid_flag":v.get("grid_charge_flag"),"grid_permission":grid_permission.evaluate(d,now),"timestamp":d["timestamp"]')
a=replace(a,'grid=d["grid_flag"]==1','grid=d["grid_permission"]["model_allowed"]')
# Missing permission in synthetic callers fails closed; real diagnostic supplies it.
d=replace(d,"p['allow_grid_charge']=live['grid_flag']==1","p['allow_grid_charge']=live.get('grid_permission',{}).get('model_allowed') is True")
files={'grid_charge_permission.py':MODULE,'battery_simulation.py':b,'automatic_plan.py':a,'day_plan.py':d}
for name,source in files.items():compile(source,name,'exec')
ns={};exec(MODULE,ns)
from datetime import timezone,timedelta
now=datetime.now(timezone.utc)
for flag,expected in [(1,True),(0,False),(True,False),(1.0,False),(None,False),(2,False)]:
    assert ns['evaluate']({'status':'online','timestamp':now.isoformat(),'values':{'grid_charge_flag':flag,'control_mode':0}},now)['model_allowed']==expected
print('SHA256, patch anchors, syntax and six isolated permission checks: OK')
if '--check' in sys.argv:print('Check only; no files changed.');sys.exit(0)
backup=ROOT/('backup_v0763411_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
for name in files:
    if (ROOT/name).exists():shutil.copy2(ROOT/name,backup/name)
written=[]
try:
    for name,source in files.items():
        fd,tmp=tempfile.mkstemp(dir=ROOT,prefix='.grid-patch-')
        try:
            with os.fdopen(fd,'w') as f:f.write(source);f.flush();os.fsync(f.fileno())
            if (ROOT/name).exists():shutil.copymode(ROOT/name,tmp)
            os.replace(tmp,ROOT/name);written.append(name)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
except BaseException:
    for name in written:
        if (backup/name).exists():shutil.copy2(backup/name,ROOT/name)
        else:(ROOT/name).unlink(missing_ok=True)
    raise
print('Installed. Backup:',backup,'| No device commands or database changes.')
