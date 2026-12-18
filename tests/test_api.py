"""HTTP REST API 및 정적 페이지 통합 테스트."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from server import create_server


class _OfflineProvider(AIProvider):
    def __init__(self) -> None:
        self.gemini_key = ""
        self.openai_key = ""
        self.anthropic_key = ""
        self.preferred = "mock"

    def generate_json(self, system_prompt: str, user_prompt: str):
        raise ProviderUnavailableError("offline")


class TestOfficeLangAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = create_server("127.0.0.1", 0, OfficeLangAnalyzer(_OfflineProvider()))
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def _opener(self):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _get(self, path: str) -> tuple[int, str]:
        with self._opener().open(f"{self.base}{path}") as resp:
            return resp.status, resp.read().decode("utf-8")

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

    def test_health_and_presets(self) -> None:
        status, body = self._get("/api/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["fallbackReady"])

        status, body = self._get("/api/presets")
        self.assertEqual(status, 200)
        presets = json.loads(body)["presets"]
        self.assertEqual(len(presets), 4)

    def test_pages_served(self) -> None:
        status, app_html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("오피스랭", app_html)

        status, landing_html = self._get("/landing")
        self.assertEqual(status, 200)
        self.assertIn("AI 업무 비서", landing_html)

    def test_decode_and_check_draft_endpoints(self) -> None:
        status, err = self._post("/api/decode", {"text": "   "})
        self.assertEqual(status, 400)
        self.assertIn("error", err)

        status, decoded = self._post(
            "/api/decode",
            {"text": "아 네, 확인했습니다.", "sender": "boss", "channel": "slack"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(decoded["mode"], "decode")
        self.assertEqual(len(decoded["replies"]), 3)

        status, checked = self._post(
            "/api/check-draft",
            {
                "draft": "넵 바빠서 내일 드릴게요 수고하세요!",
                "sender": "boss",
                "channel": "email",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(checked["mode"], "check_draft")
        self.assertGreaterEqual(len(checked["mines"]), 3)
        self.assertGreater(checked["improvedScore"], checked["safetyScore"])

    def test_rejects_cross_site_requests(self) -> None:
        def status_of(path, headers, data=None):
            req = urllib.request.Request(f"{self.base}{path}", data=data, headers=headers)
            try:
                with self._opener().open(req) as resp:
                    return resp.status
            except urllib.error.HTTPError as err:
                err.close()
                return err.code

        json_type = {"Content-Type": "application/json"}
        self.assertEqual(status_of("/api/google/status", {"Host": "evil.example"}), 403)
        self.assertEqual(status_of("/api/scan", {**json_type, "Origin": "https://evil.example"}, b"{}"), 403)
        self.assertEqual(status_of("/api/scan", {"Content-Type": "text/plain"}, b"{}"), 403)
        self.assertEqual(status_of("/api/scan", {**json_type, "Origin": self.base}, b'{"draft":""}'), 200)


if __name__ == "__main__":
    unittest.main()
