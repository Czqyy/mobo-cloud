import torch
from botorch.models import SingleTaskGP
from botorch.models.transforms import Normalize, Standardize
from botorch.acquisition.multi_objective.logei import qLogExpectedHypervolumeImprovement
from botorch.optim import optimize_acqf
from botorch.utils.multi_objective.box_decompositions.non_dominated import FastNondominatedPartitioning
from botorch.utils.multi_objective.pareto import is_non_dominated
from gpytorch.mlls import ExactMarginalLogLikelihood
from botorch.fit import fit_gpytorch_mll

from collections.abc import Callable
from tqdm import tqdm

import matplotlib.pyplot as plt

def mobo_loop(
  train_x: torch.Tensor,
  train_y: torch.Tensor,
  bounds: torch.Tensor,
  ref_point: torch.Tensor,
  objective: Callable[[torch.Tensor], torch.Tensor],
  runs=10,
  **kwargs
) -> tuple[torch.Tensor, torch.Tensor]:
  """
  Run MOBO loop, returning new x and y with additional samples
  """
  x_dim = train_x.shape[-1]
  y_dim = train_y.shape[-1]

  for _ in tqdm(range(runs)):
    model = SingleTaskGP(
      train_x,
      train_y,
      input_transform=Normalize(d=x_dim),
      outcome_transform=Standardize(m=y_dim)
    )
    mll = ExactMarginalLogLikelihood(model.likelihood, model)
    fit_gpytorch_mll(mll)

    partitioning = FastNondominatedPartitioning(ref_point=ref_point, Y=train_y)

    acq_func = qLogExpectedHypervolumeImprovement(
      model=model,
      ref_point=ref_point,
      partitioning=partitioning
    )

    candidates, _ = optimize_acqf(
      acq_function=acq_func,
      bounds=bounds,
      q=1,
      num_restarts=5,
      raw_samples=100
    )

    new_y = objective(candidates, **kwargs)
    train_x = torch.cat([train_x, candidates])
    train_y = torch.cat([train_y, new_y])

  return (train_x, train_y)

def visualise_pareto(
    train_x: torch.Tensor,
    train_y: torch.Tensor,
    ref_point: torch.Tensor,
    f1: str,
    f2: str
):
  pareto_mask = is_non_dominated(train_y)

  pareto_x = train_x[pareto_mask]
  pareto_y = train_y[pareto_mask]
  dominated_x = train_x[~pareto_mask]
  dominated_y = train_y[~pareto_mask]

  # Sort Pareto points by first objective to plot an ordered frontier
  sorted_indices = torch.argsort(pareto_y[:, 0])
  pareto_x_sorted = pareto_x[sorted_indices]
  pareto_y_sorted = pareto_y[sorted_indices]

  print("\n--- MOBO Finished ---")
  print(f"Total Evaluations: {len(train_x)}")
  print(f"Found {len(pareto_y_sorted)} Pareto-optimal points:")
  for i in range(len(pareto_y_sorted)):
    print(
      f"x = {pareto_x_sorted[i, 0].item():.4f} -->"
      f"{f1} = {pareto_y_sorted[i, 0].item():.3f}, {f2} = {pareto_y_sorted[i, 1].item():.3f}"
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
    where="post",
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

  ax.set_title("Objective Space: Constructed Pareto Frontier", fontweight="bold")
  ax.set_xlabel(f"Objective 1 {f1} [Maximise]", fontsize=11)
  ax.set_ylabel(f"Objective 2 {f2} [Maximise]", fontsize=11)
  ax.grid(True, linestyle=":", alpha=0.6)
  ax.legend()

  plt.tight_layout()
  plt.show()