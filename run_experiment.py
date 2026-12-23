from datetime import datetime
import json
import torch
from pathlib import Path
from functools import partial

from clients.locust_client import LocustClient
from clients.aws_client import AWSClient
from clients.terraform_client import TfClient
from mobo.optimiser import mobo_loop, visualise_pareto, save_samples, load_samples
from mobo.objectives import objective, objective_transform

tkwargs = {"dtype": torch.double, "device": torch.device("cpu")}
torch.manual_seed(42)

# Experiment configurations
PARAM_NAMES = ["target_cpu"]
REQUEST_TIMEOUT = 5.0
LATENCY_BOUND = (0.0, REQUEST_TIMEOUT * 1000)
N_INIT = 3
RUNS = 10
X_BOUND = torch.tensor([[10], [90]], **tkwargs)

# Reference point of objective (latency, cost)
worst_latency = 1000.0
worst_cost = 0.5
REF_POINT = torch.tensor([worst_latency, worst_cost], **tkwargs)

def run_experiment():
   start = datetime.now()
   print(f"\n--- Starting MOBO Experiment ---\n")

   exp_dir = Path(__file__).parent / "results" / f"exp_{start.strftime("%Y-%m-%d_%H-%M")}"
   exp_dir.mkdir(parents=True)

   # Clients setup
   tf_client = TfClient()
   tf_client.apply()
   tf_outputs = tf_client.get_outputs()

   alb_dns = tf_outputs["alb_dns_name"]
   region = tf_outputs["region"]

   log_path = exp_dir / "locust.log"
   locust_client = LocustClient(f"http://{alb_dns}", REQUEST_TIMEOUT, log_path)
   aws_client = AWSClient(region)

   exp_configs = {
      "parameters": PARAM_NAMES,
      "objectives": ["p99 latency", "total cost"],
      "ref_point": REF_POINT.tolist(),
      "latency_bound": LATENCY_BOUND,
      "initial_samples": N_INIT,
      "mobo_samples": RUNS,
      "log_path": str(log_path)
   }
   exp_config_path = exp_dir / "config.json"
   with exp_config_path.open("w") as f:
      json.dump(exp_configs, f, indent=2)

   print(f"Taking initial {N_INIT} random samples...")
   train_x = X_BOUND[0] + (X_BOUND[1] - X_BOUND[0]) * torch.rand(N_INIT, 1, dtype=tkwargs["dtype"])
   trial_id = 1
   train_x, train_y = objective(
      param_values=train_x,
      param_names=PARAM_NAMES,
      tf_client=tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      exp_dir=exp_dir,
      trial_id_offset=trial_id,
      tkwargs=tkwargs
   )
   trial_id += N_INIT

   y_transform = partial(objective_transform, latency_bound=LATENCY_BOUND)
   train_x, train_y = mobo_loop(
      train_x=train_x,
      train_y=train_y,
      x_bound=X_BOUND,
      ref_point=REF_POINT,
      objective=objective,
      y_transform=y_transform,
      trial_id_offset=trial_id,
      runs=RUNS,
      param_names=PARAM_NAMES,
      tf_client=tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      exp_dir=exp_dir,
      tkwargs=tkwargs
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
   samples_path = save_samples(
      train_x=train_x,
      train_y=train_y,
      x_cols=PARAM_NAMES,
      y_cols=["p99_latency", "total_cost"],
      out_dir=exp_dir
   )

   return samples_path

def show_plot(samples_path: Path):
   saved_x, saved_y = load_samples(
      samples_path=samples_path,
      x_cols=PARAM_NAMES,
      y_cols=["p99_latency", "total_cost"]
   )

   visualise_pareto(
      x=saved_x,
      y=saved_y,
      ref_point=REF_POINT,
      y_transform=objective_transform,
      ylabel1="p99 Latency/ms",
      ylabel2="Total Cost/$"
   )

if __name__ == "__main__":
   samples_path = run_experiment()
   print(samples_path)