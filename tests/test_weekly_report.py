"""주간 보고: 이번 주 자료 모으기, AI 결과 검증, AI 없을 때 규칙 정리, 키로 연결."""

from __future__ import annotations

import datetime as dt
import unittest

from core.weekly_report import build, week_of_month, week_range

NOW = dt.datetime(2026, 12, 18, 16, 0)  # 금요일


class Cal:
    def list(self, month=""):
        return [{"date": "2026-12-15", "start": "10:00", "title": "거래처 미팅"},
                {"date": "2026-12-18", "start": "17:00", "title": "주간 회의"},
                {"date": "2026-12-22", "start": "14:00", "title": "시안 발표"},
                {"date": "2026-12-01", "start": "", "title": "지난달 일정"}]


class Meetings:
    def list(self):
        return [{"createdAt": "2026-12-16T15:00", "title": "캠페인 회의", "summary": ["시안 3종 준비"],
                 "decisions": ["예산 500만 원"], "actionItems": [{"owner": "나", "task": "시안 3종 제출", "due": "12/19"}]},
                {"createdAt": "2026-12-08T10:00", "title": "지난주 회의", "summary": [], "decisions": [], "actionItems": []}]


class Links:
    def list(self):
        return {"items": [{"addedAt": "2026-12-17T09:00", "title": "Figma 가이드", "category": "디자인"}]}


class AI:
    def __init__(self, payload):
        self.payload = payload

    def generate_json(self, system, user):
        self.user = user
        return self.payload, "fake"


class WeeklyTests(unittest.TestCase):
    def test_range(self):
        self.assertEqual(week_range(NOW), (dt.date(2026, 12, 14), dt.date(2026, 12, 18)))
        self.assertEqual(week_of_month(dt.date(2026, 12, 14)), 3)

    def test_rule_report(self):
        r = build(NOW, Cal(), Meetings(), Links(), lambda mon: [{"subject": "[시안 전달] 1차 시안"}], None, "김신입")
        self.assertFalse(r["usedAI"])
        self.assertTrue(r["subject"].startswith("[주간업무보고] 12월 3주차 (12/14~12/18)"))
        self.assertIn("김신입", r["subject"])
        body = r["body"]
        self.assertIn("캠페인 회의 참석", body)
        self.assertIn("메일 발송: [시안 전달] 1차 시안", body)
        self.assertIn("시안 발표", body)          # 다음 주 일정 → 차주 계획
        self.assertIn("시안 3종 제출", body)      # 회의 할 일 → 차주 계획
        self.assertNotIn("지난달 일정", body)
        self.assertNotIn("지난주 회의", body)
        self.assertEqual(r["counts"], {"events": 2, "meetings": 1, "sent": 1, "todos": 0, "links": 1, "next": 1})

    def test_ai_report_is_validated(self):
        ai = AI({"done": ["거래처 미팅 진행 (12/15)\n추가", 5, "x" * 200], "doing": [], "next": ["시안 발표 준비 (12/22)"]})
        r = build(NOW, Cal(), Meetings(), Links(), None, ai)
        self.assertTrue(r["usedAI"])
        self.assertEqual(r["sections"]["done"][0], "거래처 미팅 진행 (12/15) 추가")
        self.assertEqual(len(r["sections"]["done"][1]), 80)
        self.assertIn("특이사항 없음", r["body"])
        self.assertIn("[이번 주 회의]", ai.user)

    def test_assistant_tool(self):
        from core.assistant import Assistant

        a = Assistant(lambda: None, None, None, None, None, lambda: {})
        a.weekly_fn = lambda now: build(now, Cal(), Meetings(), Links(), None, None)
        res = a.handle("이번 주 주간 보고 써줘", now=NOW)
        self.assertEqual(res["tool"], "weekly_report")
        self.assertEqual(res["cards"][0]["type"], "report")


if __name__ == "__main__":
    unittest.main()
