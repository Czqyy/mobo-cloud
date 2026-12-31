from datetime import datetime
import json
import torch
from pathlib import Path
from functools import partial
import logging
import sys

from clients.locust_client import LocustClient
from clients.aws_client import AWSClient
from clients.terraform_client import TfClient
from mobo.optimiser import mobo_loop, draw_random_samples, save_samples
from mobo.objectives import objective, objective_transform

tkwargs = {"dtype": torch.double, "device": torch.device("cpu")}
torch.manual_seed(42)

# Experiment configurations
N_INIT = 4
RUNS = 10

X_NAMES = ["target_cpu"]
X_BOUND = torch.tensor([[10.0], [90.0]], **tkwargs)
Y_NAMES = ["p99_latency", "total_cost"]
REQUEST_TIMEOUT = 5.0
LATENCY_BOUND = (0.0, REQUEST_TIMEOUT * 1000)

# Reference point of objective (latency, cost)
worst_latency = 3000.0
worst_cost = 0.5
REF_POINT = torch.tensor([worst_latency, worst_cost], **tkwargs)

def setup_logging(log_path: Path):
  """
  Helper to log to both stdout and log file.
  """
  logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s/%(name)s: %(message)s",
    handlers=[
      logging.FileHandler(log_path),
      logging.StreamHandler(sys.stderr)
    ]
  )

def experiment_client_setup():
  tf_client = TfClient()
  tf_client.apply()
  tf_outputs = tf_client.get_outputs()

  alb_dns = tf_outputs["alb_dns_name"]
  region = tf_outputs["region"]

  locust_client = LocustClient(f"http://{alb_dns}", REQUEST_TIMEOUT)
  aws_client = AWSClient(region)

  return tf_client, locust_client, aws_client

def run_mobo_experiment():
  start = datetime.now()
  
  exp_dir = Path(__file__).parent / "results" / f"mobo_{start.strftime("%Y-%m-%d_%H-%M")}"
  exp_dir.mkdir(parents=True)

  run_log_path = exp_dir / "run.log"
  setup_logging(run_log_path)
  logging.info(f"Starting MOBO Experiment.")

  logging.info(f"Setting up experiment clients...")
  tf_client, locust_client, aws_client = experiment_client_setup()
  tf_outputs = tf_client.get_outputs()

  exp_configs = {
    "parameters": X_NAMES,
    "objectives": Y_NAMES,
    "ref_point": REF_POINT.tolist(),
    "latency_bound": LATENCY_BOUND,
    "initial_samples": N_INIT,
    "mobo_samples": RUNS,
    "asg_id": tf_outputs["asg_name"]
  }
  exp_config_path = exp_dir / "config.json"
  with exp_config_path.open("w") as f:
    json.dump(exp_configs, f, indent=2)

  logging.info(f"Taking initial {N_INIT} random samples...")
  train_x = draw_random_samples(X_BOUND, N_INIT)
  trial_id = 1
  train_x, train_y = objective(
    param_values=train_x,
    param_names=X_NAMES,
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
    param_names=X_NAMES,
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

  logging.info(f"MOBO Experiment Complete. Total time taken: {hours}h{minutes}min{seconds}s")

  # Save results
  samples_path = save_samples(
    train_x=train_x,
    train_y=train_y,
    x_cols=X_NAMES,
    y_cols=Y_NAMES,
    out_dir=exp_dir
  )

  return samples_path

def run_rs_experiment():
  start = datetime.now()
  
  exp_dir = Path(__file__).parent / "results" / f"rs_{start.strftime("%Y-%m-%d_%H-%M")}"
  exp_dir.mkdir(parents=True)

  run_log_path = exp_dir / "run.log"
  setup_logging(run_log_path)
  logging.info(f"Starting Random Search Experiment.")

  logging.info(f"Setting up experiment clients...")
  tf_client, locust_client, aws_client = experiment_client_setup()

  tf_outputs = tf_client.get_outputs()
  n = N_INIT + RUNS
  exp_configs = {
    "parameters": X_NAMES,
    "objectives": Y_NAMES,
    "rs_samples": n,
    "asg_id": tf_outputs["asg_name"]
  }
  exp_config_path = exp_dir / "config.json"
  with exp_config_path.open("w") as f:
    json.dump(exp_configs, f, indent=2)

  logging.info(f"Taking {n} random samples...")
  train_x = draw_random_samples(X_BOUND, n)
  trial_id = 1
  train_x, train_y = objective(
    param_values=train_x,
    param_names=X_NAMES,
    tf_client=tf_client,
    aws_client=aws_client,
    locust_client=locust_client,
    exp_dir=exp_dir,
    trial_id_offset=trial_id,
    tkwargs=tkwargs
  )

  end = datetime.now()
  total_seconds = int((end - start).total_seconds())
  hours, rem = divmod(total_seconds, 3600)
  minutes, seconds = divmod(rem, 60)

  logging.info(f"Random Search Experiment Complete. Total time taken: {hours}h{minutes}min{seconds}s")

  # Save results
  samples_path = save_samples(
    train_x=train_x,
    train_y=train_y,
    x_cols=X_NAMES,
    y_cols=Y_NAMES,
    out_dir=exp_dir
  )

  return samples_path

if __name__ == "__main__":
  # run_mobo_experiment()
  run_rs_experiment()