import io,json,math,re,time
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.parse import urlencode
from urllib.error import HTTPError
import numpy as np
import pandas as pd
from portable import ROOT,m
H=pd.Timedelta(hours=1)
D=24*H
TZ='Asia/Kolkata'
PAIR=list(m.PLAN_PAIR)
DON=json.loads((ROOT/'spec.json').read_text())['split']['train']
META=pd.read_csv(ROOT/'locations.csv',index_col=0)
AQ='https://api.openaq.org/v3/'
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None
def get(url,params,key=None):
    headers={'User-Agent':'ClearAirWindow/5.1 student project'}
    if key:
        assert url.startswith(AQ)
        headers['X-API-Key']=key
        time.sleep(1.35)
    req=Request(url+'?'+urlencode(params),headers=headers)
    for i in range(2):
        try:
            with build_opener(NoRedirect).open(req,timeout=14) as f:return json.load(f)
        except HTTPError as e:
            if i or e.code not in (429,408,500,502,503,504):raise
            time.sleep(18 if e.code==429 else 2)
        except OSError:
            if i: raise
            time.sleep(2)
def norm(x):return re.sub('[^a-z0-9]','',x.lower().split(',')[0])
def match(rows):
    found={}
    for site in PAIR+DON:
        ref=META.loc[site]
        for r in rows:
            c=r.get('coordinates') or {}
            if c.get('latitude') is None or c.get('longitude') is None:continue
            km=math.hypot(111*(ref.latitude-c['latitude']),98*(ref.longitude-c['longitude']))
            name=norm(ref.station_name)
            if site in PAIR or site=='site_107':
                if r['id']!={'site_105':5610,'site_118':5626,'site_107':6356}[site]:continue
            elif name!=norm(r.get('name') or ''):continue
            if km>1.5:continue
            for s in r['sensors']:
                p=s.get('parameter') or {}
                unit=str(p.get('units')).lower().replace('µ','u').replace('μ','u').replace('³','3').replace(' ','')
                if (p.get('id')==2 or norm(p.get('name',''))=='pm25') and unit=='ug/m3':
                    score=(str((r.get('datetimeLast') or {}).get('utc') or ''),-km,int(s['id']))
                    if site not in found or score>found[site]:found[site]=score
    return {s:v[2] for s,v in found.items()}
def obs(rows,t):
    vals={}
    for r in rows:
        if r.get('value') is None or (r.get('flagInfo') or {}).get('hasFlags'):continue
        end=pd.Timestamp(r['period']['datetimeTo']['utc']).tz_convert(TZ).tz_localize(None)
        hour=end.ceil('h')
        v=float(r['value'])
        coverage=(r.get('coverage') or {}).get('percentCoverage')
        if coverage is not None and float(coverage)<75:continue
        if hour<t and 0<=v<=2000:vals[hour]=v
    return vals
def panel(t,key,notes):
    rows=get(AQ+'locations',dict(bbox='76.85,28.35,77.45,28.95',parameters_id=2,limit=1000),key)['results']
    sensors=match(rows)
    pm=pd.DataFrame(np.nan,index=pd.date_range(t-55*D,t-H,freq='h'),columns=DON+PAIR)
    def iso(x):return x.tz_localize(TZ).tz_convert('UTC').isoformat()
    for site,sid in sensors.items():
        for a,b in [(t-28*D,t),(t-55*D,t-28*D)]:
            try:
                rows=get(AQ+'sensors/'+str(sid)+'/hours',dict(datetime_from=iso(a),datetime_to=iso(b),limit=1000),key)['results']
                for hour,v in obs(rows,t).items():
                    if hour in pm.index:pm.at[hour,site]=v
            except Exception as e:
                notes.append(f"{site} hourly request {getattr(e,'code',type(e).__name__)}")
            print(site,sid,int(pm[site].count()),flush=True)
    return pm,sensors
