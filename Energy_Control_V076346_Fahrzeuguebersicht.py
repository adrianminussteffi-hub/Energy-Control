#!/usr/bin/env python3
"""Energy Control V0.76.3.4.6 – kompakte Fahrzeugübersicht.
Nur HTML-Patch für V0.76.3.4.5; keine API-, Daten- oder Steuerungsänderung.
Aufruf im Projektverzeichnis: .venv/bin/python Energy_Control_V076346_Fahrzeuguebersicht.py
"""
from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

OLD = 'V0.76.3.4.5'
NEW = 'V0.76.3.4.6'
DASHBOARD = 'dashboard_v0_76_3_4.html'
MARKER = 'ecv346Panel'
PANEL_ANCHOR = '<div id="dp48Panel" class="dp48">'
RENDER_ANCHOR = "function dpDayRender(){\n const d=dpData,day=d?.days?.find(x=>x.date===$('dpDay').value);\n if(!day)return;"
PANEL = '''<style id="ecv346Style">
#ecv346Panel{margin:14px 0;padding:13px;border:1px solid var(--line);border-radius:14px;min-width:0}
#ecv346Panel h3{margin:0 0 4px;font-size:1.04rem}
#ecv346Panel .ecv-note{display:block;color:var(--muted);font-size:.79rem;line-height:1.45;margin:5px 0 0}
#ecv346Panel .ecv-car{padding:12px 0;border-bottom:1px solid var(--line);min-width:0}
#ecv346Panel .ecv-car:last-child{padding-bottom:0;border-bottom:0}
#ecv346Panel .ecv-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
#ecv346Panel .ecv-name{font-size:1rem;font-weight:650;overflow-wrap:anywhere}
#ecv346Panel .ecv-state{font-size:.77rem;color:var(--muted);white-space:normal}
#ecv346Panel .ecv-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 12px;margin:12px 0}
#ecv346Panel .ecv-metric{min-width:0}
#ecv346Panel .ecv-metric small{display:block;font-size:.77rem;color:var(--muted);line-height:1.35;margin-bottom:3px}
#ecv346Panel .ecv-metric strong{display:block;font-size:1.02rem;line-height:1.3;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
#ecv346Panel .ecv-source{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 12px;font-size:.82rem;margin-top:8px;font-variant-numeric:tabular-nums}
#ecv346Panel .ecv-bar{height:6px;border-radius:4px;overflow:hidden;display:flex;background:var(--line);margin:7px 0}
#ecv346Panel .ecv-pv{background:var(--solar,#e7bd60)}
#ecv346Panel .ecv-net{background:#8494a5}
#ecv346Panel details{margin-top:11px}
#ecv346Panel summary{cursor:pointer;color:var(--muted);font-size:.86rem;padding:6px 0}
#ecv346Panel .ecv-block{padding:8px 0;border-top:1px solid var(--line);font-size:.84rem;line-height:1.4}
#ecv346Panel .ecv-pause{font-size:.8rem;color:var(--muted);padding:5px 0}
@media(max-width:350px){#ecv346Panel{padding:10px}#ecv346Panel .ecv-grid{gap:8px}#ecv346Panel .ecv-metric strong{font-size:.93rem}}
</style>
<section id="ecv346Panel" aria-labelledby="ecv346Title" hidden>
 <h3 id="ecv346Title">Fahrzeugladeplanung</h3>
 <small id="ecv346Context" class="ecv-note"></small>
 <div id="ecv346Cars"></div>
 <small id="ecv346Note" class="ecv-note"></small>
</section>
'''
JS = r'''// Energy Control V0.76.3.4.6: Anzeige aus dem bereits berechneten Tagesfahrplan.
const ecv346Slot = 15*60*1000;
const ecv346Known = [['vehicle_1','Tesla Adrian'],['vehicle_2','Tesla Steffi']];
const ecv346Num = v => typeof v==='number' && Number.isFinite(v);
const ecv346Nonnegative = v => ecv346Num(v) && v>=0;
const ecv346Fmt = (v,digits=2) => ecv346Num(v)?v.toLocaleString('de-DE',{minimumFractionDigits:digits,maximumFractionDigits:digits}):'–';
const ecv346Money = v => ecv346Num(v)?v.toLocaleString('de-DE',{style:'currency',currency:'EUR'}):'–';
const ecv346Clock = (v,withZone=false) => new Intl.DateTimeFormat('de-DE',{timeZone:'Europe/Berlin',hour:'2-digit',minute:'2-digit',hourCycle:'h23',...(withZone?{timeZoneName:'short'}:{})}).format(v);
const ecv346Date = v => new Intl.DateTimeFormat('de-DE',{timeZone:'Europe/Berlin',day:'2-digit',month:'2-digit'}).format(v);
function ecv346Range(a,b,zone=false){
 const full=ecv346Date(a)!==ecv346Date(b);
 return ecv346Clock(a,zone)+' – '+(full?ecv346Date(b)+' ':'')+ecv346Clock(b,zone);
}
function ecv346Duration(minutes){
 const h=Math.floor(minutes/60),m=minutes%60;
 return (h?h+' h':'')+(m?(h?' ':'')+m+' min':'')||'0 min';
}
function ecv346Aggregate(d,day){
 if(!d||!day||!['ready','partial'].includes(d.status)||!Array.isArray(d.quarters))return null;
 const begin=Date.parse(day.start),end=Date.parse(day.end),n=(end-begin)/ecv346Slot;
 if(!Number.isInteger(n)||n<1||n>100||!ecv346Nonnegative(day.ev_kwh))return null;
 const rows=[];
 for(const q of d.quarters){
  if(!q||typeof q!=='object')return null;
  const t=Date.parse(q.start);
  if(!Number.isFinite(t))return null;
  if(t<begin||t>=end)continue;
  if(!ecv346Nonnegative(q.ev_kwh))return null;
  const stop=q.end==null?t+ecv346Slot:Date.parse(q.end);
  if(stop!==t+ecv346Slot||stop>end)return null;
  rows.push({q,t,stop});
 }
 rows.sort((a,b)=>a.t-b.t);
 if(rows.length!==n||rows.some((r,i)=>r.t!==begin+i*ecv346Slot))return null;
 const sum=rows.reduce((acc,r)=>acc+r.q.ev_kwh,0);
 if(Math.abs(sum-day.ev_kwh)>0.002)return null;
 const groups=new Map(ecv346Known.map(([id,name])=>[id,{key:id,name,rows:[]}]))
 let unknown=0;
 for(const r of rows){
  const q=r.q;
  if(q.ev_kwh<=1e-8)continue;
  const key=typeof q.ev_vehicle_id==='string'&&q.ev_vehicle_id.trim()?'id:'+q.ev_vehicle_id:'id:unassigned';
  const id=ecv346Known.some(([k])=>k===q.ev_vehicle_id)?q.ev_vehicle_id:key;
  if(!groups.has(id))groups.set(id,{key:id,name:'Nicht zugeordnet'+(++unknown>1?' '+unknown:''),rows:[]});
  groups.get(id).rows.push(r);
 }
 for(const g of groups.values()){
  const items=g.rows;g.energy=0;g.pv=0;g.grid=0;g.netCost=0;g.sourceKnown=true;g.costKnown=true;g.phaseKnown=true;g.blocks=[];g.phases=new Set();
  if(!items.length)continue;
  g.start=items[0].t;g.end=items[items.length-1].stop;g.minutes=items.length*15;
  let min=Infinity,max=0;
  for(const r of items){
   const q=r.q,kw=4*q.ev_kwh;g.energy+=q.ev_kwh;min=Math.min(min,kw);max=Math.max(max,kw);
   const gridOk=ecv346Nonnegative(q.ev_grid_kwh)&&q.ev_grid_kwh<=q.ev_kwh+0.00005;
   const pvOk=ecv346Nonnegative(q.ev_pv_kwh)&&q.ev_pv_kwh<=q.ev_kwh+0.00005;
   const srcOk=gridOk&&pvOk&&Math.abs(q.ev_pv_kwh+q.ev_grid_kwh-q.ev_kwh)<=0.00015;
   if(srcOk){g.pv+=q.ev_pv_kwh;g.grid+=q.ev_grid_kwh;}else g.sourceKnown=false;
   if(gridOk&&ecv346Num(q.price_ct))g.netCost+=q.ev_grid_kwh*q.price_ct/100;else g.costKnown=false;
   const known=[1,3].includes(q.ev_phases)&&Number.isInteger(q.ev_amps)&&q.ev_amps>=6&&q.ev_amps<=16;
   const phases=known?q.ev_phases:null,amps=known?q.ev_amps:null;
   if(known)g.phases.add(phases);else g.phaseKnown=false;
   const last=g.blocks[g.blocks.length-1];
   if(last&&last.end===r.t&&last.phases===phases&&last.amps===amps&&Math.abs(last.kw-kw)<0.0001){last.end=r.stop;last.energy+=q.ev_kwh;}
   else g.blocks.push({start:r.t,end:r.stop,kw,phases,amps,energy:q.ev_kwh});
  }
  g.min=min;g.max=max;
 }
 return [...groups.values()];
}
function ecv346El(tag,cls='',value=null){
 const e=document.createElement(tag);if(cls)e.className=cls;if(value!==null)e.textContent=value;return e;
}
function ecv346Metric(label,value){
 const e=ecv346El('div','ecv-metric');e.append(ecv346El('small','',label),ecv346El('strong','',value));return e;
}
function ecv346Render(d,day){
 const panel=document.getElementById('ecv346Panel'),host=document.getElementById('ecv346Cars'),context=document.getElementById('ecv346Context'),note=document.getElementById('ecv346Note');
 if(!panel||!host||!context||!note)return;
 const open=new Set([...host.querySelectorAll('details[open]')].map(e=>e.dataset.ecvKey));
 panel.hidden=true;host.replaceChildren();context.textContent='';note.textContent='';
 if(!day||!d||!['ready','partial'].includes(d.status))return;
 try{
  panel.hidden=false;
  context.textContent=(d.scenario==='vehicle_test'?'Testvorschau':d.status==='partial'?'Teilmodell':'Modellplanung')+' · '+ecv346Date(Date.parse(day.start))+' · keine Steuerbefehle';
  const cars=ecv346Aggregate(d,day);
  if(!cars){host.append(ecv346El('p','ecv-note','Fahrzeugdetails derzeit nicht vollständig verfügbar.'));return;}
  for(const g of cars){
   const card=ecv346El('div','ecv-car'),head=ecv346El('div','ecv-head');
   head.append(ecv346El('strong','ecv-name',g.name),ecv346El('small','ecv-state',g.rows.length?'Eingeplant':d.status==='partial'?'Kein Block im Teilmodell':'Keine Ladung eingeplant'));card.append(head);
   if(!g.rows.length){host.append(card);continue;}
   const metric=ecv346El('div','ecv-grid');
   const power=Math.abs(g.max-g.min)<0.0001?ecv346Fmt(g.max)+' kW':ecv346Fmt(g.min)+'–'+ecv346Fmt(g.max)+' kW';
   metric.append(ecv346Metric('Ladeenergie',ecv346Fmt(g.energy)+' kWh'),ecv346Metric('Netzstromkosten',g.costKnown?ecv346Money(g.netCost):'–'),ecv346Metric('Ladezeitraum',ecv346Range(g.start,g.end)),ecv346Metric('Ladeleistung',power));
   card.append(metric);
   if(g.sourceKnown&&g.energy>0){
    const source=ecv346El('div','ecv-source');source.append(ecv346El('span','', 'PV '+ecv346Fmt(g.pv)+' kWh'),ecv346El('span','','Netz '+ecv346Fmt(g.grid)+' kWh'));card.append(source);
    const bar=ecv346El('div','ecv-bar'),p=ecv346El('div','ecv-pv'),n=ecv346El('div','ecv-net');bar.setAttribute('aria-hidden','true');
    const sum=g.pv+g.grid,percent=sum>0?Math.min(100,Math.max(0,100*g.pv/sum)):0;
    p.style.width=percent+'%';n.style.width=(100-percent)+'%';bar.append(p,n);card.append(bar);
   }else card.append(ecv346El('small','ecv-note','Energiequellen nicht vollständig zugeordnet.'));
   const details=ecv346El('details');details.dataset.ecvKey=day.date+'|'+g.key;details.open=open.has(details.dataset.ecvKey);
   const phaseText=g.phaseKnown?[...g.phases].sort().map(p=>p+'-phasig').join(' / '):'Phasen teilweise nicht ausgewiesen';
   details.append(ecv346El('summary','','Ladephasen · '+ecv346Duration(g.minutes)+' aktiv · '+phaseText));
   let last=null;
   for(const b of g.blocks){
    if(last!==null&&b.start>last)details.append(ecv346El('div','ecv-pause','Ladepause dieses Fahrzeugs · '+ecv346Duration((b.start-last)/60000)));
    const block=ecv346El('div','ecv-block');
    block.append(ecv346El('strong','',ecv346Range(b.start,b.end,true)),ecv346El('div','',ecv346Fmt(b.kw)+' kW'+(b.phases?' · '+b.phases+'-phasig · '+b.amps+' A':' · Phase/Strom nicht ausgewiesen')+' · '+ecv346Fmt(b.energy)+' kWh'));details.append(block);last=b.end;
   }
   card.append(details);host.append(card);
  }
  if(cars.some(g=>g.rows.length))note.textContent='Netzstromkosten aus Modellpreisen; ohne entgangene PV-Einspeiseerlöse und Fixkosten. Keine Ist-Abrechnung.';
 }catch(err){host.replaceChildren(ecv346El('p','ecv-note','Fahrzeugübersicht derzeit nicht verfügbar.'));note.textContent='';}
}
'''


