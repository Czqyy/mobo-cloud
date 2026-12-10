import subprocess
import json

class TfClient:
  def __init__(self, tf_dir="terraform"):
    self.tf_dir = tf_dir

  def apply(self, params={}):
    """
    Runs Terraform apply with provided parameters and returns outputs.
    `params` must contain key-value pair for terraform variables and values.
    """
    cmd = ["terraform", "apply", "-auto-approve"]

    for var, value in params.items():
      cmd.append(f"-var={var}={value}")

    print(f"Running Terraform apply with params: {params}")
    result = subprocess.run(
      cmd,
      cwd=self.tf_dir,
      capture_output=True,
      text=True
    )

    if result.returncode != 0:
      raise RuntimeError(f"Terraform apply failed: {result.stderr}")

    print(f"Terraform apply complete.")
    return self.get_outputs()

  def get_outputs(self):
    """
    Returns Terraform outputs
    """
    result = subprocess.run(
      ["terraform", "output", "-json"],
      cwd=self.tf_dir,
      capture_output=True,
      text=True
    )

    if result.returncode != 0:
      raise RuntimeError(f"Terraform output failed: {result.stderr}")

    outputs = json.loads(result.stdout)

    return {
      k: v["value"] for k, v in outputs.items()
    }
  