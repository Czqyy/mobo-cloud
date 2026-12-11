from datetime import datetime
import time
import os
import torch
from pathlib import Path

from objectives.locust_client import LocustClient
from objectives.aws_client import AWSClient
from objectives.terraform_client import TfClient
from mobo.helpers import mobo_loop, visualise_pareto


tkwargs = {"dtype": torch.double, "device": torch.device("cpu")}
torch.manual_seed(42)

# Optimisation parameters
PARAMS = ["target_cpu"]

def objective(
      params_vec: torch.Tensor,
      tf_client: TfClient,
      aws_client: AWSClient,
      locust_client: LocustClient
):
  outputs = torch.tensor([], **tkwargs)

  for i in range(params_vec.shape[0]):
    # Apply Terraform with given parameters
    params = {
      PARAMS[j]: round(val.item(), 2)
      for j, val in enumerate(params_vec[i,:])
    }

    tf_outputs = tf_client.apply(params)
    asg_id = tf_outputs["asg_name"]
    instance = tf_outputs["instance"]
    min_size = tf_outputs["asg_min_size"] # Base number of instances for test to start and end at

    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
        print(f"Waiting for instance count to scale down to {min_size} before starting trial...")
        time.sleep(60)

    start = datetime.now()
    print(f"Load test starting at {start}")
    run_id = start.strftime("%Y%m%d_%H%M%S")
    loadtest_res = locust_client.run_load_benchmark(run_id)

    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
      print(f"Waiting for instance count to scale down to {min_size} before ending trial...")
      time.sleep(60)

    end = datetime.now()
    cost = aws_client.compute_asg_cost(asg_id, instance, start, end)
    latency = loadtest_res['p99']
    time_taken = end - start
    print(
       f"""Load test complete at {end}, took {time_taken.total_seconds()}s\n
           P99 latency: {latency}\n
           Total cost: {cost}
        """
    )

    output = torch.Tensor([[-latency, -cost]])
    outputs = torch.cat([outputs, output])

  return outputs

start = datetime.now()
print(f"\n--- Starting MOBO ---")

# Clients setup
tf_client = TfClient()
tf_client.apply()
tf_outputs = tf_client.get_outputs()

alb_dns = tf_outputs["alb_dns_name"]
region = tf_outputs["region"]

results_dir = Path(__file__).parent / "results"
log_path = results_dir / "locust.log"
locust_client = LocustClient(f"http://{alb_dns}", log_path, results_dir)
aws_client = AWSClient(region)

# Parameter bounds
bounds = torch.tensor([[10], [90]], **tkwargs)

# Reference point of objective (latency, cost)
worst_latency = 3000.0
worst_cost = 1.0
ref_point = torch.tensor([-worst_latency, -worst_cost], **tkwargs)

n_init = 3
print(f"Taking initial {n_init} random samples...")
train_x = bounds[0] + (bounds[1] - bounds[0]) * torch.rand(n_init, 1, dtype=tkwargs["dtype"])
train_y = objective(
   train_x,
   tf_client=tf_client,
   aws_client=aws_client,
   locust_client=locust_client
)

RUNS = 10
train_x, train_y = mobo_loop(
   train_x,
   train_y,
   bounds,
   ref_point,
   objective,
   RUNS,
   tf_client=tf_client,
   aws_client=aws_client,
   locust_client=locust_client
)

end = datetime.now()
total_seconds = int((end - start).total_seconds())
hours, rem = divmod(total_seconds, 3600)
minutes, seconds = divmod(rem, 60)

print(
   f"""
   \n--- MOBO Complete ---\n
   Total time taken: {hours}h{minutes}min{seconds}s 
   """)

visualise_pareto(
   train_x,
   train_y,
   ref_point,
   "Negative P99 Latency",
   "Negative Total Cost"
)
