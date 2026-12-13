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
  def __init__(self, endpoint: str, log_path=None, results_dir=None):
    self.endpoint = endpoint
    self.results_dir = Path(results_dir) if results_dir else Path("results")
    self.results_dir.mkdir(parents=True, exist_ok=True)
    setup_logging("INFO", str(log_path) if log_path else None)

  def run_load_benchmark(self, start: datetime, run_params={}):
    """
    Runs a load test benchmark and returns statistics from the test.
    """
    date_str = start.date().strftime("%Y%m%d")
    time_str = start.time().strftime("%H%M%S")

    run_results_path = self.results_dir / date_str / time_str
    run_results_path.mkdir(parents=True, exist_ok=True)
    
    params_file = run_results_path / "params.json"
    with params_file.open("w") as f:
      json.dump(run_params, f)

    RequestSimulator.host = self.endpoint
    env = Environment(
      user_classes=[RequestSimulator],
      shape_class=StageLoadShape()
    )

    csv_writer = StatsCSVFileWriter(
      env,
      [0.25, 0.5, 0.75, 0.95, 0.99],
      str(run_results_path / "run"),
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

      report_path = run_results_path / f"report.html"
      report_path.write_text(get_html_report(env), encoding="utf-8")

      logger.kill()
      runner.quit()
      runner.greenlet.join()

    stats = env.stats.total

    return {
      "p99": stats.get_response_time_percentile(0.99),
      "failures": stats.num_failures
    }
