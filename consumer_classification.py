"""Read-only classification; does not modify the production load profile."""
import hashlib
from datetime import datetime, timezone

CATEGORIES = {'washer':'observed_flexible','dryer':'observed_flexible','dishwasher':'unobserved_flexible','car':'separate_model','wattpilot':'separate_model','ohmpilot':'separate_model'}
ACTIVE = {'washer':frozenset('RUNNING DRYING STEAM_SOFTENING REFRESHING DETECTING COOL_DOWN SPINNING RINSING'.split()), 'dryer':frozenset('DETECTING COOLING RUNNING'.split())}
HOLD = frozenset('PAUSE RINSE_HOLD WRINKLE_CARE'.split())

def category(kind):
    return CATEGORIES.get(kind, 'unclassified')

def classify_state(kind, state, quality):
    if kind not in ACTIVE or quality != 'valid' or not isinstance(state,str): return 'unknown'
    if state in ACTIVE[kind] or state in HOLD: return 'active'
    if state in ('POWER_OFF','SLEEP'): return 'inactive'
    return 'unknown'

def identities(directory):
    if not isinstance(directory,dict): return {}
    ids=directory.get('ids',{})
    if not isinstance(ids,dict): return {}
    result={k:hashlib.sha256(('lg:'+v).encode()).hexdigest() for k,v in ids.items() if k in ACTIVE and isinstance(v,str) and v.strip()}
    if len(set(result.values()))!=len(result): return {}
    return result

def snapshot():
    import lg_cycles as lg
    import device_history as h
    import sqlite3
    from contextlib import closing
    ids=identities(lg.load()['directory'])
    result={}
    with closing(sqlite3.connect(h.DB.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as c:
        c.execute('PRAGMA query_only=ON')
        if c.execute('PRAGMA user_version').fetchone()[0]!=1: raise ValueError('archive version')
        for kind in ACTIVE:
            ident=ids.get(kind)
            row=c.execute('SELECT timestamp,state,quality FROM device_measurements WHERE source=? AND device_id=? ORDER BY timestamp DESC LIMIT 1',('lg',ident)).fetchone() if ident else None
            status='unknown'
            if row:
                t=datetime.fromisoformat(row[0]); age=(datetime.now(timezone.utc)-t).total_seconds() if t.tzinfo else -1
                if 0<=age<=660: status=classify_state(kind,row[1],row[2])
            result[kind]={'mapped':bool(ident),'classification':status,'timestamp':row[0] if row else None}
    return result

if __name__=='__main__':
    import json
    print(json.dumps(snapshot(),indent=2))
