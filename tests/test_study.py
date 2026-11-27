import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import study
from backend.db import initialize, transaction
from backend.main import Command
from backend.study import action, create_day, home, snapshot


class StudyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "study.sqlite"
        initialize(self.path)

    def test_first_day_is_randomly_drawn_once(self):
        with transaction(self.path) as db:
            first = create_day(db, 20, "Asia/Shanghai", None)
        with transaction(self.path) as db:
            self.assertEqual(create_day(db, 5, "Asia/Shanghai", None), first)
            state = snapshot(db, first)
        self.assertEqual(state["number"], 1)
        self.assertEqual(len({w["word"] for w in state["words"]}), 20)

    def test_revisiting_a_flipped_card_counts_it_once(self):
        with transaction(self.path) as db:
            day = create_day(db, 2, "Asia/Shanghai", None)
            action(db, day, Command(kind="flip", revision=0))
        with transaction(self.path) as db:
            self.assertEqual(snapshot(db, day)["flipped"], 1)
            self.assertEqual(home(db, "Asia/Shanghai")["learned"], 1)
            action(db, day, Command(kind="move", index=1, revision=1))
            self.assertEqual(home(db, "Asia/Shanghai")["learned"], 1)
            action(db, day, Command(kind="move", index=0, revision=2))
            self.assertEqual(snapshot(db, day)["cursor"], 0)
            self.assertEqual(home(db, "Asia/Shanghai")["learned"], 2)

    def test_legacy_cursor_at_last_card_can_continue_without_ratings(self):
        with transaction(self.path) as db:
            day = create_day(db, 3, "Asia/Shanghai", None)
            db.execute("UPDATE days SET cursor=2 WHERE id=?", (day,))
            action(db, day, Command(kind="next", revision=0))
            self.assertEqual(snapshot(db, day)["stage"], "recognition")
            self.assertEqual(home(db, "Asia/Shanghai")["learned"], 3)

    @patch.dict("os.environ", IELTS_CONTENT_MODE="demo")
    def test_new_study_uses_today_count_after_an_unfinished_day(self):
        yesterday = datetime(2026, 11, 25, 15, 59, tzinfo=timezone.utc)
        today = datetime(2026, 11, 25, 16, 0, tzinfo=timezone.utc)
        tz = "Asia/Shanghai"
        with patch.object(study, "now", return_value=yesterday) as clock, transaction(self.path) as db:
            old = create_day(db, 10, tz, None)

            def advance(kind, **kwargs):
                revision = study.get_day(db, old)["revision"]
                action(db, old, Command(kind=kind, revision=revision, **kwargs))

            for index in range(1, 10):
                advance("move", index=index)
            advance("next")
            questions = snapshot(db, old)["questions"]
            for question in questions:
                advance("answer", index=question["id"], value=question["options"][0])
                advance("next")
            unit = study.content.generate("demo", study.words_for(db, old), study.pool(db), [q["prompt"] for q in questions])
            study.stored_unit(db, old, 0, unit)
            question = study.current_question(db, study.get_day(db, old))
            advance("answer", index=question["id"], value=unit.reading[0].options[0])
            before = snapshot(db, old)
            answered = len(questions) + 1
            self.assertEqual(len(before["passages"]), 1)
            self.assertEqual(sum(q["response"] is not None for q in before["questions"]), answered)
            self.assertEqual(create_day(db, 5, tz, None), old)

            clock.return_value = today
            with self.assertRaises(HTTPException) as late:
                action(db, old, Command(kind="next", revision=before["revision"]))
            self.assertEqual(late.exception.status_code, 409)
            self.assertEqual(snapshot(db, old), before)
            with self.assertRaises(HTTPException):
                create_day(db, 100, tz, None)
            self.assertEqual(snapshot(db, old), before)
            new = snapshot(db, create_day(db, 5, tz, old))
            self.assertNotEqual(new["id"], old)
            self.assertEqual((new["date"], new["stage"], len(new["words"])), ("2026-11-26", "cards", 5))
            self.assertTrue({word["id"] for word in new["words"]}.isdisjoint(w["id"] for w in before["words"]))
            self.assertEqual(create_day(db, 7, tz, None), new["id"])
            archived = snapshot(db, old)
            for field in ("date", "words", "passages", "questions"):
                self.assertEqual(archived[field], before[field])
            history = home(db, tz)["days"]
            self.assertEqual([d["date"] for d in history], ["2026-11-26", "2026-11-25"])
            self.assertIsNone(history[1]["completed_at"])
            self.assertEqual(history[1]["correct"] + history[1]["wrong"], answered)

    def test_same_date_resume_uses_the_current_browser_timezone(self):
        before_midnight = datetime(2026, 11, 25, 15, 59, tzinfo=timezone.utc)
        after_midnight = datetime(2026, 11, 25, 16, 0, tzinfo=timezone.utc)
        with patch.object(study, "now", return_value=before_midnight) as clock, transaction(self.path) as db:
            day = create_day(db, 10, "Asia/Shanghai", None)
            clock.return_value = after_midnight
            timezone_name = "America/Los_Angeles"
            self.assertEqual(create_day(db, 5, timezone_name, None), day)
            action(db, day, Command(kind="flip", revision=0), timezone_name)
            self.assertEqual(snapshot(db, day)["flipped"], 1)
