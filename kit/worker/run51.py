from inputs51 import *
import os,datetime
def records(x):return json.loads(x.to_json(orient='records',date_format='iso',double_precision=2))
def score(t,pm,w,d,fc,notes):
    pm=pm.loc[pm.index<t].copy()
    m.load(ROOT,pm,w,d,fc)
    recent=int(pm[DON].tail(3).notna().any().sum())
    depth=int((pm[DON].tail(24*30).count()>=360).sum())
    result=dict(issue=t.isoformat(),recent=recent,history=depth,notes=notes,hourly=[],plan=None)
    if recent<5 or depth<5:
        notes.append('Insufficient regional PM history or recent donors. Withholding forecasts.')
        return result
    f=m.forecast_at(t,PAIR,source=pm)
    if not f.weather_forecast.all():notes.append('Incomplete previous-day weather')
    if w.loc[t-14*D:t-8*D].isna().mean().max()>.25:notes.append('Sparse historical weather')
    result['hourly']=records(f)
    if t.hour==8:
        p=m.plan_practice(t,source=pm)
        result['plan']=dict(action=p['action'],chosen=p['chosen'],reason=p['reason'],
                            options=records(p['options']),evidence=records(p['evidence']))
    return result
def now():return pd.Timestamp.now(tz=TZ).tz_localize(None)
def issue_at(start):
    t=start.floor('h')
    if 6<=t.hour<=12:return t
    return t.normalize()+8*H-(D if t.hour<6 else 0*D)
def test():
    m.load(ROOT)
    req=json.loads((ROOT/'request.json').read_text())
    x=score(pd.Timestamp(req['when']),m.PM,m.WX,m.DAILY,m.FORECAST.reset_index(),[])
    np.testing.assert_allclose([r['estimate'] for r in x['hourly']],pd.read_csv(ROOT/'expected.csv').estimate,atol=.006)
    assert x['plan']['chosen']=='site_118@14'
    return {'status':'passed','rows':len(x['hourly']),'choice':x['plan']['chosen']}
def handler(event,context):
    if event.get('test'):return test()
    import boto3
    start=now()
    t=issue_at(start)
    if t.month not in [10,11,12,1,2]:return {'status':'outside winter'}
    key=boto3.client('ssm').get_parameter(Name='/clear-air/openaq-key',WithDecryption=True)['Parameter']['Value']
    notes=[]
    pm,sensors=panel(t,key,notes)
    fire=ROOT.parent/'fires.csv'
    try:counts=fire.read_text() if fire.exists() else fire_feed()
    except Exception:counts=None
    w,d,fc=weather(t,notes,counts)
    result=score(t,pm,w,d,fc,notes)
    end=now()
    result.update(generated=end.isoformat(),sensors=sensors,mode='morning' if end<t+H else 'reconstruction')
    if result['mode']=='reconstruction' and result['plan']:
        result['plan']['reason']='Retrospective only. Reports may have arrived after 08:00.'
    db=boto3.client('dynamodb')
    row=dict(pk={'S':'v51'},data={'S':json.dumps(result,allow_nan=False)},stamp={'S':start.isoformat()})
    if result['mode']=='morning' and t.hour==8 and result['plan']:row['morning']={'S':row['data']['S']}
    if result['mode']=='morning' and t.hour>8:
        old=db.get_item(TableName=os.environ['TABLE'],Key={'pk':row['pk']},ConsistentRead=True).get('Item',{})
        if 'morning' in old and json.loads(old['morning']['S'])['issue'][:10]==str(t.date()):
            row['morning']=old['morning']
    if result['mode']=='reconstruction':
        prior=db.get_item(TableName=os.environ['TABLE'],Key={'pk':row['pk']},ConsistentRead=True).get('Item')
        if prior:
            stored=json.loads(prior['data']['S'])
            if stored.get('mode')=='morning' and stored['issue'][:10]==str(t.date()):
                return dict(status='kept_morning',rows=len(stored['hourly']))
    db.put_item(TableName=os.environ['TABLE'],Item=row,ConditionExpression='attribute_not_exists(pk) OR #s < :s',ExpressionAttributeNames={'#s':'stamp'},ExpressionAttributeValues={':s':row['stamp']})
    summary={k:result[k] for k in ['issue','generated','mode','recent','history','notes']}
    summary.update(rows=len(result['hourly']),matched=len(sensors))
    print(json.dumps(summary))
    return summary
