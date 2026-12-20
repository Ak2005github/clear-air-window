"""Clear Air Window. Read only four allowlisted OpenAQ locations."""
import json, math, os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
import boto3

LOCS={5610:'North Campus',5626:'DTU',6356:'Pusa',10831:'Rohini'}
PATH='/clear-air/openaq-key'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):
        return None

def read(key,path):
    url='https://api.openaq.org/v3/locations/'+path
    request=Request(url,headers={'X-API-Key':key,'Accept':'application/json','User-Agent':'ClearAirWindow-StudentDemo/5.1'})
    with build_opener(NoRedirect).open(request,timeout=8) as resp:
        return json.load(resp)['results']

def value_at(location,key,now):
    details=read(key,str(location))
    meta=next(r for r in details if int(r['id'])==location)
    param_ids=set()
    for s in meta.get('sensors',[]):
        p=s.get('parameter') or {}
        unit=str(p.get('units','')).lower().replace('μ','u').replace('µ','u').replace('³','3').replace(' ','')
        name=str(p.get('name','')).lower().replace('.','')
        if (name=='pm25' or p.get('id')==2) and unit=='ug/m3':
            param_ids.add(int(s['id']))
    if not param_ids:
        raise ValueError('No PM2.5 mass sensor')
    samples=[]
    for r in read(key,f'{location}/latest?limit=100'):
        try:
            if int(r['locationsId'])!=location or int(r['sensorsId']) not in param_ids:continue
            ts=datetime.fromisoformat(r['datetime']['utc'].replace('Z','+00:00'))
            concentration=float(r['value'])
            if ts.tzinfo and ts<=now and math.isfinite(concentration) and concentration>=0:
                samples.append((ts,concentration,int(r['sensorsId'])))
        except (TypeError,ValueError,KeyError,AttributeError):continue
    if not samples:raise ValueError('No valid latest measurement')
    ts,val,sid=max(samples,key=lambda x:x[0])
    return dict(measured_at=ts.astimezone(timezone.utc).isoformat(),pm25=round(val,2),sensor=sid)

def collect(key,now,previous):
    def one(location):
        item=dict(id=location,name=LOCS[location])
        old=previous.get(location,{})
        try:
            current=value_at(location,key,now)
            if old.get('measured_at','')<=current['measured_at']:
                return {**item,**current,'status':'reported'}
            failure='out_of_order'
        except HTTPError as err:
            failure='http_'+str(err.code)
        except (KeyError,ValueError,StopIteration,TypeError):
            failure='no_matching_reading'
        except Exception:
            failure='source_unavailable'
        if old.get('measured_at'):
            item.update({k:old[k] for k in ['measured_at','pm25','sensor']})
        item.update(status='cached' if item.get('measured_at') else 'unavailable',error=failure)
        return item
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(one,LOCS))
    return dict(kind='observations',checked_at=now.isoformat(),stations=rows)

def handler(event,context):
    # The schedule and a console Test event are the only entry points.
    value=boto3.client('ssm').get_parameter(Name=PATH,WithDecryption=True)['Parameter']
    if value['Type']!='SecureString' or not value['Value'].strip():
        raise ValueError('An SSM SecureString is required')
    now=datetime.now(timezone.utc).replace(microsecond=0)
    db=boto3.client('dynamodb')
    table=os.environ['TABLE_NAME']
    latest={'pk':{'S':'latest'}}
    old=db.get_item(TableName=table,Key=latest,ConsistentRead=True).get('Item',{})
    previous=json.loads(old.get('data',{}).get('S','{}'))
    data=collect(value['Value'].strip(),now,{x['id']:x for x in previous.get('stations',[])})
    payload=json.dumps(data,allow_nan=False,separators=(',',':'))
    stamp=int(now.timestamp())
    # Prevent a slower run from overwriting a newer poll.
    try:
        db.put_item(TableName=table,Item={**latest,'data':{'S':payload},'checked':{'N':str(stamp)}},
                    ConditionExpression='attribute_not_exists(#t) OR #t <= :t',
                    ExpressionAttributeNames={'#t':'checked'},ExpressionAttributeValues={':t':{'N':str(stamp)}})
    except db.exceptions.ConditionalCheckFailedException:
        return {'status':'skipped_older_poll'}
    db.put_item(TableName=table,Item={'pk':{'S':'poll#'+now.isoformat()},'data':{'S':payload},
                                    'expires':{'N':str(stamp+86400*60)}})
    result={'checked_at':data['checked_at'],'reports':sum(r['status']=='reported' for r in data['stations']),
            'station_status':{r['name']:r.get('error',r['status']) for r in data['stations']}}
    print(json.dumps(result))
    return result
