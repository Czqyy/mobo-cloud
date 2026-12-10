import gevent
from locust.env import Environment
from locust.stats import stats_printer
from locust.log import setup_logging

from simulator.locustfile import RequestSimulator, StageLoadShape


class LocustClient:
  def __init__(self, endpoint: str, log_path=None):
    self.endpoint = endpoint
    if log_path: setup_logging("INFO", log_path)

  def run_load_benchmark(self):
    """
    Runs a load test benchmark and returns statistics from the test.
    """
    RequestSimulator.host = self.endpoint
    env = Environment(
      user_classes=[RequestSimulator],
      shape_class=StageLoadShape()
    )

    runner = env.create_local_runner()
    logger = gevent.spawn(stats_printer(env.stats))

    try:
      runner.start_shape()

      # Wait for greenlet to complete and return
      runner.shape_greenlet.join()
    except KeyboardInterrupt:
      print("Stopping Locust...")
      raise
    finally:
      logger.kill()

      runner.quit()
      runner.greenlet.join()

    stats = env.stats.total

    return {
      "p99": stats.get_response_time_percentile(0.99),
      "failures": stats.num_failures
    }
