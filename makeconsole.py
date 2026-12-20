import base64,io,textwrap,zipfile,yaml,os
from pathlib import Path
root=Path('kit/worker')
b=io.BytesIO()
with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.rglob('*')):
        if not p.is_file() or '__pycache__' in p.parts:continue
        z.write(p,str(p.relative_to(root)))
    z.writestr('threadpoolctl.py','from contextlib import nullcontext\ndef threadpool_limits(limits): return nullcontext()\n')
payload=base64.encodebytes(b.getvalue()).decode()
loader='''import io,zipfile,base64,tempfile,sys
# Embedded V5.1 worker and validated numeric model bundle. No API keys.
encoded = b"""
'''+payload+'''"""
folder=tempfile.mkdtemp(prefix="caw51-")
with zipfile.ZipFile(io.BytesIO(base64.b64decode(encoded))) as package:
    package.extractall(folder)
sys.path.insert(0,folder)
import run51
def handler(event,context):
    return run51.handler(event,context)
'''
s=Path('kit/stack.yml').read_text().replace('  Reports:\n    Type: String','    Default: ddyn5h3pf8\n    AllowedPattern: "[a-z0-9]{10}"')
s=s.replace('Resources:\n','''Resources:
  Reports:
    Type: AWS::DynamoDB::Table
    Properties:
      BillingMode: PAY_PER_REQUEST
      AttributeDefinitions:
        - AttributeName: pk
          AttributeType: S
      KeySchema:
        - AttributeName: pk
          KeyType: HASH
''')
s=s.replace('      Code: build\n      Handler: run51.handler','''      Layers:
        - arn:aws:lambda:ap-south-1:336392948345:layer:AWSSDKPandas-Python312:33
      Code:
        ZipFile: |
'''+textwrap.indent(loader,'          ')+'''      Handler: index.handler''')
s=s.replace('Outputs:\n','Outputs:\n  ComputeFunction:\n    Value: !Ref Worker\n')
Path('v51-console.yaml').write_text(s)
print('bytes',len(s.encode()),'zip',len(b.getvalue()))
d=yaml.load(s,Loader=yaml.BaseLoader)
code=d['Resources']['Worker']['Properties']['Code']['ZipFile']
assert code==loader and len(s)<1000000
compile(d['Resources']['Reader']['Properties']['Code']['ZipFile'],'index.py','exec')
ns={}
exec(code,ns)
print(d['Parameters'],ns['handler']({'test':True},None))
