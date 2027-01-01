from __future__ import annotations

from datetime import datetime
import time
import torch
from pathlib import Path
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
  from clients.locust_client import LocustClient
  from clients.aws_client import AWSClient
  from clients.terraform_client import TfClient

def eval_objective(
      x: torch.Tensor,
      x_names: list,
      tf_client: TfClient,
      aws_client: AWSClient,
      locust_client: LocustClient,
      trials_dir: Path,
      trial_id: int,
      tkwargs: dict
) -> tuple[torch.Tensor, torch.Tensor]:
  """
  Runs a single sampling trial to compute objectives.
  Objectives computed are (p99 latency, total cost).

  Args:
    x: Terraform parameters for single trial, must be of dimension (xdim,).
    x_names: Parameter names corresponding to `x`.
    tf_client: Terraform client.
    aws_client: AWS client.
    locust_client: Locust client.
    trials_dir: Directory path to store trial results.
    trial_id: ID assigned to trial.
    tkwargs: Tensor configurations.

  Returns:
    A pair of x and y Tensors for a sampled trial.
    The x Tensor is `x` after rounding with shape (xdim,)
    The y Tensor contains the objective metrics with shape (ydim,)
  """
  if (x.ndim != 1): 
    raise ValueError("Argument x must have shape (d,) for single trial run.")

  logging.info(f"Beginning trial_{trial_id:03d}.")
  
  trial_dir = trials_dir / f"trial_{trial_id:03d}"
  trial_dir.mkdir(parents=True)

  # Round and Terraform apply with given parameters
  rounded_x = torch.round(x, decimals=2)
  params = {
    x_names[j]: val.item()
    for j, val in enumerate(rounded_x)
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

  logging.info(f"Conducing health checks on endpoint before starting trial...")
  while not locust_client.is_healthy():
    time.sleep(30)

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

  y = torch.tensor([latency, cost], **tkwargs)
  return rounded_x, y

def eval_objective_multiple(
    x: torch.Tensor,
    x_names: list,
    tf_client: TfClient,
    aws_client: AWSClient,
    locust_client: LocustClient,
    trials_dir: Path,
    trial_id_offset: int,
    tkwargs: dict
) -> tuple[torch.Tensor, torch.Tensor]:
  """
  Runs multiple sampling trials to compute objectives for each trial.

  Args:
    x: Terraform parameters for single trial, must be of dimension (n, xdim).
    x_names: Parameter names corresponding to `x`.
    tf_client: Terraform client.
    aws_client: AWS client.
    locust_client: Locust client.
    trials_dir: Directory path to store trial results.
    trial_id: ID assigned to trial.
    tkwargs: Tensor configurations.

  Returns:
    A pair of x and y Tensors for a sampled trial.
    The x Tensor is `x` after rounding with shape (n, xdim)
    The y Tensor contains the objective metrics with shape (n, ydim)
  """
  if (x.ndim != 2): 
     raise ValueError("Argument x must have shape (n, d) for multiple trial run.")

  xs = []
  ys = []
  for i in range(x.shape[0]):
    new_x, new_y = eval_objective(
      x=x[i, :],
      x_names=x_names,
      tf_client=tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      trials_dir=trials_dir,
      trial_id=trial_id_offset + i,
      tkwargs=tkwargs
    )

    xs.append(new_x)
    ys.append(new_y)

  if not xs:
    raise ValueError("x must contain at least one trial.")
  
  return torch.stack(xs), torch.stack(ys)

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
