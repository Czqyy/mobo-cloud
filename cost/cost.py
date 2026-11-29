import boto3
import json
from datetime import datetime, timedelta


asg_client = boto3.client('autoscaling')
instance_client = boto3.client('ec2')
price_client = boto3.client('pricing') 

# TODO Handle NextToken
asg_activities = asg_client.describe_scaling_activities(
  AutoScalingGroupName='inference-fleet-20261104223436357600000002'
)

for activity in asg_activities['Activities'][::-1]:
  print(json.dumps(activity, indent=2, default=str))
