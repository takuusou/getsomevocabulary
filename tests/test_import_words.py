import bz2
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.db import ROOT, initialize, transaction
from backend.enrich_words import COMPLETION_SOURCE, TATOEBA_SOURCE, enrich, fill_saved_fields, write_sources
from backend.import_words import parse_pages


class PdfImportTest(unittest.TestCase):
    def test_saved_fields_fill_only_matching_missing_data(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "vocabulary.sqlite"
            data = Path(directory) / "filled.tsv"
            data.write_text(
                "word\tipa\tipa_source\texample\texample_zh\texample_source\n"
                "abeyance\t/əˈbeɪəns/\t示例音标\tThe plan is in abeyance.\t这项计划暂时搁置。\t示例译文\n"
                "renewable\t/other/\t示例音标\tWe use renewable energy.\t我们使用可再生能源。\t示例译文\n",
                encoding="utf-8",
            )
            initialize(database)
            with transaction(database) as db:
                db.executemany("INSERT INTO words(word,pos,meaning,ipa,example) VALUES(?,?,?,?,?)", [
                    ("abeyance", "n.", "搁置", "", "The plan is in abeyance."),
                    ("renewable", "adj.", "可再生的", "/rɪˈnjuːəbəl/", "They invested in renewable energy."),
                ])
                fill_saved_fields(db, data)
                fill_saved_fields(db, data)
                result = db.execute("""SELECT ipa,example,example_zh,ready FROM words
                    WHERE word IN ('abeyance','renewable') ORDER BY word""").fetchall()
                self.assertEqual([tuple(row) for row in result], [
                    ("/əˈbeɪəns/", "The plan is in abeyance.", "这项计划暂时搁置。", 0),
                    ("/rɪˈnjuːəbəl/", "They invested in renewable energy.", "", 0),
                ])
                source = db.execute("SELECT raw FROM word_sources WHERE source=?", (COMPLETION_SOURCE,)).fetchall()
                self.assertEqual(len(source), 1)
                self.assertEqual(json.loads(source[0]["raw"])["example_source"], "示例译文")

    def test_adverb_abbreviation_preserves_original_entry(self):
        entries, warnings = parse_pages(["22. principally ad.主要,大抵"])
        self.assertEqual(warnings, [])
        self.assertEqual(entries, [(22, "principally ad.主要,大抵", "principally", "adv.", "主要,大抵")])

    def test_number_on_its_own_line_and_wrapped_gloss(self):
        entries, warnings = parse_pages(["1\nharbour n. 港\n口\n2\nregion n. 地区"])
        self.assertEqual(warnings, [])
        self.assertEqual([(n, word) for n, _, word, _, _ in entries], [(1,"harbour"),(2,"region")])
        self.assertEqual(entries[0][-1], "港口")

    def test_reads_compound_parts_of_speech_and_abbreviated_headwords(self):
        entries, warnings = parse_pages([
            "27  prey  vi./n. 捕食;被捕食的动物\n"
            "28  oh  int. 喂\n"
            "29  p.m.  n.下午,午后\n"
            "30  amid (=amidst) prep. 在...当中\n"
            "31  A.M. (缩)上午\n"
            "32  crawl vi,爬行\n"
            "33  manuscript n."
        ])
        self.assertEqual(
            [(n, word, pos, meaning) for n, _, word, pos, meaning in entries],
            [
                (27, "prey", "vi./n.", "捕食;被捕食的动物"),
                (28, "oh", "interj.", "喂"),
                (29, "p.m.", "n.", "下午,午后"),
                (30, "amid", "prep.", "在...当中"),
                (31, "a.m.", "abbr.", "(缩)上午"),
                (32, "crawl", "vi.", "爬行"),
            ],
        )
        self.assertEqual([item["number"] for item in warnings], [33])

    def test_enrichment_preserves_reviewed_words_and_attributes_candidates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "vocabulary.sqlite"
            initialize(database)
            with transaction(database) as db:
                original = tuple(db.execute("SELECT * FROM words WHERE word='campus'").fetchone())
                word_id = db.execute("""INSERT INTO words(word,pos,meaning,example,example_zh)
                    VALUES('renewable','adj.','可再生的',?,?)""",
                    ("The school was able to invest in renewable energy after receiving a grant.", "学校获得拨款后投资了可再生能源。")
                ).lastrowid
                db.execute("INSERT INTO word_sources VALUES(?,?,?,?)",
                           (TATOEBA_SOURCE, word_id, '{"english_id": 99}', word_id))
                db.execute("INSERT INTO words(word,pos,meaning) VALUES('polish','vt.','打磨')")
            ipa = root / "en_UK.txt"
            ipa.write_text("campus\t/replaced/\nrenewable\t/rɪˈnjuːəbəl/\n", encoding="utf-8")
            wikipron = root / "eng_latn_uk_broad.tsv"
            wikipron.write_text("Polish\tp ə ʊ l ɪ ʃ\npolish\tp ɒ l ɪ ʃ\n", encoding="utf-8")
            english = root / "eng.bz2"
            english.write_bytes(bz2.compress(
                "1\teng\tOur campus is not that big.\tother\t\\N\t2024\n"
                "2\teng\tThe school invested in renewable energy.\twriter\t\\N\t2024\n"
                "3\teng\tThe equipment uses a renewable energy supply in winter.\tother\t\\N\t2024\n"
                "5\teng\tHe wanted to learn Polish.\tother\t\\N\t2024\n"
                "6\teng\tUse a soft cloth to polish the wood.\tother\t\\N\t2024\n".encode()
            ))
            mandarin = root / "cmn.bz2"
            mandarin.write_bytes(bz2.compress(
                "4\tcmn\t学校投资了可再生能源。\ttranslator\t\\N\t2024\n"
                "7\tcmn\t他想学波兰语。\ttranslator\t\\N\t2024\n".encode()
            ))
            links = root / "cmn-en.xml.gz"
            links.write_bytes(gzip.compress(
                b'<cesAlign><linkGrp fromDoc="cmn/data.xml.gz" toDoc="en/data.xml.gz">'
                b'<link xtargets="4;2"/><link xtargets="7;5"/></linkGrp></cesAlign>'
            ))
            reviewed = root / "reviewed.json"
            reviewed.write_text(json.dumps([{
                "word": "sustainable", "pos": "adj.", "meaning": "可持续的", "ipa": "/səˈsteɪnəbəl/",
                "example": "The city invests in sustainable transport.", "example_zh": "这座城市投资可持续交通。",
                "source": "test fixture",
            }], ensure_ascii=False), encoding="utf-8")
            args = (database, reviewed, ipa, english, mandarin, links)
            first = enrich(*args, wikipron=wikipron)
            self.assertEqual(enrich(*args, wikipron=wikipron), first)
            with transaction(database, write=False) as db:
                self.assertEqual(tuple(db.execute("SELECT * FROM words WHERE word='campus'").fetchone()), original)
                candidate = db.execute("SELECT ipa,example,example_zh,ready FROM words WHERE word='renewable'").fetchone()
                self.assertEqual(tuple(candidate), (
                    "/rɪˈnjuːəbəl/", "The school invested in renewable energy.", "学校投资了可再生能源。", 0,
                ))
                self.assertEqual(db.execute("SELECT ready FROM words WHERE word='sustainable'").fetchone()[0], 1)
                polish = db.execute("SELECT ipa,example FROM words WHERE word='polish'").fetchone()
                self.assertEqual(tuple(polish), ("/pɒlɪʃ/", "Use a soft cloth to polish the wood."))
                self.assertEqual(db.execute("""SELECT count(*) FROM word_sources s JOIN words w ON s.word_id=w.id
                    WHERE w.word='renewable'""").fetchone()[0], 2)
            report = root / "sources.tsv"
            write_sources(database, report)
            self.assertIn("/show/2\twriter\thttps://tatoeba.org/en/sentences/show/4\ttranslator", report.read_text())
            self.assertNotIn("/show/99", report.read_text())

    def test_reviewed_example_refresh_requires_matching_previous_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "vocabulary.sqlite"
            current = ROOT / "data/supplement.json"
            previous = root / "previous.json"
            rows = json.loads(current.read_text())
            for row in rows:
                row["example"] = f'Read the example containing the word {row["word"]}.'
                row["example_zh"] = "请读包含这个单词的例句。"
            previous.write_text(json.dumps(rows), encoding="utf-8")
            enrich(database, previous)
            with transaction(database) as db:
                db.execute("UPDATE words SET example='We can sustain these efforts.' WHERE word='sustain'")
            enrich(database, current)
            with transaction(database, write=False) as db:
                self.assertEqual(db.execute("SELECT example FROM words WHERE word='sustainable'").fetchone()[0],
                                 "The city invests in sustainable transport.")
                self.assertEqual(db.execute("SELECT example FROM words WHERE word='sustain'").fetchone()[0],
                                 "We can sustain these efforts.")
