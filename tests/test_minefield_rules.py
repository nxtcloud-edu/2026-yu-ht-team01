"""1단계 한국어 직장 지뢰 룰 엔진 단위 테스트."""

from __future__ import annotations

import unittest

from core.minefield_rules import detect_rule_mines


class TestMinefieldRules(unittest.TestCase):
    def test_detects_boss_forbidden_expressions(self) -> None:
        text = "넵 팀장님 확인했습니다! 제가 오늘 좀 바빠서 내일 드릴게요~ 수고하세요!"
        mines = detect_rule_mines(text, sender="boss", channel="email")
        categories = {m["category"] for m in mines}
        self.assertIn("윗사람 금지 표현", categories)
        self.assertIn("개인 사정 지연 핑계", categories)
        self.assertIn("일방적 일정 지연 통보", categories)
        for m in mines:
            self.assertEqual(text[m["start"] : m["end"]], m["phrase"])

    def test_peer_slack_allows_sugo(self) -> None:
        text = "자료 공유 감사합니다, 오늘도 수고하세요!"
        mines = detect_rule_mines(text, sender="peer", channel="slack")
        categories = {m["category"] for m in mines}
        self.assertNotIn("윗사람 금지 표현", categories)

    def test_clean_polite_reply_has_no_mines(self) -> None:
        text = "안녕하세요 팀장님, 요청 주신 자료 확인했습니다. 오늘 오후 4시까지 검토 후 공유드리겠습니다. 감사합니다."
        mines = detect_rule_mines(text, sender="boss", channel="email")
        self.assertEqual(mines, [])

    def test_no_overlapping_highlight_spans(self) -> None:
        text = "죄송한데 잘 모르겠어요ㅠㅠ 알아서 해볼게요!! 수고하세요~"
        mines = detect_rule_mines(text, sender="boss", channel="email")
        self.assertGreaterEqual(len(mines), 4)
        for prev, cur in zip(mines, mines[1:]):
            self.assertLessEqual(prev["end"], cur["start"])


if __name__ == "__main__":
    unittest.main()
