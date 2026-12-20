import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'kit'/'worker'))
from run51 import *
import inputs51
print(test())
t=pd.Timestamp('2025-11-11 08:00')
pm,w,d,f=m.PM,m.WX,m.DAILY,m.FORECAST.reset_index()
assert not score(t,pm*float('nan'),w,d,f,[])['hourly']
assert issue_at(t+14*H)==t and issue_at(t-4*H)==t-D
assert issue_at(t+3*H)==t+3*H
r=lambda s:dict(value=123,period={'datetimeTo':{'utc':s}})
assert inputs51.obs([r('2025-11-11T01:00Z'),r('2025-11-11T02:00Z')],t)=={t-H:123}
assert inputs51.match([{'coordinates':{'latitude':28.65738,'longitude':77.15854},'id':5610,'sensors':[{'id':1234,'parameter':{'id':2,'units':'µg/m³'}}]}])=={'site_105':1234}
for h in [6,8,12]:
    q=score(t+(h-8)*H,pm,w,d,f,[])
    print(h,len(q['hourly']),q['notes'])
    if h==8:
        q.update(mode='reconstruction',generated='2025-11-11T22:05:00')
        if '--fixture' in sys.argv:Path('fixture.json').write_text(json.dumps(q,allow_nan=False))
        assert q['plan']['chosen']=='site_118@14'
        assert len(q['hourly'])==14
        for scenario in ['distant_stale','blackout']:
            assert m.plan_practice(t,scenario=scenario,source=pm)['action']=='review'
assert 'Incomplete previous-day weather' in score(t,pm,w,d,f.iloc[:0],[])['notes']
print('Offline checks passed')
