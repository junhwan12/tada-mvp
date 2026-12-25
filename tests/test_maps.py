import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app.main import create_app


class MapsTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.client = self.enterContext(TestClient(create_app(Path(directory) / "test.sqlite3")))
        self.environment = self.enterContext(patch.dict("os.environ", {
            "NAVER_SEARCH_CLIENT_ID": "search-test-id",
            "NAVER_SEARCH_CLIENT_SECRET": "search-test-secret",
            "NAVER_MAPS_CLIENT_ID": "maps-test-id",
            "NAVER_MAPS_CLIENT_SECRET": "maps-test-secret",
        }))
        self.urlopen = self.enterContext(patch("app.maps.urlopen"))
        self.route = {
            "origin": {"longitude": 126.9873882, "latitude": 37.5666103},
            "destination": {"longitude": 126.4401, "latitude": 37.4602},
        }

    def respond(self, payload):
        self.urlopen.return_value = BytesIO(json.dumps(payload).encode("utf-8"))

    def test_places_normalize_coordinates_and_strip_provider_markup(self):
        self.respond({"items": [
            {"title": "<b>서울</b> &amp; 역", "mapx": "1269873882", "mapy": "375666103",
             "roadAddress": "서울 중구"},
            {"title": "Missing coordinates"},
        ]})
        response = self.client.post("/api/maps/places", json={"query": "  서울역  "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), [{
            "title": "서울 & 역", "address": "서울 중구", "district": "중구",
            "point": {"longitude": 126.9873882, "latitude": 37.5666103},
        }])
        request = self.urlopen.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query), {"query": ["서울역"], "display": ["5"]})
        self.assertEqual(request.get_header("X-naver-client-secret"), "search-test-secret")

    def test_route_returns_summary_and_lookup_time(self):
        self.respond({"code": 0, "route": {"traoptimal": [{"summary": {
            "duration": 2_700_000, "distance": 62_340, "tollFare": 0,
        }, "path": [[126.9, 37.5]]}]}})
        response = self.client.post("/api/maps/route", json=self.route)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertRegex(result.pop("queried_at"), r"T.*\+00:00$")
        self.assertEqual(result, {"duration_ms": 2_700_000, "distance_m": 62_340, "toll_fare": 0})
        request = self.urlopen.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query), {
            "start": ["126.9873882,37.5666103"], "goal": ["126.4401000,37.4602000"],
            "option": ["traoptimal"],
        })
        self.assertEqual(request.get_header("X-ncp-apigw-api-key"), "maps-test-secret")

    def test_invalid_coordinates_and_identical_points_do_not_use_quota(self):
        for origin in ({"longitude": 999, "latitude": 37.5}, self.route["destination"]):
            with self.subTest(origin=origin):
                response = self.client.post("/api/maps/route", json={**self.route, "origin": origin})
                self.assertEqual(response.status_code, 422)
        self.urlopen.assert_not_called()

    def test_missing_credentials_leave_manual_records_available(self):
        self.environment["NAVER_SEARCH_CLIENT_SECRET"] = ""
        response = self.client.post("/api/maps/places", json={"query": "서울역"})
        self.assertEqual(response.status_code, 503)
        self.urlopen.assert_not_called()
        self.assertEqual(self.client.get("/api/shifts").json(), [])

    def test_provider_errors_return_app_messages_without_credentials(self):
        for status, expected in ((401, 503), (429, 503), (400, 422), (500, 502)):
            with self.subTest(status=status):
                self.urlopen.side_effect = HTTPError("https://example.test", status, "test-secret", {}, None)
                response = self.client.post("/api/maps/route", json=self.route)
                self.assertEqual(response.status_code, expected)
                self.assertNotIn("test-secret", response.text)

    def test_incomplete_route_is_not_displayed_as_zero(self):
        self.respond({"code": 0, "route": {"traoptimal": [{"summary": {"duration": 60}}]}})
        self.assertEqual(self.client.post("/api/maps/route", json=self.route).status_code, 502)
