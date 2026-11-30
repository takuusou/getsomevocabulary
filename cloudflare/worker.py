import base64
import gzip
import json
from urllib.parse import urlsplit

import asgi
from js import Object
from pyodide.ffi import JsException, create_proxy, to_js
from workers import DurableObject, Response, WorkerEntrypoint

from backend import content
from backend.main import make_app
from worker_data import MIGRATIONS, SEED, STARTER

MODEL = "@cf/zai-org/glm-4.7-flash"
AI_MODE = "workers_ai"
LOCAL_FALLBACK = "demo_after_ai"
DEPLOYMENT_HOSTS = ("getsomevocabulary.com", "localhost", "127.0.0.1", "*.workers.dev")


class Row(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


class Cursor:
    def __init__(self, sql, cursor):
        self.sql = sql
        self.columns = tuple(cursor.columnNames)
        self.rows = cursor.raw()

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row

    def fetchone(self):
        row = self.rows.next()
        return None if row.done else Row(zip(self.columns, row.value))

    @property
    def lastrowid(self):
        row = self.sql.exec("SELECT last_insert_rowid()").raw().next()
        return row.value[0]


class Storage:
    def __init__(self, storage):
        self.storage = storage

    def execute(self, query, params=()):
        return Cursor(self.storage.sql, self.storage.sql.exec(query, *params))

    def executemany(self, query, params):
        for row in params:
            self.storage.sql.exec(query, *row)

    def transact(self, operation, *, write=True):
        if not write:
            # All reads finish synchronously before another request can enter.
            return operation(self)
        failure = None

        def run():
            nonlocal failure
            try:
                return operation(self)
            except Exception as error:
                failure = error
                raise

        proxy = create_proxy(run)
        try:
            return self.storage.transactionSync(proxy)
        except JsException:
            if failure is not None:
                raise failure from None
            raise
        finally:
            proxy.destroy()

    def migrate(self, db):
        version = self.storage.kv.get("schema-version") or 0
        if version > len(MIGRATIONS):
            raise RuntimeError("Worker 的代码版本低于学习数据库。")
        for migration in MIGRATIONS[version:]:
            for statement in migration.split(";"):
                if statement.strip():
                    self.storage.sql.exec(statement)
        if not version:
            rows = json.loads(gzip.decompress(base64.b64decode(SEED)))
            for i in range(0, len(rows), 11):
                chunk = rows[i:i + 11]
                placeholders = ",".join(["(?,?,?,?,?,?,?,?,?)"] * len(chunk))
                db.execute(
                    "INSERT INTO words(id,word,pos,meaning,ipa,example,example_zh,topic,ready) VALUES"
                    + placeholders, tuple(value for row in chunk for value in row))
        if version != len(MIGRATIONS):
            self.storage.kv.put("schema-version", len(MIGRATIONS))


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        path = urlsplit(request.url).path
        if not path.startswith("/api/"):
            return await self.env.ASSETS.fetch(request)
        if request.method == "POST" and (path == "/api/visitor" or path.endswith("/materials")):
            key = request.headers.get("CF-Connecting-IP") or "local"
            limit = await self.env.WRITE_LIMIT.limit(to_js({"key": key}, dict_converter=Object.fromEntries))
            if not limit.success:
                return Response.json({"detail": "操作太频繁，请稍后再试。"}, status=429,
                                     headers={"Cache-Control": "no-store", "Retry-After": "60"})
        return await self.env.STUDY.getByName("application").fetch(request)


class Study(DurableObject):
    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        self.env = env
        self.db = Storage(ctx.storage)
        self.db.transact(self.db.migrate)
        mode = env.IELTS_CONTENT_MODE
        if mode not in ("demo", AI_MODE):
            raise RuntimeError("Cloudflare 内容模式必须是 demo 或 workers_ai。")
        self.app = make_app(storage=self.db.transact, material=self.material,
                            site_hosts=DEPLOYMENT_HOSTS, content_mode=mode)

    async def fetch(self, request):
        return await asgi.fetch(self.app, request, self.env)

    async def material(self, mode, words, pool, used, *, reading_count, final_batches):
        unit = content.generate("demo", words, pool, used, reading_count=reading_count,
                                final_batches=final_batches, starter_groups=STARTER)
        if mode != AI_MODE:
            return unit, mode
        task = {
            "words": [{key: word[key] for key in ("word", "pos", "meaning")} for word in words],
            "reading_count": reading_count,
            "question_schema": content.Question.model_json_schema(),
            "used_prompts": [*used, *(question.prompt for question in unit.final)],
        }
        messages = [
            {"role": "system", "content": (
                "Return ONLY a JSON object with keys title,text,translation,forms,reading. "
                "Write one coherent B1-B2 English passage using every supplied target in its supplied sense. "
                "Separate paragraphs with blank lines in both languages. "
                "Provide a faithful Chinese translation and wrap each target's Chinese equivalent in [[brackets]]. "
                "Map each target to its exact surface form in the English passage. "
                "Return the requested number of reading questions with four distinct choices, one correct answer, "
                "an exact quote as evidence, and a Chinese explanation plus Chinese reasons for every wrong choice. "
                "Never repeat a used prompt or reveal the answer in the prompt."
            )},
            {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
        ]
        try:
            result = await self.env.AI.run(MODEL, to_js({
                "messages": messages, "max_completion_tokens": 3400, "response_format": {"type": "json_object"},
            }, dict_converter=Object.fromEntries))
            raw = result.to_py()
            generated = json.loads(raw["choices"][0]["message"]["content"])
            lesson = content.Material.model_validate({**generated, "final": unit.final})
            counts = [(len(batch) + content.FINAL_PER - 1) // content.FINAL_PER for batch in final_batches]
            return content.validate_unit(lesson, words, used, reading_count, counts), AI_MODE
        except (JsException, ValueError, TypeError, KeyError, IndexError):
            return unit, LOCAL_FALLBACK
