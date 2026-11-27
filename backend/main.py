import math
import threading
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import content, study
from .db import DATABASE, initialize, transaction


class Start(BaseModel):
    count: int = Field(strict=True, ge=1, le=study.LIMIT)
    timezone: str = Field(max_length=80)
    reviewed: int | None = None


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
    def home(timezone: str="Asia/Shanghai"):
        with transaction(path,write=False) as db:
            return study.home(db,timezone)

    @app.get("/api/words")
    def words(page:int=Query(1,ge=1), search:str=Query("",max_length=100), state:Literal["all","learned","new"]="all"):
        with transaction(path,write=False) as db:
            clause = """ FROM words w LEFT JOIN word_progress p ON w.id=p.word_id AND p.profile=1
                WHERE instr(lower(w.word),lower(?))>0"""
            clause += {"all":"","learned":" AND p.state IS NOT NULL","new":" AND p.state IS NULL"}[state]
            return {"total":db.execute("SELECT COUNT(*)"+clause,(search,)).fetchone()[0],
                "items":study.rows(db,"SELECT w.*,p.state"+clause+" ORDER BY w.word LIMIT 60 OFFSET ?",(search,(page-1)*60))}

    @app.post("/api/days")
    def start(body:Start):
        with transaction(path) as db:
            day = study.create_day(db,body.count,body.timezone,body.reviewed)
            return study.snapshot(db,day)

    @app.get("/api/days/{day}")
    def detail(day:int):
        with transaction(path,write=False) as db:
            return study.snapshot(db,day)

    @app.post("/api/days/{day}/action")
    def act(day:int,cmd:Command,timezone: str | None = None):
        with transaction(path) as db:
            study.action(db,day,cmd,timezone)
            return study.snapshot(db,day)

    def reading_day(db, day, timezone):
        d = study.get_day(db, day)
        study.require_today(d, study.now(), timezone)
        study.require(d["stage"] == "reading", "当前不处于阅读阶段。")
        return d

    @app.post("/api/days/{day}/materials")
    def prepare(day:int,timezone: str | None = None):
        if not generation.acquire(blocking=False):
            raise HTTPException(409,"阅读材料正在准备，请稍后重试。")
        try:
            with transaction(path,write=False) as db:
                d = reading_day(db, day, timezone)
                words = study.words_for(db,day)
                groups, legacy = study.material_groups(db, day, words)
                vocabulary = study.pool(db)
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
                    reading_day(db, day, timezone)
                    if not db.execute("SELECT 1 FROM passages WHERE day=? AND batch=?",(day,i)).fetchone():
                        study.stored_unit(db,day,i,unit)
            with transaction(path,write=False) as db:
                return study.snapshot(db,day)
        except (content.ContentError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        finally:
            generation.release()
    return app


app = make_app()
