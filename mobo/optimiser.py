import torch
from botorch.models import SingleTaskGP
from botorch.models.transforms.input import Normalize
from botorch.models.transforms.outcome import Standardize
from botorch.acquisition.multi_objective.logei import qLogExpectedHypervolumeImprovement
from botorch.optim import optimize_acqf
from botorch.utils.multi_objective.box_decompositions.non_dominated import FastNondominatedPartitioning
from botorch.utils.multi_objective.pareto import is_non_dominated
from botorch.utils.multi_objective.hypervolume import Hypervolume
from gpytorch.mlls import ExactMarginalLogLikelihood
from botorch.fit import fit_gpytorch_mll

from collections.abc import Callable
from tqdm import tqdm
from pathlib import Path
import numpy as np
import pandas as pd

import matplotlib.pyplot as plt

def mobo_loop(
  train_x: torch.Tensor,
  train_y: torch.Tensor,
  x_bound: torch.Tensor,
  ref_point: torch.Tensor,
  objective: Callable[[torch.Tensor], torch.Tensor],
  y_transform: Callable[[torch.Tensor], torch.Tensor],
  trial_id_offset,
  runs=10,
  **kwargs
) -> tuple[torch.Tensor, torch.Tensor]:
  """
  Run MOBO loop and return all x and y sampled.

  Args:
    train_x: Initial sampled x's.
    train_y: Initial sampled y's.
    x_bound: Domain of x.
    ref_point: y reference point for hypervolume computation
    objective: Objective function for sampling y given x
    trial_id_offset: ID offset applied to each run
    y_transform: Domain transformation function for y
    runs: Number of optimisation sampling runs

  Returns:
    A pair of sampled x and y tensors. 
  """
  x_dim = train_x.shape[-1]
  y_dim = train_y.shape[-1]
  trial_id = trial_id_offset

  ref_point_transformed = y_transform(ref_point.unsqueeze(0)).squeeze(0)

  for _ in tqdm(range(runs)):
    # Fit model on transformed y
    train_y_transformed = y_transform(train_y)

    model = SingleTaskGP(
      train_x,
      train_y_transformed,
      input_transform=Normalize(d=x_dim, bounds=x_bound),
      outcome_transform=Standardize(m=y_dim)
    )
    mll = ExactMarginalLogLikelihood(model.likelihood, model)
    fit_gpytorch_mll(mll)

    partitioning = FastNondominatedPartitioning(
      ref_point=ref_point_transformed,
      Y=train_y_transformed
    )

    acq_func = qLogExpectedHypervolumeImprovement(
      model=model,
      ref_point=ref_point_transformed,
      partitioning=partitioning
    )

    candidates, _ = optimize_acqf(
      acq_function=acq_func,
      bounds=x_bound,
      q=1,
      num_restarts=5,
      raw_samples=100
    )

    new_x, new_y = objective(
      param_values=candidates,
      trial_id_offset=trial_id,
      **kwargs
    )

    train_x = torch.cat([train_x, new_x])
    train_y = torch.cat([train_y, new_y])
    trial_id += candidates.shape[0]

  return train_x, train_y

def visualise_pareto(
    x: torch.Tensor,
    y: torch.Tensor,
    ref_point: torch.Tensor,
    y_transform: Callable[[torch.Tensor], torch.Tensor],
    ylabel1: str,
    ylabel2: str
):
  pareto_mask = is_non_dominated(y_transform(y))

  pareto_x = x[pareto_mask]
  pareto_y = y[pareto_mask]
  dominated_x = x[~pareto_mask]
  dominated_y = y[~pareto_mask]

  # Sort Pareto points by first objective to plot an ordered frontier
  sorted_indices = torch.argsort(pareto_y[:, 0])
  pareto_x_sorted = pareto_x[sorted_indices]
  pareto_y_sorted = pareto_y[sorted_indices]

  print(f"Total Evaluations: {len(x)}")
  print(f"Found {len(pareto_y_sorted)} Pareto-optimal points:")
  for i in range(len(pareto_y_sorted)):
    print(
      f"x = {pareto_x_sorted[i, 0].item():.4f} -->"
      f"{ylabel1} = {pareto_y_sorted[i, 0].item():.3f}, {ylabel2} = {pareto_y_sorted[i, 1].item():.3f}"
    )

  # Visualizing trade-off & parameter Space
  _, ax = plt.subplots(1, 1, figsize=(6, 4))

  # Objective space showing Pareto frontier
  ax.scatter(
    dominated_y[:, 0].numpy(),
    dominated_y[:, 1].numpy(),
    color="gray",
    alpha=0.6,
    label="Dominated Points",
  )
  ax.scatter(
    pareto_y_sorted[:, 0].numpy(),
    pareto_y_sorted[:, 1].numpy(),
    color="crimson",
    s=80,
    edgecolors="k",
    zorder=5,
    label="Pareto Front (Non-dominated)",
  )
  ax.plot(
    pareto_y_sorted[:, 0].numpy(),
    pareto_y_sorted[:, 1].numpy(),
    "r--",
    alpha=0.7,
    label="Empirical Front",
  )
  ax.step(
    pareto_y_sorted[:, 0].numpy(),
    pareto_y_sorted[:, 1].numpy(),
    where="pre",
    color="crimson",
    alpha=0.3,
  )
  ax.scatter(
    [ref_point[0].item()],
    [ref_point[1].item()],
    color="black",
    marker="x",
    s=60,
    label="Reference Point",
  )

  ax.set_title("Pareto Frontier over Objective Space", fontweight="bold")
  ax.set_xlabel(f"Objective 1 {ylabel1} [Maximise]", fontsize=11)
  ax.set_ylabel(f"Objective 2 {ylabel2} [Maximise]", fontsize=11)
  ax.grid(True, linestyle=":", alpha=0.6)
  ax.legend()

  # TODO: Plot input space

  plt.tight_layout()
  plt.show()

def visualise_hypervolume_growth(
  y: torch.Tensor,
  ref_point: torch.Tensor  
):
  hv = Hypervolume(ref_point)
  hv_series = np.empty(y.shape[0])

  for i in range(y.shape[0]):
    pareto_mask = is_non_dominated(y[:i+1, :])
    pareto_y = y[pareto_mask]
    hv_series[i] = hv.compute(pareto_y)
  
  _, ax = plt.subplots(1, 1, figsize=(6, 4))
  ax.plot(hv_series)
  ax.set_ylabel("Hypervolume")
  ax.set_title("Hypervolume Growth")

def save_samples(train_x: torch.Tensor, train_y: torch.Tensor, x_cols: list, y_cols: list, out_dir: Path):
  """
  Saves sampled points into samples.csv file under `out_dir` for reusability.
  Returns saved file path.
  """
  x_df = pd.DataFrame(train_x.detach().cpu().numpy(), columns=x_cols)
  y_df = pd.DataFrame(train_y.detach().cpu().numpy(), columns=y_cols)
  joint_df = pd.concat([x_df, y_df], axis=1)
  joint_df.index.name = "iteration"

  out_dir.mkdir(parents=True, exist_ok=True)
  csv_path = out_dir / "samples.csv"
  joint_df.to_csv(csv_path, index=True)

  return csv_path

def load_samples(samples_path: Path, x_cols: list, y_cols: list):
  """
  Loads saved samples from `samples_path` as pair of x and y tensors.
  """
  df = pd.read_csv(samples_path)
  train_x = torch.tensor(df[x_cols].values, dtype=torch.double)
  train_y = torch.tensor(df[y_cols].values, dtype=torch.double)

  return (train_x, train_y)