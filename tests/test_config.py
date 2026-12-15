import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.auth import issue
from app.db import db


class ConfigTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"DATABASE_URL": "", "DB_PATH": temp.name + "/config.db"})
        env.start()
        self.addCleanup(env.stop)
        application = FastAPI()
        application.include_router(config.router)

        self.api = TestClient(application, headers=self.headers("editor"))
        self.addCleanup(self.api.close)
        with db() as conn:
            self.assertEqual(config.approved_quotas(conn), {})
            config.init(conn)
            config.init(conn)
        self.base = self.api.get("/config").json()
        self.assertEqual(self.base["version"], 1)

    @staticmethod
    def headers(who):
        return {"Authorization": f"Bearer {issue(who)}"}

    def draft(self, quota=300):
        c = self.base["config"]
        c["stations"][0]["open_quota"] = quota
        c["fields"][2]["llm_visible"] = False
        r = self.api.post("/config/drafts", json={"config": c, "base_version": 1})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def step(self, version, op, who="editor", body=None):
        return self.api.post(f"/config/versions/{version}/{op}", json=body, headers=self.headers(who))

    def apply(self, v):
        self.assertEqual(self.step(v, "review", "reviewer").status_code, 200)
        self.assertEqual(self.step(v, "publish").status_code, 200)

    def test_two_people_diff_publish_and_rollback(self):
        v = self.draft()
        self.assertEqual(self.step(v, "review").status_code, 403)
        self.assertEqual(self.step(v, "publish", "reviewer").status_code, 409)
        self.assertEqual(self.api.get("/config/outbox").json(), [])
        self.assertEqual(self.api.get("/config").json()["version"], 1)
        diff = self.api.get(f"/config/diff?before=1&after={v}").json()
        self.assertIn("stations.ST01.open_quota", [d["path"] for d in diff])
        self.apply(v)
        with db() as conn:
            self.assertEqual(config.approved_quotas(conn)["ST01"], 300)
        self.assertEqual(self.step(v, "publish").status_code, 409)
        undo = self.step(1, "rollback", body={"base_version": v}).json()["id"]
        self.assertEqual(self.step(undo, "publish").status_code, 409)
        self.assertEqual(self.step(undo, "review").status_code, 403)
        self.apply(undo)
        self.assertEqual(self.api.get("/config").json()["config"]["stations"][0]["open_quota"], 230)
        self.assertEqual(len(self.api.get("/config/versions").json()), 3)
        self.assertEqual(len(self.api.get("/config/outbox").json()), 2)

    def test_contract_and_signature(self):
        v = self.draft()
        self.apply(v)
        task = self.api.get("/config/task1").json()
        self.assertNotIn("accounts", task)
        self.assertEqual(task["version"], v)
        self.assertFalse(task["fields"][2]["llm_visible"])
        for field in task["fields"]:
            self.assertEqual(field["forbid_model"], not field["llm_visible"])
        event = self.api.get("/config/outbox").json()[0]
        self.assertEqual(event["version"], v)
        self.assertEqual(event["status"], "mock_ack")
        self.assertEqual(json.loads(event["payload"])["data"], task)
        self.assertEqual(task["underage_action"], "end_minor")
        self.assertTrue(config.verify(event["payload"], event["signature"]))
        self.assertFalse(config.verify(event["payload"] + " ", event["signature"]))

    def test_protected_flow_and_policy_versions(self):
        for modify in [
            lambda c: c["flow"][0].update(enabled=False),
            lambda c: c["flow"].reverse(),
            lambda c: c["flow"].pop(1),
            lambda c: c["flow"][1].update(enabled=False),
            lambda c: c["fields"][0].update(required=False),
            lambda c: c["policies"][0].update(content="新版内容"),
            lambda c: c["stations"][0].update(open_quota=-1),
            lambda c: c["accounts"][0].update(role="root"),
        ]:
            c = self.api.get("/config").json()["config"]
            modify(c)
            r = self.api.post("/config/drafts", json={"config": c, "base_version": 1})
            self.assertEqual(r.status_code, 422, r.text)
        self.base["config"]["policies"][0].update(version="2026.2", content="仅限星汀")
        self.apply(self.draft())
        self.assertEqual(self.api.get("/config/task1").json()["policies"][0]["content"], "仅限星汀")
        self.assertEqual(self.step(1, "rollback", body={"base_version": 1}).status_code, 409)

    def test_parallel_publish_cannot_overwrite(self):
        versions = [self.draft(101), self.draft(102)]
        for v in versions:
            self.assertEqual(self.step(v, "review", "reviewer").status_code, 200)
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda v: self.step(v, "publish").status_code, versions))
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(len(self.api.get("/config/outbox").json()), 1)

    def test_rejected_notification_rolls_back_the_publication(self):
        v = self.draft()
        self.assertEqual(self.step(v, "review", "reviewer").status_code, 200)
        with patch.object(config, "verify", return_value=False):
            self.assertEqual(self.step(v, "publish").status_code, 502)
        self.assertEqual(self.api.get("/config").json()["version"], 1)
        self.assertEqual(self.api.get("/config/outbox").json(), [])
        self.assertEqual(self.api.get("/config/versions").json()[0]["status"], "reviewed")
        self.assertEqual(self.step(v, "publish").status_code, 200)

    def test_identity_comes_only_from_the_bearer_token(self):
        v = self.draft()
        url = f"/config/versions/{v}/review"
        self.assertEqual(self.api.post(url, headers={"Authorization": "Bearer invalid"}).status_code, 401)
        self.assertEqual(self.api.post(url, json={"user": "reviewer"}).status_code, 403)

    def test_business_accounts_and_flow_publish_then_revert(self):
        settings = self.base["config"]
        settings["accounts"][0].update(role="viewer", enabled=False)
        settings["flow"][3], settings["flow"][4] = settings["flow"][4], settings["flow"][3]
        settings["flow"][4]["enabled"] = False
        settings["policies"][0].update(version="2", content="新增政策")
        v = self.draft()
        self.apply(v)
        live = self.api.get("/config").json()["config"]
        self.assertEqual(live, settings)
        self.assertEqual(self.step(v, "rollback", body={"base_version": v}).status_code, 409)
        undo = self.step(1, "rollback", body={"base_version": v}).json()["id"]
        self.apply(undo)
        reverted = self.api.get("/config").json()["config"]
        self.assertEqual(reverted["accounts"][0]["role"], "operator")
        self.assertEqual(reverted["policies"][0]["version"], "1.0")
        self.assertEqual(reverted["flow"][3]["key"], "policy")
        reverted["policies"][0].update(version="2", content="复用旧版本号")
        r = self.api.post("/config/drafts", json={"config": reverted, "base_version": undo})
        self.assertEqual(r.status_code, 422)

    def test_city_policy_restore_preserves_other_changes(self):
        self.base["config"]["policies"][0].update(version="2.0", content="星汀修订")
        self.base["config"]["policies"][1].update(version="2.0", content="岚川修订")
        v = self.draft(400)
        url = "/config/policies/history?city=星汀"
        self.assertEqual([p["version"] for p in self.api.get(url).json()], ["1.0"])
        self.apply(v)
        policies = self.api.get(url).json()
        self.assertEqual([p["version"] for p in policies], ["2.0", "1.0"])
        settings = self.api.get("/config").json()["config"]
        settings["policies"][0] = policies[-1]
        r = self.api.post("/config/drafts", json={"config": settings, "base_version": v})
        restored = r.json()["id"]
        self.assertEqual(self.step(restored, "publish").status_code, 409)
        self.apply(restored)
        live = self.api.get("/config").json()["config"]
        self.assertEqual(live["policies"][0]["version"], "1.0")
        self.assertEqual(live["policies"][1]["version"], "2.0")
        self.assertEqual(live["stations"][0]["open_quota"], 400)
