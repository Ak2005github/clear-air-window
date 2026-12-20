"""Clear Air Window 5.1. Load a trusted numeric bundle once per Python worker."""
import os, warnings, hashlib, math, json, io
from pathlib import Path
from itertools import combinations
import pandas as pd
import numpy as np
from sklearn.metrics.pairwise import haversine_distances
from threadpoolctl import threadpool_limits
THREADS=2
WEATHER_MODE='offline'
PERIODS={'replay24':('2024-10-01','2024-12-31'),'new25':('2025-01-01','2025-02-28'),
         'transfer25':('2025-10-01','2025-12-31')}
MODES=['cold','audited','monitored']

def clock(bounds):
    days=pd.date_range(*bounds,freq='D')
    days=days[days.month.isin([10,11,12,1,2])]
    return days.repeat(7)+pd.to_timedelta(np.tile(np.arange(6,13),len(days)),unit='h')
_W4={'temp_c':'temperature_2m','rh_pct':'relative_humidity_2m','speed_ms':'wind_speed_10m',
     'wind_from_deg':'wind_direction_10m','rain_mm':'precipitation','pressure_hpa':'pressure_msl',
     'cloud_pct':'cloud_cover'}
_W4_CLOCK=['valid_utc','issued_utc','available_utc']
_W4_SHIFT=pd.Timedelta(minutes=330)
WX4=['wx4_temp','wx4_rh','wx4_speed','wx4_from_e','wx4_from_n','wx4_rain',
     'wx4_msl','wx4_cloud','wx4_available']
_WX_QC4=[]

def _check_weather4(q, *, provider_units_verified=False):
    q=q[_W4_CLOCK+list(_W4)].copy()
    for k in _W4_CLOCK:
        q[k]=pd.to_datetime(q[k],utc=True).dt.tz_localize(None).dt.as_unit('ns')
    if (q[_W4_CLOCK].isna().any().any() or q.valid_utc.duplicated().any() or
        (q.valid_utc!=q.valid_utc.dt.floor('h')).any() or (q.available_utc<q.issued_utc).any() or
        (q.valid_utc-q.issued_utc<pd.Timedelta(hours=24)).any()):
        raise ValueError('Check UTC times, duplicate hours and minimum 24 h forecast lead')
    for k,(lo,hi) in zip(_W4,[(-70,70),(0,100),(0,150),(0,360),(0,500),(750,1150),(0,100)]):
        q[k]=pd.to_numeric(q[k],errors='raise').astype(float)
        bad=q[k].notna() & ~q[k].between(lo,hi)
        if bad.any():
            if not provider_units_verified or WEATHER_MODE=='require':
                raise ValueError(f'{k} outside [{lo}, {hi}] at {int(bad.sum())} hour(s)')
            for ts,value in q.loc[bad,['valid_utc',k]].itertuples(index=False,name=None):
                _WX_QC4.append(dict(valid_utc=str(ts),field=k,raw_value=float(value),
                                    lower=lo,upper=hi,action='masked'))
            q.loc[bad,k]=np.nan
    return q.sort_values('valid_utc').set_index('valid_utc')

def _weather_values4(issues,targets,archive):
    issued=pd.DatetimeIndex(issues).as_unit('ns')-_W4_SHIFT
    valid=(pd.DatetimeIndex(targets).as_unit('ns')-_W4_SHIFT).floor('h')
    result=np.full((len(valid),len(WX4)),np.nan,dtype='float32')
    result[:,-1]=0
    if not len(archive) or not len(valid): return result
    # Handle many station rows per valid UTC hour without materializing a full weather join.
    idx=archive.index.get_indexer(valid)
    usable=((idx>=0)&(archive.available_utc.to_numpy()[idx]<=issued.to_numpy())&
            (archive.issued_utc.to_numpy()[idx]<=issued.to_numpy()))
    w=archive
    a=np.deg2rad(w.wind_from_deg.to_numpy())
    fields=np.column_stack([w.temp_c,w.rh_pct,w.speed_ms,np.sin(a),np.cos(a),w.rain_mm,
                            w.pressure_hpa,w.cloud_pct,w[list(_W4)].notna().any(axis=1).astype(float)])
    result[usable]=fields[idx[usable]]
    return result

class FrozenHGB:
    """Numerical V5 trees with their original missing-value branches and identity link."""
    def __init__(self, data, name):
        self.feature_names_in_ = data[name+'_names'].tolist()
        self.base = float(data[name+'_base'][0])
        fields = ['feature_idx','num_threshold','missing_go_to_left','left','right','is_leaf','value']
        self.nodes = {key: data[name+'_'+key] for key in fields}
        self.n_iter_, width = self.nodes['value'].shape
        self.n_features_in_ = len(self.feature_names_in_)
        self.fast = self._compile_optional()
        pos = np.arange(self.n_iter_*width, dtype=np.int32).reshape(self.n_iter_, width)
        self.root = pos[:,0].copy()
        for side in ['left','right']:
            self.nodes[side] = np.where(self.nodes['is_leaf'], pos,
                                        self.nodes[side]+self.root[:,None])
        self.depth = 0
        reachable = self.root
        while reachable.size:
            open_nodes = reachable[self.nodes['is_leaf'].ravel()[reachable] == 0]
            if not len(open_nodes):
                break
            self.depth += 1
            if self.depth > width:
                raise ValueError('Invalid tree depth')
            reachable = np.concatenate([self.nodes[s].ravel()[open_nodes] for s in ['left','right']])
        self.flat = {k:v.ravel() for k,v in self.nodes.items()}

    def _compile_optional(self):
        # Optional local acceleration. Keep NumPy as the portable reference implementation.
        try:
            from sklearn.ensemble._hist_gradient_boosting.common import PREDICTOR_RECORD_DTYPE
            from sklearn.ensemble._hist_gradient_boosting.predictor import TreePredictor
            trees = []
            bits = np.zeros((0,8),dtype=np.uint32)
            for t in range(self.n_iter_):
                nodes = np.zeros(self.nodes['value'].shape[1],dtype=PREDICTOR_RECORD_DTYPE)
                for key,values in self.nodes.items():
                    nodes[key] = values[t]
                trees.append(TreePredictor(nodes,bits,bits))
            return trees
        except (ImportError,AttributeError,TypeError,ValueError):
            return None

    def predict(self, X):
        if hasattr(X,'columns') and list(X.columns) != self.feature_names_in_:
            raise ValueError('Predictors are not in the fitted order.')
        x = np.asarray(X,dtype=np.float64,order='C')
        if x.ndim != 2 or x.shape[1] != self.n_features_in_:
            raise ValueError('Unexpected feature matrix.')
        if self.fast is not None and len(x):
            try:
                scores = np.full(len(x),self.base,dtype=np.float64)
                bits = np.empty((0,8),dtype=np.uint32)
                mapping = np.zeros(self.n_features_in_,dtype=np.uint32)
                for tree in self.fast:
                    scores += tree.predict(x,bits,mapping,1)
                return scores
            except (AttributeError,TypeError,ValueError):
                self.fast = None
        z = self.flat
        out = np.empty(len(x),dtype=np.float64)
        for start in range(0,len(x),1024):
            part = x[start:start+1024]
            ix = self.root[None,:]
            row = np.arange(len(part))[:,None]
            for _ in range(self.depth):
                v = part[row,z['feature_idx'][ix]]
                left = np.where(np.isnan(v),z['missing_go_to_left'][ix],v <= z['num_threshold'][ix])
                ix = np.where(left,z['left'][ix],z['right'][ix])
            terms = z['value'][ix]
            terms[:,0] += self.base
            out[start:start+len(part)] = np.cumsum(terms,axis=1)[:,-1]
        return out

