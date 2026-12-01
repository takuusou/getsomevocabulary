import asyncio
import hashlib
import math
import secrets
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import content, study
from .db import DATABASE, initialize, transaction


COOKIE = "gv_visitor"


def hash_credential(token):
    return hashlib.sha256(token.encode()).hexdigest()


def resolve(db, request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    row = db.execute("SELECT id, name FROM profiles WHERE credential=?", (hash_credential(token),)).fetchone()
    return dict(row) if row else None


def require_visitor(visitor):
    if visitor is None:
        raise HTTPException(401, "请先填写称呼。")
    return visitor


class Start(BaseModel):
    count: int = Field(strict=True, ge=1, le=study.LIMIT)
    timezone: str = Field(max_length=80)
    reviewed: int | None = None


class Visitor(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    timezone: str = Field(default="Asia/Shanghai", max_length=80)


class Command(BaseModel):
    kind: Literal["flip","move","next","answer"]
    revision: int = Field(ge=0)
    index: int | None = None
    value: str = Field(default="", max_length=20000)


def make_app(path=DATABASE, *, storage=None, material=None, site_hosts=None, content_mode=None):
    def transact(operation, *, write=True):
        if storage is not None:
            return storage(operation, write=write)
        with transaction(path, write=write) as db:
            return operation(db)

    async def async_transact(operation, *, write=True):
        if storage is None:
            return await run_in_threadpool(transact, operation, write=write)
        return transact(operation, write=write)

    @asynccontextmanager
    async def lifespan(app):
        if storage is None:
            initialize(path)
        study.mode()
        yield

    app = FastAPI(title="getsomevocabulary", lifespan=lifespan,docs_url=None,redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=site_hosts or ["localhost","127.0.0.1"])
    generating: dict[int, asyncio.Event] = {}

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method == "POST":
            if site_hosts is not None and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail":"只接受同域页面操作。"}, status_code=403)
            if site_hosts is None and origin and urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
                return JSONResponse({"detail":"仅接受本机页面操作。"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/home")
    def home(request: Request, timezone: str="Asia/Shanghai"):
        def read(db):
            visitor = resolve(db, request)
            if visitor is None:
                return {"visitor": None, "latest": None, "days": [], "total": 0, "learned": 0, "available": 0, "pending": 0,
                        "today": study.now().astimezone(study.zone(timezone)).date().isoformat(),
                        "limit": study.LIMIT, "mode": content_mode or study.mode(), "daily_count": 20}
            data = study.home(db,timezone,visitor["id"],content_mode=content_mode)
            data["visitor"] = {"id": visitor["id"], "name": visitor["name"]}
            return data
        return transact(read, write=False)

    @app.get("/api/words")
    def words(request: Request, page:int=Query(1,ge=1), search:str=Query("",max_length=100), state:Literal["all","learned","new"]="all"):
        def read(db):
            visitor = resolve(db, request)
            if visitor is None:
                return {"total": 0, "items": []}
            profile = visitor["id"]
            clause = """ FROM words w LEFT JOIN word_progress p ON w.id=p.word_id AND p.profile=?
                WHERE instr(lower(w.word),lower(?))>0"""
            clause += {"all":"","learned":" AND p.state IS NOT NULL","new":" AND p.state IS NULL"}[state]
            return {"total":db.execute("SELECT COUNT(*)"+clause,(profile,search)).fetchone()[0],
                "items":study.rows(db,"SELECT w.*,p.state"+clause+" ORDER BY w.word LIMIT 60 OFFSET ?",(profile,search,(page-1)*60))}
        return transact(read, write=False)

    @app.post("/api/visitor")
    def create_visitor(body: Visitor, request: Request, response: Response):
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "请输入称呼。")
        token = secrets.token_urlsafe(32)
        def write(db):
            if resolve(db, request):
                raise HTTPException(409, "已经设置过称呼，不能修改。")
            profile_id = db.execute("INSERT INTO profiles(timezone,daily_count,name,credential) VALUES(?,20,?,?)",
                                    (body.timezone, name, hash_credential(token))).lastrowid
            data = study.home(db, body.timezone, profile_id, content_mode=content_mode)
            data["visitor"] = {"id": profile_id, "name": name}
            return data
        data = transact(write)
        response.set_cookie(key=COOKIE, value=token, httponly=True, samesite="lax", path="/",
                            secure=request.url.scheme == "https", max_age=31536000)
        return data

    @app.post("/api/days")
    def start(body:Start, request: Request):
        def write(db):
            visitor = require_visitor(resolve(db, request))
            day = study.create_day(db,body.count,body.timezone,body.reviewed,visitor["id"],content_mode=content_mode)
            return study.snapshot(db, day, visitor["id"])
        return transact(write)

    @app.get("/api/days/{day}")
    def detail(day:int, request: Request):
        def read(db):
            visitor = require_visitor(resolve(db, request))
            return study.snapshot(db, day, visitor["id"])
        return transact(read, write=False)

    @app.post("/api/days/{day}/action")
    def act(day:int,cmd:Command,request: Request,timezone: str | None = None):
        def write(db):
            visitor = require_visitor(resolve(db, request))
            study.action(db,day,cmd,timezone,visitor["id"])
            return study.snapshot(db, day, visitor["id"])
        return transact(write)

    def material_day(db, day, timezone, profile):
        d = study.get_day(db, day, profile)
        study.require_today(d, study.now(), timezone)
        early = content_mode == "workers_ai" and d["mode"] in ("workers_ai", "demo_after_ai")
        study.require(d["stage"] == "reading" or (early and d["stage"] in ("cards", "recognition")),
                      "当前无法生成阅读材料。")
        return d

    @app.post("/api/days/{day}/materials")
    async def prepare(day:int,request: Request,timezone: str | None = None):
        def load(db):
            profile = require_visitor(resolve(db, request))["id"]
            d = material_day(db, day, timezone, profile)
            words = study.words_for(db,day)
            groups, legacy = study.material_groups(db, day, words)
            return profile, d, groups, legacy, study.pool(db)
        profile, d, groups, legacy, vocabulary = await async_transact(load, write=False)
        if pending := generating.get(day):
            if content_mode != "workers_ai":
                raise HTTPException(409,"阅读材料正在准备，请稍后重试。")
            await pending.wait()
            snapshot = await async_transact(lambda db: study.snapshot(db, day, profile), write=False)
            if not snapshot["prepared"]:
                raise HTTPException(503, "阅读材料未生成，请重试。")
            return snapshot
        generating[day] = asyncio.Event()
        try:
            mode = d["mode"]
            for i,group in enumerate(groups):
                def prompts(db):
                    if db.execute("SELECT 1 FROM passages WHERE day=? AND batch=?",(day,i)).fetchone():
                        return None
                    return [r[0] for r in db.execute("SELECT prompt FROM questions WHERE day=?",(day,))]
                used = await async_transact(prompts, write=False)
                if used is None:
                    continue
                reading_count = math.ceil(len(group) / study.LEGACY_READING_PER) if legacy else content.READING_COUNT
                final_batches = [group] if legacy else list(study.topic_batches(group))
                args = dict(reading_count=reading_count, final_batches=final_batches)
                generated_mode = mode
                if material is None:
                    unit = await run_in_threadpool(content.generate, mode, group, vocabulary, used, **args)
                else:
                    unit, generated_mode = await material(mode, group, vocabulary, used, **args)
                def save(db):
                    material_day(db, day, timezone, profile)
                    if not db.execute("SELECT 1 FROM passages WHERE day=? AND batch=?",(day,i)).fetchone():
                        study.stored_unit(db,day,i,unit)
                        if generated_mode != mode:
                            db.execute("UPDATE days SET mode=? WHERE id=?", (generated_mode, day))
                        return generated_mode
                    return mode
                mode = await async_transact(save)
            return await async_transact(lambda db: study.snapshot(db, day, profile), write=False)
        except (content.ContentError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        finally:
            generating.pop(day).set()
    return app


app = make_app()
