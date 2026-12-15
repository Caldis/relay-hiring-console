"""Versioned recruitment settings and a signed, local Task 1 integration."""

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auth import actor
from .db import db
from .seed import STATIONS

router = APIRouter(prefix="/config", tags=["配置发布"])
_SECRET = os.getenv("CONFIG_HMAC_SECRET", "").encode() or secrets.token_bytes(32)
CITIES = list(dict.fromkeys(s[1] for s in STATIONS))
FIELDS = ["birth_ym", "area_text", "job_type", "has_ebike", "start_text", "experience_text", "health_cert"]
FLOW = ["age_gate", "end_minor", "collect", "policy", "station", "book", "handoff"]
ACCOUNTS = ["OPS-01", "OPS-02", "OPS-03"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class CollectionField(StrictModel):
    key: str
    required: bool
    level: Literal["L1", "L2", "L3"]
    llm_visible: bool
    retention_days: int = Field(ge=1, le=3650)


class Node(StrictModel):
    key: str
    enabled: bool


class Policy(StrictModel):
    city: str
    version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
    content: str = Field(min_length=1, max_length=20000)


class Station(StrictModel):
    id: str
    city: str
    name: str
    open_quota: int = Field(ge=0, le=100000)


class Account(StrictModel):
    id: str
    role: Literal["operator", "auditor", "viewer"]
    enabled: bool


class Settings(StrictModel):
    fields: list[CollectionField]
    flow: list[Node]
    policies: list[Policy]
    stations: list[Station]
    accounts: list[Account]

    @model_validator(mode="after")
    def validate_structure(self):
        if [x.key for x in self.fields] != FIELDS or not self.fields[0].required:
            raise ValueError("出生年月须为必填项，采集字段必须齐全")
        if sorted(x.key for x in self.flow) != sorted(FLOW):
            raise ValueError("对话节点缺失或重复")
        if [x.key for x in self.flow[:2] if x.enabled] != FLOW[:2]:
            raise ValueError("必须首先判断年龄并为未成年用户终止对话")
        if [x.city for x in self.policies] != CITIES:
            raise ValueError("每个城市须配置一份生效政策")
        if [(s.id, s.city, s.name) for s in self.stations] != [tuple(s[:3]) for s in STATIONS]:
            raise ValueError("站点标识与基础数据不一致")
        if [x.id for x in self.accounts] != ACCOUNTS:
            raise ValueError("模拟账号列表不完整")
        return self


class BaseVersion(StrictModel):
    base_version: int = Field(ge=1)


class Draft(BaseVersion):
    config: Settings


def _initial():
    return Settings(
        fields=[CollectionField(key=k, required=i < 5, level=level, llm_visible=level != "L3", retention_days=90)
                for i, (k, level) in enumerate(zip(FIELDS, ["L3", "L2", "L1", "L1", "L2", "L2", "L3"]))],
        flow=[Node(key=k, enabled=True) for k in FLOW],
        policies=[Policy(city=city, version="1.0", content=f"{city}站点仅面向成年人开放预约。预约时段以站点公布的剩余名额为准。")
                  for city in CITIES],
        stations=[Station(id=i, city=c, name=n, open_quota=q) for i, c, n, q in STATIONS],
        accounts=[Account(id=i, role=role, enabled=True) for i, role in zip(ACCOUNTS, ["operator", "auditor", "viewer"])],
    ).model_dump()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS cfg_versions (
        id INTEGER PRIMARY KEY, base_version INTEGER, restored_from INTEGER,
        payload TEXT NOT NULL, status TEXT NOT NULL, author TEXT NOT NULL,
        reviewer TEXT, publisher TEXT, created_at TEXT NOT NULL, published_at TEXT,
        CHECK (reviewer IS NULL OR reviewer <> author)
    )""")
    conn.execute("CREATE TABLE IF NOT EXISTS cfg_head (id INTEGER PRIMARY KEY, live_id INTEGER NOT NULL)")
    conn.execute("""CREATE TABLE IF NOT EXISTS cfg_outbox (
        version INTEGER PRIMARY KEY, payload TEXT NOT NULL, signature TEXT NOT NULL,
        status TEXT NOT NULL, sent_at TEXT NOT NULL
    )""")
    now = _now()
    conn.execute("""INSERT INTO cfg_versions (id,payload,status,author,created_at,published_at)
        VALUES (1,?,'published','system',?,?) ON CONFLICT (id) DO NOTHING""",
                 (_json(_initial()), now, now))
    conn.execute("INSERT INTO cfg_head (id,live_id) VALUES (1,1) ON CONFLICT (id) DO NOTHING")


def approved_quotas(conn):
    if conn.dialect == "sqlite":
        exists = conn.execute("SELECT 1 AS ok FROM sqlite_master WHERE type='table' AND name='cfg_head'").fetchone()
    else:
        exists = conn.execute("SELECT 1 AS ok WHERE to_regclass('cfg_head') IS NOT NULL").fetchone()
    if not exists:
        return {}
    live = conn.execute("SELECT v.payload FROM cfg_head h JOIN cfg_versions v ON h.live_id=v.id WHERE h.id=1").fetchone()
    return {s["id"]: s["open_quota"] for s in json.loads(live["payload"])["stations"]} if live else {}


def _live(conn, lock=False):
    if lock:
        # A single row serializes draft IDs and publication in both supported databases.
        conn.execute("UPDATE cfg_head SET live_id=live_id WHERE id=1")
    return conn.execute("SELECT live_id FROM cfg_head WHERE id=1").fetchone()["live_id"]


def _get(conn, version):
    row = conn.execute("SELECT * FROM cfg_versions WHERE id=?", (version,)).fetchone()
    if not row:
        raise HTTPException(404, "配置版本不存在")
    return row


def _summary(row):
    return {key: value for key, value in row.items() if key != "payload"}


def _changes(old, new):
    for group, rows in old.items():
        for i, item in enumerate(rows):
            ident = item.get("key") or item.get("id") or item["city"]
            updated = new[group][i]
            for k, before in item.items():
                if before != updated[k]:
                    yield {"path": f"{group}.{ident}.{k}", "before": before, "after": updated[k]}


def _draft(conn, live, base_version, payload, author, restored_from=None):
    if live != base_version:
        raise HTTPException(409, "线上版本已更新，请重新加载")
    if payload == json.loads(_get(conn, live)["payload"]):
        raise HTTPException(422, "配置没有变化")
    # Released policy identifiers stay immutable even after a rollback.
    archived = {(p["city"], p["version"]): p["content"] for p in _released_policies(conn)}
    for p in payload["policies"]:
        if archived.get((p["city"], p["version"]), p["content"]) != p["content"]:
            raise HTTPException(422, f"{p['city']}政策内容已修改，请使用新版本号")
    v = conn.execute("SELECT MAX(id) AS latest FROM cfg_versions").fetchone()["latest"] + 1
    conn.execute("""INSERT INTO cfg_versions (id,base_version,restored_from,payload,status,author,created_at)
        VALUES (?,?,?,?,'draft',?,?)""", (v, live, restored_from, _json(payload), author, _now()))
    return _summary(_get(conn, v))


def _task1(row):
    settings = json.loads(row["payload"])
    return {
        "version": row["id"],
        "fields": [{**field, "forbid_model": not field["llm_visible"]} for field in settings["fields"]],
        "flow": settings["flow"],
        "underage_action": "end_minor",
        "policies": settings["policies"],
        "stations": settings["stations"],
    }


def _sign(payload):
    return "sha256=" + hmac.new(_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify(payload, signature):
    return hmac.compare_digest(_sign(payload), signature)


def _notify(conn, row, now):
    event = _json({"type": "config.published", "id": f"config-{row['id']}", "at": now, "data": _task1(row)})
    signature = _sign(event)
    conn.execute("INSERT INTO cfg_outbox VALUES (?,?,?,'pending',?)", (row["id"], event, signature, now))
    # The local Task 1 stand-in checks the exact wire bytes before acknowledging.
    stored = conn.execute("SELECT payload,signature FROM cfg_outbox WHERE version=?", (row["id"],)).fetchone()
    if not verify(stored["payload"], stored["signature"]):
        raise HTTPException(502, "任务 1 模拟接收端签名校验失败")
    conn.execute("UPDATE cfg_outbox SET status='mock_ack' WHERE version=?", (row["id"],))


@router.get("")
def current(user: str = Depends(actor)):
    with db() as conn:
        v = _live(conn)
        return {"version": v, "config": json.loads(_get(conn, v)["payload"])}


def _released_policies(conn):
    rows = conn.execute("SELECT payload FROM cfg_versions WHERE status='published' ORDER BY id DESC").fetchall()
    for row in rows:
        yield from json.loads(row["payload"])["policies"]


@router.get("/policies/history", response_model=list[Policy])
def policy_history(city: str, user: str = Depends(actor)):
    if city not in CITIES:
        raise HTTPException(404, "未知城市")
    with db() as conn:
        items = {}
        for policy in _released_policies(conn):
            if policy["city"] == city:
                items.setdefault(policy["version"], policy)
        return list(items.values())


@router.get("/versions")
def versions(user: str = Depends(actor)):
    with db() as conn:
        return [_summary(row) for row in conn.execute("SELECT * FROM cfg_versions ORDER BY id DESC").fetchall()]


@router.get("/diff")
def diff(before: int, after: int, user: str = Depends(actor)):
    with db() as conn:
        a = json.loads(_get(conn, before)["payload"])
        b = json.loads(_get(conn, after)["payload"])
        return list(_changes(a, b))


@router.post("/drafts", status_code=201)
def draft(body: Draft, user: str = Depends(actor)):
    with db() as conn:
        return _draft(conn, _live(conn, lock=True), body.base_version, body.config.model_dump(), user)


@router.post("/versions/{v}/review")
def review(v: int, user: str = Depends(actor)):
    with db() as conn:
        live = _live(conn, lock=True)
        row = _get(conn, v)
        if row["author"] == user:
            raise HTTPException(403, "请另一位员工复核")
        if row["status"] != "draft" or row["base_version"] != live:
            raise HTTPException(409, "仅当前生效版本的待审草稿可复核")
        conn.execute("UPDATE cfg_versions SET status='reviewed', reviewer=? WHERE id=?", (user, v))
        return _summary(_get(conn, v))


@router.post("/versions/{v}/publish")
def publish(v: int, user: str = Depends(actor)):
    with db() as conn:
        live = _live(conn, lock=True)
        row = _get(conn, v)
        if row["status"] != "reviewed" or not row["reviewer"] or row["reviewer"] == row["author"]:
            raise HTTPException(409, "发布前须完成第二人复核")
        if row["base_version"] != live:
            raise HTTPException(409, "线上版本已更新，请基于最新版本重新提交")
        now = _now()
        conn.execute("UPDATE cfg_versions SET status='published',publisher=?,published_at=? WHERE id=?", (user, now, v))
        conn.execute("UPDATE cfg_head SET live_id=? WHERE id=1", (v,))
        _notify(conn, row, now)
        return _summary(_get(conn, v))


@router.post("/versions/{v}/rollback", status_code=201)
def rollback(v: int, body: BaseVersion, user: str = Depends(actor)):
    with db() as conn:
        live = _live(conn, lock=True)
        target = _get(conn, v)
        if target["status"] != "published" or v == live:
            raise HTTPException(409, "只能回滚到已发布的历史版本")
        return _draft(conn, live, body.base_version, json.loads(target["payload"]), user, restored_from=v)


@router.get("/task1")
def task1(user: str = Depends(actor)):
    with db() as conn:
        return _task1(_get(conn, _live(conn)))


@router.get("/outbox")
def outbox(user: str = Depends(actor)):
    with db() as conn:
        return conn.execute("SELECT * FROM cfg_outbox ORDER BY sent_at DESC, version DESC").fetchall()
