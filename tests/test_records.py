import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from uuid import uuid4

from fastapi.testclient import TestClient

from app.backup import create
from app.main import MIGRATIONS, create_app, database, migrate
from app.regions import seoul_district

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

    def test_trip_must_fit_the_shift_and_not_overlap(self):
        shift_id = self.create_shift(self.example["shift"])
        path = f"/api/shifts/{shift_id}/trips"

        def trip(pickup, dropoff, **changes):
            return {**self.example["trip"], "pickup_at": pickup, "dropoff_at": dropoff, **changes}

        first = self.client.post(path, json=trip("2026-12-05T21:00", "2026-12-05T22:00"))
        self.assertEqual(first.status_code, 201, first.text)
        rejected = {
            "months away": trip("2026-03-01T10:00", "2026-03-01T11:00"),
            "before start": trip("2026-12-05T19:59", "2026-12-05T20:30"),
            "after end": trip("2026-12-06T01:30", "2026-12-06T02:01"),
            "inside another": trip("2026-12-05T21:30", "2026-12-05T21:40"),
            "around another": trip("2026-12-05T20:30", "2026-12-05T22:30"),
            "pickup inside another": trip("2026-12-05T21:30", None),
            "pickup outside Seoul": trip(None, None, pickup_district="해운대구"),
        }
        for name, payload in rejected.items():
            with self.subTest(name):
                self.assertEqual(self.client.post(path, json=payload).status_code, 422)
        following = self.client.post(path, json=trip("2026-12-05T22:00", "2026-12-05T22:40"))
        self.assertEqual(following.status_code, 201, following.text)
        self.assertEqual(self.client.post(path, json=trip(None, None)).status_code, 201)

        first_path = f"{path}/{first.json()['id']}"
        self.assertEqual(self.client.put(first_path, json=trip("2026-12-05T21:10", "2026-12-05T22:00")).status_code, 200)
        self.assertEqual(self.client.put(first_path, json=trip("2026-12-05T21:10", "2026-12-05T22:10")).status_code, 422)

        moved = {"work_date": "2026-12-20"}
        self.assertEqual(self.client.put(f"/api/shifts/{shift_id}", json=moved).status_code, 422)
        self.assertEqual(self.client.get(f"/api/shifts/{shift_id}").json()["work_date"], "2026-12-05")

    def test_delete_removes_children_and_retry_keys(self):
        key = {"Idempotency-Key": str(uuid4())}
        shift_id = self.client.post("/api/shifts", json=self.example["shift"], headers=key).json()["id"]
        path = f"/api/shifts/{shift_id}/trips"
        trip_id = self.client.post(path, json=self.example["trip"], headers=key).json()["id"]
        other_shift = self.create_shift(self.example["shift"])
        self.assertEqual(self.client.delete(f"/api/shifts/{other_shift}/trips/{trip_id}").status_code, 404)
        self.assertEqual(self.client.delete(f"{path}/{trip_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"{path}/{trip_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/shifts/{shift_id}").json()["trips"], [])

        self.assertEqual(self.client.post(path, json=self.example["trip"], headers=key).status_code, 201)
        self.assertEqual(self.client.delete(f"/api/shifts/{shift_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/shifts/{shift_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/shifts/{other_shift}").status_code, 200)
        with database(self.path) as connection:
            for table in ("trips", "passenger_tolls", "create_requests"):
                self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)

    def test_version_1_database_is_migrated_with_a_copy_kept(self):
        old = self.path.with_name("old.sqlite3")
        with database(old) as connection:
            migrate(connection, old, MIGRATIONS[:1])
            connection.execute("INSERT INTO shifts (id, work_date, kind) VALUES (1, '2026-12-05', 'shift')")
            connection.execute("INSERT INTO trips (shift_id, pickup_area, dropoff_area) VALUES (1, '서울역', '공항')")
        with TestClient(create_app(old)) as client:
            trip = client.get("/api/shifts/1").json()["trips"][0]
            self.assertEqual((trip["pickup_area"], trip["pickup_district"]), ("서울역", None))
        copies = list(old.parent.glob("old.v1-*.sqlite3"))
        self.assertEqual(len(copies), 1)
        with closing(sqlite3.connect(copies[0])) as copy:
            self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(copy.execute("SELECT COUNT(*) FROM trips").fetchone()[0], 1)
        with TestClient(create_app(old)):
            self.assertEqual(len(list(old.parent.glob("old.v1-*.sqlite3"))), 1)

    def test_failed_migration_leaves_the_database_unchanged(self):
        broken = self.path.with_name("broken.sql")
        broken.write_text("ALTER TABLE trips ADD COLUMN extra TEXT;\nALTER TABLE missing ADD COLUMN x TEXT;")
        with self.assertRaises(sqlite3.Error), database(self.path) as connection:
            migrate(connection, self.path, [*MIGRATIONS, broken])
        with database(self.path) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], len(MIGRATIONS))
            self.assertNotIn("extra", [row["name"] for row in connection.execute("PRAGMA table_info(trips)")])

    def test_newer_database_is_refused(self):
        with database(self.path) as connection:
            connection.execute("PRAGMA user_version = 99")
        with self.assertRaises(RuntimeError), TestClient(create_app(self.path)):
            pass

    def test_backup_keeps_only_the_newest_copies(self):
        folder = self.path.parent / "backups"
        made = [create(self.path, folder, keep=2) for _ in range(3)]
        self.assertEqual(sorted(folder.iterdir()), made[1:])

    def test_seoul_district_is_read_from_the_address(self):
        for address, district in (
            ("서울특별시 중구 한강대로 405", "중구"), ("서울 강남구", "강남구"),
            ("대구 중구 동성로", None), ("서울", None), ("", None),
        ):
            with self.subTest(address):
                self.assertEqual(seoul_district(address), district)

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
