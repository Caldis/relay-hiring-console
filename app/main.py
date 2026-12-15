import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from redis import Redis
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import analytics, auth, config, exports
from .db import db


class Error(BaseModel):
    code: int
    message: str


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str | None = None
    city: str | None = None
    station: str | None = None
    start: str | None = None
    end: str | None = None


class Metrics(BaseModel):
    inbound: int
    ai_rate: float
    complete_rate: float
    first_avg_ms: float
    first_p95_ms: int
    attendance_rate: float
    handoff_rate: float
    hired: int


class Stage(BaseModel):
    stage: str
    value: int


class Channel(BaseModel):
    channel: str
    inbound: int
    completed: int
    booked: int
    attended: int
    hired: int


class Station(BaseModel):
    id: str
    city: str
    label: str


class Options(BaseModel):
    channels: list[str]
    cities: list[str]
    stations: list[Station]
    start: str
    end: str
    event_count: int


class StationReport(Station):
    quota: int
    hired: int
    gap: int


class Concurrency(BaseModel):
    time: str
    active: int
    capacity: int


class Gap(BaseModel):
    topic: str
    count: int


class Quality(BaseModel):
    sampled: int
    violations: int
    gaps: list[Gap]


class Report(BaseModel):
    metrics: Metrics
    funnel: list[Stage]
    channels: list[Channel]
    stations: list[StationReport]
    concurrency: list[Concurrency]
    quality: Quality


class ExportRecord(BaseModel):
    id: str
    format: Literal["csv", "xlsx"]
    actor: str
    created_at: str
    watermark: str


class History(BaseModel):
    items: list[ExportRecord]


@asynccontextmanager
async def lifespan(_app):
    with db() as conn:
        analytics.init(conn)
        config.init(conn)
        exports.init(conn)
    yield


app = FastAPI(
    title="招聘驾驶舱与配置后台", version="1.0.0", lifespan=lifespan,
    redirect_slashes=False,
    responses={status: {"model": Error} for status in (401, 403, 404, 409, 422, 500)},
)
api = APIRouter(prefix="/api/v1")
api.include_router(auth.router)
api.include_router(config.router)


def failure(status, message, headers=None):
    return JSONResponse({"code": status, "message": message}, status_code=status, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    message = exc.detail if isinstance(exc.detail, str) else "请求失败"
    return failure(exc.status_code, message, exc.headers)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return failure(422, "请求参数无效")


@app.exception_handler(Exception)
async def unexpected(request, exc):
    return failure(500, "服务暂时不可用")


@api.get("/health", responses={503: {"model": Error}})
def health():
    url = os.getenv("REDIS_URL")
    try:
        with db() as conn:
            conn.execute("SELECT 1 AS ok").fetchone()
            dialect = conn.dialect
        if url:
            with Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2) as client:
                if not client.ping():
                    raise OSError
    except Exception:
        raise HTTPException(503, "依赖服务暂时不可用") from None
    return {"status": "ok", "database": dialect, "valkey": "ok" if url else "disabled"}


Actor = Annotated[str, Depends(auth.actor)]
FilterQuery = Annotated[Filters, Query()]


def _report(conn, request, filters):
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise HTTPException(422, "筛选参数重复")
    try:
        return analytics.report(conn, **filters.model_dump())
    except ValueError:
        raise HTTPException(422, "筛选条件无效") from None


@api.get("/analytics/options")
def options(request: Request, user: Actor) -> Options:
    if request.query_params:
        raise HTTPException(422, "请求参数无效")
    with db() as conn:
        return analytics.options(conn)


@api.get("/analytics/report")
def report(request: Request, user: Actor, filters: FilterQuery) -> Report:
    with db() as conn:
        return _report(conn, request, filters)


@api.get("/exports")
def export_history(user: Actor) -> History:
    with db() as conn:
        return {"items": exports.history(conn)}


@api.get("/exports/{fmt}", response_class=Response, responses={
    200: {"content": {kind: {"schema": {"type": "string", "format": "binary"}}
                      for kind in exports.CONTENT_TYPES.values()}}
})
def download(request: Request, fmt: Literal["csv", "xlsx"], user: Actor, filters: FilterQuery):
    with db() as conn:
        data = _report(conn, request, filters)
        key, payload = exports.create(conn, fmt, user, data, filters.model_dump())
    return Response(payload, media_type=exports.CONTENT_TYPES[fmt], headers={
        "Content-Disposition": f'attachment; filename="report-{key}.{fmt}"',
        "Cache-Control": "private, no-store",
    })


app.include_router(api)
web = Path(__file__).resolve().parents[1] / "web" / "dist"
if web.is_dir():
    app.mount("/", StaticFiles(directory=web, html=True), name="web")
