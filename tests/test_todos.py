"""할 일 목록: 마감 해석, 중복 방지, 끝내기·지우기, 키로 연결, 아침 브리핑·주간 보고 반영, 뉴스→자료함 저장."""

from __future__ import annotations

import datetime as dt
import tempfile
import unittest

from core.assistant import Assistant
from core.briefing import BriefingService
from core.link_library import LinkLibrary
from core.todos import TodoStore
from core.weekly_report import build as weekly

TODAY = dt.date(2026, 12, 18)  # 금요일
NOW = dt.datetime(2026, 12, 18, 9, 0)


class Cal:
    def list(self, **k):
        return []


class TodoTests(unittest.TestCase):
    def setUp(self):
        self.store = TodoStore(tempfile.mkdtemp())

    def test_due_parsing_and_states(self):
        a = self.store.add("시안 3종 제출", "12/17", today=TODAY)
        b = self.store.add("주간 보고", "오늘", today=TODAY)
        c = self.store.add("자료 정리", "2026-12-22", today=TODAY)
        self.assertEqual((a["dueDate"], b["dueDate"], c["dueDate"]), ("2026-12-17", "2026-12-18", "2026-12-22"))
        res = self.store.list(TODAY)
        self.assertEqual([t["text"] for t in res["open"]], ["시안 3종 제출", "주간 보고", "자료 정리"])
        self.assertEqual([t["dueState"] for t in res["open"]], ["overdue", "today", ""])
        self.assertEqual((res["counts"]["overdue"], res["counts"]["today"]), (1, 1))

    def test_duplicates_done_delete(self):
        t = self.store.add("시안 제출")
        self.assertIsNone(self.store.add("시안  제출!"))
        with self.assertRaises(ValueError):
            self.store.add("x")
        self.store.update(t["id"], {"done": True})
        self.assertEqual(self.store.list()["counts"]["done"], 1)
        self.assertIsNotNone(self.store.add("시안 제출"))  # 끝낸 일과 같은 내용은 다시 넣을 수 있다
        self.assertTrue(self.store.delete(t["id"]))
        with self.assertRaises(KeyError):
            self.store.update("nope", {"done": True})

    def test_meeting_items(self):
        added = self.store.add_many([{"owner": "나", "task": "시안 3종 제출", "due": "금요일"}, {"task": ""}], "meeting", "캠페인 회의")
        self.assertEqual(len(added), 1)
        self.assertEqual((added[0]["source"], added[0]["ref"], added[0]["sourceLabel"]), ("meeting", "캠페인 회의", "회의"))

    def test_assistant_add_and_list(self):
        bot = Assistant(lambda: None, None, None, None, None, lambda: {})
        bot.todos = self.store
        r = bot.handle("금요일까지 시안 제출 할 일에 추가해줘", now=NOW)
        self.assertEqual(r["tool"], "add_todo")
        t = self.store.list()["open"][0]
        self.assertIn("시안 제출", t["text"])
        self.assertNotIn("추가", t["text"])
        self.assertTrue(t["dueDate"])
        r = bot.handle("남은 할 일 보여줘", now=NOW)
        self.assertEqual((r["tool"], r["cards"][0]["type"]), ("list_todos", "todos"))

    def test_briefing_and_weekly(self):
        self.store.add("시안 제출", "오늘", today=TODAY)
        done = self.store.add("회의록 정리")
        self.store.update(done["id"], {"done": True})
        b = BriefingService(tempfile.mkdtemp(), lambda: {"mails": []}, lambda: [], Cal())
        b.todos = self.store
        out = b.build(NOW)
        self.assertEqual(out["todos"][0]["text"], "시안 제출")
        self.assertIn("할 일 1건", out["summary"])
        r = weekly(NOW, Cal(), None, None, None, None, "", self.store)
        self.assertIn("회의록 정리 완료", r["body"])
        self.assertIn("시안 제출", r["body"])


class NewsToLinksTests(unittest.TestCase):
    def test_hint_skips_fetch(self):
        def no_fetch(url):
            raise AssertionError("뉴스 저장은 페이지를 다시 읽지 않아야 해요")

        lib = LinkLibrary(tempfile.mkdtemp(), lambda: None, fetcher=no_fetch)
        res = lib.add("https://news.google.com/rss/articles/abc", "관심 뉴스 · 생성형 AI",
                      hint={"title": "생성형 AI 개발자 채용 늘어", "source": "연합뉴스"})
        item = res["added"][0]
        self.assertEqual((item["title"], item["site"]), ("생성형 AI 개발자 채용 늘어", "연합뉴스"))
        self.assertEqual(item["category"], "채용·커리어")
        with self.assertRaises(Exception):
            lib.add("http://127.0.0.1/x", hint={"title": "내부"})["added"][0]


if __name__ == "__main__":
    unittest.main()
