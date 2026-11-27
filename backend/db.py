import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "data" / "vocabulary.sqlite"


@contextmanager
def transaction(path=DATABASE, *, write=True):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def starter():
    return json.loads((ROOT / "data/starter.json").read_text())


def initialize(path=DATABASE):
    with transaction(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        migrations = sorted((ROOT / "backend/migrations").glob("*.sql"))
        if version > len(migrations):
            raise RuntimeError("数据库版本高于程序，请使用匹配的程序版本。")
        for file in migrations[version:]:
            for statement in file.read_text().split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute(f"PRAGMA user_version={int(file.stem)}")
        if version == 0:
            for group in starter():
                db.executemany("""INSERT INTO words(word,pos,meaning,ipa,example,example_zh,topic,ready)
                    VALUES(:word,:pos,:meaning,:ipa,:example,:example_zh,:topic,1)""",
                    [dict(w, topic=group["title"]) for w in group["words"]])
