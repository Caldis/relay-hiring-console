"""Read-only checks against the local demo and its independent SQL report."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


ROOT = Path(__file__).resolve().parents[1]


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get_report(db_file):
    sql = (ROOT / "sql/verify.sql").read_text().strip().rstrip(";")
    if db_file:
        with sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            return dict(conn.execute(sql).fetchone())
    statement = f"SELECT row_to_json(metrics) FROM ({sql}) metrics;"
    psql = ["docker", "compose", "exec", "-T", "db", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
            "-U", "relay", "-d", "relay"]
    out = subprocess.check_output(psql, cwd=ROOT, input=statement, text=True)
    version = subprocess.check_output(psql, cwd=ROOT, text=True,
                                      input="SELECT extversion FROM pg_extension WHERE extname='vector';")
    if not version.strip():
        raise RuntimeError("pgvector extension is missing")
    print("pgvector", version.strip())
    return json.loads(out)


def check(port, db_file):
    root = f"http://127.0.0.1:{port}"
    local = build_opener(ProxyHandler({}), LocalOnly())
    auth = {}

    def request(route, body=None, raw=False):
        headers = {"Content-Type": "application/json", **auth}
        data = json.dumps(body).encode() if body is not None else None
        with local.open(Request(root + route, data=data, headers=headers), timeout=20) as response:
            content = response.read()
            return content if raw else json.loads(content)

    expected = {"status": "ok", "database": "sqlite" if db_file else "postgres",
                "valkey": "disabled" if db_file else "ok"}
    if request("/api/v1/health") != expected:
        raise RuntimeError("Unexpected database or Valkey status")
    if b"/assets/" not in request("/", raw=True):
        raise RuntimeError("Compiled frontend not served")
    if request("/openapi.json") != json.loads((ROOT / "openapi.json").read_text()):
        raise RuntimeError("Live API differs from the published schema")

    auth["Authorization"] = "Bearer " + request("/api/v1/mock/login", {"user": "editor"})["token"]
    events = request("/api/v1/analytics/options")["event_count"]
    metrics = request("/api/v1/analytics/report")["metrics"]
    if events < 10000 or metrics != get_report(db_file):
        raise RuntimeError("Seed size or SQL reconciliation failed")
    query = urlencode({"channel": "员工推荐", "city": "星汀", "station": "ST01",
                       "start": "2026-11-16", "end": "2026-11-20"})
    filtered = request("/api/v1/analytics/report?" + query)["metrics"]
    if (filtered["inbound"], filtered["hired"]) != (36, 11):
        raise RuntimeError("Unexpected filtered metrics")
    task1 = request("/api/v1/config/task1")
    if not task1["fields"] or any(x["forbid_model"] == x["llm_visible"] for x in task1["fields"]):
        raise RuntimeError("Task 1 field contract mismatch")
    print("Health", expected, "events", events, "SQL matches HTTP", metrics)
    print("Filtered inbound/hired", filtered["inbound"], filtered["hired"], "config", task1["version"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite-db", type=Path, help="Check a native SQLite instance instead of Compose")
    parser.add_argument("--port", type=int, default=int(os.getenv("RELAY_PORT", "8000")))
    options = parser.parse_args()
    check(options.port, options.sqlite_db)
