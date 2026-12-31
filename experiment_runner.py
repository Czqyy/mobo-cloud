from datetime import datetime
import json
import torch
from pathlib import Path
from functools import partial
import logging
import sys
from dataclasses import dataclass
from enum import Enum

from clients.locust_client import LocustClient
from clients.aws_client import AWSClient
from clients.terraform_client import TfClient
from mobo.optimiser import mobo_loop, draw_random_samples, save_samples
from mobo.objectives import eval_objective_multiple, objective_transform

tkwargs = {"dtype": torch.double, "device": torch.device("cpu")}
torch.manual_seed(42)

class ExperimentMode(str, Enum):
  MOBO = "mobo"
  RS = "random search"

@dataclass(frozen=True)
class ExperimentConfig:
  initial_samples: int
  opt_samples: int
  x_names: list[str]
  y_names: list[str]
  x_bounds: torch.Tensor
  latency_bound: tuple[float, float]
  reference_point: torch.Tensor
  request_timeout: float

class ExperimentRunner:
  def __init__(self, config: ExperimentConfig, results_dir: Path):
    self.config = config
    self.results_dir = results_dir
    self.tf_client = TfClient()

  def run(self, mode: ExperimentMode) -> Path:
    if mode is ExperimentMode.MOBO:
      return self.run_mobo()
    elif mode is ExperimentMode.RS:
      return self.run_rs()
    raise ValueError(f"Invalid experiment mode: {mode}")
  
  def run_mobo(self) -> Path:
    start = datetime.now()
    
    exp_dir = self.results_dir / f"mobo_{start.strftime("%Y-%m-%d_%H-%M")}"
    exp_dir.mkdir(parents=True, exist_ok=True)

    log_path = exp_dir / "run.log"
    self._setup_logging(log_path)
    
    logging.info(f"Starting MOBO Experiment.")
    
    logging.info(f"Setting up experiment infrastructure...")
    tf_outputs, locust_client, aws_client = self._setup_infra()
    self._save_exp_config(exp_dir, tf_outputs)
    
    logging.info(f"Taking initial {self.config.initial_samples} random samples...")
    train_x = draw_random_samples(self.config.x_bounds, self.config.initial_samples)
    trial_id = 1
    trials_dir = exp_dir / "trials"

    train_x, train_y = eval_objective_multiple(
      x=train_x,
      x_names=self.config.x_names,
      tf_client=self.tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      trials_dir=trials_dir,
      trial_id_offset=trial_id,
      tkwargs=tkwargs
    )
    trial_id += train_x.shape[0]

    y_transform = partial(objective_transform, latency_bound=self.config.latency_bound)
    objective_f = partial(eval_objective_multiple,
      x_names=self.config.x_names,
      tf_client=self.tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      trials_dir=trials_dir,
      tkwargs=tkwargs
    )
    logging.info(f"Running MOBO loop with {self.config.opt_samples} samples...")
    train_x, train_y = mobo_loop(
      train_x=train_x,
      train_y=train_y,
      x_bound=self.config.x_bounds,
      ref_point=self.config.reference_point,
      objective=objective_f,
      y_transform=y_transform,
      trial_id_offset=trial_id,
      runs=self.config.opt_samples
    )

    end = datetime.now()
    total_seconds = int((end - start).total_seconds())
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
  
    logging.info(f"MOBO Experiment Complete. Total time taken: {hours}h{minutes}min{seconds}s")
  
    samples_path = save_samples(
      train_x=train_x,
      train_y=train_y,
      x_cols=self.config.x_names,
      y_cols=self.config.y_names,
      out_dir=exp_dir
    )
  
    return samples_path

  def run_rs(self) -> Path:
    start = datetime.now()
        
    exp_dir = self.results_dir / f"rs_{start.strftime("%Y-%m-%d_%H-%M")}"
    exp_dir.mkdir(parents=True, exist_ok=True)

    log_path = exp_dir / "run.log"
    self._setup_logging(log_path)
    
    logging.info(f"Starting Random Search Experiment.")
    
    logging.info(f"Setting up experiment infrastructure...")
    tf_outputs, locust_client, aws_client = self._setup_infra()
    self._save_exp_config(exp_dir, tf_outputs)

    n_samples = self.config.initial_samples + self.config.opt_samples
    logging.info(f"Running Random Search loop with {n_samples} samples...")
    train_x = draw_random_samples(self.config.x_bounds, n_samples)
    trials_dir = exp_dir / "trials"
    train_x, train_y = eval_objective_multiple(
      x=train_x,
      x_names=self.config.x_names,
      tf_client=self.tf_client,
      aws_client=aws_client,
      locust_client=locust_client,
      trials_dir=trials_dir,
      trial_id_offset=1,
      tkwargs=tkwargs
    )

    end = datetime.now()
    total_seconds = int((end - start).total_seconds())
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
  
    logging.info(f"Random Search Experiment Complete. Total time taken: {hours}h{minutes}min{seconds}s")
  
    samples_path = save_samples(
      train_x=train_x,
      train_y=train_y,
      x_cols=self.config.x_names,
      y_cols=self.config.y_names,
      out_dir=exp_dir
    )
  
    return samples_path

  def _setup_infra(self):
    tf_outputs = self.tf_client.apply()
    locust_client = LocustClient(
      f"http://{tf_outputs["alb_dns_name"]}",
      self.config.request_timeout
    )
    aws_client = AWSClient(tf_outputs["region"])

    return tf_outputs, locust_client, aws_client

  def _save_exp_config(self, exp_dir: Path, tf_outputs: dict):
    exp_configs = {
      "parameters": self.config.x_names,
      "objectives": self.config.y_names,
      "ref_point": self.config.reference_point.tolist(),
      "latency_bound": self.config.latency_bound,
      "initial_samples": self.config.initial_samples,
      "opt_samples": self.config.opt_samples,
      "asg_id": tf_outputs["asg_name"]
    }
    config_path = exp_dir / "config.json"
    with config_path.open("w") as f:
      json.dump(exp_configs, f, indent=2)

  def _setup_logging(self, log_path: Path):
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

if __name__ == "__main__":
  REQUEST_TIMEOUT = 5.0

  # Reference point of objective (latency, cost)
  worst_latency = 3000.0
  worst_cost = 0.5
  REF_POINT = torch.tensor([worst_latency, worst_cost], **tkwargs)

  config = ExperimentConfig(
    initial_samples=4,
    opt_samples=10,
    x_names=["target_cpu"],
    y_names=["p99_latency", "total_cost"],
    x_bounds=torch.tensor([[10.0], [90.0]], **tkwargs),
    latency_bound=(0.0, REQUEST_TIMEOUT * 1000),
    reference_point=REF_POINT,
    request_timeout=REQUEST_TIMEOUT
  )
  
  results_dir = Path(__file__).parent / "results"
  runner = ExperimentRunner(config, results_dir)
  runner.run(ExperimentMode.MOBO)