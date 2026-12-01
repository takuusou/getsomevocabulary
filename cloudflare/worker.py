import base64
import gzip
import json
import re
from urllib.parse import urlsplit

import asgi
from js import Object
from pyodide.ffi import JsException, create_proxy, to_js
from workers import DurableObject, Response, WorkerEntrypoint

from backend import content
from backend.main import make_app
from worker_data import MIGRATIONS, SEED, STARTER

MODEL = "@cf/google/gemma-4-26b-a4b-it"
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

    async def generate_json(self, messages, max_tokens):
        result = await self.env.AI.run(MODEL, to_js({
            "messages": messages, "max_completion_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "chat_template_kwargs": {"enable_thinking": False},
        }, dict_converter=Object.fromEntries))
        return json.loads(result["choices"][0]["message"]["content"])

    async def material(self, mode, words, pool, used, *, reading_count, final_batches):
        unit = content.generate("demo", words, pool, used, reading_count=reading_count,
                                final_batches=final_batches, starter_groups=STARTER)
        if mode != AI_MODE:
            return unit, mode
        targets = [{key: word[key] for key in ("word", "pos", "meaning")} for word in words]
        question_schema = content.Question.model_json_schema()
        del question_schema["properties"]["evidence"]
        question_schema["properties"]["paragraph"] = {"type": "integer", "minimum": 1}
        question_schema["required"].append("paragraph")
        messages = [
            {"role": "system", "content": (
                "Return ONLY a JSON object with keys title,paragraphs,translation. "
                "Write one coherent B1-B2 English passage. Return paragraphs as an array of strings, "
                "one connected paragraph per word group, in order. "
                "Use ALL headwords in each group in its own paragraph before moving to the next group. "
                "Keep their supplied spellings (case may vary) and senses. Allow 60–100 words per paragraph. "
                "The title and paragraphs must be English only. Never add Chinese annotations to English text. "
                "Separate paragraphs with blank lines in the translation. "
                "Provide a faithful Chinese translation and wrap each target's Chinese equivalent in [[brackets]]."
            )},
            {"role": "user", "content": json.dumps({
                "word_groups": [targets[i:i + 8] for i in range(0, len(targets), 8)],
            }, ensure_ascii=False)},
        ]
        try:
            generated = await self.generate_json(messages, max(3400, 2200 + 80 * len(words)))
            forms = {word["word"]: word["word"] for word in words}
            paragraphs = generated["paragraphs"]
            if not isinstance(paragraphs, list) or not paragraphs or not all(isinstance(p, str) and p.strip() for p in paragraphs):
                raise ValueError("文章段落格式错误")
            text = "\n\n".join(paragraphs)
            translation = generated["translation"]
            if not re.search(r"[\u3400-\u9fff]", translation):
                raise ValueError("缺少正文的中文译文")
            missing = [target for target in targets if not content.contains(text, target["word"])]
            if missing:
                supplement = await self.generate_json([
                    {"role": "system", "content": (
                        "Return a JSON object with keys paragraph and translation. Write one brief English paragraph "
                        "that continues the given passage and includes ALL supplied headwords with their exact spellings "
                        "and meanings. Keep the paragraph entirely in English. Translate it faithfully into Chinese, "
                        "marking the corresponding terms with [[brackets]]."
                    )},
                    {"role": "user", "content": json.dumps({
                        "title": generated["title"], "previous_paragraph": paragraphs[-1], "words": missing,
                    }, ensure_ascii=False)},
                ], max(700, 180 + 80 * len(missing)))
                if not re.search(r"[\u3400-\u9fff]", supplement["translation"]):
                    raise ValueError("缺少补充段落的中文译文")
                paragraphs.append(supplement["paragraph"])
                text = "\n\n".join(paragraphs)
                translation += "\n\n" + supplement["translation"]
            if any(not content.contains(text, word) for word in forms):
                raise ValueError("目标词覆盖不完整")
            questions = await self.generate_json([
                {"role": "system", "content": (
                    f'Return a JSON object with a "reading" array of exactly {reading_count} questions. '
                    "Use the supplied passage only. Write distinct English questions with four distinct choices "
                    "and one answer each. Set paragraph to the 1-based paragraph number supporting the answer. "
                    "Set point to a Chinese reading skill, such as 定位事实细节 or 理解文章主旨. "
                    "Explain the answer and every wrong choice briefly in Chinese. Use the exact option strings as "
                    "answer and reasons keys. Do not repeat a used prompt or reveal the answer in the prompt."
                )},
                {"role": "user", "content": json.dumps({
                    "paragraphs": dict(enumerate(paragraphs, start=1)), "question_schema": question_schema,
                    "used_prompts": [*used, *(question.prompt for question in unit.final)],
                }, ensure_ascii=False)},
            ], max(1800, 500 * reading_count))
            reading = []
            for question in questions["reading"]:
                paragraph = question["paragraph"]
                if type(paragraph) is not int or not 1 <= paragraph <= len(paragraphs):
                    raise ValueError("阅读题的依据段落不存在")
                reading.append({**question, "evidence": paragraphs[paragraph - 1]})
            lesson = content.Material.model_validate({"title": generated["title"], "text": text, "translation": translation,
                                                       "forms": forms, "reading": reading, "final": unit.final})
            counts = [(len(batch) + content.FINAL_PER - 1) // content.FINAL_PER for batch in final_batches]
            return content.validate_unit(lesson, words, used, reading_count, counts), AI_MODE
        except (JsException, ValueError, TypeError, KeyError, IndexError):
            return unit, LOCAL_FALLBACK
