import boto3
import json
from datetime import datetime, timedelta


class AWSClient:
  def __init__(self):
    self.cloudwatch_client = boto3.client('cloudwatch')
    self.price_client = boto3.client('pricing')

  def compute_asg_cost(self, asg_id: str, start: datetime, end: datetime):
    metrics = self.cloudwatch_client.get_metric_statistics(
      Namespace='AWS/AutoScaling',
      MetricName='GroupTotalInstances',
      Dimensions=[
        {"Name": "AutoScalingGroupName", "Value": asg_id},
      ],
      StartTime=start,
      EndTime=end,
      Period=60,
      Statistics=['Average']
    )
    datapoints = metrics['Datapoints']
    print(sorted(datapoints, key=lambda d: d['Timestamp'], reverse=True))

# TODO: Feed in from terraform output
asg_id = 'inference-fleet-20261104223436357600000002'

client = AWSClient()
client.compute_asg_cost(asg_id, datetime.now()-timedelta(days=1), datetime.now())
