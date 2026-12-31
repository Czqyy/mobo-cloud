from datetime import datetime
import time
import torch
from pathlib import Path
from tqdm import tqdm
import logging

from clients.locust_client import LocustClient
from clients.aws_client import AWSClient
from clients.terraform_client import TfClient

def objective(
      param_values: torch.Tensor,
      param_names: list,
      tf_client: TfClient,
      aws_client: AWSClient,
      locust_client: LocustClient,
      exp_dir: Path,
      trial_id_offset: int,
      tkwargs: dict
) -> tuple[torch.Tensor, torch.Tensor]:
  """
  Runs sampling trials to compute objectives.
  Objectives computed are (p99 latency, total cost).

  Args:
    param_values: Parameters (Terraform) for each trial.
    param_names: Parameter names corresponding to `param_values`
    tf_client: Terraform client.
    aws_client: AWS client.
    locust_client: Locust client.
    exp_dir: Directory path of experiment to store trial results.
    trial_id_offset: Offset applied to trial id assigned to each trial.
    tkwargs: Tensor configurations.

  Returns:
    A pair of x and y Tensors corresponding to sampled trials.
    The x Tensor is `params_values` after rounding.
    The y Tensor contains the objective metrics obtained after running each trial.
  """
  trials_dir = exp_dir / "trials"
  trials_dir.mkdir(parents=True, exist_ok=True)

  xs = torch.tensor([], **tkwargs)
  ys = torch.tensor([], **tkwargs)

  # Round parameter values
  rounded_params = torch.round(param_values, decimals=2)

  for i in range(rounded_params.shape[0]):
    trial_id = trial_id_offset + i
    logging.info(f"Beginning trial_{trial_id:03d}.")
    trial_dir = trials_dir / f"trial_{trial_id:03d}"
    trial_dir.mkdir()

    # Apply Terraform with given parameters
    params = {
      param_names[j]: val.item()
      for j, val in enumerate(rounded_params[i,:])
    }
    logging.info(f"Running Terraform apply with params: {params}")
    tf_outputs = tf_client.apply(params)
    logging.info(f"Terraform apply complete.")

    asg_id = tf_outputs["asg_name"]
    instance = tf_outputs["instance"]
    min_size = tf_outputs["asg_min_size"] # Base number of instances for test to start and end at

    logging.info(f"Waiting for instance count to scale down to {min_size} before starting trial...")
    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
        time.sleep(60)

    start = datetime.now()
    logging.info(f"Load test started at {start.strftime("%H:%M:%S")}")
    loadtest_res = locust_client.run_load_benchmark(trial_dir, params)

    logging.info(f"Waiting for instance count to scale down to {min_size} before ending trial...")
    while aws_client.get_latest_asg_instance_count(asg_id) > min_size:
      time.sleep(60)

    end = datetime.now()
    time_taken = end - start
    logging.info(f"Load test complete at {end.strftime("%H:%M:%S")}, took {round(time_taken.total_seconds())}s.")

    cost = aws_client.compute_asg_cost(asg_id, instance, start, end)
    latency = loadtest_res["p99"]
    logging.info(f"Trial metrics: p99={latency}, cost={cost}")

    y = torch.Tensor([[latency, cost]])
    ys = torch.cat([ys, y])
    xs = torch.cat([xs, rounded_params[i:i+1, :]])

  return xs, ys

def objective_transform(y: torch.Tensor, latency_bound: tuple[float, float], eps=1e-6):
  """
  Applies respective objective transforms to `y` of shape (n, d)
  where n is the number of samples and d is the number of objectives.
  """
  low, high = latency_bound
  if high <= low:
     raise ValueError("Latency upper bound must be greater than lower bound.")

  latency = y[:, 0]
  p = (latency - low) / (high - low)
  if (torch.any((p <= 0) | (p >= 1))):
    raise ValueError(f"Latency must be strictly inside bounds ({low}, {high})")
  neg_logit_latency = -torch.logit(p, eps)
  
  cost = y[:, 1]
  if torch.any(cost <= 0):
     raise ValueError("Cost must be positive.")
  neg_log_cost = -torch.log(cost)

  return torch.stack([neg_logit_latency, neg_log_cost], dim=1)