def load_frozen(data_bytes):
    with np.load(io.BytesIO(data_bytes), allow_pickle=False) as data:
        return {k: FrozenHGB(data,k) for k in ('M1','M2','M3','M4')}

def _median(a,axis=1):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        return np.nanmedian(a,axis=axis)

def met_features(issues):
    t=issues.repeat(7)
    h=np.tile(np.arange(1,8),len(issues))
    target=t+pd.to_timedelta(h,unit='h')
    def profile(idx):
        blocks=[WX.reindex(idx-pd.Timedelta(days=d)).to_numpy(dtype=float) for d in range(8,15)]
        return _median(np.stack(blocks),axis=0).T
    # The latest weather observation in this summary predates the earliest issue by > 7 days.
    t0,_,_,b0=profile(t)
    temp,rh,speed,blh=profile(target)
    archive=_weather_values4(t,target,FORECAST)
    fc_temp,fc_rh,fc_speed,fe,fn,rain,pressure,cloud,have=archive.T
    hist=DAILY.reindex(t.normalize()-pd.Timedelta('8d'))
    deg=np.deg2rad(hist.wdir.to_numpy())
    day=DAILY.reindex(t.normalize()-pd.Timedelta('2d'))
    east=np.where(np.isfinite(fe),fe,np.sin(deg))
    north=np.where(np.isfinite(fn),fn,np.cos(deg))
    vel=np.where(np.isfinite(fc_speed),fc_speed,speed)
    warm=np.where(np.isfinite(fc_temp),fc_temp,temp)-t0
    damp=np.where(np.isfinite(fc_rh),fc_rh,rh)
    fire=day.Punjab_hits.to_numpy()+day.Haryana_hits.to_numpy()
    fields=dict(mix=blh,mix_rise=blh-b0,vent=vel*blh,stability=np.log1p(np.maximum(blh,0)/(b0+20)),
                stagnant=((vel<1.8)&(blh<350)).astype(float),warming=warm,rh=damp,mix_start=b0,
                air_speed=vel,from_e=east,from_n=north,fire_nw=np.log1p(fire)*np.maximum(0,north-east),
                fc_temp=fc_temp,fc_cloud=cloud,fc_rain=rain,fc_msl=pressure,fc_ok=have)
    return fields

def _transport(site,ids,near_km,lag,now,met,h):
    lat,lon=META.loc[site,['latitude','longitude']].astype(float)
    x=111.2*np.cos(np.deg2rad(lat))*(META.loc[ids,'longitude'].to_numpy()-lon)
    y=111.2*(META.loc[ids,'latitude'].to_numpy()-lat)
    km=np.maximum(near_km,.25)
    z=np.repeat(lag[ids].to_numpy()[now],7,axis=0)
    aligned=(met['from_e'][:,None]*x+met['from_n'][:,None]*y)/km
    reach=3.6*met['air_speed'][:,None]*(h[:,None]+1)
    def mean(w):
        den=(w*np.isfinite(z)).sum(axis=1)
        return (np.nan_to_num(z)*w).sum(axis=1)/np.where(den>0,den,np.nan)
    geo=mean(np.broadcast_to(1/(km+1),z.shape))
    directional=mean(np.exp(2*aligned)/(km+1))
    arrival=mean(np.exp(2*aligned-np.abs(km-reach)/(4+.6*reach))/(km+1))
    return dict(idw=geo,upwind=directional,wind_contrast=directional-geo,arriving=arrival,plume_delta=arrival-geo)

