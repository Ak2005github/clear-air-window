"""Offline tests with fabricated inputs. No keys or cloud connections required."""
import sys,os,json,types,unittest
from pathlib import Path
from datetime import datetime, timezone
from urllib.error import HTTPError
from unittest.mock import patch
from types import SimpleNamespace

class Data:
    def __init__(self):
        self.rows={}
    def put_item(self,**kw):
        self.rows[kw['Item']['pk']['S']]=kw['Item']
    def get_item(self,**kw):
        value=self.rows.get(kw['Key']['pk']['S'])
        return {'Item':value} if value else {}
class Ssm:
    mode='SecureString'
    def get_parameter(self,Name,WithDecryption):
        assert Name=='/clear-air/openaq-key' and WithDecryption
        return {'Parameter':{'Type':self.mode,'Value':'TEST_TOKEN'}}
aws={'ssm':Ssm(),'dynamodb':Data()}
sys.modules['boto3']=SimpleNamespace(client=aws.__getitem__)
os.environ['TABLE_NAME']='test'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'aws'))
import collect, show

def source(key,path):
    assert key=='TEST_TOKEN'
    i=int(path.split('/')[0])
    if '/' not in path:
        return [{'id':i,'sensors':[{'id':9,'parameter':{'id':2,'name':'pm25','units':'µg/m³'}},
                    {'id':10,'parameter':{'id':1,'name':'pm10','units':'µg/m³'}}]}]
    def row(v,t='2025-10-21T01:00:00Z',s=9):
        return {'sensorsId':s,'locationsId':i,'datetime':{'utc':t},'value':v}
    return [row(10,'2025-10-20T00:15:00Z'),row(99,s=10),row(-2),row(None),row(1000,'2099-01-01T00:00:00Z'),row(23.52)]

class Checks(unittest.TestCase):
    def setUp(self):
        aws['dynamodb']=Data()
        aws['ssm'].mode='SecureString'
    def view(self):
        return json.loads(show.handler({},None)['body'])
    @patch('collect.read',side_effect=source)
    def test_ingest(self,fake):
        self.assertEqual(self.view()['kind'],'waiting')
        out=collect.handler({},None)
        self.assertEqual(out['reports'],4)
        self.assertEqual(fake.call_count,8)
        view=self.view()
        self.assertNotIn('TEST_TOKEN',json.dumps(view))
        self.assertEqual(len(aws['dynamodb'].rows),2)
        for row in view['stations']:
            self.assertEqual(row['sensor'],9)
            self.assertEqual(row['pm25'],23.52)
        fake.side_effect=HTTPError('x',429,'limit',{},None)
        self.assertEqual(collect.handler({},None)['reports'],0)
        self.assertEqual(self.view()['stations'][0]['status'],'cached')
        self.assertEqual(self.view()['stations'][0]['pm25'],23.52)
    def test_bad_config(self):
        aws['ssm'].mode='String'
        with self.assertRaises(ValueError):collect.handler({},None)
    def test_unauthorized(self):
        with patch('collect.read',side_effect=HTTPError('x',401,'denied',{},None)):
            collect.handler({},None)
            self.assertEqual(self.view()['stations'][0]['status'],'unavailable')
            self.assertEqual(self.view()['stations'][0]['error'],'http_401')
    def test_partial(self):
        def partial(key,path):
            ans=source(key,path)
            if path=='5626':ans[0]['sensors'][0]['parameter']['units']='ppm'
            return ans
        with patch('collect.read',side_effect=partial):
            self.assertEqual(collect.handler({},None)['reports'],3)
            self.assertEqual(self.view()['stations'][1]['status'],'unavailable')
if __name__=='__main__':unittest.main()
