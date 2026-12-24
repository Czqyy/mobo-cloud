import torch
from botorch.models import SingleTaskGP
from botorch.models.transforms.input import Normalize
from botorch.models.transforms.outcome import Standardize
from botorch.acquisition.multi_objective.logei import qLogExpectedHypervolumeImprovement
from botorch.optim import optimize_acqf
from botorch.utils.multi_objective.box_decompositions.non_dominated import FastNondominatedPartitioning
from botorch.utils.sampling import draw_sobol_samples
from gpytorch.mlls import ExactMarginalLogLikelihood
from botorch.fit import fit_gpytorch_mll

from collections.abc import Callable
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
from pathlib import Path
import numpy as np
import pandas as pd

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

  with logging_redirect_tqdm():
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

def draw_initial_samples(x_bound: torch.Tensor, n: int):
  return draw_sobol_samples(x_bound, n, 1).unsqueeze(1)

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