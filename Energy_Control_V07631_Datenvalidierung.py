#!/usr/bin/env python3
"""Energy Control V0.76.3.1: first validation patch, no hardware commands."""
import ast, hashlib, os, pathlib, shutil, tempfile, datetime, re, sys
ROOT=pathlib.Path(__file__).resolve().parent
EXPECTED={'battery_simulation.py':'15296379a3ee257c383b5673ed0c3398c3bedf261115c63875867a53c106bc7b','day_plan.py':'71dc464f4b4a06b1f5087363993d06391f8354c806efe35711abb03c69733789','energy_api.py':'bec35530321188a87e48b64b1e9f828394b6b32c2756b58332014635d22b640d','dashboard_v0_76_1.html':'39bbc8b473a1af5185e7c528e85deff23e45546729a40546a7d39475bdde8966'}
LIB='''"""Shared, side-effect-free validation. Energies in kWh per 15 minutes."""
import math

def finite(v):
    try:
        return type(v) in (int,float) and math.isfinite(v)
    except OverflowError:
        return False

def number(v,lo,hi,name):
    if not finite(v) or not lo<=v<=hi:
        raise ValueError(name+" außerhalb des zulässigen Bereichs.")
    return float(v)

# Provisional diagnostic ceilings, not hardware control settings.
QUARTER_LIMITS={"pv":2.0,"base":7.5,"import":7.5,"export":2.5,"ev":2.75,"warm":2.25,"appliance":7.5}

def validate_day_row(q,eps=1e-7):
    for key,limit in QUARTER_LIMITS.items():
        if not finite(q[key]) or not -eps<=q[key]<=limit+eps:
            raise ValueError("Unplausible Viertelstundenenergie: "+key)
    if not finite(q["price"]):
        raise ValueError("Ungültiger Strompreis.")
    g=q["grid_charge"]
    if not finite(g) or g < -eps or g > min(q["charge"],q["import"])+eps:
        raise ValueError("Ungültiger Batterienetzladeanteil.")

def validate_json(value):
    if isinstance(value,dict):
        for v in value.values(): validate_json(v)
    elif isinstance(value,(list,tuple)):
        for v in value: validate_json(v)
    elif type(value) in (int,float) and not finite(value):
        raise ValueError("Nicht endlicher Ergebniswert.")
'''
def replace_once(s,a,b):
    if s.count(a)!=1: raise RuntimeError('Quelltextanker nicht eindeutig: '+a[:70])
    return s.replace(a,b,1)
def prepare(b,d):
    b=replace_once(b,'def finite(v):return type(v) in (float,int) and math.isfinite(v)','from energy_validation import finite, number')
    tree=ast.parse(b); node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='number'); lines=b.splitlines(keepends=True); del lines[node.lineno-1:node.end_lineno]; b=''.join(lines)
    d=replace_once(d,'import battery_simulation as battery','import battery_simulation as battery\nfrom energy_validation import validate_day_row, validate_json')
    d=replace_once(d,'        demand=q[\'base\']+q[\'appliance\']+q[\'warm\']+q[\'ev\']','        validate_day_row(q,EPS)\n        demand=q[\'base\']+q[\'appliance\']+q[\'warm\']+q[\'ev\']')
    d=replace_once(d,'    try:return response(build(payload=payload))','    try:\n        result=build(payload=payload)\n        try:validate_json(result)\n        except ValueError as e:return response({"status":"waiting","reason":str(e),"controls_enabled":False,"mode":"simulation","events":[],"days":[]})\n        return response(result)')
    return {'energy_validation.py':LIB,'battery_simulation.py':b,'day_plan.py':d}
def atomic(path,data,mode):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name+'.')
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def selftest():
    ns={};exec(LIB,ns); f=ns['finite']; assert all(f(x) for x in [0,-1,1.5]);assert not any(f(x) for x in [True,None,'1',float('nan'),float('inf'),10**1000]); q=dict(pv=0,base=0,appliance=0,**{'import':0,'export':0},ev=0,warm=0,price=-.1,grid_charge=0,charge=0); ns['validate_day_row'](q)
    for k,v in [('pv',1000),('base',1000),('ev',1000),('price',float('nan')),('price',float('inf')),('grid_charge',-1),('grid_charge',1)]:
        try:ns['validate_day_row']({**q,k:v})
        except ValueError:continue
        raise AssertionError(k)
    try:ns['validate_json']({'x':[float('nan')]})
    except ValueError:pass
    else:raise AssertionError('JSON')
def main():
    selftest()
    if '--self-test' in sys.argv:print('Bibliothek: Selbsttest bestanden.');return
    for name,digest in EXPECTED.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise SystemExit('Abbruch: Prüfsumme abweichend: '+name)
    if (ROOT/'energy_validation.py').exists():raise SystemExit('Abbruch: energy_validation.py existiert bereits.')
    changes=prepare(*( (ROOT/n).read_text() for n in ('battery_simulation.py','day_plan.py')))
    for n,s in changes.items():compile(s,n,'exec')
    backup=ROOT/('backup_v07631_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir(mode=0o700)
    for n in changes:
        if (ROOT/n).exists():shutil.copy2(ROOT/n,backup/n)
    written=[]
    try:
        for n,s in changes.items():
            path=ROOT/n;atomic(path,s.encode(),path.stat().st_mode & 0o777 if path.exists() else 0o644);written.append(n)
    except BaseException:
        for n in reversed(written):
            if (backup/n).exists():atomic(ROOT/n,(backup/n).read_bytes(),(backup/n).stat().st_mode & 0o777)
            else:(ROOT/n).unlink(missing_ok=True)
        raise
    print('V0.76.3.1 Backend-Teilpatch installiert. Dashboard unverändert.')
    print('Sicherung:',backup)
    print('Keine Gerätesteuerung, keine Datenbankänderung. Vor Neustart Selbsttest day_plan.py ausführen.')
if __name__=='__main__':main()
