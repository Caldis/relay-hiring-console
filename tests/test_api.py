import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db import db
from app.main import app


BASE = "/api/v1"
FILTER = "?channel=员工推荐&city=星汀&station=ST01&start=2026-11-16&end=2026-11-20"


class ApiTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", DATABASE_URL="", DB_PATH=temp + "/api.db",
                                     REDIS_URL="", DEMO_LOGIN="1"))
        self.api = self.enterContext(TestClient(app, raise_server_exceptions=False))
        response = self.api.post(BASE + "/mock/login", json={"user": "editor"})
        self.assertEqual(response.status_code, 200)
        self.api.headers["Authorization"] = "Bearer " + response.json()["token"]

    def assert_error(self, response, code):
        self.assertEqual(response.status_code, code, response.text)
        self.assertEqual(set(response.json()), {"code", "message"})
        self.assertNotIn("PRIVATE_MARKER", response.text)

    def test_health_and_redis(self):
        info = self.api.get(BASE + "/health").json()
        self.assertEqual(info["status"], "ok")
        self.assertEqual(info["database"], "sqlite")
        with patch.dict("os.environ", REDIS_URL="redis://localhost"), patch("app.main.Redis.from_url") as client:
            ping = client.return_value.__enter__.return_value.ping
            ping.return_value = True
            self.assertEqual(self.api.get(BASE + "/health").json()["valkey"], "ok")
            ping.assert_called_once()
            ping.side_effect = OSError("PRIVATE_MARKER")
            self.assert_error(self.api.get(BASE + "/health"), 503)

    def test_bearer_and_errors(self):
        self.api.headers.pop("Authorization")
        for route in ("/analytics/options", "/analytics/report", "/config", "/exports", "/exports/csv"):
            self.assert_error(self.api.get(BASE + route), 401)
        self.assert_error(self.api.post(BASE + "/mock/login", json={"user": "PRIVATE_MARKER"}), 422)
        self.assert_error(self.api.get(BASE + "/PRIVATE_MARKER"), 404)
        self.assert_error(self.api.post(BASE + "/analytics/report"), 405)

    def test_aggregate_projection_sql_and_privacy(self):
        options = self.api.get(BASE + "/analytics/options").json()
        self.assertGreaterEqual(options["event_count"], 10_000)
        full = self.api.get(BASE + "/analytics/report").json()
        sql = (Path(__file__).resolve().parents[1] / "sql" / "verify.sql").read_text()
        with db() as conn:
            self.assertEqual(full["metrics"], conn.execute(sql).fetchone())
        sample = self.api.get(BASE + "/analytics/report" + FILTER).json()
        self.assertEqual(len(sample["channels"]), 1)
        self.assertEqual(len(sample["stations"]), 1)
        for block in full:
            self.assertNotEqual(full[block], sample[block])
        for result in (full, sample, options):
            text = json.dumps(result, ensure_ascii=False)
            self.assertNotRegex(text, r'(?i)name|phone|token|birth_ym|candidate_id|session_id|姓名|手机号|(?<!\d)1[3-9]\d{9}(?!\d)')
        for route in ("/analytics/options", "/analytics/report", "/exports/csv", "/exports/xlsx"):
            for params in ("?fields=name,phone", "?station=PRIVATE_MARKER", "?channel=站点海报&channel=员工推荐",
                           "?start=2026-02-30", "?end=2026-01-01&start=2026-01-02", "?city=星汀&station=ST05"):
                with self.subTest(route=route, query=params):
                    self.assert_error(self.api.get(BASE + route + params), 422)
        self.assertEqual(self.api.get(BASE + "/exports").json()["items"], [])

    def test_exports_watermark_filters_and_audit(self):
        for fmt in ("csv", "xlsx"):
            response = self.api.get(BASE + "/exports/" + fmt + FILTER)
            self.assertEqual(response.status_code, 200)
            self.assertIn("." + fmt, response.headers["content-disposition"])
            entry = self.api.get(BASE + "/exports").json()["items"][0]
            self.assertEqual(entry["actor"], "editor")
            self.assertEqual(entry["format"], fmt)
            self.assertIn(entry["id"], entry["watermark"])
            if fmt == "csv":
                payload = response.content.decode("utf-8-sig")
                self.assertEqual(next(csv.reader(io.StringIO(payload)))[0], entry["watermark"])
            else:
                with zipfile.ZipFile(io.BytesIO(response.content)) as package:
                    self.assertIsNone(package.testzip())
                    payload = package.read("xl/sharedStrings.xml").decode()
            self.assertIn(entry["watermark"], payload)
            self.assertIn("星港站", payload)
            self.assertNotIn("青丘站", payload)
            self.assertIn("员工推荐", payload)
            self.assertNotIn("招聘平台", payload)
        self.assertEqual(len(self.api.get(BASE + "/exports").json()["items"]), 2)
        self.assert_error(self.api.get(BASE + "/exports/pdf"), 422)

    def test_frame_drops_private_columns_and_reports_generic_failures(self):
        full = self.api.get(BASE + "/analytics/report").json()
        full["name"] = "PRIVATE_MARKER"
        full["channels"][0]["phone_token"] = "PRIVATE_MARKER"
        full["stations"][0]["candidate_id"] = "PRIVATE_MARKER"
        with patch("app.main.analytics.report", return_value=full):
            response = self.api.get(BASE + "/analytics/report")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("PRIVATE_MARKER", response.text)
            self.assertNotIn("PRIVATE_MARKER", self.api.get(BASE + "/exports/csv").text)
        with patch("app.main.analytics.report", side_effect=RuntimeError("PRIVATE_MARKER")):
            self.assert_error(self.api.get(BASE + "/analytics/report"), 500)

    def test_snapshot(self):
        live = self.api.get("/openapi.json").json()
        self.assertEqual(live, json.loads((Path(__file__).resolve().parents[1] / "openapi.json").read_text()))
        self.assertTrue(live["paths"][BASE + "/analytics/report"]["get"]["security"])
        self.assertNotIn("HTTPValidationError", json.dumps(live))
