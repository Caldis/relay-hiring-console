import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import analytics
from app.db import db


SQL = (Path(__file__).resolve().parents[1] / "sql" / "verify.sql").read_text()


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"DB_PATH": str(Path(self.temp.name) / "test.sqlite")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DATABASE_URL", None)
        self.conn = self.enterContext(db())
        analytics.init(self.conn)

    def test_seed_idempotence_and_sql_reconciliation(self):
        opts = analytics.options(self.conn)
        self.assertGreaterEqual(opts["event_count"], 10_000)
        self.assertEqual(len(opts["channels"]), 4)
        self.assertEqual(len(opts["cities"]), 3)
        self.assertEqual(len(opts["stations"]), 6)
        first = analytics.report(self.conn)
        analytics.init(self.conn)
        self.assertEqual(opts, analytics.options(self.conn))
        self.assertEqual(first, analytics.report(self.conn))
        self.assertEqual(dict(self.conn.execute(SQL).fetchone()), first["metrics"])
        counts = [row["value"] for row in first["funnel"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        for key, count in zip(("inbound", "completed", "booked", "attended", "hired"), counts, strict=True):
            self.assertEqual(sum(c[key] for c in first["channels"]), count)
        self.assertEqual(sum(s["hired"] for s in first["stations"]), counts[-1])
        self.assertGreater(first["quality"]["sampled"], first["quality"]["violations"])
        self.assertGreater(first["metrics"]["first_p95_ms"], first["metrics"]["first_avg_ms"])

    def test_every_block_respects_filters(self):
        full = analytics.report(self.conn)
        opts = analytics.options(self.conn)
        channel, station = opts["channels"][0], opts["stations"][0]
        for args in (dict(channel=channel), dict(city=station["city"]), dict(station=station["id"]),
                     dict(start=opts["start"], end=opts["start"])):
            with self.subTest(args=args):
                filtered = analytics.report(self.conn, **args)
                for key in ("metrics", "funnel", "channels", "stations", "concurrency", "quality"):
                    self.assertNotEqual(filtered[key], full[key])
                self.assertLess(filtered["metrics"]["inbound"], full["metrics"]["inbound"])
        combined = analytics.report(self.conn, channel=channel, city=station["city"],
                                    station=station["id"], start=opts["start"], end=opts["start"])
        self.assertEqual([r["channel"] for r in combined["channels"]], [channel])
        self.assertEqual([r["id"] for r in combined["stations"]], [station["id"]])
        self.assertGreater(combined["metrics"]["inbound"], 0)
        self.assertEqual(combined["metrics"]["inbound"], combined["channels"][0]["inbound"])

    def test_sensitive_inputs_and_projection(self):
        secret = "PRIVATE_MARKER"
        for key in ("channel", "city", "station", "start", "end"):
            for value in (secret, "' OR TRUE --", "phone_token", "*", ["name"], "2026-13-01", "20261116"):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError) as error:
                        analytics.report(self.conn, **{key: value})
                    self.assertNotIn(secret, str(error.exception))
        with self.assertRaises(ValueError):
            analytics.report(self.conn, start="2026-12-01", end="2026-11-30")
        data = json.dumps(analytics.report(self.conn))
        for word in ("phone", "name", "birth_ym", "token", "candidate_id", "session_id", "user_id"):
            self.assertNotIn(word, data)

    def test_empty_interval(self):
        summary = analytics.report(self.conn, end="2020-01-01")
        self.assertTrue(all(v == 0 for v in summary["metrics"].values()))
        self.assertTrue(all(row["active"] == 0 for row in summary["concurrency"]))
        self.assertEqual(summary["quality"], {"sampled": 0, "violations": 0, "gaps": []})

    def test_half_open_sessions_and_distinct_days(self):
        samples = [
            (80001, "2026-01-09", 8 * 3600 + 3000, 9 * 3600 + 720),
            (80002, "2026-01-09", 9 * 3600, 9 * 3600 + 540),
            (80003, "2026-01-09", 9 * 3600 + 540, 9 * 3600 + 780),
            (80004, "2026-01-10", 9 * 3600, 9 * 3600 + 1800),
        ]
        for key, day, start, end in samples:
            self.conn.execute("INSERT INTO analytics_sessions VALUES (?, ?, ?, ?, ?, ?)",
                              (key, day, "员工推荐", "ST03", start, end))
            self.conn.execute("INSERT INTO analytics_events VALUES (?, 'candidate.created', NULL, NULL)", (key,))
        self.conn.execute("INSERT INTO analytics_events VALUES (80001, 'ai.replied', 5, NULL)")
        self.conn.execute("INSERT INTO analytics_events VALUES (80002, 'ai.replied', 12, NULL)")
        self.conn.execute("INSERT INTO analytics_events VALUES (80003, 'quality.gap', NULL, 'PRIVATE_MARKER')")
        out = analytics.report(self.conn, start="2026-01-09", end="2026-01-10")
        self.assertEqual([row["active"] for row in out["concurrency"][:3]], [1, 2, 0])
        self.assertEqual(out["metrics"]["ai_rate"], 0.5)
        self.assertEqual(out["metrics"]["first_avg_ms"], 8.5)
        self.assertEqual(out["metrics"]["first_p95_ms"], 12)
        self.assertNotIn("PRIVATE_MARKER", json.dumps(out))
