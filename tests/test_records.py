import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]


class RecordTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temporary) / "test.sqlite3"
        self.client = self.enterContext(TestClient(create_app(self.path)))
        self.example = json.loads((ROOT / "fixtures/example.json").read_text(encoding="utf-8"))

    def create_shift(self, payload):
        response = self.client.post("/api/shifts", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_midnight_and_app_counter_are_preserved(self):
        shift_id = self.create_shift(self.example["shift"])
        self.create_shift({"work_date": "2026-12-06"})
        response = self.client.post(f"/api/shifts/{shift_id}/trips", json=self.example["trip"])
        self.assertEqual(response.status_code, 201, response.text)
        before_midnight = self.client.get("/api/shifts?work_date=2026-12-05").json()
        after_midnight = self.client.get("/api/shifts?work_date=2026-12-06").json()
        self.assertEqual(before_midnight[0]["app_trip_count"], 12)
        self.assertEqual(before_midnight[0]["recorded_trip_count"], 1)
        self.assertEqual(after_midnight[0]["recorded_trip_count"], 0)
        with TestClient(create_app(self.path)) as restarted:
            detail = restarted.get(f"/api/shifts/{shift_id}").json()
            self.assertEqual(detail["trips"][0]["pickup_at"], "2026-12-06T01:00:00+09:00")
            self.assertEqual(restarted.get("/readyz").status_code, 200)

    def test_edit_toll_and_preserve_unrelated_values(self):
        shift_id = self.create_shift(self.example["shift"])
        trip = self.example["trip"]
        trip_id = self.client.post(f"/api/shifts/{shift_id}/trips", json=trip).json()["id"]
        path = f"/api/shifts/{shift_id}/trips/{trip_id}"
        trip["tolls"] = [{"amount": 0}]
        edited = self.client.put(path, json=trip)
        self.assertEqual(edited.status_code, 200, edited.text)
        detail = self.client.get(f"/api/shifts/{shift_id}").json()["trips"][0]
        self.assertEqual(detail["app_total"], 50900)
        self.assertEqual(detail["tip"], 0)
        self.assertIsNone(detail["extra_fee"])
        self.assertEqual(detail["tolls"], [{"road": None, "amount": 0}])
        trip["tolls"].append({"road": "예시 도로", "amount": 500})
        self.assertEqual(self.client.put(path, json=trip).status_code, 422)
        unchanged = self.client.get(f"/api/shifts/{shift_id}").json()["trips"][0]
        self.assertEqual(unchanged, detail)
        other_shift = self.create_shift(self.example["shift"])
        detail_payload = {**trip, "tolls": [{"amount": 0}]}
        self.assertEqual(self.client.put(f"/api/shifts/{other_shift}/trips/{trip_id}", json=detail_payload).status_code, 404)

    def test_daily_total_is_independent(self):
        daily = self.example["daily_total"]
        shift_id = self.create_shift(daily)
        self.create_shift({"work_date": daily["work_date"]})
        daily["personal_toll"] = 0
        response = self.client.put(f"/api/shifts/{shift_id}", json=daily)
        self.assertEqual(response.status_code, 200, response.text)
        record = self.client.get(f"/api/shifts/{shift_id}").json()
        self.assertEqual(record["app_total"], 123000)
        self.assertEqual(record["personal_toll"], 0)
        self.assertEqual(record["trips"], [])
        self.assertEqual(len(self.client.get(f"/api/shifts?work_date={daily['work_date']}").json()), 2)
        self.assertEqual(self.client.post(f"/api/shifts/{shift_id}/trips", json=self.example["trip"]).status_code, 409)

    def test_repeated_creation_returns_the_same_record(self):
        key = {"Idempotency-Key": str(uuid4())}
        first = self.client.post("/api/shifts", json=self.example["shift"], headers=key)
        retry = self.client.post("/api/shifts", json=self.example["shift"], headers=key)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json(), retry.json())
        changed = {**self.example["shift"], "notes": "수정"}
        self.assertEqual(self.client.post("/api/shifts", json=changed, headers=key).status_code, 409)

        shift_id = first.json()["id"]
        path = f"/api/shifts/{shift_id}/trips"
        first_trip = self.client.post(path, json=self.example["trip"], headers=key)
        retry_trip = self.client.post(path, json=self.example["trip"], headers=key)
        self.assertEqual(first_trip.status_code, 201, first_trip.text)
        self.assertEqual(first_trip.json(), retry_trip.json())
        self.assertEqual(len(self.client.get(f"/api/shifts/{shift_id}").json()["trips"]), 1)

    def test_sqlite_backup_can_be_restored(self):
        shift_id = self.create_shift(self.example["shift"])
        path = f"/api/shifts/{shift_id}"
        created = self.client.post(path + "/trips", json=self.example["trip"])
        self.assertEqual(created.status_code, 201, created.text)

        restored = self.path.with_name("restored.sqlite3")
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(restored)) as target:
            source.backup(target)
            self.assertEqual(target.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        with TestClient(create_app(restored)) as restored_app:
            self.assertEqual(restored_app.get(path).json(), self.client.get(path).json())

    def test_validation_and_pages(self):
        wrong_date = {**self.example["shift"], "work_date": "2026-12-06"}
        self.assertEqual(self.client.post("/api/shifts", json=wrong_date).status_code, 422)
        negative_amount = {**self.example["shift"], "personal_toll": -1}
        self.assertEqual(self.client.post("/api/shifts", json=negative_amount).status_code, 422)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        self.assertEqual(self.client.get("/api/shifts").headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
