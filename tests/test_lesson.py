import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import content, study
from backend.db import initialize, starter, transaction
from backend.main import Command


class LessonTest(unittest.TestCase):
    def test_imported_word_without_supplement_is_available_for_learning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "study.sqlite"
            initialize(path)
            with transaction(path) as db:
                previous = study.home(db, "Asia/Shanghai")["available"]
                db.execute("INSERT INTO words(word,pos,meaning) VALUES('bookcase','n.','书柜')")
                self.assertEqual(study.home(db, "Asia/Shanghai")["available"], previous + 1)
                day = study.create_day(db, previous + 1, "Asia/Shanghai", None)
                word = next(w for w in study.words_for(db, day) if w["word"] == "bookcase")
                self.assertEqual((word["meaning"], word["ipa"], word["example"], word["ready"]), ("书柜", "", "", 0))
                pool = study.pool(db)
                recognition = content.recognition([word], pool)[0]
                self.assertIn("bookcase", recognition.prompt)
                self.assertEqual(recognition.answer, "书柜")
                self.assertEqual(len(recognition.options), 4)
                unit = content.generate("demo", [word], pool, [recognition.prompt])
                self.assertEqual(unit.forms, {"bookcase": "bookcase"})
                self.assertEqual(len(unit.reading), 5)
                self.assertIn("书柜", unit.final[0].prompt)
                self.assertEqual(unit.final[0].answer, "bookcase")

    def test_second_batch_uses_remaining_reading_question(self):
        groups = starter()
        pool = [dict(word, topic=g["title"]) for g in groups for word in g["words"]]
        questions = groups[0]["reading"]
        used = [q["prompt"] for q in questions[:-1]]
        with patch.object(content.random, "sample", side_effect=lambda items, n: items[:n]):
            unit = content.generate("demo", pool[8:10], pool, used, reading_count=1)
        self.assertEqual([q.prompt for q in unit.reading], [questions[-1]["prompt"]])

    def test_partially_saved_legacy_lesson_keeps_its_original_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "study.sqlite"
            initialize(path)
            with transaction(path) as db:
                day = study.create_day(db, 20, "Asia/Shanghai", None)
                words = study.words_for(db, day)
                first, second = study.topic_batches(words)
                pool = study.pool(db)
                study.stored_unit(db, day, 0, content.generate("demo", first, pool, [], reading_count=3))
                initial = study.snapshot(db, day)
                self.assertFalse(initial["prepared"])
                used = [q["prompt"] for q in initial["questions"]]
            with transaction(path) as db:
                groups, legacy = study.material_groups(db, day, words)
                self.assertTrue(legacy)
                self.assertEqual(groups, [first, second])
                study.stored_unit(db, day, 1, content.generate("demo", second, pool, used, reading_count=3))
                finished = study.snapshot(db, day)
                self.assertTrue(finished["prepared"])
                self.assertEqual(finished["passages"][0], initial["passages"][0])
                self.assertEqual(sum(q["stage"] == "reading" for q in finished["questions"]), 6)

    def test_imported_target_keeps_its_reviewed_example(self):
        word = dict(word="study", pos="v.", meaning="学习", topic="",
            example="We study English every day.", example_zh="我们每天学习英语。")
        unit = content.generate("demo", [word], [word], [])
        self.assertIn(word["example"], unit.text)
        self.assertIn(word["example_zh"], unit.translation)
        self.assertEqual(len(unit.reading), 5)

    def test_imported_day_reading_covers_target_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "study.sqlite"
            initialize(path)
            with transaction(path) as db:
                imported = [
                    ("zzvice", "罪恶", "They called it a zzvice in the report."),
                    ("zzfiddle", "提琴", "He played the zzfiddle all night."),
                    ("zznote", "笔记", "She wrote a zznote on the board."),
                    ("zzsoftly", "温柔地", "She sang zzsoftly."),
                    ("zzgarden", "花园", "She grows roses in her zzgarden."),
                ]
                for word, meaning, example in imported:
                    db.execute("INSERT INTO words(word,pos,meaning,example,topic,ready) VALUES(?,?,?,?,?,0)",
                               (word, "n.", meaning, example, ""))
                pool = study.pool(db)
                words = [dict(r) for r in db.execute("SELECT * FROM words WHERE topic=''")]
                unit = content.generate("demo", words, pool, [], reading_count=5)
            self.assertEqual(len(unit.reading), 5)
            self.assertEqual({q.answer for q in unit.reading}, {m for _, m, _ in imported})
            for q in unit.reading:
                self.assertTrue(q.evidence in unit.text)

    def test_small_and_mixed_reading_uses_the_imported_target(self):
        group = starter()[0]
        pool = [dict(word, topic=group["title"]) for word in group["words"]]
        imported = dict(word="sustainable", pos="adj.", meaning="可持续的", topic="", ready=1,
            example="The city invests in sustainable transport.", example_zh="城市投资可持续交通。")
        for words in ([imported], [pool[0], imported]):
            with self.subTest(count=len(words)):
                unit = content.generate("demo", words, pool, [])
                self.assertEqual(len(unit.reading), 5)
                self.assertIn(imported["example"], unit.text)
                self.assertTrue(any(q.answer == imported["meaning"] and q.evidence == imported["example"]
                                    for q in unit.reading))

    def test_legacy_imported_reading_without_examples_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "study.sqlite"
            initialize(path)
            with transaction(path) as db:
                for word, meaning in (("zzvice", "罪恶"), ("zzfiddle", "提琴"), ("zznote", "笔记")):
                    db.execute("INSERT INTO words(word,pos,meaning,topic,ready) VALUES(?,?,?,?,0)",
                               (word, "n.", meaning, ""))
                pool = study.pool(db)
                words = [dict(r) for r in db.execute("SELECT * FROM words WHERE topic=''")]
                unit = content.generate("demo", words, pool, [], reading_count=3)
            self.assertEqual(len(unit.reading), 3)
            for q in unit.reading:
                self.assertTrue(q.evidence in unit.text)

    def test_generation_retries_timeout_or_invalid_json_twice(self):
        group = starter()[0]
        words = [dict(w, topic=group["title"]) for w in group["words"][:2]]
        for failure in (TimeoutError(), ValueError("invalid JSON")):
            with self.subTest(failure=type(failure)), patch.object(content, "request_json", side_effect=failure) as request:
                with self.assertRaises(content.ContentError):
                    content.generate("deepseek", words, words, [])
                self.assertEqual(request.call_count, 2)

    @patch.dict("os.environ", IELTS_CONTENT_MODE="demo")
    def test_demo_lesson_and_next_day(self):
        for count in (1, 5, 10, 20, 40, 100):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "study.sqlite"
                initialize(path)
                with transaction(path) as db:
                    if count == 100:
                        db.executemany("INSERT INTO words(word,pos,meaning,example,example_zh,ready) VALUES(?,?,?,?,?,1)",
                            [(f"testword{i}", "n.", f"测试词{i}",
                                f"The researcher recorded testword{i} in a report after comparing the results from several independent trials and checking them against earlier observations. "
                                "She also shared her notes with colleagues who wanted to see whether similar results would appear in other regions.",
                                f"研究人员比较了多项独立试验的结果并与早期观察核对后，在报告中记录了测试词{i}。") for i in range(45)])
                    day = study.create_day(db, count, "Asia/Shanghai", None)
                    def act(kind, **kwargs):
                        revision = study.get_day(db, day)["revision"]
                        study.action(db, day, Command(kind=kind, revision=revision, **kwargs))

                    for index in range(1, count):
                        act("move", index=index)
                    act("next")
                    for stage in ("recognition", "reading", "final"):
                        if stage == "reading":
                            words = study.words_for(db, day)
                            groups, legacy = study.material_groups(db, day, words)
                            self.assertFalse(legacy)
                            self.assertEqual(groups, [words])
                            self.assertFalse(study.snapshot(db, day)["prepared"])
                            used = [q["prompt"] for q in study.snapshot(db, day)["questions"]]
                            final_batches = list(study.topic_batches(words))
                            final_count = sum(math.ceil(len(batch) / content.FINAL_PER) for batch in final_batches)
                            unit = content.generate("demo", words, study.pool(db), used, final_batches=final_batches)
                            study.stored_unit(db, day, 0, unit)
                            self.assertTrue(study.snapshot(db, day)["prepared"])
                        while study.get_day(db, day)["stage"] == stage:
                            state = study.snapshot(db, day)
                            question = [q for q in state["questions"] if q["stage"] == stage][state["cursor"]]
                            answer = question["options"][0] if question["options"] else "practice"
                            act("answer", index=question["id"], value=answer)
                            act("next")
                    finished = study.snapshot(db, day)
                    self.assertEqual(finished["stage"], "done")
                    completed = study.home(db, "Asia/Shanghai")["latest"]["completed_at"]
                    self.assertIsNotNone(completed)
                    with self.assertRaises(HTTPException):
                        act("next")
                    self.assertEqual(study.home(db, "Asia/Shanghai")["latest"]["completed_at"], completed)
                    self.assertEqual(len(finished["passages"]), 1)
                    passage = finished["passages"][0]
                    self.assertEqual(set(passage["forms"]), {w["word"] for w in finished["words"]})
                    questions = finished["questions"]
                    expected = {
                        "recognition": math.ceil(count / content.RECOGNITION_PER),
                        "reading": 5,
                        "final": final_count,
                    }
                    for stage, size in expected.items():
                        self.assertEqual(sum(q["stage"] == stage for q in questions), size)
                    self.assertEqual(len({q["prompt"] for q in questions}), len(questions))
                    for q in (q for q in questions if q["stage"] == "reading"):
                        self.assertEqual(q["passage"], passage["id"])
                        self.assertIn(q["evidence"], passage["body"])
                with transaction(path) as db:
                    self.assertEqual(study.snapshot(db, day), finished)
                    self.assertTrue(all(q["response"] is not None for q in finished["questions"]))
                    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
                    with patch.object(study, "now", return_value=tomorrow):
                        with self.assertRaises(HTTPException):
                            study.create_day(db, 5, "Asia/Shanghai", day + 1)
                        reviewed = day if count in (5, 20) else None
                        next_day = study.create_day(db, 5, "Asia/Shanghai", reviewed)
                        other_choice = day if reviewed is None else None
                        self.assertEqual(study.create_day(db, 5, "Asia/Shanghai", other_choice), next_day)
                    review = db.execute("SELECT previous FROM reviews WHERE day=?", (next_day,)).fetchone()
                    self.assertEqual(review["previous"] if review else None, reviewed)
                    first = {w["id"] for w in finished["words"]}
                    self.assertTrue(first.isdisjoint(w["id"] for w in study.words_for(db, next_day)))

    def test_ai_rejects_missing_word_unfounded_questions_and_incomplete_json(self):
        pool = [dict(w,topic=g["title"]) for g in starter() for w in g["words"]]
        words = pool[:5]
        unit = content.demo_unit(words,pool,[])
        no_word = unit.model_copy(deep=True)
        no_word.forms.pop(words[0]["word"])
        bad_quote = unit.model_copy(deep=True)
        bad_quote.reading[0].evidence = "This sentence is absent."
        too_few_questions = unit.model_copy(deep=True)
        too_few_questions.reading.pop()
        for raw in ({}, no_word.model_dump(), bad_quote.model_dump(), too_few_questions.model_dump()):
            with self.subTest(raw=list(raw)), patch.object(content,"request_json",return_value=raw) as request:
                with self.assertRaises(content.ContentError):
                    content.generate("deepseek",words,pool,[])
                self.assertEqual(request.call_count,2)

    def test_ai_retries_a_semantically_ambiguous_lesson(self):
        pool = [dict(w,topic=g["title"]) for g in starter() for w in g["words"]]
        words = pool[:5]
        valid = content.demo_unit(words,pool,[]).model_dump()
        replies = [valid,{"issues":["Two answers fit the context."]},valid,{"issues":[]}]
        with patch.object(content,"request_json",side_effect=replies) as request:
            accepted = content.generate("deepseek",words,pool,[])
        self.assertEqual(accepted.model_dump(),valid)
        self.assertEqual(request.call_args_list[0].args[1]["reading_count"], 5)
