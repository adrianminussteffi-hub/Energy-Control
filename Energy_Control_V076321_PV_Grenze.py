import argparse, hashlib, os, shutil, tempfile
from pathlib import Path
from datetime import datetime

EXPECTED='7c1f5cb626d13f6447c16bc8475a5ce15413174203cd8afab0256c7f44237833'
OLD='''    from pv_forecast import snapshot
    out={}
    seen=set()
    p=snapshot(now)
    status=p.get("status","unavailable")
    if status not in ("online","older"):
        return out,status
'''
NEW='''    from pv_forecast import snapshot, load_config
    out={}
    seen=set()
    p=snapshot(now)
    status=p.get("status","unavailable")
    if status not in ("online","older"):
        return out,status
    try:
        cfg=p.get("config")
        if cfg is None:cfg=load_config()
        from energy_validation import number
        limit=number(cfg["dc_limit_kw"],.01,100,"PV-Eingangsleistung")*STEP.total_seconds()/3600
    except (OSError,ValueError,TypeError,KeyError):
        return out,"unavailable"
'''
A='if finite(v) and 0<=v<=2.0:out[t]=v'
B='if finite(v) and 0<=v<=limit+0.000001:out[t]=v'
def patch(s):
    if s.count(OLD)!=1 or s.count(A)!=1:raise ValueError('Patch-Anker nicht eindeutig')
    s=s.replace(OLD,NEW).replace(A,B)
    compile(s,'consumption_plan.py','exec')
    return s

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    root=Path(__file__).resolve().parent;p=root/'consumption_plan.py';raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED:raise SystemExit('Prüfsumme abweichend. Keine Änderungen.')
    new=patch(raw.decode('utf-8'))
    if args.check:print('Prüfsumme, Patch-Anker und Syntax OK. Keine Änderungen.');return
    backup=root/('backup_v076321_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir();shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(dir=root,prefix='.pv-limit-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(new);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('V0.76.3.2.1 installiert. Sicherung:',backup)
    print('Keine Datenbankänderungen oder Steuerbefehle. Vor Neustart testen.')
if __name__=='__main__':main()
