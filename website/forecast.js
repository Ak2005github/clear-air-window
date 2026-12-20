(()=>{
 const el=document.getElementById('view51'),reload=document.getElementById('reload51');
 const time=s=>String(s).slice(11,16),stamp=s=>Date.parse(s+'+05:30');
 const sites=['site_105','site_118'];
 const val=x=>valid(x)?Math.round(x):'n/a';
 const interval=r=>valid(r.lower)&&valid(r.upper)?val(r.lower)+'–'+val(r.upper):'n/a';
 const tab=(head,rows)=>'<table><thead><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table>';
 function show(d){
  if(d.mode==='waiting'){el.textContent='Waiting for the first winter model run.';return}
  const now=Date.now(),past=d.mode==='reconstruction',expired=now>=stamp(d.issue)+7*3600000;
  const historical=past||expired, delayed=now-stamp(d.issue)>90*60000;
  const status=past?'Reconstruction':expired?'Expired forecast':delayed?'Earlier forecast':'Morning forecast';
  const p=d.plan;
  let heading=historical?'Past estimates only':!d.hourly.length?'Insufficient evidence':'Seven hourly estimates per ground';
  const hasPick=p&&p.chosen&&sites.includes(p.chosen.split('@')[0]);
  let detail=p?p.reason:'The booking comparison runs at 08:00 IST. Hourly forecasts run from 06:00 to 12:00 IST.';
  let current=false;
  if(hasPick){
   const [s,h]=p.chosen.split('@');
   current=!historical&&now<stamp(d.issue.slice(0,10)+'T'+h+':00:00');
   if(current)heading='08:00 model pick · '+labels[s]+' · '+windowOf(p.chosen);
   else detail='Earlier model pick · '+labels[s]+' · '+windowOf(p.chosen)+'. No current recommendation.';
  }else if(p&&!historical)heading='Review both grounds';
  if(past)detail+=' This run uses a later download of morning data. It cannot establish what was available then.';
  let html='<div class="hero51"><small>'+status.toUpperCase()+' · '+safe(d.issue.slice(0,10))+' · '+safe(time(d.issue))+' IST</small><h2>'+safe(heading)+'</h2><p>'+safe(detail)+'</p></div>';
  html+='<p class="info51">Computed '+safe(d.generated.slice(0,16).replace('T',' '))+' IST · '+val(d.recent)+' of 21 regional stations reporting in the prior 3 hours · '+val(d.history)+' with sufficient history</p>';
  if(d.notes.length)html+='<p class="warn51">Limited inputs · '+safe([...new Set(d.notes)].join(' · '))+'</p>';
  if(p){
   html+='<div class="section"><h2>08:00 comparison</h2><p>Two-hour windows · PM2.5 in µg/m³</p></div><div class="grounds">'+sites.map(s=>{
    const ev=p.evidence.find(e=>e.site===s);
    return '<article class="card"><h3>'+labels[s]+'</h3><p class="info51">On-site report · '+age(ev.local_age)+'<br>Nearby stations · '+val(ev.active)+' reporting · nearest '+decimal(ev.nearest_km,1)+' km</p>'+
    tab(['Window','Estimate','Range'],p.options.filter(o=>o.slot.startsWith(s+'@')).map(o=>'<tr class="'+(current&&p.chosen===o.slot?'pick51':'')+'"><td>'+safe(windowOf(o.slot))+'</td><td><b>'+(o.supported?val(o.estimate):'Review')+'</b></td><td>'+(o.supported?interval(o):'n/a')+'</td></tr>'))+'</article>';
   }).join('')+'</div>';
  }
  if(d.hourly.length)html+='<div class="section"><h2>Hourly PM2.5</h2><p>µg/m³ · Forecast hour in IST</p></div><div class="grounds">'+sites.map(s=>'<article class="card"><h3>'+labels[s]+'</h3>'+tab(['Hour','Estimate','Range','Input'],d.hourly.filter(r=>r.site===s).map(r=>'<tr><td>'+safe(time(r.target))+'</td><td><b>'+val(r.estimate)+'</b></td><td>'+interval(r)+'</td><td>'+(r.status==='review'?'Review':r.local_used?'Local':'Regional')+'</td></tr>'))+'</article>').join('')+'</div>';
  el.innerHTML=html;
 }
 let prev;
 window.refresh51=async()=>{
  if(reload.disabled)return;
  reload.disabled=true;el.textContent='Checking the latest model run…';
  try{
   const r=await fetch('https://ddyn5h3pf8.execute-api.ap-south-1.amazonaws.com/forecast',{cache:'no-store',signal:AbortSignal.timeout(12000)});
   if(!r.ok)throw Error();
   const data=await r.json();show(data);prev=data;
  }catch(e){prev=null;el.textContent='Forecast unavailable. Live readings and historical replay are still available.'}
  finally{reload.disabled=false}
 };
 reload.onclick=window.refresh51;
 setInterval(()=>{if(prev&&!reload.disabled)show(prev)},30000);
 setInterval(()=>{if(!document.hidden&&!el.parentElement.hidden)window.refresh51()},300000);
})();