def patch_html(source: str) -> str:
    if MARKER in source or NEW in source:
        raise ValueError('Update-Marker oder Zielversion bereits vorhanden; keine doppelte Änderung.')
    version = re.compile(re.escape(OLD) + r'(?![\d.])')
    if not version.search(source):
        raise ValueError(f'Erwartete Ausgangsversion {OLD} nicht gefunden.')
    for anchor in (PANEL_ANCHOR, RENDER_ANCHOR, '<div id="dpContents" hidden>', '<small id="dpRange"></small>'):
        if source.count(anchor) != 1:
            raise ValueError('Einfügeposition nicht eindeutig; Dashboard unverändert.')
    result=source.replace(PANEL_ANCHOR, PANEL+PANEL_ANCHOR,1)
    hook=RENDER_ANCHOR.replace(' if(!day)return;', ' ecv346Render(d,day);\n if(!day)return;')
    result=result.replace(RENDER_ANCHOR, JS+'\n'+hook,1)
    return version.sub(NEW,result)


def install(base: Path, check_only: bool=False) -> None:
    route=base/'energy_api.py'; dashboard=base/DASHBOARD
    if not route.is_file() or not dashboard.is_file() or dashboard.is_symlink():
        raise ValueError('Erwartete Projektdateien fehlen oder Dashboard ist ein Symlink.')
    api=route.read_text(encoding='utf-8')
    active=re.findall(r'BASE\s*/\s*[\"\'](dashboard[^\"\']*\.html)[\"\']', api)
    if set(active)!={DASHBOARD}:
        raise ValueError('Aktive Dashboard-Datei nicht eindeutig bestätigt. Keine Änderungen.')
    old=dashboard.read_bytes()
    source=old.decode('utf-8')
    if 'id="ecv346Panel"' in source and NEW in source and 'ecv346Render(d,day);' in source:
        print(f'{NEW} bereits installiert. Keine Änderungen.');return
    patched=patch_html(source).encode('utf-8')
    if check_only:
        print(f'Kompatibel: {OLD} → {NEW} | {dashboard.name} | keine Änderungen.');return
    mode=stat.S_IMODE(dashboard.stat().st_mode)
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup=dashboard.with_name(dashboard.name+'.pre_v076346_'+stamp)
    fd, tempname=tempfile.mkstemp(prefix='.'+dashboard.name+'.', dir=base)
    temp=Path(tempname)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(patched);f.flush();os.fsync(f.fileno())
        os.chmod(temp,mode)
        if dashboard.read_bytes()!=old:
            raise RuntimeError('Dashboard wurde parallel geändert. Keine Änderungen.')
        shutil.copy2(dashboard,backup)
        if backup.read_bytes()!=old or dashboard.read_bytes()!=old:
            raise RuntimeError('Sicherungsprüfung fehlgeschlagen oder parallele Änderung.')
        os.replace(temp,dashboard)
    finally:
        temp.unlink(missing_ok=True)
    print(f'Energy Control {NEW} · Kompakte Fahrzeugübersicht installiert.')
    print('Sicherung:',backup)
    print('Nur Dashboard geändert. Keine Datenbank-, API-, Tarif- oder Gerätesteuerungsänderung.')
    print('App neu laden. Kein Neustart durch das Installationsprogramm.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Nur Kompatibilität prüfen')
    args=parser.parse_args()
    try:
        install(Path.cwd(),args.check)
    except (OSError,ValueError,RuntimeError) as exc:
        parser.exit(1,'Abbruch: '+str(exc)+'\n')


if __name__=='__main__':main()
