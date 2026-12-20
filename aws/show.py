"""Return just the latest cached data. No access to upstream credentials."""
import boto3,json,os
def handler(event,context):
    row=boto3.client('dynamodb').get_item(TableName=os.environ['TABLE_NAME'],
           Key={'pk':{'S':'latest'}},ConsistentRead=True).get('Item')
    headers={'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store'}
    if not row:
        return {'statusCode':200,'headers':headers,'body':json.dumps({'kind':'waiting','stations':[]})}
    return {'statusCode':200,'headers':headers,'body':row['data']['S']}
