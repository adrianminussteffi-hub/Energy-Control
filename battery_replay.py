"""Read-only historical battery replay; no device control."""
import math, sqlite3, json
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import defaultdict
UTC=timezone.utc
TZ=ZoneInfo('Europe/Berlin')
ROOT=Path(__file__).resolve().parent

def finite(v):
    return type(v) in (int,float) and math.isfinite(v)

def bounds(day):
    return tuple(datetime.combine(d,datetime.min.time(),TZ).astimezone(UTC) for d in (day,day+timedelta(days=1)))

def prepare(day, measurements, prices):
    a,b=bounds(day); n=int((b-a).total_seconds()/60)
    groups=defaultdict(set)
    for stamp,pv,house,soc,samples in measurements:
        try:
            t=datetime.fromisoformat(stamp)
            if t.tzinfo is None: continue
            t=t.astimezone(UTC)
            center=(t-timedelta(seconds=30)).replace(second=0,microsecond=0)
            i=int((center-a).total_seconds()/60)
            if 0<=i<n: groups[i].add((pv,house,soc,samples))
        except (ValueError,TypeError,OverflowError): continue
    good={}
    for i,vs in groups.items():
        if len(vs)!=1: continue
        pv,h,s,k=next(iter(vs))
        if all(map(finite,(pv,h,s,k))) and 0<=pv<=8000 and 0<=h<=30000 and 0<=s<=100 and type(k) is int and 8<=k<=60: good[i]=(pv,h,s)
    rows=[]; bad=0; missing_prices=0
    for i in range(0,n,15):
        v=[good[j] for j in range(i,i+15) if j in good]
        t=a+timedelta(minutes=i); p=prices.get(int(t.timestamp()))
        if len(v)<14: bad+=1
        if not finite(p): missing_prices+=1
        if len(v)>=14 and finite(p): rows.append(dict(time=t,pv=sum(x[0] for x in v)/len(v)/4000,load=sum(x[1] for x in v)/len(v)/4000,price=p,fallback=False))
    q=dict(day=day.isoformat(),valid_minutes=len(good),expected_minutes=n,coverage_pct=round(100*len(good)/n,4),bad_quarters=bad,missing_prices=missing_prices,estimated_minutes=n-len(good),conflicting_minutes=sum(len(v)>1 for v in groups.values()),controls_enabled=False,actual_savings_eur=None)
    if len(good)*100<98*n or bad or missing_prices or 0 not in good:
        return dict(q,status='waiting',reason='Messdaten, Preise oder Anfangs-SOC unzureichend'),[],None
    return dict(q,status='ready'),rows,good[0][2]

def evaluate(day, measurements, prices, settings, solver):
    q,rows,soc=prepare(day,measurements,prices)
    if q['status']!='ready': return q
    result=solver(rows,soc,settings,allow_grid_charge=False)
    a,b=result['reference'],result['optimized']
    if abs(a['end_pct']-b['end_pct'])>0.001: raise ValueError('End-SOC nicht vergleichbar')
    return dict(q,mode='perfect_foresight_simulation',start_soc_pct=soc,grid_charge_model_allowed=False,reference=a,optimized=b,cash_gain_eur=result['cash_saving_eur'],objective_gain_eur=result['objective_saving_eur'])

def replay(day):
    if day>=datetime.now(TZ).date(): raise ValueError('Nur abgeschlossene Tage')
    import battery_simulation as battery
    import battery_archive as archive
    a,b=bounds(day)
    from contextlib import closing
    with closing(sqlite3.connect((ROOT/'data/energy.db').as_uri()+'?mode=ro',uri=True)) as db:
        # Parse timestamps in Python to avoid lexical timestamp format differences.
        measurements=db.execute('SELECT timestamp,pv_w,house_w,soc,samples FROM fronius_minutes WHERE timestamp>=? AND timestamp<?',((a-timedelta(days=1)).date().isoformat(),(b+timedelta(days=1)).date().isoformat())).fetchall()
    with closing(sqlite3.connect((ROOT/'data/energy_costs.db').as_uri()+'?mode=ro',uri=True)) as db:
        prices=dict(db.execute('SELECT slot,total FROM prices WHERE slot>=? AND slot<?',(int(a.timestamp()),int(b.timestamp()))))
    return evaluate(day,measurements,prices,archive.load_settings(),battery.solve_rows)

def self_test():
    for day,n in [(date(2026,12,19),1440),(date(2026,3,29),1380),(date(2026,10,25),1500)]:
        a,b=bounds(day)
        m=[((a+timedelta(minutes=i+1)).isoformat(),400.,800.,50.,12) for i in range(n)]
        p={int(a.timestamp())+i*60:.3 for i in range(0,n,15)}
        q,r,s=prepare(day,m,p); assert q['status']=='ready' and len(r)==n//15 and s==50 and abs(r[0]['load']-.2)<1e-9
        assert prepare(day,m+[m[0]],p)[0]['valid_minutes']==n
        assert prepare(day,m[:1]+m[2:],p)[0]['status']=='ready'
        assert prepare(day,m[:1]+m[3:],p)[0]['status']=='waiting'
        assert prepare(day,m[1:],p)[0]['status']=='waiting'
        assert prepare(day,m,dict(list(p.items())[1:]))[0]['status']=='waiting'
        assert prepare(day,m+[(m[0][0],500.,800.,50.,12)],p)[0]['status']=='waiting'
    print('21 Datenqualitaetspruefungen bestanden')

if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--self-test']: self_test()
    else:
        for arg in sys.argv[1:]: print(json.dumps(replay(date.fromisoformat(arg)),ensure_ascii=False))