def weather(t,notes,fire=None):
    date=t.normalize()
    common=dict(latitude=28.68,longitude=77.17,timezone='GMT',wind_speed_unit='ms')
    w=pd.DataFrame(index=pd.date_range(date-71*D,date,freq='h'),columns=['temp','humidity','wind','blh'],dtype=float)
    d=pd.DataFrame(index=pd.date_range(date-71*D,date),columns=['wdir','Punjab_hits','Haryana_hits'],dtype=float)
    if fire:
        df=pd.read_csv(io.StringIO(fire),index_col='date',parse_dates=True)
        d.update(df[['Punjab_hits','Haryana_hits']].astype(float).clip(lower=0))
    if d.loc[date-2*D,['Punjab_hits','Haryana_hits']].isna().any():notes.append('Fire counts unavailable')
    try:
        names=['temperature_2m','relative_humidity_2m','wind_speed_10m','boundary_layer_height','wind_direction_10m']
        a=get('https://archive-api.open-meteo.com/v1/archive',dict(common,start_date=str((date-72*D).date()),end_date=str((date-6*D).date()),models='era5',hourly=','.join(names)))['hourly']
        x=pd.DataFrame(a)
        x.index=pd.to_datetime(x.pop('time'))+6*H
        w.loc[:,:]=x[names[:4]].reindex(w.index).to_numpy()
        rad=np.radians(x[names[-1]].astype(float))
        d['wdir']=np.degrees(np.arctan2(np.sin(rad).resample('D').mean(),np.cos(rad).resample('D').mean()))%360
    except Exception as e:notes.append('ERA5 missing '+str(getattr(e,'code',type(e).__name__)))
    fc=pd.DataFrame(columns=m._W4_CLOCK+list(m._W4))
    try:
        names=[n+'_previous_day1' for n in m._W4.values()]
        a=get('https://previous-runs-api.open-meteo.com/v1/forecast',dict(common,models='jma_seamless',start_date=str((date-24*D).date()),end_date=str(date.date()),hourly=','.join(names)))['hourly']
        f=pd.DataFrame(a)
        v=pd.to_datetime(f.pop('time'))
        f=f[names].astype(float)
        f.columns=list(m._W4)
        f['valid_utc']=v
        f['issued_utc']=v-D
        f['available_utc']=v-18*H
        f.loc[~f.rain_mm.between(0,500),'rain_mm']=np.nan
        m._check_weather4(f)
        fc=f
    except Exception as e:notes.append('JMA missing '+str(getattr(e,'code',type(e).__name__)))
    return w,d,fc

def parse_fires(raw):
    f=pd.read_csv(io.BytesIO(raw),low_memory=False)
    byname={norm(c):c for c in f.columns}
    def col(*names):
        return f[next(byname[x] for x in names if x in byname)]
    state=col('state','statename','adm1','province')
    sensor=col('sensor','satellite','product','source').astype(str).map(norm)
    keep=sensor.isin(['snpp','npp','viirssnpp','viirsnpp','suominpp','snppviirs','vnp14img','vnp14imgtdlnrt','viirssuominpp'])
    out=pd.DataFrame(dict(date=pd.to_datetime(col('date','acqdate','day','dateist'),errors='coerce'),
                          state=state,hits=pd.to_numeric(col('hits','count','fires','detections','firecount','n','nfires','firepixels','ndetections'),errors='coerce')))
    out=out[keep & state.isin(['Punjab','Haryana']) & out.hits.ge(0)]
    if out.empty or out.duplicated(['date','state']).any():raise ValueError('fire schema')
    f=out.pivot(index='date',columns='state',values='hits')
    return f[['Punjab','Haryana']].add_suffix('_hits').to_csv()
def fire_feed():
    # Only read bounded CSV data from the attributed source. Never run downloaded code.
    repo='reclaimchennai/stubble-fire-watch'
    tree=get('https://api.github.com/repos/'+repo+'/git/trees/main',dict(recursive=1))['tree']
    files=[o['path'] for o in tree if o['path'].startswith('datasets/fires/') and
           o['path'].endswith('.csv') and 'state' in o['path'].lower() and o.get('size',1e9)<30_000_000]
    for path in sorted(files,key=lambda s:'dai' not in s)[:4]:
        if not re.fullmatch('[a-zA-Z0-9_./-]+',path):continue
        try:
            url='https://raw.githubusercontent.com/'+repo+'/main/'+path
            with build_opener(NoRedirect).open(url,timeout=10) as f:raw=f.read(30_000_001)
            if len(raw)<=30_000_000:return parse_fires(raw)
        except Exception:continue
