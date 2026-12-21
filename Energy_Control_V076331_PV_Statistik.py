#!/usr/bin/env python3
"""Guarded PV statistics patch. Run in project directory."""
import argparse, hashlib, os, shutil, tempfile
from pathlib import Path
from datetime import datetime
p=Path('pv_statistics.py')
expected='f80684f9720a91635f0ae41be76b97018f83998f2e54701feea90133fae947fd'

def patch(s):
    def replace(a,b):
        nonlocal s
        if s.count(a)!=1: raise ValueError('Patch anchor mismatch: '+a[:70])
        s=s.replace(a,b,1)
    replace('def finite(v):return type(v) in (float,int) and math.isfinite(v)', 'from energy_validation import finite')
    replace('    out=empty();prev=None\n    for stamp,pv,house,grid,battery,samples in db.execute(', '    out=empty();prev=None\n    grouped={}\n    for stamp,pv,house,grid,battery,samples in db.execute(')
    replace('        if t>now:continue\n        left=', '''        if t>now:continue
        values=(pv,house,grid,battery,samples)
        if t not in grouped:grouped[t]=values
        elif grouped[t]!=values:grouped[t]=None
    for t,values in sorted(grouped.items()):
        pv,house,grid,battery,samples=values if values is not None else (None,None,None,None,None)
        left=''')
    replace('vp,vh,vg,vb=valid(pv),valid(house),finite(grid),finite(battery)', 'vp,vh,vg,vb=valid(pv) and pv<=8000,valid(house) and house<=30000,finite(grid) and -10000<=grid<=30000,finite(battery) and -7000<=battery<=7000')
    replace('d<today and not rebuild and isinstance(old,dict)', 'd<today and isinstance(old,dict)')
    replace('for k in SEC_KEYS)):', "for k in (*SEC_KEYS,'joint_seconds'))):")
    replace('    return result\n\ndef total(rows):', '''    eps=1e-8
    limits={'pv_kwh':8000,'house_kwh':30000,'import_kwh':30000,'export_kwh':10000,'charge_kwh':7000,'discharge_kwh':7000}
    for channel,keys in CHANNELS.items():
        seconds=result[channel+'_seconds']
        if sum(result[k]/limits[k] for k in keys)>seconds/3600000+eps:
            raise ValueError('Energy exceeds channel power limit')
    joint=result['joint_seconds']
    for k in ('pv_kwh','house_kwh','import_kwh','export_kwh'):
        v=result['joint_'+k]
        if v>result[k]+eps or v>joint*limits[k]/3600000+eps or (joint==0 and v>0):
            raise ValueError('Invalid joint energy')
    for k,a,b in (('possible_grid_charge_kwh','joint_import_kwh','charge_kwh'),('possible_battery_export_kwh','joint_export_kwh','discharge_kwh')):
        if result[k]>min(result[a],result[b],joint*7000/3600000)+eps or (joint==0 and result[k]>0):
            raise ValueError('Invalid overlap energy')
    return result

def total(rows):''')
    return s

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');args=ap.parse_args()
    raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected:raise SystemExit('Pruefsumme abweichend; keine Aenderung.')
    new=patch(raw.decode());compile(new,str(p),'exec')
    if args.check:print('Pruefsumme, Patch-Anker und Syntax OK. Keine Aenderung.');return
    backup=Path('backup_v076331_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir(mode=0o700)
    shutil.copy2(p,backup/p.name)
    if Path('data/pv_statistics.json').exists():shutil.copy2('data/pv_statistics.json',backup/'pv_statistics.json')
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.pv-statistics-patch-')
    try:
        with os.fdopen(fd,'w') as f:f.write(new);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('V0.76.3.3.1 installiert. Sicherung:',backup,'Keine Datenbank- oder Steuerbefehle.')
if __name__=='__main__':main()
