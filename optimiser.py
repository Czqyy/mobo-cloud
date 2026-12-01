from datetime import datetime, timedelta, timezone
import time
import os

from objectives.locust_client import LocustClient
from objectives.aws_client import AWSClient

REGION = "eu-west-2"

# TODO: Setup Terraform and get outputs
asg_id = "inference-fleet-20261104223436357600000002"
instance = "t3.large"

locust_client = LocustClient()
aws_client = AWSClient(REGION)


def objective():
  # TODO: Before starting trial, need to make sure instance count is 1
  start = datetime.now(tz=timezone.utc)
  loadtest_res = locust_client.run_load_benchmark()

  # # Wait for instance count to scale down to 1 to conclude trial
  while aws_client.get_latest_asg_instance_count(asg_id) > 1:
    print("Waiting for instance count to scale down to 1...")
    time.sleep(60)

  end = datetime.now(tz=timezone.utc)

  cost = aws_client.compute_asg_cost(asg_id, instance, start, end)

  print(f"P99 latency: {loadtest_res['p99']}")
  print(f"Total cost: {cost}")

  time_taken = end - start
  print(f"Total time taken: {time_taken.total_seconds()}")

objective()