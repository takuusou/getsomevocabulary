import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from backend import study
from backend.db import initialize, transaction
from backend.main import COOKIE, Command, hash_credential, make_app, resolve


class VisitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "visitor.sqlite"
        initialize(self.path)

    def new_profile(self, db, name, token):
        return db.execute(
            "INSERT INTO profiles(timezone,daily_count,name,credential) VALUES('Asia/Shanghai',5,?,?)",
            (name, hash_credential(token)),
        ).lastrowid

    def test_migration_keeps_seed_profile_unclaimed(self):
        with transaction(self.path, write=False) as db:
            self.assertEqual(db.execute("pragma user_version").fetchone()[0], 2)
            cols = [r[1] for r in db.execute("pragma table_info(profiles)")]
            self.assertIn("name", cols)
            self.assertIn("credential", cols)
            seed = db.execute("SELECT name, credential FROM profiles WHERE id=1").fetchone()
            self.assertEqual(seed["name"], "")
            self.assertIsNone(seed["credential"])

    def test_two_profiles_start_at_day_one_independently(self):
        with transaction(self.path) as db:
            a = self.new_profile(db, "小明", "token-a")
            b = self.new_profile(db, "小明", "token-b")
            day_a = study.create_day(db, 5, "Asia/Shanghai", None, a)
            day_b = study.create_day(db, 5, "Asia/Shanghai", None, b)
            self.assertNotEqual(day_a, day_b)
            self.assertEqual(study.snapshot(db, day_a, a)["number"], 1)
            self.assertEqual(study.snapshot(db, day_b, b)["number"], 1)

    def test_visitor_cannot_read_another_profiles_day(self):
        with transaction(self.path) as db:
            a = self.new_profile(db, "A", "token-a")
            b = self.new_profile(db, "B", "token-b")
            day_a = study.create_day(db, 5, "Asia/Shanghai", None, a)
            with self.assertRaises(HTTPException) as ctx:
                study.get_day(db, day_a, b)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_progress_does_not_leak_between_profiles(self):
        with transaction(self.path) as db:
            a = self.new_profile(db, "A", "token-a")
            b = self.new_profile(db, "B", "token-b")
            day_a = study.create_day(db, 5, "Asia/Shanghai", None, a)
            study.action(db, day_a, Command(kind="flip", revision=0), profile=a)
            self.assertEqual(study.home(db, "Asia/Shanghai", a)["learned"], 1)
            self.assertEqual(study.home(db, "Asia/Shanghai", b)["learned"], 0)

    def test_resolve_matches_credential_hash(self):
        with transaction(self.path) as db:
            self.new_profile(db, "小明", "token-a")
        with transaction(self.path, write=False) as db:
            self.assertEqual(resolve(db, SimpleNamespace(cookies={COOKIE: "token-a"})),
                             {"id": 2, "name": "小明"})
            self.assertIsNone(resolve(db, SimpleNamespace(cookies={COOKIE: "wrong"})))
            self.assertIsNone(resolve(db, SimpleNamespace(cookies={})))

    def test_onboarding_response_and_material_ownership(self):
        lock = Lock()
        with patch("backend.main.threading", SimpleNamespace(Lock=lambda: lock)):
            app = make_app(self.path)

        async def request(method, path, data=None, cookie=None):
            headers = [(b"host", b"localhost"), (b"content-type", b"application/json")]
            if cookie:
                headers.append((b"cookie", cookie))
            messages = []

            async def receive():
                body = json.dumps(data).encode() if data is not None else b""
                return {"type": "http.request", "body": body}

            async def send(message):
                messages.append(message)

            await app({"type": "http", "asgi": {"version": "3.0"}, "method": method,
                       "scheme": "https", "root_path": "", "path": path,
                       "query_string": b"", "headers": headers}, receive, send)
            response = json.loads(b"".join(message.get("body", b"") for message in messages))
            set_cookie = dict(messages[0]["headers"]).get(b"set-cookie")
            return messages[0]["status"], response, set_cookie

        async def verify():
            status, anonymous, _ = await request("GET", "/api/home")
            self.assertEqual(status, 200)
            self.assertIsNone(anonymous["visitor"])
            self.assertEqual(anonymous["days"], [])
            bad = {"name": "小明", "timezone": "Wrong/Zone"}
            self.assertEqual((await request("POST", "/api/visitor", bad))[0], 422)
            with transaction(self.path, write=False) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM profiles").fetchone()[0], 1)
            cookies = [(await request("POST", "/api/visitor", {"name": "小明"}))[2] for _ in range(2)]
            self.assertIn(b"Secure", cookies[0])
            self.assertIn(b"HttpOnly", cookies[0])
            a, b = [cookie.split(b";")[0] for cookie in cookies]
            status, day, _ = await request("POST", "/api/days", {"count": 5, "timezone": "Asia/Shanghai"}, a)
            self.assertEqual(status, 200)
            with lock:
                path = f"/api/days/{day['id']}/materials"
                self.assertEqual((await request("POST", path, {}, b))[0], 404)

        asyncio.run(verify())


if __name__ == "__main__":
    unittest.main()
