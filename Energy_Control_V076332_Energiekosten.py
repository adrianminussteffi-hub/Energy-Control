#!/usr/bin/env python3
"""Energy Control: guarded energy-cost patch; run --check first."""
import ast, hashlib, pathlib, shutil, tempfile, os, sys, datetime, copy
EXPECTED='be86190841da4d681d543cca3c18a17167a2fd542d25b14de8d8712398bea809'
HELPERS='''
def _ec_rows(rows):
    grouped = {}
    for row in rows:
        try:
            t = epoch(row[0])
            if not math.isfinite(t): continue
        except (ValueError, TypeError, OverflowError):
            continue
        values = tuple(row[1:])
        if t not in grouped: grouped[t] = values
        elif grouped[t] != values: grouped[t] = None
    for t, values in sorted(grouped.items()):
        yield (iso(t), *(values if values is not None else (None, None, None, 0)))

def _ec_power(v, lo, hi):
    return finite(v) and lo <= v <= hi

def _ec_keep(old, new):
    return any(finite(old.get(k)) and old[k] > new[k] + 1e-6 for k in ('grid_seconds','pv_seconds','house_seconds','priced_seconds'))

def _ec_write_day(db, day, row, now):
    key = day.isoformat()
    previous = db.execute('SELECT payload FROM days WHERE day=?', (key,)).fetchone()
    if previous and day < now.astimezone(TZ).date():
        old = json.loads(previous[0])
        if _ec_keep(old, row): return
    db.execute('INSERT INTO days(day,payload) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET payload=excluded.payload', (key,json.dumps(row,allow_nan=False)))
'''
def patch_source(source):
    tree=ast.parse(source); funcs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
    counts={}
    def mark(k): counts[k]=counts.get(k,0)+1
    class Patch(ast.NodeTransformer):
        def visit_For(self,n):
            self.generic_visit(n)
            if isinstance(n.target,(ast.Tuple,ast.List)) and len(n.target.elts)==5:
                n.iter=ast.Call(ast.Name('_ec_rows',ast.Load()),[n.iter],[]); mark('rows')
            return n
        def visit_If(self,n):
            self.generic_visit(n)
            return n
        def visit_BoolOp(self,n):
            self.generic_visit(n)
            s=ast.unparse(n)
            for name,hi in [('pv',8000),('house',30000)]:
                if s in (f'finite({name}) and {name} >= 0',f'finite({name}) and 0 <= {name}'):
                    mark(name); return ast.parse(f'_ec_power({name},0,{hi})',mode='eval').body
            return n
        def visit_Call(self,n):
            self.generic_visit(n)
            if ast.unparse(n)=='finite(grid)':
                mark('grid'); return ast.parse('_ec_power(grid,-10000,30000)',mode='eval').body
            return n
    # Infer actual variable names from the five-column measurement loop.
    daily=funcs['daily']; loops=[n for n in ast.walk(daily) if isinstance(n,ast.For) and isinstance(n.target,(ast.Tuple,ast.List)) and len(n.target.elts)==5]
    if len(loops)!=1: raise ValueError('Measurement loop not uniquely identified')
    names=[ast.unparse(x) for x in loops[0].target.elts]; _,pv,house,grid,samples=names
    class Daily(ast.NodeTransformer):
        def visit_For(self,n):
            self.generic_visit(n)
            if n is loops[0]: n.iter=ast.Call(ast.Name('_ec_rows',ast.Load()),[n.iter],[]); mark('rows')
            return n
        def visit_BoolOp(self,n):
            self.generic_visit(n); s=ast.unparse(n)
            for name,hi,label in [(pv,8000,'pv'),(house,30000,'house')]:
                if s in (f'finite({name}) and {name} >= 0',f'finite({name}) and 0 <= {name}'):
                    mark(label); return ast.parse(f'_ec_power({name},0,{hi})',mode='eval').body
            return n
        def visit_Call(self,n):
            self.generic_visit(n)
            if ast.unparse(n)==f'finite({grid})':
                mark('grid'); return ast.parse(f'_ec_power({grid},-10000,30000)',mode='eval').body
            return n
    Daily().visit(daily)
    class Collect(ast.NodeTransformer):
        def visit_Expr(self,n):
            c=n.value
            if isinstance(c,ast.Call) and isinstance(c.func,ast.Attribute) and c.func.attr=='execute' and c.args and isinstance(c.args[0],ast.Constant) and 'INSERT INTO days' in str(c.args[0].value):
                # Extract existing day and payload expressions, preserving variable names.
                args=c.args[1]; key,payload=args.elts
                if not isinstance(key,ast.Call) or not isinstance(payload,ast.Call): raise ValueError('Unexpected day write')
                mark('history'); return ast.Expr(ast.Call(ast.Name('_ec_write_day',ast.Load()),[c.func.value,key.func.value,payload.args[0],ast.Name('now',ast.Load())],[]))
            return self.generic_visit(n)
    Collect().visit(funcs['collect'])
    class Prices(ast.NodeTransformer):
        def visit_Call(self,n):
            self.generic_visit(n)
            if isinstance(n.func,ast.Attribute) and n.func.attr=='executemany' and n.args and isinstance(n.args[0],ast.Constant) and 'INSERT INTO prices' in str(n.args[0].value):
                rows=n.args[1]; n.args[1]=ast.parse(f'[r for r in {ast.unparse(rows)} if old.get(r[0]) != r[1]]',mode='eval').body; mark('prices')
            return n
    Prices().visit(funcs['retain_prices'])
    if counts!={'rows':1,'pv':1,'house':1,'grid':1,'history':1,'prices':1}: raise ValueError(f'Unexpected patch anchors: {counts}')
    # Add explicit coverage metadata without changing existing measured-cost semantics.
    snap=funcs['snapshot']; returns=[n for n in snap.body if isinstance(n,ast.Return)]
    if len(returns)!=1 or not isinstance(returns[0].value,ast.Name): raise ValueError('Unexpected snapshot return')
    r=returns[0].value.id
    extra=f'''\n{r}['measurement_coverage_pct'] = min(100.0,100.0*{r}['grid_seconds']/{r}['expected_seconds']) if {r}['expected_seconds']>0 else None
{r}['measurement_complete'] = {r}['expected_seconds']>0 and {r}['grid_seconds'] >= {r}['expected_seconds']-1e-6
{r}['cost_scope'] = 'measured_intervals_only'
if {r}['grid_seconds']>0 and {r}['import_kwh']==0:
    {r}['import_eur']=0.0
    {r}['net_eur']=-{r}['export_eur']
'''
    i=snap.body.index(returns[0]); snap.body[i:i]=ast.parse(extra).body
    tree.body[tree.body.index(daily):tree.body.index(daily)]=ast.parse(HELPERS).body
    ast.fix_missing_locations(tree); out=ast.unparse(tree)+'\n'; compile(out,'energy_costs.py','exec'); return out

def main():
    p=pathlib.Path('energy_costs.py'); raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED: raise SystemExit('STOP: original SHA256 mismatch')
    out=patch_source(raw.decode()); print('Patch anchors and syntax: OK')
    if '--check' in sys.argv: print('Check only; no files changed.'); return
    if len(sys.argv)!=1: raise SystemExit('Use --check or no arguments')
    backup=pathlib.Path('backup_v076332_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')); backup.mkdir(mode=0o700); shutil.copy2(p,backup/p.name)
    fd,tmp=tempfile.mkstemp(dir='.',prefix='.energy_costs_');
    try:
        with os.fdopen(fd,'w') as f: f.write(out); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp,p.stat().st_mode & 0o777); os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print('Installed; backup:',backup,'; no database or device changes')
if __name__=='__main__': main()
