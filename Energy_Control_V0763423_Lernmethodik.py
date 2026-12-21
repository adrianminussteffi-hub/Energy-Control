#!/usr/bin/env python3
import argparse, ast, hashlib, os, shutil, tempfile
from pathlib import Path
from datetime import datetime
EXPECTED='b830e063b2c68924a8041bfd61d697ce24f16a3ccd8222ab8a08895831798396'
HELPER='''def learning_models(samples, today):
    if not samples:
        return {k:None for k in ("median_w","mean_w","weighted_w","hybrid_w","std_w","min_w","max_w")}
    med=statistics.median([m for d,m,a in samples])
    means=[a for d,m,a in samples]
    weights=[0.5**((today-d).days/14) for d,m,a in samples]
    weighted=sum(a*w for a,w in zip(means,weights))/sum(weights)
    return {k:round(v,1) for k,v in {"median_w":med,"mean_w":statistics.mean(means),"weighted_w":weighted,"hybrid_w":(med+weighted)/2,"std_w":statistics.pstdev(means),"min_w":min(means),"max_w":max(means)}.items()}

'''
def patch(s):
    anchors=[('def summarize(house,ev,now):',HELPER+'def summarize(house,ev,now):'),('    distribution=defaultdict(list)','    distribution=defaultdict(list)\n    model_samples=defaultdict(list)'),('        distribution[(bucket_day(d),q)].append(statistics.median(vals))','        distribution[(bucket_day(d),q)].append(statistics.median(vals))\n        model_samples[(bucket_day(d),q)].append((d,statistics.median(vals),statistics.mean(vals)))'),('"days":len(s),"ready":len(s)>=MIN_DAYS}', '"days":len(s),"ready":len(s)>=MIN_DAYS,\n                         "models":learning_models(model_samples[(kind,q)],today)}')]
    for a,b in anchors:
        if s.count(a)!=1: raise SystemExit('Patch anchor mismatch: '+repr(a)+'; no files changed.')
        s=s.replace(a,b)
    return s

def test():
    import statistics
    from datetime import date,timedelta
    ns={'statistics':statistics};exec(HELPER,ns); f=ns['learning_models']; d=date(2027,1,1)
    a=f([(d-timedelta(days=1),300,720)],d)
    b=f([(d-timedelta(days=1),300,300),(d-timedelta(days=15),900,900)],d)
    checks=[a['median_w']==300,a['mean_w']==720,a['weighted_w']==720,a['hybrid_w']==510,a['std_w']==0,b['mean_w']==600,b['weighted_w']==500,b['hybrid_w']==550,b['std_w']==300,b['min_w']==300,b['max_w']==900,all(v is None for v in f([],d).values())]
    if not all(checks):raise SystemExit('Model self-test failed')
    print('Model self-test:',sum(checks),'/',len(checks))
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    p=Path(__file__).resolve().parent/'load_profile.py';raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED:raise SystemExit('SHA256 mismatch; no files changed.')
    s=patch(raw.decode('utf-8'));compile(s,str(p),'exec');test();print('SHA256, patch anchors and syntax: OK')
    if args.check:print('Check only; no files changed.');return
    backup=p.parent/('backup_v0763423_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir();shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.load_profile_')
    try:
        with os.fdopen(fd,'wb') as f:f.write(s.encode('utf-8'));f.flush();os.fsync(f.fileno())
        shutil.copymode(p,tmp);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Installed:',p);print('Backup:',backup)
if __name__=='__main__':main()
