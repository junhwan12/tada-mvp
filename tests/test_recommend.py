import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.recommend import MIN_SAMPLES, Candidate, compare


def option(area, move, wait, samples=MIN_SAMPLES, toll=0, km=0):
    return Candidate(kind="move", area=area, move_minutes=move, distance_km=km, toll=toll,
                     wait_minutes=wait, samples=samples)


class RecommendTests(unittest.TestCase):
    def test_total_time_toll_and_distance_decide_the_order(self):
        result = compare([option("stay", 0, 30), option("near", 10, 5), option("toll", 5, 5, toll=5000)])
        self.assertEqual(result["basis"], "history")
        self.assertEqual([c["area"] for c in result["candidates"]], ["near", "toll", "stay"])
        self.assertEqual(result["candidates"][0]["cost"], 5000)  # 15 minutes at 20,000 won per hour
        self.assertEqual(compare([option("far", 0, 0, km=10)])["candidates"][0]["cost"], 1500)

    def test_one_thin_history_switches_every_candidate_to_moving_cost(self):
        for wait, samples in ((1, MIN_SAMPLES - 1), (None, 0)):
            with self.subTest(samples=samples):
                result = compare([option("known", 5, 60), option("thin", 10, wait, samples)])
                self.assertEqual(result["basis"], "moving_cost")
                self.assertEqual([c["minutes"] for c in result["candidates"]], [5, 10])

    def test_demo_is_marked_as_sample_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder, TestClient(create_app(Path(folder) / "t.sqlite3")) as client:
            self.assertEqual(client.get("/demo").status_code, 200)
            data = client.get("/api/demo/recommendations").json()
            self.assertTrue(data["sample"])
            self.assertEqual([s["basis"] for s in data["scenarios"]], ["history", "history", "moving_cost"])
            self.assertEqual(client.get("/api/shifts").json(), [])
