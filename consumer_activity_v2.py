"""Read-only inferred LG activity intervals; no production profile changes."""
from datetime import datetime, timezone
from collections import defaultdict
from contextlib import closing
import sqlite3
from bisect import bisect_right
import consumer_classification as cc

MAX_GAP = 660

def instant(s):
    t = datetime.fromisoformat(s) if isinstance(s, str) else s
    if not isinstance(t, datetime) or t.utcoffset() is None:
        raise ValueError('aware timestamp required')
    return t.astimezone(timezone.utc)

def intervals(kind, rows, now):
    now = instant(now)
    groups = defaultdict(set)
    for row in rows:
        try:
            stamp, state, quality = row
            t = instant(stamp)
            if t <= now:
                groups[t].add(cc.classify_state(kind, state, quality))
        except (ValueError, TypeError, OverflowError):
            # Unlocatable corruption: no safe inference for this device.
            return []
    points = sorted((t, next(iter(v)) if len(v)==1 else 'unknown') for t,v in groups.items())
    out = []
    for (a,x),(b,y) in zip(points,points[1:]):
        status = 'unknown' if (b-a).total_seconds()>MAX_GAP or 'unknown' in (x,y) else ('active' if 'active' in (x,y) else 'inactive')
        out.append((a,b,status))
    return out

class IntervalIndex:
    def __init__(self, items):
        self.items = ()
        self.ends = ()
        try:
            rows = sorted((instant(a), instant(b), state) for a,b,state in items)
            if any(a>=b or state not in ('active','inactive','unknown') for a,b,state in rows):
                return
            if any(x[1]>y[0] for x,y in zip(rows,rows[1:])):
                return
            self.items = tuple(rows)
            self.ends = tuple(b for a,b,state in rows)
        except (ValueError, TypeError, OverflowError):
            return

    def __iter__(self): return iter(self.items)
    def __len__(self): return len(self.items)


def assess(items, begin, end):
    begin,end = instant(begin),instant(end)
    if end<=begin: raise ValueError('invalid interval')
    cursor=begin
    unknown=False
    active=False
    index = items if isinstance(items, IntervalIndex) else IntervalIndex(items)
    for i in range(bisect_right(index.ends, begin), len(index.items)):
        a,b,state = index.items[i]
        if a>=end: break
        if a>cursor: unknown=True
        if state=='active': active=True
        elif state!='inactive': unknown=True
        cursor=max(cursor,min(b,end))
    if active: return 'active'
    return 'unknown' if unknown or cursor<end else 'inactive'

def combined(profiles,begin,end):
    states=[assess(profiles.get(k,[]),begin,end) for k in ('washer','dryer')]
    return 'active' if 'active' in states else ('inactive' if all(s=='inactive' for s in states) else 'unknown')

def read(now=None):
    import lg_cycles as lg
    import device_history as h
    now=instant(now or datetime.now(timezone.utc))
    ids=cc.identities(lg.load()['directory'])
    result={}
    with closing(sqlite3.connect(h.DB.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as c:
        c.execute('PRAGMA query_only=ON')
        if c.execute('PRAGMA user_version').fetchone()[0]!=1: raise ValueError('archive version')
        for k in ('washer','dryer'):
            rows=c.execute('SELECT timestamp,state,quality FROM device_measurements WHERE source=? AND device_id=? ORDER BY timestamp',('lg',ids[k])).fetchall() if k in ids else []
            result[k]=IntervalIndex(intervals(k,rows,now))
    return result

def selftest():
    from datetime import timedelta
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    at=lambda s:t+timedelta(seconds=s)
    row=lambda s,state,q='valid':(at(s),state,q)
    make=lambda rows:intervals('washer',rows,at(2000))
    off=row(0,'POWER_OFF')
    checks=[make([off,row(300,'POWER_OFF')])[0][2]=='inactive',make([off,row(300,'RUNNING')])[0][2]=='active',make([row(0,'RUNNING'),row(300,'POWER_OFF')])[0][2]=='active',make([off,row(660,'POWER_OFF')])[0][2]=='inactive',make([off,row(661,'POWER_OFF')])[0][2]=='unknown',make([off,row(300,'POWER_OFF','unknown')])[0][2]=='unknown',make([off,row(0,'RUNNING'),row(300,'POWER_OFF')])[0][2]=='unknown',make([off,off])==[],make([off,row(2001,'POWER_OFF')])==[]]
    p=make([off,row(300,'POWER_OFF'),row(600,'POWER_OFF')])
    checks += [assess(p,at(0),at(600))=='inactive',assess(p,at(-1),at(300))=='unknown',assess(p,at(300),at(601))=='unknown',combined({'washer':p},at(0),at(60))=='unknown',combined({'washer':p,'dryer':p},at(0),at(60))=='inactive']
    print('Bestanden:',sum(checks),'/',len(checks)); assert all(checks)

if __name__=='__main__':
    import sys
    if '--test' in sys.argv: selftest()
    else:
        for k,items in read().items():
            print(k, 'Intervalle:',len(items), 'Sekunden:',{s:round(sum((b-a).total_seconds() for a,b,v in items if v==s),2) for s in ('inactive','active','unknown')})
