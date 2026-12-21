#!/usr/bin/env python3
import hashlib, pathlib, tempfile, os, shutil, sys, ast
from datetime import datetime
BASE=pathlib.Path(__file__).resolve().parent
MODULE='''"""Archive observed LG states and newly completed cycles, without cloud calls."""
import hashlib, sqlite3
import device_history as h

STATES={"washer":set("RUNNING DRYING STEAM_SOFTENING REFRESHING DETECTING COOL_DOWN SPINNING RINSING".split()),"dryer":set("DETECTING COOLING RUNNING".split())}
COMMON=set("POWER_OFF INITIAL SLEEP RESERVED PAUSE RINSE_HOLD WRINKLE_CARE END ERROR".split())

def key(did):
    if not isinstance(did,str) or not did.strip(): raise ValueError("device identity")
    return hashlib.sha256(("lg:"+did).encode()).hexdigest()

def quality(kind,state):
    if kind not in STATES: raise ValueError("device kind")
    return "valid" if isinstance(state,str) and state in STATES[kind]|COMMON else "unknown"

def archive(kind,did,reading,stamp,event=None):
    try:
        ident=key(did)
        state=reading.get("state")
        q=quality(kind,state)
        if not h.DB.is_file(): raise ValueError("archive missing")
        with sqlite3.connect(h.DB,timeout=3) as c:
            if c.execute("PRAGMA user_version").fetchone()[0]!=1: raise ValueError("archive version")
            h.measurement(c,"lg",ident,stamp,state=state if q=="valid" else "UNKNOWN",quality=q)
        if event is not None:
            if state!="END" or event.get("device")!=kind or h.utc(event["end"])!=h.utc(stamp): raise ValueError("event mismatch")
            with sqlite3.connect(h.DB,timeout=3) as c:
                h.cycle(c,"lg",ident,event["id"],event["start"],event["end"])
    except (sqlite3.Error,OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        print("LG cycle archive warning:",type(exc).__name__)
'''

def patch(s):
    changes=[('        for kind in KINDS.values():\n            if kind not in readings:', '        archive_rows=[]\n        for kind in KINDS.values():\n            if kind not in readings:'),('                continue\n            reading,t,did=readings[kind]', '                did=directory.get("ids",{}).get(kind)\n                if did: archive_rows.append((kind,did,d["devices"][kind],d["devices"][kind]["timestamp"],None))\n                continue\n            reading,t,did=readings[kind]'),('            event=transition(d,kind,reading,t,did)', '            event=transition(d,kind,reading,t,did)\n            archive_rows.append((kind,did,reading,iso(t),event))'),('        save(d)\n        print("LG-Zyklen:",', '        save(d)\n        from lg_cycle_archive import archive\n        for args in archive_rows: archive(*args)\n        print("LG-Zyklen:",')]
    for old,new in changes:
        if s.count(old)!=1: raise ValueError('anchor mismatch: '+old[:60])
        s=s.replace(old,new,1)
    return s

def atomic(p,s):
    fd,n=tempfile.mkstemp(dir=p.parent,prefix='.'+p.name)
    try:
        with os.fdopen(fd,'w') as f: f.write(s); f.flush(); os.fsync(f.fileno())
        os.replace(n,p)
    finally:
        if os.path.exists(n): os.unlink(n)

def main():
    for name,digest in {'lg_cycles.py':'d5c2a432d7aab1c1018b46c15453ed75fc15387749d97186874f860766db4341','device_history.py':'0bd24ec62628055bbf327327cabd81662de152059b4f6f8b60fe2fa21b514ba9'}.items():
        if hashlib.sha256((BASE/name).read_bytes()).hexdigest()!=digest: raise ValueError('SHA mismatch: '+name)
    p=BASE/'lg_cycles.py'; m=BASE/'lg_cycle_archive.py'
    if m.exists(): raise ValueError('module already exists')
    updated=patch(p.read_text()); compile(updated,str(p),'exec'); compile(MODULE,str(m),'exec')
    print('SHA, anchors, syntax: OK')
    if '--check' in sys.argv: return
    backup=BASE/('backup_v076342422_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')); backup.mkdir(mode=0o700); shutil.copy2(p,backup/p.name)
    atomic(m,MODULE)
    try: atomic(p,updated)
    except BaseException: m.unlink(); raise
    print('Installed. Backup:',backup)
if __name__=='__main__': main()
