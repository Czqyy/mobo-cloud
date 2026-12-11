import os
from locust import FastHttpUser, LoadTestShape, task, poisson
from dotenv import load_dotenv
from pathlib import Path
import random
import json

load_dotenv()

random.seed(42)

ENDPOINT = f"http://{os.getenv('BASE_IP')}"
REQUEST_TIMEOUT_S = 10.0

corpus_path = Path(__file__).parent / "corpus.jsonl"
with corpus_path.open("r", encoding="utf-8") as f:
   PAYLOADS = [json.loads(line) for line in f if line.strip()]

class RequestSimulator(FastHttpUser):
  host = ENDPOINT
  wait_time = poisson(2)

  @task
  def send_inference(self):
    payload = random.choice(PAYLOADS)
    self.client.post("/classify", json=payload, timeout=REQUEST_TIMEOUT_S)

class StageLoadShape(LoadTestShape):
  stages = [
     {"duration": 30, "users": 10, "spawn_rate": 2},
     {"duration": 120, "users": 20, "spawn_rate": 2},
     {"duration": 500, "users": 30, "spawn_rate": 2},
    #  {"duration": 720, "users": 5, "spawn_rate": 5}
  ]

  def tick(self):
    run_time = self.get_run_time()

    for stage in self.stages:
      if run_time < stage["duration"]:
        return (stage["users"], stage["spawn_rate"])

    return None