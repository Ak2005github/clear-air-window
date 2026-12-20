/* Live measurements and the frozen historical scenario never share a data source. */
(() => {
  const el=id=>document.getElementById(id);
  const root=el('current'), host='ddyn5h3pf8.execute-api.ap-south-1.amazonaws.com';
  const connected=/^[a-z0-9]{6,16}\.execute-api\.[a-z]{2}-[a-z0-9-]+-\d+\.amazonaws\.com$/.test(host);
  const labels={5610:'North Campus',5626:'DTU',6356:'Pusa',10831:'Rohini'};
  const order=[5610,5626,6356,10831];
  const formatter=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
  const fmt=t=>Number.isFinite(t)?formatter.format(new Date(t))+' IST':'Unknown';
  const minute=60000;
  const age=(time,now)=>Math.floor((now-time)/minute);
  const ageLabel=m=>m<0?'Clock mismatch':m<1?'Just now':m<60?m+' min ago':Math.floor(m/60)+' h '+m%60+' min ago';
  let loading=false,active=false,prev=null;
  function setNote(title,text,good=false) {
    el('nowHeading').textContent=title;
    el('nowNote').textContent=text;
    el('measurements').dataset.ok=good?'yes':'no';
  }
  function paint(d) {
    const now=Date.now(), stamp=Date.parse(d.checked_at);
    if(d.kind==='waiting'){
      el('checked').textContent='Waiting for the first update';
      setNote('No reports yet','The first poll has not finished. You can still explore the historical replay.');
      el('stationCards').innerHTML='';
      return;
    }
    if(d.kind!=='observations'||!Number.isFinite(stamp)||!Array.isArray(d.stations))throw Error('Invalid reply');
    el('checked').textContent='Last poll · '+fmt(stamp);
    const stations=order.map(id=>d.stations.find(x=>x.id===id)||{id});
    const delayed=now-stamp>35*minute || now<stamp-minute;
    const views=stations.map(r=>{
      const when=Date.parse(r.measured_at);
      const valid=Number.isFinite(r.pm25)&&r.pm25>=0&&Number.isFinite(when);
      const m=age(when,now);
      const fresh=valid&&m>=0&&now-when<=360*minute&&r.status==='reported'&&!delayed;
      const label=!valid?'Unavailable':r.status==='cached'?'Last known':m<0?'Check clock':now-when>360*minute?'Expired':delayed?'Feed delayed':'Reported';
      return {r,when,valid,m,fresh,label};
    });
    const a=views[0],b=views[1];
    if(delayed)setNote('Check the collection time','The last poll is delayed or your computer clock differs from AWS. These readings may be old.');
    else if(!a.fresh||!b.fresh)setNote('A direct comparison needs fresh reports','At least one campus has an expired, missing or cached reading. Nearby stations provide context only.');
    else if(a.when!==b.when)setNote('The two reports cover different times','Check each timestamp below. A newer report alone does not establish which ground has lower PM2.5.');
    else {
      const gap=Math.abs(a.r.pm25-b.r.pm25), cleaner=labels[(a.r.pm25<b.r.pm25?a:b).r.id];
      const claim=gap<0.05?'Both monitors recorded similar PM2.5':cleaner+' recorded '+gap.toFixed(1)+' µg/m³ less PM2.5';
      setNote(claim,'Both stations reported at '+fmt(a.when)+'. This compares the latest measurements. Use the replay to explore practice forecasts.',true);
    }
    el('stationCards').innerHTML=views.map(({r,when,valid,m,fresh,label},i)=>
      '<article class="card measure"><div class="place"><h3>'+labels[r.id]+'</h3><span class="pill'+(fresh?'':' thin')+'">'+label+'</span></div>'+
      '<div class="label">'+(i<2?'Campus monitor':'Nearby monitor')+'</div>'+
      '<div class="number">'+(valid?r.pm25.toFixed(1)+' <small>µg/m³</small>':'No data')+'</div>'+
      '<div class="quiet">'+(valid?fmt(when)+' · '+ageLabel(m):'Waiting for a valid PM2.5 reading')+'</div>'+
      '<a href="https://explore.openaq.org/locations/'+r.id+'" target="_blank" rel="noopener noreferrer">OpenAQ · '+(r.id===5610?'IMD':r.id===5626?'CPCB':'DPCC')+' ↗</a></article>'
    ).join('');
  }
  async function refresh(){
    if(loading||!active)return;
    if(!connected){
      el('checked').textContent='Live feed not connected';
      setNote('Open the connected dashboard','Use DashboardURL from the AWS stack outputs to connect the monitors. The historical replay works on its own.');
      return;
    }
    loading=true;el('refresh').disabled=true;
    const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),16000);
    try{
      const response=await fetch('https://'+host+'/live',{signal:ctrl.signal,cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer'});
      if(!response.ok)throw Error('request failed');
      const data=await response.json();
      paint(data);prev=data;
    }catch(e){
      prev=null;
      el('checked').textContent='Live feed unavailable';
      el('stationCards').innerHTML='';
      setNote('Unable to check current readings','Refresh to retry. The historical replay remains available in its own tab.');
    }finally{clearTimeout(timer);loading=false;el('refresh').disabled=false;}
  }
  function switchMode(live,model=false) {
    el('modelPanel').hidden=!model;
    el('modelTab').setAttribute('aria-pressed',String(model));
    if(model)window.refresh51();
    active=live;
    root.hidden=!live;el('historical').hidden=live||model;el('status').hidden=live||model;
    el('liveTab').setAttribute('aria-pressed',String(live));
    el('pastTab').setAttribute('aria-pressed',String(!live));
    if(live)refresh();
  }
  el('liveTab').addEventListener('click',()=>switchMode(true));
  el('pastTab').addEventListener('click',()=>switchMode(false));
  el('refresh').addEventListener('click',refresh);
  setInterval(()=>{if(active&&prev)paint(prev)},minute);
  setInterval(()=>{if(active&&!document.hidden)refresh()},5*minute);
  el('modelTab').onclick=()=>switchMode(false,true);
  switchMode(connected);
})();
