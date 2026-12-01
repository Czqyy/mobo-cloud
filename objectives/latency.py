import gevent
from locust.env import Environment
from locust.stats import stats_printer
from locust.log import setup_logging

from simulator.locustfile import RequestSimulator, StageLoadShape


class LocustClient:
  def __init__(self):
    self.env = Environment(
      user_classes=[RequestSimulator],
      shape_class=StageLoadShape()
    )

    setup_logging("INFO", None)

  def get_latency(self):
    runner = self.env.create_local_runner()
    logger = gevent.spawn(stats_printer(self.env.stats))

    try:
      runner.start_shape()

      # Wait for coroutine to complete and return
      runner.greenlet.join()
    except KeyboardInterrupt:
      print("Stopping Locust...")
      runner.quit()
      runner.greenlet.join()
    finally:
      logger.kill()

    stats = self.env.stats.total
    print(stats)


client = LocustClient()
client.get_latency()