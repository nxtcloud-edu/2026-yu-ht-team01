"""구독 ACP 매니저, Slack, Gmail, Google 드라이브 API 통합 테스트."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from core.acp_manager import AcpManager
from core.ai_provider import AIProvider
from core.analyzer import OfficeLangAnalyzer
from core.google_service import GoogleService
from core.slack_service import SlackService
from server import OfficeLangRuntime, create_server


class _FakeTurn:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeEngineClient:
    def __init__(self, name: str, workspace: str, **_opts) -> None:
        self.name = name
        self.workspace = workspace
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def send(self, prompt: str) -> _FakeTurn:
        if "지뢰" in prompt:
            return _FakeTurn(
                json.dumps(
                    {
                        "mines": [
                            {
                                "phrase": "수고하세요!",
                                "severity": "high",
                                "category": "윗사람 금지 표현",
                                "reason": "윗사람에게는 감사합니다가 적절합니다.",
                                "suggestion": "감사합니다.",
                            }
                        ],
                        "improvedText": "안녕하세요 팀장님, 확인했습니다. 감사합니다.",
                        "coachComment": "구독 엔진이 정중하게 교정했습니다.",
                    },
                    ensure_ascii=False,
                )
            )
        return _FakeTurn(
            json.dumps(
                {
                    "surfaceTone": {"label": "짧고 건조함", "score": 40},
                    "realUrgency": {"label": "빠른 확인 필요", "score": 78, "level": "high"},
                    "hiddenMeaning": "구독 엔진이 해독한 속뜻입니다.",
                    "warningTip": "다음 일정을 먼저 공유하세요.",
                    "actionItems": [{"task": "확인 답장 보내기", "deadline": "10분 이내"}],
                    "replies": [
                        {
                            "tone": "safe",
                            "label": "🛡 정중·안전형",
                            "summary": "안전",
                            "text": "확인 감사합니다, 팀장님!",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        )

    def close(self) -> None:
        self.closed = True


class _FakeEngineCls:
    name = "fake"
    login_mode = "terminal"
    login = ["fake-cli", "login"]
    logout = []

    @classmethod
    def installed(cls) -> bool:
        return True

    @classmethod
    def check_login(cls) -> bool:
        return True


class TestIntegrationsAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        acp = AcpManager(
            root=root,
            client_factory=lambda name, ws, **opts: _FakeEngineClient(name, ws, **opts),
            load_engine=lambda _name: _FakeEngineCls,
            list_names=lambda: ["fake"],
        )
        runtime = OfficeLangRuntime(
            root=root,
            acp=acp,
            analyzer=OfficeLangAnalyzer(AIProvider(acp_manager=acp)),
            slack=SlackService(root / ".homes"),
            google=GoogleService(root / ".homes"),
        )
        self.server = create_server("127.0.0.1", 0, runtime=runtime)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _opener(self):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _get(self, path: str) -> tuple[int, dict]:
        with self._opener().open(f"{self.base}{path}") as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._opener().open(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read().decode("utf-8"))
            finally:
                err.close()

    def test_subscription_acp_connect_and_analyze(self) -> None:
        status, engs = self._get("/api/engines")
        self.assertEqual(status, 200)
        self.assertEqual(engs["engines"][0]["name"], "fake")
        self.assertFalse(engs["engines"][0]["connected"])

        status, conn = self._post("/api/engines/connect", {"engine": "fake"})
        self.assertEqual(status, 200)
        self.assertTrue(conn["connected"])

        status, decoded = self._post("/api/decode", {"text": "확인했습니다.", "sender": "boss", "channel": "slack"})
        self.assertEqual(status, 200)
        self.assertFalse(decoded["usedFallback"])
        self.assertEqual(decoded["provider"], "구독:fake")
        self.assertIn("구독 엔진", decoded["hiddenMeaning"])

        status, disc = self._post("/api/engines/disconnect", {})
        self.assertEqual(status, 200)
        self.assertFalse(disc["connected"])

    def test_slack_demo_channels_messages_and_send(self) -> None:
        status, chs = self._get("/api/slack/channels")
        self.assertEqual(status, 200)
        self.assertEqual(chs["source"], "demo")
        first_id = chs["channels"][0]["id"]

        status, msgs = self._get(f"/api/slack/messages?channel={first_id}")
        self.assertEqual(status, 200)
        before_cnt = len(msgs["messages"])

        status, sent = self._post("/api/slack/send", {"text": "안녕하세요 팀장님, 확인했습니다.", "channelId": first_id})
        self.assertEqual(status, 200)
        self.assertTrue(sent["sent"])

        status, msgs_after = self._get(f"/api/slack/messages?channel={first_id}")
        self.assertEqual(len(msgs_after["messages"]), before_cnt + 1)

    def test_mail_and_drive_demo_endpoints(self) -> None:
        status, mails = self._get("/api/mail/list")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(mails["mails"]), 3)
        first_mail = mails["mails"][0]

        status, sent = self._post(
            "/api/mail/send",
            {
                "to": first_mail["replyTo"],
                "subject": f"Re: {first_mail['subject']}",
                "body": "안녕하세요 팀장님, 오후 4시까지 공유드리겠습니다.",
                "threadId": first_mail["threadId"],
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(sent["sent"])

        status, files = self._get("/api/drive/files?kind=document")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(files["files"]), 2)
        doc_id = files["files"][0]["id"]

        status, doc = self._get(f"/api/drive/read/{doc_id}")
        self.assertEqual(status, 200)
        self.assertTrue(len(doc["text"]) > 20)


if __name__ == "__main__":
    unittest.main()
