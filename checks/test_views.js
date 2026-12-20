/* Minimal DOM test with simulated HTTP responses and the actual replay payload. */
const fs=require('fs'), path=require('path'), vm=require('vm'),assert=require('node:assert/strict');
const read=(name)=>fs.readFileSync(path.join(__dirname,'../website',name),'utf8');
const cases=JSON.parse(read('replay.json'));
const step=()=>new Promise(r=>setTimeout(r,5));
async function check(){
 const elements={};
 const elem=id=>elements[id]??={id,textContent:'',innerHTML:'',hidden:false,dataset:{},setAttribute(k,v){this[k]=v},lastElementChild:{},addEventListener(k,f){this[k]=f}};
 const buttons=Object.keys(cases).map(id=>{const el=elem(id);el.dataset.id=id;return el});
 let ts=new Date(Date.now()-3600000).toISOString();
 let response={kind:'observations',checked_at:new Date().toISOString(),stations:[5610,5626,6356,10831].map((id,i)=>({id,measured_at:ts,pm25:40+i,status:'reported'}))};
 const ctx={window:{},AbortSignal,AbortController,clearTimeout,setTimeout, setInterval:()=>{},URLSearchParams,
    location:{search:'?feed=abcdefghij.execute-api.ap-southeast-2.amazonaws.com'},document:{getElementById:elem,querySelectorAll:()=>buttons},
    fetch:async(url)=>({ok:true,json:async()=>{if(url.endsWith('replay.json'))return cases;if(response) return response;throw new Error('test offline')}})};
 vm.createContext(ctx);
 vm.runInContext(read('config.js'),ctx);
 vm.runInContext(read('index.html').match(/<script>([\s\S]*?)<\/script>/)[1],ctx);
 vm.runInContext(read('forecast.js'),ctx);
 vm.runInContext(read('live.js'),ctx);
 await step();
 assert.equal(elem('historical').hidden,true);
 assert.match(elem('nowHeading').textContent,/North Campus recorded/);
 assert.match(elem('stationCards').innerHTML,/40.0/);
 response.stations[1].measured_at=new Date(Date.now()-7200000).toISOString();
 await elem('refresh').click();assert.match(elem('nowHeading').textContent,/different times/);
 response.stations[1].status='cached';
 await elem('refresh').click();assert.match(elem('nowHeading').textContent,/fresh reports/);
 response.stations[1].status='reported';response.stations[1].measured_at=new Date(Date.now()-7*3600000).toISOString();
 await elem('refresh').click();assert.match(elem('stationCards').innerHTML,/Expired/);
 response=null;await elem('refresh').click();assert.equal(elem('stationCards').innerHTML,'');
 assert.match(elem('nowHeading').textContent,/Unable/);
 elem('pastTab').click();
 assert.equal(elem('historical').hidden,false);
 for(const mode of ['normal','distant_stale','blackout']){
    elem(mode).click();await step();
    assert.match(elem('title').textContent,mode==='normal'?/DTU/:mode==='distant_stale'?/Hold/:/Wait/);
    if(mode==='distant_stale')assert.match(elem('grounds').innerHTML,/12.74 km/);
 }
 response=JSON.parse(fs.readFileSync(path.join(__dirname,'../fixture.json')));
 elem('modelTab').onclick();await step();
 assert.match(elem('view51').innerHTML,/RECONSTRUCTION/);
 assert.equal((elem('view51').innerHTML.match(/<tbody>/g)||[]).length,4);
 response.mode='morning';await ctx.window.refresh51();
 assert.match(elem('view51').innerHTML,/EXPIRED FORECAST/);
 response=null;await ctx.window.refresh51();assert.match(elem('view51').textContent,/unavailable/);
 elem('pastTab').click();assert.equal(elem('historical').hidden,false);
 console.log('Forecast, expiry, reconstruction, isolation passed');
 console.log('Live, differences in report times, cached data, expiry, outage and V5.1 replay passed.');
}
check().catch(e=>{console.error(e);process.exit(1)});
