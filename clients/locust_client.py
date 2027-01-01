from pathlib import Path
import json
from urllib.request import urlopen
from urllib.error import URLError

import gevent
from locust.env import Environment
import locust.stats
from locust.stats import StatsCSVFileWriter, stats_history
from locust.web import get_html_report

from simulator.locustfile import RequestSimulator, StageLoadShape

class LocustClient:
  def __init__(self, endpoint: str, req_timeout: float):
    """
    Constructs client for Locust load tests.

    Params:
      endpoint: URL to send request to.
      req_timeout: Maximum request timeout in seconds.
    """
    RequestSimulator.host = endpoint
    RequestSimulator.network_timeout = req_timeout

    # Default latency precision is 10ms, increase to 1ms
    locust.stats.bucket_response_time = lambda t: round(t)

  def is_healthy(self):
    """
    Sends a health check request to the endpoint.

    Returns:
      True if endpoint returns status 200.
    """
    try:
      with urlopen(
        f"{RequestSimulator.host}/health",
        timeout=RequestSimulator.network_timeout
      ) as response:
        return response.status == 200
    except (URLError, TimeoutError):
      return False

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
