"""Fill vocabulary fields and shorten corpus examples using local, attributed sources."""
import argparse
import bz2
from collections import defaultdict
import csv
import gzip
import hashlib
from itertools import islice
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from .content import contains
from .db import DATABASE, ROOT, initialize, transaction
from .import_words import reviewed_file

IPA_SOURCE = "https://github.com/open-dict-data/ipa-dict"
WIKIPRON_SOURCE = "https://github.com/CUNY-CL/wikipron"
TATOEBA_SOURCE = "Tatoeba · CC BY 2.0 FR"
ORIGINAL_EXAMPLE_SOURCE = "项目原创短例句"
COMPLETION_SOURCE = "本地词库缺项补充"
TOKEN = re.compile(r"[a-z]+(?:[.'’/-][a-z]+)*\.?", re.I | re.ASCII)
HAN_PHRASE = re.compile(r"[\u3400-\u9fff]{2,}")
IPA_VARIANTS = re.compile(r"/[^/\r\n]+/(?:,\s*/[^/\r\n]+/)*")
MAX_EXAMPLE_WORDS = 10
MAX_EXAMPLE_CHARS = 80


def read_ipa(path, source):
    data = path.read_bytes()
    entries = defaultdict(dict)
    for line_no, line in enumerate(data.decode("utf-8").splitlines(), 1):
        word, separator, pronunciation = line.partition("\t")
        if separator and source == WIKIPRON_SOURCE and pronunciation.strip():
            pronunciation = f"/{''.join(pronunciation.split())}/"
        if separator and IPA_VARIANTS.fullmatch(pronunciation):
            entries[word].setdefault(pronunciation, line_no)
    folded = {}
    for word in sorted(entries, key=lambda word: word != word.casefold()):
        folded.setdefault(word.casefold(), entries[word])
    return folded, hashlib.sha256(data).hexdigest()


def sentences(path, language):
    with bz2.open(path, "rt", encoding="utf-8") as archive:
        for line in archive:
            row = line.rstrip("\r\n").split("\t", 5)
            if len(row) == 6 and row[1] == language:
                yield int(row[0]), row[2], row[3]


def translation_links(archive_path, mandarin):
    links = defaultdict(set)
    with gzip.open(archive_path, "rb") as archive:
        for group in ElementTree.parse(archive).getroot().findall("linkGrp"):
            if not group.attrib["fromDoc"].startswith("cmn/") or not group.attrib["toDoc"].startswith("en/"):
                raise ValueError("对齐文件须使用 OPUS Tatoeba 普通话到英语的 XML。")
            for link in group.findall("link"):
                chinese, english = link.attrib["xtargets"].split(";")
                if chinese.isdecimal() and english.isdecimal() and int(chinese) in mandarin:
                    links[int(english)].add(int(chinese))
    if not links:
        raise ValueError("对齐文件和普通话句子表没有匹配的编号。")
    return links


def matched_words(text, tokens, targets, phrases):
    for token in tokens:
        raw = token.group()
        value = raw.lower().replace("’", "'")
        same_case = raw == raw.lower()
        if value in targets:
            yield value, same_case
        plain = value.rstrip(".")
        if plain != value and plain in targets:
            yield plain, same_case
        for phrase in phrases.get(plain, ()):
            tail = token.start() + len(phrase)
            segment = text[token.start():tail]
            if segment.lower() == phrase and (tail == len(text) or not re.match(r"[a-z'-]", text[tail], re.I)):
                yield phrase, segment == phrase


def collect_examples(english_path, mandarin_path, links_path, targets):
    mandarin = {sid: (text, author) for sid, text, author in sentences(mandarin_path, "cmn")
                if len(text) <= 100 and HAN_PHRASE.search(text)}
    links = translation_links(links_path, mandarin)
    phrases = defaultdict(list)
    hints = {}
    for word, meaning in targets.items():
        if " " in word:
            phrases[word.split()[0]].append(word)
        hints[word] = [part for part in HAN_PHRASE.findall(meaning) if len(part) <= 8]
    best = {}
    for sid, text, author in sentences(english_path, "eng"):
        if not 9 <= len(text) <= MAX_EXAMPLE_CHARS or text[-1] not in ".?!" or HAN_PHRASE.search(text):
            continue
        tokens = list(islice(TOKEN.finditer(text), MAX_EXAMPLE_WORDS + 1))
        if not 3 <= len(tokens) <= MAX_EXAMPLE_WORDS:
            continue
        # Prefer short declarative examples that do not rely on a named speaker.
        quality = -abs(len(tokens) - 7) - 2 * (text[-1] != ".") - 2 * bool(re.search(r"\b(?:Tom|Mary)\b", text))
        for word, same_case in set(matched_words(text, tokens, targets, phrases)):
            translated = max(
                ((sum(part in mandarin[other][0] for part in hints[word]), -len(mandarin[other][0]), -other)
                 for other in links.get(sid, ())),
                default=(0, 0, 0),
            )
            other = -translated[2]
            # Lowercase usage distinguishes common words from names such as Polish.
            score = (same_case, bool(other), translated[0], quality, -sid)
            if word in best and score <= best[word][0]:
                continue
            chinese, chinese_author = mandarin[other] if other else ("", "")
            source = {"english_id": sid, "english_author": author, "mandarin_id": other or None,
                      "mandarin_author": chinese_author or None}
            best[word] = (score, text, chinese, source)
    return best


