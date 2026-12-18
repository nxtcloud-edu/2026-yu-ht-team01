"""시연 모드: 실제 데이터와 시연 데이터가 섞이지 않고, 끄면 원래대로 돌아오며, Google·Slack은 체험 데이터로 동작."""

from __future__ import annotations

import tempfile
import unittest

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from server import OfficeLangRuntime


class Off(AIProvider):
    def __init__(self):
        self.gemini_key = self.openai_key = self.anthropic_key = ""
        self.preferred = "mock"

    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class DemoModeTests(unittest.TestCase):
    def test_switch_profiles(self):
        root = tempfile.mkdtemp()
        rt = OfficeLangRuntime(root=root, analyzer=OfficeLangAnalyzer(Off()))
        rt.chats.append(None, "내 진짜 대화", "답")
        rt.contacts.upsert({"email": "real@corp.com", "name": "실제 팀장", "role": "boss"})
        self.assertFalse(rt.demo)

        self.assertTrue(rt.set_demo(True)["demo"])
        self.assertTrue(rt.google.demo and rt.slack.demo)
        self.assertFalse(rt.google.status()["connected"])
        self.assertEqual(rt.chats.list(), [])  # 실제 대화는 안 보인다
        self.assertNotIn("real@corp.com", [c["email"] for c in rt.contacts.list()["contacts"]])
        self.assertGreater(rt.links.list()["total"], 0)  # 시연용 링크가 미리 들어 있다
        self.assertEqual(rt.mails()["source"], "demo")
        rt.chats.append(None, "시연 대화", "답")

        # 앱을 다시 켜도 시연 모드가 유지된다
        rt2 = OfficeLangRuntime(root=root, analyzer=OfficeLangAnalyzer(Off()))
        self.assertTrue(rt2.demo)
        self.assertEqual(rt2.chats.list()[0]["title"], "시연 대화")

        rt2.set_demo(False)
        self.assertFalse(rt2.google.demo)
        self.assertEqual([c["title"] for c in rt2.chats.list()], ["내 진짜 대화"])
        self.assertIn("real@corp.com", [c["email"] for c in rt2.contacts.list()["contacts"]])

    def test_slack_settings_locked_in_demo(self):
        from core.slack_service import SlackError

        rt = OfficeLangRuntime(root=tempfile.mkdtemp(), analyzer=OfficeLangAnalyzer(Off()))
        rt.set_demo(True)
        self.assertEqual(rt.slack.status()["mode"], "demo")
        with self.assertRaises(SlackError):
            rt.slack._save({"botToken": "x"})


if __name__ == "__main__":
    unittest.main()
