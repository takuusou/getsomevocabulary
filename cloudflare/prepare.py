"""Prepare only public application assets and vocabulary for a Cloudflare Worker."""
import argparse
import base64
import csv
import gzip
import json
import shutil
import sqlite3
from pathlib import Path

from browser_speech import BROWSER_SPEECH_FILES, browser_voice_directory
from pronunciation import write_pronunciation

ROOT = Path(__file__).resolve().parents[1]
WORD_COLUMNS = "id,word,pos,meaning,ipa,example,example_zh,topic,ready"
SOURCE_NOTES = "https://github.com/takuusou/getsomevocabulary/blob/main/data/SOURCES.md"


def vocabulary(starter, source):
    if source:
        with sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True) as db:
            return db.execute(f"SELECT {WORD_COLUMNS} FROM words ORDER BY id").fetchall()
    return [(index, word["word"], word["pos"], word["meaning"], word["ipa"],
             word["example"], word["example_zh"], group["title"], 1)
            for index, (group, word) in enumerate(
                ((group, word) for group in starter for word in group["words"]), start=1)]


def write_attribution(source, destination):
    with sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True) as db:
        rows = db.execute("""SELECT w.word, s.source, s.raw
            FROM word_sources s JOIN words w ON w.id=s.word_id
            WHERE s.source IN ('Tatoeba · CC BY 2.0 FR', '本地词库缺项补充') ORDER BY w.word""").fetchall()
    with destination.open("w", encoding="utf-8", newline="") as file:
        export = csv.writer(file, delimiter="\t")
        export.writerow(("word", "license", "english_source", "english_author", "chinese_source", "chinese_author"))
        url = "https://tatoeba.org/en/sentences/show/"
        for word, label, raw in rows:
            entry = json.loads(raw)
            if label.startswith("Tatoeba"):
                if entry["english_id"]:
                    english, chinese = entry["english_id"], entry["mandarin_id"]
                    export.writerow((word, "CC BY 2.0 FR", url + str(english), entry["english_author"],
                                     url + str(chinese) if chinese else "", entry["mandarin_author"]))
            elif entry.get("example_source", "").startswith("Tatoeba #"):
                sentence, author, translation = entry["example_source"].split(" · ", 2)
                export.writerow((word, "CC BY 2.0 FR", url + sentence.removeprefix("Tatoeba #"),
                                 author, translation, ""))


def prepare(destination, source, pronunciation_model):
    frontend = ROOT / "frontend/dist"
    if not (frontend / "index.html").is_file():
        raise SystemExit("请先在 frontend 运行 npm run build。")
    browser_voice = browser_voice_directory(pronunciation_model)
    if any(not (browser_voice / name).is_file() for name in BROWSER_SPEECH_FILES):
        raise SystemExit("请先用 cloudflare/browser_speech.py 准备全文朗读资源。")
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise SystemExit("请选择一个空目录，避免旧文件一起打包。")
    (destination / "backend").mkdir()
    for name in ("__init__.py", "content.py", "db.py", "main.py", "study.py"):
        shutil.copy2(ROOT / "backend" / name, destination / "backend" / name)
    for name in ("worker.py", "pyproject.toml", "wrangler.toml"):
        shutil.copy2(ROOT / "cloudflare" / name, destination / name)
    shutil.copytree(frontend, destination / "assets")
    notes = f"getsomevocabulary 词库来源\n{SOURCE_NOTES}\n"
    notes += (
        "朗读音频（合成）：Piper Cori，录音 Cori Samuel，Hi-Fi TTS（NVIDIA），CC BY 4.0。\n"
        "https://huggingface.co/rhasspy/piper-voices/blob/cf910fb/en/en_GB/cori/medium/MODEL_CARD\n"
        "https://www.openslr.org/109/ · https://creativecommons.org/licenses/by/4.0/\n"
        "全文朗读组件及来源见 /pronunciation/browser/LICENSES.txt。\n"
    )
    if source:
        write_attribution(source, destination / "assets/tatoeba-attribution.tsv")
        notes += "Tatoeba 例句署名见 /tatoeba-attribution.tsv。\n"
    (destination / "assets/vocabulary-sources.txt").write_text(notes, encoding="utf-8")
    starter = json.loads((ROOT / "data/starter.json").read_text(encoding="utf-8"))
    migrations = [path.read_text(encoding="utf-8") for path in sorted((ROOT / "backend/migrations").glob("*.sql"))]
    words = vocabulary(starter, source)
    write_pronunciation(destination / "assets", words, pronunciation_model)
    browser_assets = destination / "assets/pronunciation/browser"
    browser_assets.mkdir()
    for name in BROWSER_SPEECH_FILES:
        shutil.copyfile(browser_voice / name, browser_assets / name)
    compressed = gzip.compress(json.dumps(words, ensure_ascii=False).encode(), mtime=0)
    with (destination / "worker_data.py").open("w", encoding="utf-8") as file:
        file.write(f"STARTER = {starter!r}\nMIGRATIONS = {migrations!r}\nSEED = {base64.b64encode(compressed)!r}\n")
    print(f"已准备 {len(words)} 个词条。打包范围仅含网页、应用代码、结构迁移和词汇字段。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--vocabulary-db", type=Path, help="可选。只读导出指定 SQLite 的词汇字段")
    parser.add_argument("--pronunciation-model", type=Path, required=True, help="用本地 Cori 模型生成单词和例句的 MP3")
    args = parser.parse_args()
    prepare(args.destination, args.vocabulary_db, args.pronunciation_model)
