import ast, hashlib, sys, shutil, os, tempfile
from pathlib import Path
from datetime import datetime
EXPECTED='5814f472269e813b2abc3c134209421fba52f9778f57d8a1841ed7d88f3a5e47'
HELPER='''def _validate_simulation_rows(rows, soc, s, allow_grid_charge):
    if type(allow_grid_charge) is not bool:
        raise ValueError("Ungültige Netzladeannahme.")
    s = validate(s)
    if not finite(soc) or not 0 <= soc <= 100:
        raise ValueError("Gemessener Ladezustand ungültig.")
    if not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= 200:
        raise ValueError("Ungültiger Simulationszeitraum.")
    previous = None
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError("Ungültige Viertelstunde.")
        t = r.get("time")
        if not isinstance(t, datetime) or t.utcoffset() is None:
            raise ValueError("Zeitstempel ohne Zeitzone.")
        t = t.astimezone(UTC)
        if t.minute % 15 or t.second or t.microsecond or (previous is not None and t-previous != STEP):
            raise ValueError("Viertelstunden nicht lückenlos.")
        previous = t
        for key, limit in (("load", 7.5), ("pv", 2.0)):
            v = r.get(key)
            if not finite(v) or not 0 <= v <= limit:
                raise ValueError("Ungültige Energie: " + key)
        price = r.get("price")
        if not finite(price) or abs(price) > 100:
            raise ValueError("Ungültiger Modellpreis.")
        if type(r.get("fallback", False)) is not bool:
            raise ValueError("Ungültige Profilkennzeichnung.")
    return s

'''
def patch(src):
    tree=ast.parse(src)
    f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='solve_rows')
    lines=src.splitlines(keepends=True)
    pos=f.body[0].lineno-1
    lines.insert(pos,'    s = _validate_simulation_rows(rows, soc, s, allow_grid_charge)\n')
    lines.insert(f.lineno-1,HELPER)
    out=''.join(lines)
    compile(out,'battery_simulation.py','exec')
    return out

def main():
    if sys.argv[1:] not in ([],['--check']): raise SystemExit('Use --check or no arguments')
    p=Path('battery_simulation.py'); raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED: raise SystemExit('Original SHA256 mismatch; no changes')
    out=patch(raw.decode()); print('Patch anchors and syntax: OK')
    if '--check' in sys.argv: print('Check only; no files changed.'); return
    backup=Path('backup_v076341_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')); backup.mkdir(); shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(dir='.',prefix='.battery_')
    try:
        with os.fdopen(fd,'w') as f: f.write(out); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp,p.stat().st_mode & 0o777); os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print('Installed; backup:',backup,'; no database or device changes')
if __name__=='__main__': main()