def original_examples():
    examples = {}
    with (ROOT / "data/short-examples.tsv").open(encoding="utf-8", newline="") as file:
        for word, english, chinese in csv.reader(file, delimiter="\t"):
            if word in examples or not contains(english, word) or not HAN_PHRASE.search(chinese) or (
                len(english) > MAX_EXAMPLE_CHARS or len(TOKEN.findall(english)) > MAX_EXAMPLE_WORDS
            ):
                raise ValueError(f"原创短例句的长度或内容有误：{word}")
            examples[word] = (None, english, chinese, None)
    return examples


def add_reviewed(db, words):
    for word in words.values():
        raw = json.dumps(word, ensure_ascii=False)
        # Refresh only examples that still match the previously imported supplement.
        updated = db.execute("""UPDATE words AS w SET example=:example, example_zh=:example_zh
            WHERE w.word=:word AND w.ready=1 AND (w.example!=:example OR w.example_zh!=:example_zh)
            AND EXISTS (SELECT 1 FROM word_sources s WHERE s.source=:source AND s.word_id=w.id
                AND json_valid(s.raw)
                AND json_extract(s.raw,'$.example')=w.example AND json_extract(s.raw,'$.example_zh')=w.example_zh)""",
            word)
        if updated.rowcount:
            db.execute("""UPDATE word_sources SET raw=? WHERE source=?
                AND word_id=(SELECT id FROM words WHERE word=?)""", (raw, word["source"], word["word"]))
        db.execute("""INSERT INTO words(word,pos,meaning,ipa,example,example_zh,ready)
            VALUES(:word,:pos,:meaning,:ipa,:example,:example_zh,1)
            ON CONFLICT(word) DO UPDATE SET pos=excluded.pos, meaning=excluded.meaning, ipa=excluded.ipa,
                example=excluded.example, example_zh=excluded.example_zh, ready=1
            WHERE words.ready=0""", word)
        db.execute("""INSERT OR IGNORE INTO word_sources
            SELECT ?, w.id, ?, w.id FROM words w WHERE w.word=? AND w.ipa=? AND w.example=?
            AND NOT EXISTS (SELECT 1 FROM word_sources s WHERE s.source=? AND s.word_id=w.id)""",
            (word["source"], raw, word["word"], word["ipa"], word["example"],
             word["source"]))


def candidate_rows(db):
    return db.execute("""SELECT w.id, w.word, w.meaning, w.ipa, w.example, w.example_zh, s.raw AS corpus_source
        FROM words w LEFT JOIN word_sources s ON s.source=? AND s.original_no=w.id AND s.word_id=w.id
        WHERE w.ready=0""", (TATOEBA_SOURCE,)).fetchall()


def needs_short_example(row):
    example = row["example"]
    if not example:
        return True
    if row["corpus_source"] is None or (
        len(example) <= MAX_EXAMPLE_CHARS and len(TOKEN.findall(example)) <= MAX_EXAMPLE_WORDS
    ):
        return False
    source = json.loads(row["corpus_source"])
    return source.get("example", example) == example and source.get("example_zh", row["example_zh"]) == row["example_zh"]


def fill_candidates(db, pronunciations, examples):
    for row in candidate_rows(db):
        word_id, word = row["id"], row["word"]
        if not row["ipa"] and word in pronunciations:
            source, variants = pronunciations[word]
            db.execute("UPDATE words SET ipa=? WHERE id=?", (", ".join(variants), word_id))
            db.executemany("INSERT OR IGNORE INTO word_sources VALUES(?,?,?,?)",
                           [(source, line, ipa, word_id) for ipa, line in variants.items()])
        if word in examples and needs_short_example(row):
            _, text, chinese, source = examples[word]
            if row["example_zh"] and not chinese:
                continue
            db.execute("UPDATE words SET example=?,example_zh=? WHERE id=?", (text, chinese, word_id))
            content = {"example": text, "example_zh": chinese}
            if source is None:
                db.execute("DELETE FROM word_sources WHERE source=? AND original_no=? AND word_id=?",
                           (TATOEBA_SOURCE, word_id, word_id))
                provenance = ORIGINAL_EXAMPLE_SOURCE
            else:
                provenance = TATOEBA_SOURCE
                content.update(source)
            db.execute("""INSERT INTO word_sources VALUES(?,?,?,?)
                ON CONFLICT(source,original_no) DO UPDATE SET raw=excluded.raw""",
                       (provenance, word_id, json.dumps(content, ensure_ascii=False), word_id))


