from datetime import datetime
import time
import json
import torch
from pathlib import Path
from tqdm import tqdm

from objectives.locust_client import LocustClient
from objectives.aws_client import AWSClient
from objectives.terraform_client import TfClient
from mobo.helpers import mobo_loop, visualise_pareto, save_samples, load_samples


tkwargs = {"dtype": torch.double, "device": torch.device("cpu")}
torch.manual_seed(42)

# Optimisation parameters
PARAMS = ["target_cpu"]

def objective(
      params_vec: torch.Tensor,
      tf_client: TfClient,
      aws_client: AWSClient,
      locust_client: LocustClient,
      exp_dir: Path,
      run_id_offset: int
):
  """
  Samples load test objective. Runs are based on `params_vec`.
  Each load test is assigned a run id from offset `run_id_offset`.

  Returns a pair of x and y Tensors corresponding to load tests.
  The x Tensor `params_vec` after rounding.
  The y Tensor contains the objective metrics obtained after running the load test.
  """
  trials_dir = exp_dir / "trials"
  trials_dir.mkdir(parents=True, exist_ok=True)

  xs = torch.tensor([], **tkwargs)
  ys = torch.tensor([], **tkwargs)

  # Round parameter values
  rounded_params = torch.round(params_vec, decimals=2)

  for i in range(rounded_params.shape[0]):
    run_id = run_id_offset + i
    trial_dir = trials_dir / f"trial_{run_id:03d}"
    trial_dir.mkdir()

    # Apply Terraform with given parameters
    params = {
      PARAMS[j]: val.item()
      for j, val in enumerate(rounded_params[i,:])
    }
    tqdm.write(f"Running Terraform apply with params: {params}")
    tf_outputs = tf_client.apply(params)
    tqdm.write(f"Terraform apply complete.")

    asg_id = tf_outputs["asg_name"]
    instance = tf_outputs["instance"]
    min_size = tf_outputs["asg_min_size"] # Base number of instances for test to start and end at

    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
        tqdm.write(f"Waiting for instance count to scale down to {min_size} before starting trial...")
        time.sleep(60)

    start = datetime.now()
    tqdm.write(f"Load test starting at {start.strftime("%Y-%m-%d_%H-%M")}")
    loadtest_res = locust_client.run_load_benchmark(trial_dir, params)

    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
      tqdm.write(f"Waiting for instance count to scale down to {min_size} before ending trial...")
      time.sleep(60)

    end = datetime.now()

    cost = aws_client.compute_asg_cost(asg_id, instance, start, end)
    latency = loadtest_res["p99"]
    time_taken = end - start
    tqdm.write(
       f"""Load test complete at {end}, took {time_taken.total_seconds()}s\n
           P99 latency: {latency}\n
           Total cost: {cost}
        """
    )

    y = torch.Tensor([[-latency, -cost]])
    ys = torch.cat([ys, y])
    xs = torch.cat([xs, rounded_params[i:i+1, :]])

  return xs, ys

# Experiment configurations
N_INIT = 3
RUNS = 10
trial_id = 1

# Parameter bounds
bounds = torch.tensor([[10], [90]], **tkwargs)

# Reference point of objective (latency, cost)
worst_latency = 1000.0
worst_cost = 0.5
ref_point = torch.tensor([-worst_latency, -worst_cost], **tkwargs)

start = datetime.now()
print(f"\n--- Starting MOBO Experiment ---")

# Clients setup
tf_client = TfClient()
tf_client.apply()
tf_outputs = tf_client.get_outputs()

alb_dns = tf_outputs["alb_dns_name"]
region = tf_outputs["region"]

exp_dir = Path(__file__).parent / "results" / f"exp_{start.strftime("%Y-%m-%d_%H-%M")}"
exp_dir.mkdir(parents=True)

log_path = exp_dir / "locust.log"
locust_client = LocustClient(f"http://{alb_dns}", log_path)
aws_client = AWSClient(region)

exp_configs = {
   "params": PARAMS,
   "objectives": ["p99 latency", "total cost"],
   "ref_point": ref_point.tolist(),
   "initial_samples": N_INIT,
   "mobo_samples": RUNS,
   "endpoint": alb_dns,
   "log_path": str(log_path)
}
exp_config_path = exp_dir / "config.json"
with exp_config_path.open() as f:
   json.dump(exp_configs, f)

print(f"Taking initial {N_INIT} random samples...")
train_x = bounds[0] + (bounds[1] - bounds[0]) * torch.rand(N_INIT, 1, dtype=tkwargs["dtype"])
train_x, train_y = objective(
   train_x,
   tf_client,
   aws_client,
   locust_client,
   exp_dir,
   trial_id
)
trial_id += N_INIT

train_x, train_y = mobo_loop(
   train_x,
   train_y,
   bounds,
   ref_point,
   objective,
   trial_id,
   RUNS,
   tf_client=tf_client,
   aws_client=aws_client,
   locust_client=locust_client,
   exp_dir=exp_dir,
)

end = datetime.now()
total_seconds = int((end - start).total_seconds())
hours, rem = divmod(total_seconds, 3600)
minutes, seconds = divmod(rem, 60)

print(
   f"""
   \n--- MOBO Experiment Complete ---\n
   Total time taken: {hours}h{minutes}min{seconds}s 
   """
)

# Save results
x_cols = PARAMS
y_cols = ["neg_latency", "neg_cost"]
samples_path = save_samples(train_x, train_y, x_cols, y_cols, exp_dir)

# Plots
saved_x, saved_y = load_samples(samples_path, x_cols, y_cols)
visualise_pareto(
   saved_x,
   saved_y,
   ref_point,
   "Negative P99 Latency/ms",
   "Negative Total Cost/$"
)