def site_features(pm,site,issues,drop,met,isolated=None):
    if site not in META.index: raise KeyError(f'No coordinates for {site}')
    donors=[k for k in DONORS if k!=site and k not in drop]
    assert site not in donors and len(donors)>=5
    km=haversine_distances(np.radians(META.loc[[site],['latitude','longitude']].to_numpy(float)),
                           np.radians(META.loc[donors,['latitude','longitude']].to_numpy(float)))[0]*6371.0088
    dist=pd.Series(km,index=donors).sort_values(kind='stable')
    close=dist.index[:5]
    if isolated is None:
        ix=pd.date_range(issues.min().normalize()-pd.Timedelta('9d'),issues.max(),freq='h')
        obs=pm.reindex(index=ix,columns=donors+[site])
        now=ix.get_indexer(issues)
    else:
        # Disjoint nine-day snapshots ensure a counterfactual outage affects only today's inputs.
        block,keys=isolated
        n,span,width=block.shape
        assert span>=217 and len(issues)==n
        obs=pd.DataFrame(block.reshape(n*span,width),columns=keys)[donors+[site]]
        ix=obs.index
        now=np.arange(1,n+1)*span-1
    lag=obs.shift(1).ffill(limit=5)
    assert (now>=8*24).all()
    times=issues.repeat(7)
    h=np.tile(np.arange(1,8),len(issues))
    target=times+pd.to_timedelta(h,unit='h')
    g=lag[donors]
    reg=g.median(axis=1)
    near=lag[close].median(axis=1)
    local=lag[site]
    def pull(v): return np.repeat(v.to_numpy()[now],7)
    z=dict(lead=h,clock=times.hour,target_hr=target.hour,weekend=(target.dayofweek>=5),
           day=np.cos(2*np.pi*target.dayofyear/365.25),season=np.sin(2*np.pi*target.dayofyear/365.25),
           sd=pull(g.std(axis=1)),frac=pull(g.count(axis=1)),nearsd=pull(lag[close].std(axis=1)))
    back=np.repeat(now,7)[:,None]-24*np.arange(1,8)[None,:]
    extras={}
    for k,s in [('reg',reg),('near',near),('local',local)]:
        a=s.to_numpy()
        z[k]=pull(s)
        for l in [1,3,6,24]:
            z[k+'_d'+str(l)]=np.repeat(a[now]-a[now-l],7)
        z[k+'_m6']=pull(s.rolling(6,min_periods=2).median())
        z[k+'_m24']=pull(s.rolling(24,min_periods=4).median())
        z[k+'_std6']=pull(s.rolling(6,min_periods=3).std())
        z[k+'_morn']=pull(s.rolling(4,min_periods=2).mean().diff(4))
        # lag at t+1 describes the reading at t. Each analogue is at least 17 hours old.
        hist=a[back+h[:,None]+1]
        before=a[back]
        z[k+'_prev']=hist[:,0]
        z[k+'_profile']=_median(hist)
        z[k+'_cycle']=_median((hist+25)/(before+25))
        if k!='reg':
            ratio=np.log((s+25)/(reg+25))
            z[k+'_citygap']=pull(s-reg)
            z[k+'_r']=pull(ratio)
            for w in [6,24,168]:
                rel=ratio.rolling(w,min_periods=min(w//2,12)).median()
                z[k+'_r'+str(w)]=pull(rel)
                z[k+'_shock'+str(w)]=pull(ratio-rel)
        extras[k+'_analog']=(z[k]+25)*z[k+'_cycle']-25
        extras[k+'_momentum']=z[k+'_d3']*np.log1p(h)/3
        extras[k+'_drop']=_median(hist-before)
    z['local_count6']=pull(obs[site].shift().notna().rolling(6,min_periods=1).sum())
    z['local_vs_near']=pull(local-near)
    z['local_anomaly']=pull(local-local.rolling(12,min_periods=3).median())
    # A true age feature, separate from the recent observation count.
    j=np.arange(len(ix))
    age=j-np.maximum.accumulate(np.where(obs[site].shift().notna().to_numpy(),j-1,-999))
    extras['local_age']=np.repeat(np.minimum(age[now],7),7)
    extras['local_reversion']=z['local_shock24']/(1+h)
    extras['local_decayed_gap']=z['local_citygap']*np.exp(-h/4)
    extras['local_target_bias']=_median(np.log((local.to_numpy()[back+h[:,None]+1]+25)/(reg.to_numpy()[back+h[:,None]+1]+25)))
    extras.update(_transport(site,dist.index[:10].tolist(),dist.values[:10],lag,now,met,h))
    extras.update(met)
    extras['surge']=(z['reg_d3']>40).astype(float)
    extras['falling']=(z['reg_d3']< -40).astype(float)
    extras['elevated']=(z['reg']>200).astype(float)
    extras['region_dispersion']=z['sd']/(z['reg']+25)
    extras['regime']=np.select([extras['surge']>0,extras['falling']>0,extras['elevated']>0],[3,2,1],default=0)
    a=pd.DataFrame({**z,**extras},dtype=np.float32)
    a['site']=site
    a['issue']=times
    a['target']=target
    a['h']=h
    return a

def features(pm,sites,issues,drop=()):
    idx=pd.DatetimeIndex(issues).as_unit('ns')
    if len(idx)==0 or idx.tz is not None or not idx.is_unique or not idx.equals(idx.floor('h')):
        raise ValueError('Supply unique whole hours in naive IST.')
    if not (idx.hour>=6).all() or not (idx.hour<=12).all():
        raise ValueError('The trained issue hours are 06 through 12 IST.')
    if pm.index.has_duplicates or not pm.columns.is_unique: raise ValueError('Duplicate PM inputs')
    context=met_features(idx)
    return pd.concat([site_features(pm,s,idx,drop,context) for s in sites],ignore_index=True)

def add_labels(x,pm):
    out=x.copy(deep=False)
    i=pm.index.get_indexer(out.target)
    j=pm.columns.get_indexer(out.site)
    out['y']=np.where((i>=0)&(j>=0),pm.to_numpy()[i,j],np.nan)
    return out

def component(model,name,frame,cols):
    if frame.empty: return np.empty(0)
    a=model.predict(frame[cols])
    if name in ['M2','M4']:
        b=frame['reg' if name=='M2' else 'local'].to_numpy(float)
        a=(b+25)*np.exp(np.clip(a,-5,5))-25
    return np.maximum(0,a)
LEAD_GROUP={1:0,2:0,3:1,4:1,5:2,6:2,7:2}

def infer_components(frame,models,cols):
    result=frame[['site','issue','target','h','local','reg','near','regime','fc_ok','frac']].copy()
    with threadpool_limits(limits=THREADS):
        for name in models:
            result[name]=component(models[name],name,frame,cols[name])
    return result.reset_index(drop=True)

def mix(z,weights):
    out=z.copy()
    group=out.h.map(LEAD_GROUP).to_numpy()
    wc=np.array(weights['cold'])[group]
    wm=np.array(weights['monitored'])[group]
    out['local_used']=out.local.notna()
    ok=out.reg.notna()&out.frac.ge(3)
    out['raw_cold']=(wc*out.M1+(1-wc)*out.M2).where(ok)
    out['raw_monitored']=(wm*out.M3+(1-wm)*out.M4).where(out.local_used,out.raw_cold).where(ok)
    return out

def predict_base(pm,sites,issues,drop=(),bundle=None):
    x=features(pm,sites,issues,drop)
    models,cols,w=(MODELS,COLS,WEIGHTS) if bundle is None else (bundle['models'],bundle['columns'],bundle['weights'])
    return mix(infer_components(x,models,cols),w)

def raw_predict(pm,sites,issues,drop=()):
    return predict_base(pm,sites,issues,drop)[['site','issue','h','target','raw_cold','raw_monitored']]

def delayed_comparator(pm,q):
    # Only consumed inside a previous-day aggregation. Omit the site from its reference.
    value=np.full(len(q),np.nan)
    for site,idx in q.groupby('site').indices.items():
        cols=[k for k in DONORS if k!=site]
        target=q.target.iloc[idx]
        panel=pm.reindex(index=pd.DatetimeIndex(target.unique()),columns=cols)
        reg=panel.median(axis=1).where(panel.count(axis=1)>=5)
        value[idx]=reg.reindex(target).to_numpy()
    return value

def offset_stats(q,col):
    a=q[['site','target','issue','h','y']].copy()
    a['day']=a.issue.dt.normalize()
    assert a.day.equals(a.target.dt.normalize())
    a['r']=np.log((a.y+25)/(q[col]+25)).clip(-1,1)
    calendar=pd.date_range(a.day.min(),a.day.max(),freq='D')
    def collect(table):
        rolled=table.reindex(calendar).shift(1).rolling(21,min_periods=1)
        keys=pd.MultiIndex.from_frame(a[['site','h']]) if table.columns.nlevels>1 else a.site
        i,j=calendar.get_indexer(a.day),table.columns.get_indexer(keys)
        assert (i>=0).all() and (j>=0).all()
        return [z.fillna(0).to_numpy()[i,j] for z in [rolled.median(),rolled.count()]]
    daily=a.groupby(['day','site','target']).r.median().groupby(level=[0,1]).median().unstack()
    site,n=collect(daily)
    lead,m=collect(a.groupby(['day','site','h']).r.median().unstack(['site','h']))
    offset=np.clip((lead*m+8*site)/(m+8)*n/(n+4),-.7,.7)
    return offset,n

def apply_offset(pred,offset,strength,guard,threshold):
    risk=np.clip((pred-.65*threshold)/(.6*threshold),0,1)
    adj=strength*np.where(offset<0,offset*(1-guard*risk),offset)
    return np.maximum(0,(pred+25)*np.exp(adj)-25)
FEEDBACK_BASE={'audited':'raw_cold','monitored':'raw_monitored'}

def calibrate_points(base,settings,threshold,pm):
    q=base.copy()
    q['cold']=q.raw_cold
    for mode,col in FEEDBACK_BASE.items():
        delta,n=offset_stats(q,col)
        if mode=='audited':
            past=q.assign(past_area=delayed_comparator(pm,q))
            spatial,_=offset_stats(past,'past_area')
            delta=(delta+spatial)/2
        q[mode]=apply_offset(q[col],delta,**settings[mode],threshold=threshold)
        q[mode+'_days']=n.astype(int)
    return q

def band_key(q,m):
    return 10*q.h.map(LEAD_GROUP).to_numpy()+np.digitize(q[m],[100,180,260])

def intervals(q,radii):
    for mode in MODES:
        lookup=radii[mode]
        r=np.array([lookup.get(int(k),lookup[-1]) for k in band_key(q,mode)])
        q[mode+'_lo']=np.maximum(0,q[mode]-r)
        q[mode+'_hi']=q[mode]+r
    return q

def register_ground(site,name,latitude,longitude):
    if not isinstance(site,str) or not site or '@' in site or site in META.index:
        raise ValueError('Choose a new unique site ID without @.')
    lat,lon=float(latitude),float(longitude)
    if not np.isfinite([lat,lon]).all() or not (-90<=lat<=90 and -180<=lon<=180):
        raise ValueError('Invalid coordinates')
    distance=6371.0088*haversine_distances(np.radians([[lat,lon]]),
                np.radians(META.loc[DONORS,['latitude','longitude']].to_numpy(float)))[0]
    if ((distance>=.25)&(distance<=25.)).sum()<3:
        raise ValueError('At least three nearby donors are needed for this new ground.')
    META.loc[site,['station_name','latitude','longitude']]=[name,lat,lon]
    return site

def forecast_at(when,sites,profile='monitored',source=None,bundle=None):
    t=pd.Timestamp(when)
    if t.tz is not None: t=t.tz_convert('Asia/Kolkata').tz_localize(None)
    if profile not in MODES or t.month not in (10,11,12,1,2) or t!=t.floor('h') or not 6<=t.hour<=12:
        raise ValueError('Use cold, audited or monitored with a winter issue 06:00 to 12:00 IST.')
    sites=[sites] if isinstance(sites,str) else list(sites)
    if not sites or len(set(sites))!=len(sites) or not set(sites)<=set(META.index)-set(DONORS):
        raise ValueError('Use unique non-donor site IDs.')
    if bundle is None: bundle=BUNDLE
    spec=bundle['settings']
    pm=PM if source is None else source
    if not (isinstance(pm.index,pd.DatetimeIndex) and pm.index.tz is None and pm.index.is_unique and
            pm.index.is_monotonic_increasing and pm.columns.is_unique and pm.index.equals(pm.index.floor('h'))):
        raise ValueError('Expected an ordered hourly panel in naive IST.')
    first=next((pd.Timestamp(a) for a,b in PERIODS.values() if pd.Timestamp(a)<=t.normalize()<=pd.Timestamp(b)),None)
    if first is None and source is None: raise ValueError('For other dates pass a new source panel.')
    start=t.normalize()-pd.Timedelta(days=21)
    if first is not None: start=max(first,start)
    if profile=='cold': start=t.normalize()
    panel=pm.loc[start-pd.Timedelta(days=10):t-pd.Timedelta('1h')].reindex(columns=DONORS+sites).astype(float)
    panel=panel.where(np.isfinite(panel)&(panel>=0))
    if panel.empty:
        panel=pd.DataFrame(np.nan,index=[t-pd.Timedelta('1h')],columns=DONORS+sites)
    if profile=='cold': panel.loc[:,sites]=np.nan
    if profile=='audited': panel.loc[panel.index>=t.normalize(),sites]=np.nan
    prior=clock((start,t.normalize()))
    when_list=prior[prior<t.normalize()].append(pd.DatetimeIndex([t]))
    base=predict_base(panel,sites,when_list,bundle=bundle)
    q=calibrate_points(add_labels(base,panel),spec['corrections'],spec['threshold'],panel)
    q=intervals(q[q.issue.eq(t)].copy(),spec['radii'])
    output=q[['site','issue','target','h']].copy()
    output['profile']=profile
    output['estimate']=q[profile]
    output['lower']=q[profile+'_lo']
    output['upper']=q[profile+'_hi']
    output['donors']=q.frac.astype(int)
    output['local_used']=q.local_used & (profile=='monitored')
    output['prior_days']=0 if profile=='cold' else q[profile+'_days'].astype(int)
    output['weather_forecast']=q.fc_ok.astype(bool)
    output['status']=np.select([output.estimate.isna(),output.local_used,output.prior_days.gt(0)],
                  ['review','local','regional with history'],default='regional')
    return output.reset_index(drop=True)
PLAN_PAIR = ('site_105','site_118')
PLAN_STARTS = (1,3,6)
PLAN_MODES = {'cold':'cold','audited':'cold','monitored':'monitored'}
PLAN_COST, PLAN_GAIN, PLAN_DELAY, PLAN_DAYS = 5., 10., 6, 21
PLAN_POLICY = {
 'cold': {'alpha': 1.0,
          'free': {'risk': 0.25, 'robust': 1.0},
          'booking': {'risk': 0.0, 'extra': 0.0, 'never': False},
          'radius': {'1': 31.472427324937996, '3': 39.270142998445294, '6': 37.20521537452862}},
 'audited': {'alpha': 1.0,
             'free': {'risk': 0.0, 'robust': 0.5},
             'booking': {'risk': 0.0, 'extra': 0.0, 'never': False},
             'radius': {'1': 35.01962497974273, '3': 36.09770339032028, '6': 33.676432939963334}},
 'monitored': {'alpha': 1.25,
               'free': {'risk': 0.0, 'robust': 0.5},
               'booking': {'risk': 0.0, 'extra': 0.0, 'never': False},
               'radius': {'1': 27.816876046466263,
                          '3': 35.562263908094764,
                          '6': 34.07191426273245}}
}

def _plan_near(s):
    ids=[k for k in SPLIT['train'] if k!=s]
    lat,lon=np.radians(META.loc[s,['latitude','longitude']].to_numpy(float))
    u,v=np.radians(META.loc[ids,['latitude','longitude']].to_numpy(float)).T
    d=np.sin((u-lat)/2)**2+np.cos(lat)*np.cos(u)*np.sin((v-lon)/2)**2
    km=pd.Series(12742.0176*np.arcsin(np.sqrt(d)),index=ids).sort_values(kind='stable')
    return km[km.between(.25,25.)].head(6)

def _plan_truth(p,ids,dates):
    # Explicit two-hour means. If either hour is missing the result is missing.
    return np.column_stack([(p[s].reindex(dates+pd.Timedelta(hours=h)).to_numpy()+
                             p[s].reindex(dates+pd.Timedelta(hours=h+1)).to_numpy())/2
                             if s in p else np.full(len(dates),np.nan)
                             for s in ids for h in PLAN_STARTS])

def _plan_stats(times,feedback,delay=PLAN_DELAY,window=PLAN_DAYS):
    # d × k matrix, ordered by site then lead. No outcome inside the current session is eligible.
    n,k=feedback.shape
    correction=np.zeros((n,k))
    counts=np.zeros((n,k),int)
    latest=np.full((n,k),np.datetime64('NaT'),dtype='datetime64[ns]')
    dispersion=np.zeros((n,k,k))
    pair_count=np.zeros((n,k,k),int)
    lags=np.tile(PLAN_STARTS,k//3)
    times_ns=times.to_numpy(dtype='datetime64[ns]')
    release=times_ns[:,None]+(lags+2+delay)[None,:].astype('timedelta64[h]')
    assert np.all(release>times_ns[:,None])
    for d in range(n):
        t=times_ns[d]
        lo=np.searchsorted(times_ns,t-np.timedelta64(window,'D'))
        if d<=lo: continue
        eligible=(release[lo:d]<=t)&np.isfinite(feedback[lo:d])
        r=np.where(eligible,feedback[lo:d],np.nan)
        counts[d]=cnt=eligible.sum(axis=0)
        for j in np.flatnonzero(cnt):
            latest[d,j]=release[lo:d,j][eligible[:,j]][-1]
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore',message='All-NaN slice encountered')
            slot=np.nan_to_num(np.nanmedian(r,axis=0))
            days=r.reshape(len(r),-1,3)
            site=np.repeat(np.nan_to_num(np.nanmedian(days,axis=(0,2))),3)
            # Count distinct days per site. Same-day slots are dependent.
            ndays=np.repeat(np.isfinite(days).any(axis=2).sum(axis=0),3)
            pooled=(cnt*slot+5*site)/(cnt+5)
            correction[d]=np.clip(pooled*ndays/(ndays+4),-.70,.70)
            contrast=r[:,:,None]-r[:,None,:]
            centered=contrast-np.nanmedian(contrast,axis=0)
            dispersion[d]=1.4826*np.nan_to_num(np.nanmedian(abs(centered),axis=0))
            pair_count[d]=np.isfinite(contrast).sum(axis=0)
    assert ((latest<=times_ns[:,None])|np.isnat(latest)).all()
    return dict(offset=correction,n=counts,latest=latest,spread=dispersion,pairs=pair_count)

def _plan_strength(env,profile,alpha):
    p=env['estimates'][PLAN_MODES[profile]]
    history=env['history'][profile]
    # Correct the base forecast and each omission scenario on the same log-ratio scale.
    adjusted=np.maximum(0,(p+25.)*np.exp(alpha*history['offset'][:,:,None])-25.)
    level=adjusted[:,:,0]+25.
    pair_level=(level[:,:,None]+level[:,None,:])/2.
    same=np.equal.outer([s for s,h in env['options']],[s for s,h in env['options']])
    count=history['pairs']
    prior=np.where(same,.15,.28)
    spread=(count*history['spread']+6*prior)/(count+6)
    uncertainty=spread*pair_level
    k=np.arange(len(env['options']))
    uncertainty[:,k,k]=0.
    return adjusted,uncertainty

def _plan_loss(p,noise,risk,robust):
    # gap[d,i,j,s] is the scenario difference between options i and j.
    gap=p[:,:,None,:]-p[:,None,:,:]
    pair=(1-robust)*gap[:,:,:,0]+robust*gap.max(axis=-1)+risk*noise
    return pair.max(axis=2)

def _plan_matrix(p,noise,risk,extra,cost=PLAN_COST,minimum=PLAN_GAIN):
    # row j is the existing booking, column i is an alternative. Bigger is better.
    worst=(p[:,:,None,:]-p[:,None,:,:]).min(axis=-1)
    value=worst-risk*noise-cost-extra
    value=np.where((worst>=minimum)&(value>0),value,-np.inf)
    diag=np.arange(p.shape[1])
    value[:,diag,diag]=0.
    return value,worst

def _plan_act(p,noise,policy,cost=PLAN_COST,minimum=PLAN_GAIN):
    if not (np.isfinite(p).all() and np.isfinite(noise).all()):
        raise ValueError('Incomplete scenarios must be routed to review')
    f=policy['free']
    move=policy['booking']
    risk=_plan_loss(p,noise,f['risk'],f['robust'])
    # On a tie prefer the lower central estimate, then the first available option.
    best=np.where(risk==risk.min(axis=1,keepdims=True),p[:,:,0],np.inf).argmin(axis=1)
    values,worst=_plan_matrix(p,noise,move['risk'],move['extra'],cost,minimum)
    if move['never']:
        values[:]=-np.inf
        k=np.arange(p.shape[1])
        values[:,k,k]=0
    return best,values.argmax(axis=2),risk,worst,values

def _plan_slots(pm,sites,times,drop=()):
    # A single batched forecast per outage. Join both hours explicitly.
    t=raw_predict(pm,list(sites),times,drop=drop)
    pred=t.set_index(['issue','site','h'])[['raw_cold','raw_monitored']]
    def hours(shift):
        idx=pd.MultiIndex.from_product([times,sites,[h+shift for h in PLAN_STARTS]])
        return pred.reindex(idx).to_numpy(float).reshape(len(times),-1,2)
    return (hours(0)+hours(1))/2

def _plan_choices(pair,availability):
    if availability not in ('all','morning'): raise ValueError('Use all or morning')
    return [(s,h) for s in pair for h in PLAN_STARTS if availability=='all' or h!=6]

def _slot_name(x):
    return f'{x[0]}@{8+x[1]:02d}'
SCENARIOS=['normal','local_gap','stale_local','sparse_near','distant_stale','no_near','blackout','no_history','distant_no_history']
LIMITS=dict(radius_km=25.,maximum_neighbors=6,half_life=2.,max_age=6,close_km=12.,
            max_fresh_age=3,local_live=2,min_count=2,history_min=3,hint_days=14,city_min=5,interval=.80,gap=.75)

def nearby(site):
    ids=[k for k in DONORS if k!=site]
    xy=META.loc[[site]+ids,['latitude','longitude']].to_numpy(float)
    r=6371.0088*haversine_distances(np.radians(xy[:1]),np.radians(xy[1:]))[0]
    d=pd.Series(r,index=ids).sort_values(kind='stable')
    return d[d<=LIMITS['radius_km']].head(LIMITS['maximum_neighbors'])

def snapshots(pm,sites,times):
    keys=list(DONORS)+list(sites)
    t=pd.DatetimeIndex(times).as_unit('ns')
    index=(t.to_numpy()[:,None]-np.arange(216,-1,-1)[None,:]*np.timedelta64(1,'h')).ravel()
    panel=pm.reindex(index=pd.DatetimeIndex(index),columns=keys).to_numpy(float)
    block=panel.reshape(len(t),217,len(keys)).copy()
    block[(block<0)|~np.isfinite(block)]=np.nan
    block[:,-1,:]=np.nan
    return block,keys

def simulate(block,keys,sites,scenario):
    if scenario not in SCENARIOS: raise ValueError('Unknown scenario')
    a=block.copy()
    last=keys.index(sites[1])
    ns=[keys.index(k) for k in nearby(sites[1]).index]
    if scenario in ['no_history','distant_no_history']: a[:,:,last]=np.nan
    if scenario=='distant_no_history': scenario='distant_stale'
    if scenario=='blackout': a[:,-7:-1,:]=np.nan
    elif scenario!='normal':
        a[:,-7:-1,last]=np.nan
        if scenario=='stale_local': a[:,-6,last]=block[:,-6,last]
        if scenario in ['sparse_near','distant_stale','no_near']:
            a[:,-7:-1,ns]=np.nan
            if scenario=='sparse_near':
                for j in ns[-2:]: a[:,-7:-1,j]=block[:,-7:-1,j]
            if scenario=='distant_stale' and ns: a[:,-6,ns[-1]]=block[:,-6,ns[-1]]
    return a

def quality(block,keys,site,times,detail=False):
    dist=nearby(site)
    if not len(dist): raise ValueError('Ground outside donor network')
    js=[keys.index(s) for s in dist.index]
    window=block[:,-25:-1,js]
    values=window[:,-6:,:][:,::-1,:]
    avail=np.isfinite(values)
    ok=avail.any(axis=1)
    recency=avail.argmax(axis=1)
    age=np.where(ok,recency+1,0)
    obs=np.take_along_axis(values,recency[:,None,:],axis=1)[:,0,:]
    comp=np.isfinite(window).mean(axis=1)
    km=dist.to_numpy()
    weights=ok*2.**(-age/LIMITS['half_life'])*(.2+.8*comp)/np.maximum(.25,km)**2
    total=weights.sum(1)
    normalized=weights/np.maximum(total[:,None],1.e-15)
    def weighted(x): return np.where(total>0,(np.nan_to_num(x)*normalized).sum(1),np.nan)
    avg=weighted(obs)
    spread=np.sqrt(weighted((obs-avg[:,None])**2))
    local=np.isfinite(block[:,-7:-1,keys.index(site)][:,::-1])
    age_here=np.where(local.any(1),1+local.argmax(1),np.nan)
    count=ok.sum(1)
    closest=np.min(np.where(ok,km,999.),axis=1)
    youngest=np.min(np.where(ok,age,99),axis=1)
    live=age_here<=LIMITS['local_live']
    support=(count>=LIMITS['min_count'])&(youngest<=LIMITS['max_fresh_age'])&(closest<=LIMITS['close_km'])
    reason=np.select([live,support,count==0,count<2,youngest>3,closest>12],
                     ['ok','ok','no nearby data','single donor','stale neighbors','distant neighbors'],default='insufficient')
    lead=np.asarray(dist.index)[weights.argmax(1)]
    evidence=pd.DataFrame(dict(issue=times,site=site,local_age=age_here,active=count,
        fresh=(ok&(age==1)).sum(1),effective_n=np.where(total>0,1/np.maximum(1.e-12,(normalized**2).sum(1)),0),
        nearest_km=np.where(count>0,closest,np.nan),youngest_h=np.where(count>0,youngest,np.nan),
        weighted_km=weighted(km),weighted_age=weighted(age),reliability_pm=avg,spread=spread,
        weighted_completeness=weighted(comp),top=np.where(total>0,lead,''),reason=reason))
    rows=None
    if detail:
        rows=pd.DataFrame(dict(site=site,sensor=dist.index,distance_km=km,age_h=np.where(ok[-1],age[-1],np.nan),
               available_24h=comp[-1],pm=obs[-1],weight=normalized[-1]))
    return evidence,rows

def prev_session(pm,sites,times):
    base=_plan_slots(pm,sites,times)
    y=_plan_truth(pm,sites,times)
    previous={}
    for name,j in [('audited',0),('monitored',1)]:
        err=np.log((y+25)/(base[:,:,j]+25)).clip(-1,1)
        previous[name]=_plan_stats(times,err)
    return previous,base

def snapshot_forecast(block,keys,sites,times,drop=()):
    met=met_features(times)
    frames=[site_features(None,s,times,drop,met,(block,keys)) for s in sites]
    z=mix(infer_components(pd.concat(frames,ignore_index=True),MODELS,COLS),WEIGHTS)
    out=z[['raw_cold','raw_monitored']].to_numpy().reshape(2,len(times),7,2).transpose(1,0,2,3)
    return ((out[:,:,[0,2,5]]+out[:,:,[1,3,6]])/2).reshape(len(times),6,2)

def scenario_views(block,keys,sites,times,ev):
    n=len(times)
    baseline=snapshot_forecast(block,keys,sites,times)
    static=[np.full(n,_plan_near(s).index[0],dtype=object) for s in sites]
    targets=np.stack(static+[a.top.to_numpy() for a in ev],axis=1)
    scen=np.repeat(baseline[:,:,None,:],5,axis=2)
    for sensor in sorted(set(targets.ravel())-{''}):
        rows=np.flatnonzero((targets==sensor).any(axis=1))
        vals=snapshot_forecast(block[rows],keys,sites,times[rows],(sensor,))
        for col in range(4):
            keep=(targets[rows,col]==sensor)
            if keep.any():scen[rows[keep],:,col+1,:]=vals[keep]
    return scen,targets

def assemble_case(block,keys,sites,times,history,scenario='normal',detail=False):
    altered=simulate(block,keys,sites,scenario)
    info=[quality(altered,keys,s,times,detail) for s in sites]
    ev=[x[0] for x in info]
    scen,omitted=scenario_views(altered,keys,sites,times,ev)
    n=len(times)
    if scenario in ['no_history','distant_no_history']:
        # Erase site B from both feedback streams, including pairwise residuals.
        history={k:{key:v.copy() for key,v in row.items()} for k,row in history.items()}
        for row in history.values():
            row['offset'][:,3:]=0.
            row['n'][:,3:]=0
            row['latest'][:,3:]=np.datetime64('NaT')
            for key in ['spread','pairs']:
                row[key][:,3:,:]=0
                row[key][:,:,3:]=0
    env=dict(estimates={'monitored':scen[:,:,:,1],'cold':scen[:,:,:,0]},history=history,
             options=_plan_choices(sites,'all'))
    base,noise=_plan_strength(env,'monitored',PLAN_POLICY['monitored']['alpha'])
    audited,_=_plan_strength(env,'audited',PLAN_POLICY['audited']['alpha'])
    days=history['audited']['n'].copy()
    if scenario in ['no_history','distant_no_history']: days[:,3:]=0
    audit_ok=days>=LIMITS['history_min']
    regional=np.where(audit_ok[:,:,None],audited,scen[:,:,:,0])
    def tile(col): return np.repeat(np.column_stack([x[col].to_numpy() for x in ev]),3,axis=1)
    age=tile('local_age')
    live=age<=LIMITS['local_live']
    alpha=np.where(np.isfinite(age),2.**(-np.maximum(0,age-2)/2),0.)
    value=alpha[:,:,None]*base+(1-alpha[:,:,None])*regional
    route=np.select([live,alpha>0,audit_ok],['live','aging','history'],default='regional')
    # The scale is a ranking of likely difficulty. Learn the residual quantile separately.
    effective=np.maximum(tile('effective_n'),1.)
    km=np.nan_to_num(tile('weighted_km'),nan=25.)
    hours=np.nan_to_num(tile('weighted_age'),nan=7.)
    split=np.nan_to_num(tile('spread'),nan=80.)
    completeness=np.nan_to_num(tile('weighted_completeness'))
    difficult=(.30*np.minimum(km/10,2)+.18*(hours-1)+.35/np.sqrt(effective)
               +.20*np.minimum(split/60,2)+.20*(1-completeness))
    scaling=(20+.14*np.maximum(value[:,:,0],0))*(1+difficult*(1-.80*alpha))
    scaling*=np.where(audit_ok|live,1.,1.20)
    # A limited advisory signal needs a recent city network and a long site record.
    city=np.isfinite(altered[:,-4:-1,:len(DONORS)]).any(axis=1).sum(axis=1)
    good=np.isfinite(value).all(axis=2)&(tile('reason')=='ok')
    return dict(sites=sites,times=times,options=env['options'],ev=ev,omitted=omitted,days=days,
        city=city,base=base[:,:,:3],noise=noise,p=value,good=good,route=route,scale=scaling,
        scenario=scenario,detail=pd.concat([u[1] for u in info]) if detail else None)
ROUTE_ORDER=['live','aging','history','regional']

def relation(a,b):
    if a//3==b//3:return 'same_site'
    return 'same_time' if a%3==b%3 else 'other_time'

def route_id(r):
    return np.select([r==k for k in ROUTE_ORDER],list(range(4)),default=3)

def lookup(bank,family,kind,ranks):
    return np.asarray([bank[f'{family}/{kind}/{k}'] for k in range(4)])[ranks]

def margins(case,bank):
    shape=case['scale'].shape
    kinds=route_id(case['route'])
    s=case['scale']
    r=np.zeros(shape)
    gaps=np.zeros((*shape,6))
    for j in range(6):
        r[:,j]=s[:,j]*lookup(bank,'session',str(j%3),kinds[:,j])
        for k in range(j):
            rank=np.maximum(kinds[:,j],kinds[:,k])
            amount=lookup(bank,'gap',relation(j,k),rank)*np.hypot(s[:,j],s[:,k])
            gaps[:,k,j]=gaps[:,j,k]=amount
    return r,gaps

def choices(c,idx,bank):
    # Indexing and proposals have no access to ground truth.
    indices=np.asarray(idx)
    p=c['p'][:,indices,:]
    raw=c['base'][:,indices,:]
    count,width=p.shape[:2]
    sigma=c['noise'][:,indices][:,:,indices]
    r,gap=margins(c,bank)
    gap=gap[:,indices][:,:,indices]
    radius=r[:,indices]
    base_ok=np.isfinite(raw).all((1,2))
    for s in set(indices//3): base_ok&=c['ev'][s].active.to_numpy()>0
    if c['scenario'] in ['no_history','distant_no_history'] and any(indices//3==1):
        base_ok[:]=False  # a single monitored request has no site history
    ok=c['good'][:,indices].all(1)&np.isfinite(p).all((1,2))
    # Route incomplete rows to review. Placeholder values never enter an action.
    noise_ok=np.isfinite(sigma).all((1,2))
    base_ok&=noise_ok
    ok&=noise_ok
    def v3(v):
        valid=np.isfinite(v).all((1,2))&noise_ok
        best=np.zeros(count,int)
        moves=np.tile(np.arange(width),(count,1))
        worst=np.full((count,width,width),np.nan)
        if valid.any():
            best[valid],moves[valid],_,worst[valid],_=_plan_act(v[valid],sigma[valid],PLAN_POLICY['monitored'])
        return best,moves,worst
    orig,mv,_=v3(raw)
    pref,proposed,worst=v3(p)
    # gap[old,new] is an absolute error allowance for that difference.
    margin=worst-gap
    conservative=margin.copy()
    diag=np.arange(width)
    conservative[:,diag,diag]=np.inf
    days=np.arange(count)
    best_margin=conservative[days,:,pref].min(axis=1)
    claim=ok&(best_margin>0)
    hint=np.zeros(count,dtype=bool)
    if width==2 and relation(*indices)=='same_time':
        for j,k in [(0,1),(1,0)]:
            a,b=indices[j],indices[k]
            weak=c['ev'][b//3]
            candidate=(c['route'][:,a]=='live') & (c['route'][:,b]=='history')
            candidate&=(weak.active.to_numpy()==1)&weak.local_age.isna().to_numpy()
            candidate&=(c['days'][:,b]>=LIMITS['hint_days'])&(c['city']>=LIMITS['city_min'])
            hint|=candidate&(~ok)&noise_ok&np.isfinite(p).all((1,2))&(best_margin>PLAN_GAIN)
    base_moves=np.where(base_ok[:,None],mv,diag)
    minimum=margin[days[:,None],diag,proposed]
    moves=np.where(ok[:,None]&(minimum>PLAN_COST),proposed,diag)
    assert ((moves==diag)|((minimum>PLAN_COST)&(worst[days[:,None],diag,moves]>=PLAN_GAIN))).all()
    return dict(base_ok=base_ok,old=orig,old_moves=base_moves,supported=ok,accept=claim,
                winner=pref,hint=hint,moves=moves,lower_gap=best_margin,margin=margin,worst=worst,
                gap_radius=gap,session_radius=radius,points=p[:,:,0],proposed=proposed)

def plan_practice(when,sites=PLAN_PAIR,profile='auto',booking=None,allowed=None,
                  availability='all',source=None,scenario='normal',research=False):
    t=pd.Timestamp(when)
    if t.tz is not None: t=t.tz_convert('Asia/Kolkata').tz_localize(None)
    if t!=t.normalize()+pd.Timedelta('8h') or t.month not in (10,11,12,1,2):
        raise ValueError('Select 08:00 IST in October through February.')
    sites=list(sites)
    if len(sites)!=2 or len(set(sites))!=2 or not set(sites)<=set(META.index)-set(DONORS):
        raise ValueError('Supply two distinct registered non-donor sites.')
    if min(len(_plan_near(k)) for k in sites)<2:
        raise ValueError('A ground is outside the supported network.')
    modes=profile if isinstance(profile,dict) else dict.fromkeys(sites,profile)
    if set(modes)!=set(sites) or not set(modes.values())<=set(MODES+['auto']):
        raise ValueError('Supply a profile for each ground.')
    def name(x):return _slot_name(tuple(x)) if isinstance(x,(tuple,list)) else x
    labels=[_slot_name(x) for x in _plan_choices(sites,'all')]
    available=[_slot_name(x) for x in _plan_choices(sites,availability)]
    slots=available if allowed is None else [name(x) for x in allowed]
    booking=name(booking)
    if len(set(slots))!=len(slots) or len(slots)<2 or not set(slots)<=set(available):
        raise ValueError('Choose two or more distinct available sessions.')
    if booking is not None and booking not in slots:raise ValueError('Booking must be in allowed sessions.')
    ix=[labels.index(x) for x in slots]
    first=next((pd.Timestamp(a) for a,b in PERIODS.values() if pd.Timestamp(a)<=t.normalize()<=pd.Timestamp(b)),None)
    if first is None and source is None:raise ValueError('Provide new input data for dates outside the historical replay.')
    start=t.normalize()-pd.Timedelta(days=PLAN_DAYS)
    if first is not None:start=max(first,start)
    times=pd.date_range(start,t.normalize())+pd.Timedelta('8h')
    pm=PM if source is None else source
    if not (isinstance(pm.index,pd.DatetimeIndex) and pm.index.tz is None and pm.index.is_unique and
            pm.index.is_monotonic_increasing and pm.columns.is_unique and pm.index.equals(pm.index.floor('h'))):
        raise ValueError('Use a unique ordered hourly index in naive IST.')
    panel=pm.reindex(index=pd.date_range(start-pd.Timedelta('10d'),t-pd.Timedelta('1h'),freq='h'),
                     columns=DONORS+sites).astype(float)
    panel=panel.where(np.isfinite(panel)&(panel>=0))
    for s in sites:
        if modes[s]=='cold': panel.loc[:,s]=np.nan
        if modes[s]=='audited':panel.loc[panel.index>=t.normalize(),s]=np.nan
    hist,_=prev_session(panel,sites,times)
    history={k:{a:x[-1:] for a,x in v.items()} for k,v in hist.items()}
    block,keys=snapshots(panel,sites,times[-1:])
    c=assemble_case(block,keys,sites,times[-1:],history,scenario,True)
    q=choices(c,ix,BOUND)
    info=pd.concat(c['ev'],ignore_index=True)
    info.insert(1,'ground',META.loc[sites,'station_name'].str.split(',').str[0].to_list())
    info['local_timestamp']=t-pd.to_timedelta(info.local_age,unit='h')
    info['city_reporting_3h']=int(c['city'][0])
    sensors=c['detail'].reset_index(drop=True)
    sensors['last_report']=t-pd.to_timedelta(sensors.age_h,unit='h')
    central=q['points'][0]
    r=q['session_radius'][0]
    options=pd.DataFrame(dict(slot=slots,route=c['route'][0,ix],prior_days=c['days'][0,ix],
        estimate=central,lower=np.maximum(0,central-r),upper=central+r,
        supported=c['good'][0,ix],min_if_outage=c['p'][0,ix].min(1),max_if_outage=c['p'][0,ix].max(1)))
    gaps=[]
    for i,j in combinations(range(len(ix)),2):
        z=c['p'][0,ix[i]]-c['p'][0,ix[j]]
        allowance=q['gap_radius'][0,i,j]
        gaps.append(dict(first=slots[i],second=slots[j],gap=z[0],min_gap=z.min(),max_gap=z.max(),
                         error_allowance=allowance,adjusted_low=z.min()-allowance,adjusted_high=z.max()+allowance))
    chosen=hint=None
    action='review'
    direction=slots[q['winner'][0]]
    if not q['supported'][0]:
        why=[]
        for j,s in enumerate(sites):
            row=info.iloc[j]
            if row.reason=='ok' or j not in {u//3 for u in ix}:continue
            if row.active==1:
                why.append(f"{row.ground} has one reporting neighbor, {row.nearest_km:.1f} km away and {row.youngest_h:.0f} h old")
            else:why.append(f"{row.ground} has insufficient support ({row.reason})")
        reason=', '.join(why) or 'Too few reporting stations after a simulated outage'
        if research and q['hint'][0]:
            hint=direction
            reason+='. History and regional data favor '+hint+' even without the strongest donor. Confirm before acting.'
        else:
            reason+='. Wait for a fresh report before comparing grounds.'
    elif booking is not None:
        j=slots.index(booking)
        chosen=slots[q['moves'][0,j]]
        action='switch' if chosen!=booking else 'keep'
        reason=('Change survives every outage and exceeds the error and cost margins.' if action=='switch'
                else 'No proposed change cleared the outage, cost and error checks.')
    elif q['accept'][0]:
        action='choose'
        chosen=direction
        reason='Lower estimated PM2.5 across all alternatives after outage and error checks.'
    else:
        reason='The forecast difference is too small or unstable to distinguish the available options.'
    single={}
    if action=='review' and booking is None:
        for j,site in enumerate(sites):
            ids=[a for a in ix if a//3==j]
            if len(ids)<2:continue
            time_pick=choices(c,ids,BOUND)
            if time_pick['accept'][0]:single[site]=labels[ids[time_pick['winner'][0]]]
    return dict(issue=str(t),scenario=scenario,action=action,chosen=chosen,advisory=hint,reason=reason,
        booking=booking,booking_after=chosen if action=='switch' else booking,within_ground=single,
        options=options,evidence=info,sensors=sensors,gaps=pd.DataFrame(gaps),
        omitted=list(dict.fromkeys(s for s in c['omitted'][0] if s)))

def load(folder,pm=None,weather=None,daily=None,forecasts=None):
    global META,WX,DAILY,FORECAST,PM,BUNDLE,MODELS,COLS,WEIGHTS,SPLIT,DONORS,BOUND
    folder=Path(folder)
    expected=json.loads((folder/'integrity.json').read_text())
    for k,digest in expected.items():
        if hashlib.sha256((folder/k).read_bytes()).hexdigest()!=digest:
            raise ValueError('File changed since export: '+k)
    spec=json.loads((folder/'spec.json').read_text())
    spec['radii']={m:{int(k):v for k,v in bins.items()} for m,bins in spec['radii'].items()}
    policy=json.loads((folder/'evidence_policy.json').read_text())
    if policy['parameters']!=LIMITS: raise ValueError('Evidence definitions differ')
    BOUND=policy['quantiles']
    MODELS=load_frozen((folder/'trees.npz').read_bytes())
    COLS,WEIGHTS=spec['features'],spec['blend']
    BUNDLE=dict(models=MODELS,columns=COLS,weights=WEIGHTS,settings=spec)
    SPLIT=spec['split']
    DONORS=SPLIT['train']
    META=pd.read_csv(folder/'locations.csv',index_col=0)
    def get(data,name):
        frame=data.copy() if data is not None else pd.read_csv(folder/(name+'.csv.gz'),index_col=0,parse_dates=True)
        frame.index=pd.to_datetime(frame.index).as_unit('ns')
        if frame.index.tz is not None or not frame.index.is_unique: raise ValueError('Expected unique naive IST hours')
        return frame.sort_index()
    PM=get(pm,'pm')
    WX=get(weather,'weather')
    DAILY=get(daily,'daily')
    if forecasts is None: forecasts=pd.read_csv(folder/'day_ahead.csv.gz')
    FORECAST=_check_weather4(forecasts)
    return spec['decision_version']

if __name__=='__main__':
    folder=Path(__file__).resolve().parent
    load(folder)
    req=json.loads((folder/'request.json').read_text())
    hourly=forecast_at(**req)
    np.testing.assert_allclose(hourly.estimate,pd.read_csv(folder/'expected.csv').estimate,atol=.001)
    print(hourly.round(2).to_string(index=False))
    for scenario in ['normal','distant_stale','blackout']:
        action=plan_practice(req['when'],sites=req['sites'],scenario=scenario)
        print(scenario,action['action'],action['chosen'],action['reason'],action['within_ground'])
        if scenario!='normal': assert action['action']=='review'