def fill_saved_fields(db, path=ROOT / "data/filled-vocabulary.tsv"):
    """Import the saved offline completions while preserving existing fields."""
    seen = set()
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            word, ipa = row["word"], row["ipa"]
            english, chinese = row["example"], row["example_zh"]
            invalid_ipa = ipa and (not row["ipa_source"] or not IPA_VARIANTS.fullmatch(ipa))
            invalid_example = (english or chinese) and (
                not english or not row["example_source"] or not HAN_PHRASE.search(chinese)
                or HAN_PHRASE.search(english) or len(english) > MAX_EXAMPLE_CHARS
                or len(TOKEN.findall(english)) > MAX_EXAMPLE_WORDS
            )
            if not word or word in seen or invalid_ipa or invalid_example:
                raise ValueError(f"补充资料有误：{word}")
            seen.add(word)
            current = db.execute("SELECT id,ipa,example,example_zh FROM words WHERE word=?", (word,)).fetchone()
            if current is None:
                continue
            fields = {}
            if ipa and not current["ipa"].strip():
                fields.update(ipa=ipa, ipa_source=row["ipa_source"])
            if english and not current["example_zh"].strip() and (not current["example"].strip() or current["example"] == english):
                fields.update(example=english, example_zh=chinese, example_source=row["example_source"])
            if not fields:
                continue
            word_id = current["id"]
            db.execute("UPDATE words SET ipa=?,example=?,example_zh=? WHERE id=?", (
                fields.get("ipa", current["ipa"]), fields.get("example", current["example"]),
                fields.get("example_zh", current["example_zh"]), word_id,
            ))
            db.execute("""INSERT INTO word_sources VALUES(?,?,?,?)
                ON CONFLICT(source,original_no) DO UPDATE SET raw=json_patch(word_sources.raw,excluded.raw)""",
                (COMPLETION_SOURCE, word_id, json.dumps(fields, ensure_ascii=False), word_id))


def enrich(path, reviewed, ipa_path=None, english=None, mandarin=None, links=None, *, wikipron=None):
    curated = reviewed_file(reviewed)
    examples = original_examples()
    pronunciations = {}
    for source_path, source, edition in (
        (ipa_path, IPA_SOURCE, "en_UK"), (wikipron, WIKIPRON_SOURCE, "eng_latn_uk_broad")
    ):
        if source_path:
            entries, checksum = read_ipa(source_path, source)
            for word, variants in entries.items():
                pronunciations.setdefault(word, (f"{source} {edition} sha256:{checksum}", variants))
    initialize(path)
    with transaction(path, write=False) as db:
        targets = {row["word"]: row["meaning"] for row in candidate_rows(db)
                   if row["word"] not in curated and row["word"] not in examples and needs_short_example(row)}
    if english and targets:
        examples.update(collect_examples(english, mandarin, links, targets))
    with transaction(path) as db:
        add_reviewed(db, curated)
        fill_candidates(db, pronunciations, examples)
        fill_saved_fields(db)
        return dict(db.execute("""SELECT count(*) AS total, sum(ipa!='') AS ipa,
            sum(example!='') AS examples, sum(example!='' AND example_zh!='') AS bilingual,
            sum(ready) AS ready FROM words""").fetchone())


def write_sources(path, report):
    with transaction(path, write=False) as db:
        rows = db.execute("""SELECT w.word, s.raw FROM words w JOIN word_sources s ON s.word_id=w.id
            WHERE s.source=? ORDER BY w.word""", (TATOEBA_SOURCE,)).fetchall()
    with report.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, delimiter="\t")
        writer.writerow(("word", "license", "english_source", "english_author", "mandarin_source", "mandarin_author"))
        for word, raw in rows:
            source = json.loads(raw)
            url = "https://tatoeba.org/en/sentences/show/"
            other = source["mandarin_id"]
            writer.writerow((word, "CC BY 2.0 FR", url + str(source["english_id"]), source["english_author"],
                             url + str(other) if other else "", source["mandarin_author"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", type=Path, default=ROOT / "data/supplement.json")
    parser.add_argument("--ipa", type=Path, help="ipa-dict en_UK.txt")
    parser.add_argument("--wikipron", type=Path, help="WikiPron eng_latn_uk_broad.tsv")
    parser.add_argument("--english", type=Path, help="Tatoeba eng_sentences_detailed.tsv.bz2")
    parser.add_argument("--mandarin", type=Path, help="Tatoeba cmn_sentences_detailed.tsv.bz2")
    parser.add_argument("--links", type=Path, help="OPUS Tatoeba cmn-en.xml.gz")
    args = parser.parse_args()
    if sum(item is not None for item in (args.english, args.mandarin, args.links)) not in (0, 3):
        parser.error("--english、--mandarin、--links 须一起提供")
    summary = enrich(DATABASE, args.reviewed, args.ipa, args.english, args.mandarin, args.links, wikipron=args.wikipron)
    write_sources(DATABASE, ROOT / "data/imports/例句来源.tsv")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
