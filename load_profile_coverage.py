"""Experimental LG coverage diagnostics, read-only; no production changes."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import load_profile as lp
import consumer_activity as ca

STATES=('inactive','active','unknown')
DEVICES=('washer','dryer','combined')

def quality(n,known):
    if not n or not known:return 'unavailable'
    p=100*known/n
    return 'insufficient' if p<50 else 'limited' if p<80 else 'good' if p<95 else 'very_good'

def metrics(c):
    n=sum(c.values()); known=c['inactive']+c['active']
    return {**{s:c[s] for s in STATES},'minutes':n,'coverage_pct':round(100*known/n,2) if n else None,'usable_pct':round(100*c['inactive']/n,2) if n else None,'quality':quality(n,known)}

def evaluate(house,ev,now,profiles):
    totals=defaultdict(Counter); days=defaultdict(lambda:defaultdict(Counter)); quarters=defaultdict(lambda:defaultdict(Counter))
    indexes={k:ca.IntervalIndex(profiles.get(k,[])) for k in DEVICES[:2]}
    def screen(begin,end):
        states={k:ca.assess(indexes[k],begin,end) for k in DEVICES[:2]}
        v=list(states.values()); states['combined']='active' if 'active' in v else 'inactive' if all(x=='inactive' for x in v) else 'unknown'
        local=(end-timedelta(seconds=30)).astimezone(lp.TZ)
        day=local.date().isoformat(); q=f'{lp.bucket_day(local.date())}:{lp.quarter_key(local):02d}'
        for k,s in states.items():
            totals[k][s]+=1; days[day][k][s]+=1; quarters[q][k][s]+=1
        return states['combined']
    a=lp.summarize(house,ev,now); b=lp.summarize(house,ev,now,activity_filter=screen)
    n=a['stats']['usable_minutes']
    if any(sum(totals[k].values())!=n for k in DEVICES) or totals['combined']['inactive']!=b['stats']['usable_minutes']:
        raise RuntimeError('coverage reconciliation failed')
    return {'computed_at':now.isoformat(),'scope':'inferred LG states among baseline-eligible minutes; dishwasher unobserved; no automatic switching','overall':{k:metrics(totals[k]) for k in DEVICES},'days':{d:{k:metrics(v[k]) for k in DEVICES} for d,v in sorted(days.items())},'quarters':{f'{kind}:{q:02d}':{k:metrics(quarters[f'{kind}:{q:02d}'][k]) for k in DEVICES} for kind in ('weekday','weekend') for q in range(96)},'readiness':{k:{'baseline_ready':a['profiles'][k]['ready_quarters'],'filtered_ready':b['profiles'][k]['ready_quarters'],'filtered_sample_days':b['profiles'][k]['sample_days']} for k in ('weekday','weekend')},'production_switch_allowed':False}

def snapshot():
    now=datetime.now(timezone.utc); h,e=lp.read_rows(now)
    return evaluate(h,e,now,ca.read(now))

def selftest():
    cases=[(0,0,'unavailable'),(100,0,'unavailable'),(100,1,'insufficient'),(100,49,'insufficient'),(100,50,'limited'),(100,79,'limited'),(100,80,'good'),(100,94,'good'),(100,95,'very_good'),(100,100,'very_good')]
    checks=[quality(n,k)==v for n,k,v in cases]
    m=metrics(Counter(inactive=20,active=75,unknown=5)); checks += [m['coverage_pct']==95,m['usable_pct']==20,m['minutes']==100,metrics(Counter())['coverage_pct'] is None]
    if not all(checks):raise RuntimeError('selftest failed')
    print(f'Bestanden: {sum(checks)}/{len(checks)}')

if __name__=='__main__':
    import sys
    if '--test' in sys.argv:selftest()
    else:
        d=snapshot()
        if '--full' not in sys.argv:d.pop('quarters')
        print(json.dumps(d,indent=2,allow_nan=False))
