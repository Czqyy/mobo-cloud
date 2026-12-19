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
LATENCY_BOUND = (0.0, 5000.0)
N_INIT = 3
RUNS = 10
trial_id = 1
x_bound = torch.tensor([[10], [90]], **tkwargs)

# Reference point of objective (latency, cost)
worst_latency = 1000.0
worst_cost = 0.5
ref_point = torch.tensor([worst_latency, worst_cost], **tkwargs)

start = datetime.now()
print(f"\n--- Starting MOBO Experiment ---\n")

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
   "parameters": PARAM_NAMES,
   "objectives": ["p99 latency", "total cost"],
   "ref_point": ref_point.tolist(),
   "latency_bound": LATENCY_BOUND,
   "initial_samples": N_INIT,
   "mobo_samples": RUNS,
   "log_path": str(log_path)
}
exp_config_path = exp_dir / "config.json"
with exp_config_path.open("w") as f:
   json.dump(exp_configs, f, indent=2)

print(f"Taking initial {N_INIT} random samples...")
train_x = x_bound[0] + (x_bound[1] - x_bound[0]) * torch.rand(N_INIT, 1, dtype=tkwargs["dtype"])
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
   x_bound=x_bound,
   ref_point=ref_point,
   objective=objective,
   y_transform=y_transform,
   run_id_offset=trial_id,
   runs=RUNS,
   param_names=PARAM_NAMES,
   tf_client=tf_client,
   aws_client=aws_client,
   locust_client=locust_client,
   exp_dir=exp_dir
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
   y_cols=["neg_latency", "neg_cost"],
   out_dir=exp_dir
)

# Plots
# saved_x, saved_y = load_samples(samples_path, x_cols, y_cols)
# visualise_pareto(
#    saved_x,
#    saved_y,
#    ref_point,
#    objective_transform,
#    "Negative P99 Latency/ms",
#    "Negative Total Cost/$"
# )
