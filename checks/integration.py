"""Simulated provider and AWS transport, real model, clock and persistence paths."""
from pathlib import Path
import json,sys,types
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit'/'worker'))
import inputs51 as a,run51 as r
import pandas as pd
t=pd.Timestamp('2026-12-20 08:00')
def iso(x):return x.tz_localize(a.TZ).tz_convert('UTC').isoformat()
def fetch(url,p,key=None):
    if url.endswith('locations'):
        rows=[]
        for i,site in enumerate(a.PAIR+a.DON):
            meta=a.META.loc[site]
            rows.append(dict(id=[5610,5626][i] if i<2 else 6356 if site=='site_107' else 100+i,
                name=meta.station_name,coordinates=dict(latitude=meta.latitude,longitude=meta.longitude),
                sensors=[dict(id=i,parameter=dict(id=2,units='µg/m³'))]))
        return {'results':rows}
    if url.endswith('hours'):
        return {'results':[dict(value=110+x.hour+int(url.split('/')[-2]),period=dict(datetimeTo=dict(utc=x.isoformat()))) for x in pd.date_range(p['datetime_from'],p['datetime_to'],freq='h')]}
    hours=pd.date_range(p['start_date'],p['end_date']+' 23:00',freq='h')
    vals=[16,55,2,400,50] if 'archive' in url else [16,55,2,90,0,1000,55]
    return {'hourly':dict(time=hours.astype(str).tolist(),**{k:[v]*len(hours) for k,v in zip(p['hourly'].split(','),vals)})}
class DB:
    item=None
    def get_parameter(self,**k):return {'Parameter':{'Value':'mock'}}
    def get_item(self,**k):return {'Item':self.item} if self.item else {}
    def put_item(self,Item,**k):self.item=Item
db=DB()
sys.modules['boto3']=types.SimpleNamespace(client=lambda _:db)
r.os.environ['TABLE']='test'
a.get=fetch
r.fire_feed=lambda:None
for h in [8,10,22]:
    r.now=lambda:t+a.H*(h-8)+pd.Timedelta(minutes=3)
    result=r.handler({},None)
    assert result['rows']==14
    if h!=22:assert result['matched']==23 and result['notes']==['Fire counts unavailable']
    if h==10:assert 'morning' in db.item
    if h==22:assert result['status']=='kept_morning'
print('Mocked end-to-end OK')
