"""마감 인식, 일정 보존, 빠른 검사 테스트."""

from __future__ import annotations

import unittest
from datetime import datetime

from core.analyzer import _fallback_decode, find_deadline, suggest_reply_time
from tests.test_api import _OfflineProvider
from core.analyzer import OfficeLangAnalyzer


class TestCoachUpgrades(unittest.TestCase):
    def setUp(self) -> None:
        self.analyzer = OfficeLangAnalyzer(_OfflineProvider())

    def test_find_deadline(self) -> None:
        self.assertEqual(find_deadline("금요일까지 부탁해요"), "금요일까지")
        self.assertEqual(find_deadline("오늘 오후 3시 전까지 주세요"), "오늘 오후 3시 전까지")
        self.assertIsNone(find_deadline("편하실 때 봐주세요"))

    def test_reply_time_depends_on_now(self) -> None:
        self.assertEqual(suggest_reply_time(datetime(2026, 12, 17, 10, 0)), "오늘 오후 12시")
        self.assertEqual(suggest_reply_time(datetime(2026, 12, 17, 18, 0)), "내일 오전 10시")
        self.assertEqual(suggest_reply_time(datetime(2026, 12, 18, 17, 0)), "월요일 오전 10시")

    def test_replies_use_stated_deadline(self) -> None:
        result = _fallback_decode("보고서 금요일까지 부탁해요", "boss", "slack", datetime(2026, 12, 17, 10, 0))
        self.assertIn("말씀하신 금요일 전까지", result["replies"][0]["text"])

    def test_delay_keeps_the_stated_date(self) -> None:
        improved = self.analyzer.check_draft("다음 주에 보낼게요", channel="email")["improvedText"]
        self.assertIn("다음 주에", improved)
        self.assertNotIn("내일", improved)

    def test_formal_delay_is_detected(self) -> None:
        mines = self.analyzer.scan("내일 드리겠습니다")["mines"]
        self.assertTrue(mines)

    def test_improved_score_never_drops(self) -> None:
        result = self.analyzer.check_draft("네, 확인했습니다. 감사합니다.")
        self.assertGreaterEqual(result["improvedScore"], result["safetyScore"])


if __name__ == "__main__":
    unittest.main()
