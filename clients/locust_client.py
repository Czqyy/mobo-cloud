from datetime import datetime
from pathlib import Path
import json

import gevent
from locust.env import Environment
from locust.stats import StatsCSVFileWriter, stats_history
from locust.log import setup_logging
from locust.web import get_html_report

from simulator.locustfile import RequestSimulator, StageLoadShape

class LocustClient:
  def __init__(self, endpoint: str, req_timeout: float, log_path=None):
    """
    Constructs client for Locust load tests.

    Params:
      endpoint: URL to send request to.
      req_timeout: Maximum request timeout in seconds.
      log_path: Path for Locust logs.
    """
    self.endpoint = endpoint
    self.req_timeout = req_timeout
    setup_logging("DEBUG", str(log_path) if log_path else None)

  def run_load_benchmark(self, results_dir: Path, run_params={}):
    """
    Runs a load test benchmark and returns statistics from the test.

    Params:
      results_dir: Path to save load test results.
      run_params: Optional parameters to save as additional params.json file to associate with specific load test.
    Returns:
      Dictionary containing "p99" and "failures" statistics.
    """
    params_file = results_dir / "params.json"
    with params_file.open("w") as f:
      json.dump(run_params, f, indent=2)

    RequestSimulator.host = self.endpoint
    RequestSimulator.network_timeout = self.req_timeout
    env = Environment(
      user_classes=[RequestSimulator],
      shape_class=StageLoadShape()
    )

    csv_writer = StatsCSVFileWriter(
      env,
      [0.25, 0.5, 0.75, 0.95, 0.99],
      str(results_dir / "run"),
      full_history=True
    )

    runner = env.create_local_runner()
    logger = gevent.spawn(stats_history, env.runner)
    csv_logger = gevent.spawn(csv_writer)

    try:
      runner.start_shape()

      # Wait for greenlet to complete and return
      runner.shape_greenlet.join()
    except KeyboardInterrupt:
      print("Stopping Locust...")
      raise
    finally:
      csv_logger.kill()
      csv_writer.close_files()

      report_path = results_dir / f"report.html"
      report_path.write_text(get_html_report(env), encoding="utf-8")

      logger.kill()
      runner.quit()
      runner.greenlet.join()

    stats = env.stats.total

    return {
      "p99": stats.get_response_time_percentile(0.99),
      "failures": stats.num_failures
    }
