import boto3
import json
from datetime import datetime, timedelta


class AWSClient:
  def __init__(self, region: str):
    self.region = region
    self.cloudwatch_client = boto3.client("cloudwatch", region)
    self.price_client = boto3.client("pricing", "us-east-1")
  
  def compute_asg_cost(self, asg_id: str, instance: str, start: datetime, end: datetime):
    """
    Compute total ASG running costs within time interval `start` and `end` (UTC)
    based on instance type.
    """
    total_uptime = self.get_ec2_total_uptime(asg_id, start, end)
    hourly_rate = self.get_ec2_hourly_rate(instance)

    return hourly_rate * (total_uptime / 3600)

  def get_ec2_total_uptime(self, asg_id: str, start: datetime, end: datetime, timeframe=60):
    """
    Returns total uptime in terms of `timeframe` (in seconds) of all ec2 instances in time interval.
    """
    metrics = self.cloudwatch_client.get_metric_statistics(
      Namespace="AWS/AutoScaling",
      MetricName="GroupTotalInstances",
      Dimensions=[
        {"Name": "AutoScalingGroupName", "Value": asg_id},
      ],
      StartTime=start,
      EndTime=end,
      Period=timeframe,
      Statistics=["Average"]
    )

    datapoints = metrics.get("Datapoints")
    if not datapoints: return 0

    datapoints.sort(key=lambda d: d["Timestamp"])
    print(json.dumps(datapoints, default=str, indent=2))

    total_time = 0
    t = datapoints[0]['Timestamp'] # Start from the first aligned timestamp
    delta_t = timedelta(seconds=timeframe)

    for i in range(len(datapoints)):
      datapoint = datapoints[i]
      if datapoint["Timestamp"] != t:
        # Datapoint is skipped so forward fill using previous datapoint
        total_time += datapoints[i-1].get("Average", 0) * timeframe
      else:
        total_time += datapoints[i].get("Average", 0) * timeframe
      
      t += delta_t

    print(total_time)
    return total_time

  def get_ec2_hourly_rate(self, instance: str):
    """
    Returns hourly rate of given EC2 instance.
    """
    product = self.price_client.get_products(
      ServiceCode="AmazonEC2",
      Filters=[
        {"Type": "TERM_MATCH", "Field": "instanceType", "Value": instance},
        {"Type": "TERM_MATCH", "Field": "regionCode", "Value": self.region}
      ]
    )

    for product_str in product["PriceList"]:
      product = json.loads(product_str)
      print(product)


# TODO: Feed in from terraform output
asg_id = "inference-fleet-20261104223436357600000002"
instance = "t3.large"
region = "eu-west-2"

client = AWSClient(region)

start = datetime(year=2026, month=12, day=1, hour=8, minute=50)
end = datetime(year=2026, month=12, day=1, hour=8, minute=54)
# client.get_ec2_total_uptime(asg_id, start, end)
# client.get_ec2_hourly_rate(instance)