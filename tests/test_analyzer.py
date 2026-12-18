"""하이브리드 분석기(Fallback, Mock AI, Diff, 채널 변환) 단위 테스트."""

from __future__ import annotations

import unittest

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.presets import PRESETS


class _AlwaysFailProvider(AIProvider):
    def __init__(self) -> None:
        self.gemini_key = ""
        self.openai_key = ""
        self.anthropic_key = ""
        self.preferred = "mock"

    def generate_json(self, system_prompt: str, user_prompt: str):
        raise ProviderUnavailableError("offline test")


class _FakeSuccessProvider(AIProvider):
    def __init__(self) -> None:
        self.gemini_key = "fake"
        self.openai_key = ""
        self.anthropic_key = ""
        self.preferred = "gemini"

    def generate_json(self, system_prompt: str, user_prompt: str):
        if "지뢰" in system_prompt:
            return (
                {
                    "mines": [
                        {
                            "phrase": "대충 봐주세요",
                            "severity": "high",
                            "category": "성의 없는 요청",
                            "reason": "검토를 가볍게 여기는 인상을 줍니다.",
                            "suggestion": "바쁘시겠지만 검토 부탁드립니다.",
                        }
                    ],
                    "improvedText": "안녕하세요 팀장님, 초안 공유드립니다. 바쁘시겠지만 검토 부탁드립니다. 감사합니다.",
                    "coachComment": "성의 없는 표현을 정중한 검토 요청으로 교정했습니다.",
                },
                "gemini",
            )
        return (
            {
                "surfaceTone": {"label": "정중함", "score": 80},
                "realUrgency": {"label": "당일 확인 필요", "score": 85, "level": "high"},
                "hiddenMeaning": "오늘 퇴근 전까지 회신을 원합니다.",
                "warningTip": "지금 바로 예상 시각을 답장하세요.",
                "actionItems": [{"task": "수신 확인 답장하기", "deadline": "10분 이내"}],
                "replies": [
                    {"tone": "safe", "label": "🛡 정중·안전형", "summary": "안전", "text": "확인했습니다. 오후 4시까지 드리겠습니다."}
                ],
            },
            "gemini",
        )


class TestAnalyzer(unittest.TestCase):
    def test_decode_all_presets_offline_fallback(self) -> None:
        analyzer = OfficeLangAnalyzer(_AlwaysFailProvider())
        for preset in PRESETS:
            if preset["mode"] != "decode":
                continue
            res = analyzer.decode(preset["text"], sender=preset["sender"], channel=preset["channel"])
            self.assertTrue(res["usedFallback"])
            self.assertEqual(len(res["replies"]), 3)
            self.assertGreaterEqual(res["realUrgency"]["score"], 0)
            self.assertLessEqual(res["realUrgency"]["score"], 100)

    def test_check_draft_improves_score_and_produces_diff(self) -> None:
        analyzer = OfficeLangAnalyzer(_AlwaysFailProvider())
        draft = "넵 팀장님 확인했습니다! 제가 오늘 좀 바빠서 내일 드릴게요~ 잘 모르겠는 부분은 알아서 해보겠습니다 수고하세요!"
        res = analyzer.check_draft(draft, sender="boss", channel="email")
        self.assertGreaterEqual(len(res["mines"]), 4)
        self.assertLess(res["safetyScore"], 40)
        self.assertGreaterEqual(res["improvedScore"], 90)
        self.assertTrue(any(seg["type"] == "remove" for seg in res["diffSegments"]))
        self.assertTrue(any(seg["type"] == "add" for seg in res["diffSegments"]))

    def test_hybrid_merges_ai_and_rule_mines(self) -> None:
        analyzer = OfficeLangAnalyzer(_FakeSuccessProvider())
        draft = "팀장님 대충 봐주세요 수고하세요!"
        res = analyzer.check_draft(draft, sender="boss", channel="slack")
        self.assertFalse(res["usedFallback"])
        self.assertEqual(res["provider"], "gemini")
        phrases = [m["phrase"] for m in res["mines"]]
        self.assertIn("대충 봐주세요", phrases)
        self.assertTrue(any("수고하세요" in p for p in phrases))

    def test_convert_channel_email_and_slack(self) -> None:
        analyzer = OfficeLangAnalyzer(_AlwaysFailProvider())
        email = analyzer.convert_channel("오늘 오후 4시까지 공유드리겠습니다.", sender="boss", target_channel="email")
        self.assertIn("제목:", email["convertedText"])
        self.assertIn("안녕하세요 팀장님", email["convertedText"])

        slack = analyzer.convert_channel(email["convertedText"], sender="boss", target_channel="slack")
        self.assertNotIn("제목:", slack["convertedText"])


if __name__ == "__main__":
    unittest.main()
