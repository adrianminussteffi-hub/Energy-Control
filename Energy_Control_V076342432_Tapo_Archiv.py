from pathlib import Path
import hashlib, os, shutil, tempfile, argparse
from datetime import datetime
SOURCE = '''"""Read-only Tapo history adapter."""
import re
import sqlite3
import math
import device_history as h


def bounded(value, maximum):
    try:
        return float(value) if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= maximum else None
    except OverflowError:
        return None


def normalize(row):
    ident = row.get("id")
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise ValueError("device identity")
    stamp = h.checked_time(row["timestamp"])
    if row.get("status") != "online" or type(row.get("on")) is not bool:
        return ident, stamp, None, None, "UNKNOWN", "unknown"
    model = row.get("model")
    energy = isinstance(model, str) and model.upper().startswith("P110")
    power = bounded(row.get("power_w"), 3680) if energy else None
    today = bounded(row.get("today_kwh"), 88.32) if energy else None
    return ident, stamp, power, today, "ON" if row["on"] else "OFF", "valid"


def archive(data):
    count = 0
    try:
        if not h.DB.is_file():
            raise ValueError("archive missing")
        with sqlite3.connect(h.DB, timeout=3) as c:
            if c.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("archive version")
            for row in data["devices"]:
                try:
                    values = normalize(row)
                    h.measurement(c, "tapo", *values)
                    count += 1
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                    print("Tapo archive row warning:", type(exc).__name__)
        print("Tapo archive:", count, "accepted")
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print("Tapo archive warning:", type(exc).__name__)
        return 0
    return count
'''

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--check',action='store_true'); args=parser.parse_args()
    p=Path('tapo_collector.py'); h=Path('device_history.py'); dest=Path('tapo_archive.py')
    for path, expected in [(p,'25dcbf6bff4124d982d662d47d06befb91a213f505c42794867a5450d0620120'),(h,'0bd24ec62628055bbf327327cabd81662de152059b4f6f8b60fe2fa21b514ba9')]:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected: raise SystemExit('SHA mismatch: '+str(path))
    if dest.exists(): raise SystemExit('Archive module already exists')
    raw=p.read_bytes(); anchor=b'        log(data)\n        print("Nur Lesezugriffe.")'; replacement=b'        try:\n            from tapo_archive import archive\n            archive(data)\n        except Exception as exc:\n            print("Tapo archive warning:", type(exc).__name__)\n'+anchor
    if raw.count(anchor)!=1: raise SystemExit('Anchor mismatch')
    updated=raw.replace(anchor,replacement); compile(updated,str(p),'exec'); compile(SOURCE,str(dest),'exec')
    print('SHA, anchor, syntax: OK')
    if args.check: return
    backup=p.with_name('tapo_collector_before_v076342432_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.py'); shutil.copy2(p,backup)
    def write(path, content):
        fd,tmp=tempfile.mkstemp(dir='.',prefix=path.name+'.');
        try:
            with os.fdopen(fd,'wb') as f: f.write(content); f.flush(); os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    write(dest,SOURCE.encode()); write(p,updated)
    print('Installed. Backup:',backup)
    for path in (p,dest): print(hashlib.sha256(path.read_bytes()).hexdigest(),path)
if __name__=='__main__': main()
