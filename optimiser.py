from datetime import datetime, timedelta, timezone
import time
import os

from objectives.locust_client import LocustClient
from objectives.aws_client import AWSClient
from objectives.terraform_client import TfClient

REGION = "eu-west-2"

PARAMS = {
   "target_cpu": 40
}

locust_client = LocustClient()
aws_client = AWSClient(REGION)
tf_client = TfClient()

# Apply Terraform
tf_client.apply(PARAMS)
tf_outputs = tf_client.get_outputs()
print(f"Terraform config complete.")

asg_id = tf_outputs["asg_name"]
instance = tf_outputs["instance"]
alb_dns = tf_outputs["alb_dns_name"] # TODO: Input into locust client
min_size = tf_outputs["asg_min_size"] # Base number of instances for test to start and end at
max_size = tf_outputs["asg_max_size"]


def objective():
  while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
      print("Waiting for instance count to scale down to 1 before starting trial...")
      time.sleep(60)

  start = datetime.now(tz=timezone.utc)
  print(f"Load test starting at {start}")
  loadtest_res = locust_client.run_load_benchmark()

  while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
    print("Waiting for instance count to scale down to 1 before ending trial...")
    time.sleep(60)

  end = datetime.now(tz=timezone.utc)
  print(f"Load test complete at {end}")

  cost = aws_client.compute_asg_cost(asg_id, instance, start, end)
  latency = loadtest_res['p99']

  print(f"P99 latency: {latency}")
  print(f"Total cost: {cost}")

  time_taken = end - start
  print(f"Load test took {time_taken.total_seconds()}s")

  return (latency, cost)

objective()