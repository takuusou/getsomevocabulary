import hashlib
import math
import secrets
import threading
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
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


def make_app(path=DATABASE):
    @asynccontextmanager
    async def lifespan(app):
        initialize(path)
        study.mode()
        yield

    app = FastAPI(title="getsomevocabulary", lifespan=lifespan,docs_url=None,redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost","127.0.0.1"])
    generation = threading.Lock()

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method=="POST" and origin and urlsplit(origin).hostname not in ("localhost","127.0.0.1"):
            return JSONResponse({"detail":"仅接受本机页面操作。"},status_code=403)
        return await call_next(request)

    @app.get("/api/home")
    def home(request: Request, timezone: str="Asia/Shanghai"):
        with transaction(path,write=False) as db:
            visitor = resolve(db, request)
            if visitor is None:
                return {"visitor": None, "latest": None, "days": [], "total": 0, "learned": 0, "available": 0, "pending": 0,
                        "today": study.now().astimezone(study.zone(timezone)).date().isoformat(),
                        "limit": study.LIMIT, "mode": study.mode(), "daily_count": 20}
            data = study.home(db,timezone,visitor["id"])
            data["visitor"] = {"id": visitor["id"], "name": visitor["name"]}
            return data

    @app.get("/api/words")
    def words(request: Request, page:int=Query(1,ge=1), search:str=Query("",max_length=100), state:Literal["all","learned","new"]="all"):
        with transaction(path,write=False) as db:
            visitor = resolve(db, request)
            if visitor is None:
                return {"total": 0, "items": []}
            profile = visitor["id"]
            clause = """ FROM words w LEFT JOIN word_progress p ON w.id=p.word_id AND p.profile=?
                WHERE instr(lower(w.word),lower(?))>0"""
            clause += {"all":"","learned":" AND p.state IS NOT NULL","new":" AND p.state IS NULL"}[state]
            return {"total":db.execute("SELECT COUNT(*)"+clause,(profile,search)).fetchone()[0],
                "items":study.rows(db,"SELECT w.*,p.state"+clause+" ORDER BY w.word LIMIT 60 OFFSET ?",(profile,search,(page-1)*60))}

    @app.post("/api/visitor")
    def create_visitor(body: Visitor, request: Request, response: Response):
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "请输入称呼。")
        token = request.cookies.get(COOKIE)
        with transaction(path) as db:
            if token and db.execute("SELECT 1 FROM profiles WHERE credential=?", (hash_credential(token),)).fetchone():
                raise HTTPException(409, "已经设置过称呼，不能修改。")
            token = secrets.token_urlsafe(32)
            profile_id = db.execute("INSERT INTO profiles(timezone,daily_count,name,credential) VALUES(?,20,?,?)",
                                    (body.timezone, name, hash_credential(token))).lastrowid
            data = study.home(db, body.timezone, profile_id)
            data["visitor"] = {"id": profile_id, "name": name}
        response.set_cookie(key=COOKIE, value=token, httponly=True, samesite="lax", path="/",
                            secure=request.url.scheme == "https", max_age=31536000)
        return data

    @app.post("/api/days")
    def start(body:Start, request: Request):
        with transaction(path) as db:
            visitor = require_visitor(resolve(db, request))
            day = study.create_day(db,body.count,body.timezone,body.reviewed,visitor["id"])
            return study.snapshot(db, day, visitor["id"])

    @app.get("/api/days/{day}")
    def detail(day:int, request: Request):
        with transaction(path,write=False) as db:
            visitor = require_visitor(resolve(db, request))
            return study.snapshot(db, day, visitor["id"])

    @app.post("/api/days/{day}/action")
    def act(day:int,cmd:Command,request: Request,timezone: str | None = None):
        with transaction(path) as db:
            visitor = require_visitor(resolve(db, request))
            study.action(db,day,cmd,timezone,visitor["id"])
            return study.snapshot(db, day, visitor["id"])

    def reading_day(db, day, timezone, profile):
        d = study.get_day(db, day, profile)
        study.require_today(d, study.now(), timezone)
        study.require(d["stage"] == "reading", "当前不处于阅读阶段。")
        return d

    @app.post("/api/days/{day}/materials")
    def prepare(day:int,request: Request,timezone: str | None = None):
        with transaction(path,write=False) as db:
            profile = require_visitor(resolve(db, request))["id"]
            d = reading_day(db, day, timezone, profile)
            words = study.words_for(db,day)
            groups, legacy = study.material_groups(db, day, words)
            vocabulary = study.pool(db)
        if not generation.acquire(blocking=False):
            raise HTTPException(409,"阅读材料正在准备，请稍后重试。")
        try:
            for i,group in enumerate(groups):
                with transaction(path,write=False) as db:
                    if db.execute("SELECT 1 FROM passages WHERE day=? AND batch=?",(day,i)).fetchone():
                        continue
                    used = [r[0] for r in db.execute("SELECT prompt FROM questions WHERE day=?",(day,))]
                reading_count = math.ceil(len(group) / study.LEGACY_READING_PER) if legacy else content.READING_COUNT
                final_batches = [group] if legacy else list(study.topic_batches(group))
                unit = content.generate(d["mode"], group, vocabulary, used,
                    reading_count=reading_count, final_batches=final_batches)
                with transaction(path) as db:
                    reading_day(db, day, timezone, profile)
                    if not db.execute("SELECT 1 FROM passages WHERE day=? AND batch=?",(day,i)).fetchone():
                        study.stored_unit(db,day,i,unit)
            with transaction(path,write=False) as db:
                return study.snapshot(db, day, profile)
        except (content.ContentError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        finally:
            generation.release()
    return app


app = make_app()
