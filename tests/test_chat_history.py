"""지난 대화 저장: 새 대화 만들기, 이어 쓰기, 목록·삭제, 크기 제한, API 저장."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request

from core.chat_history import MAX_MESSAGES, ChatHistory


class ChatHistoryTests(unittest.TestCase):
    def setUp(self):
        self.store = ChatHistory(tempfile.mkdtemp())

    def test_new_then_continue(self):
        cid = self.store.append(None, "내일 오후 3시 회의 잡아줘", "캘린더에 추가했어요.", [{"type": "events", "events": []}])
        same = self.store.append(cid, "그 회의 장소는 3층이야", "알겠어요.")
        self.assertEqual(cid, same)
        chat = self.store.get(cid)
        self.assertEqual(chat["title"], "내일 오후 3시 회의 잡아줘")
        self.assertEqual([m["role"] for m in chat["messages"]], ["user", "assistant", "user", "assistant"])
        self.assertEqual(chat["messages"][1]["cards"][0]["type"], "events")

    def test_unknown_id_starts_new_chat(self):
        a = self.store.append(None, "안녕", "안녕하세요")
        b = self.store.append("없는번호", "두 번째", "네")
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.store.list()), 2)

    def test_list_newest_first_delete_clear(self):
        a = self.store.append(None, "첫 대화", "답1")
        b = self.store.append(None, "둘째 대화", "답2")
        self.assertEqual([c["id"] for c in self.store.list()], [b, a])
        self.assertEqual(self.store.list()[0]["preview"], "답2")
        self.assertTrue(self.store.delete(a))
        self.assertFalse(self.store.delete(a))
        self.assertEqual(self.store.clear(), 1)
        self.assertEqual(self.store.list(), [])

    def test_limits(self):
        cid = None
        for i in range(MAX_MESSAGES):
            cid = self.store.append(cid, f"질문 {i}", "답", [{"type": "x", "data": "가" * 40_000}])
        chat = self.store.get(cid)
        self.assertEqual(len(chat["messages"]), MAX_MESSAGES)
        self.assertEqual(chat["messages"][-1]["cards"], [])  # 너무 큰 카드는 글만 남긴다
        self.assertTrue(len(self.store.append(None, "가" * 100, "답")) > 0)
        self.assertTrue(self.store.list()[0]["title"].endswith("…"))


class ChatApiTests(unittest.TestCase):
    def test_assistant_saves_and_api_lists(self):
        from core.ai_provider import AIProvider, ProviderUnavailableError
        from core.analyzer import OfficeLangAnalyzer
        from server import OfficeLangRuntime, create_server

        class Off(AIProvider):
            def __init__(self):
                self.gemini_key = self.openai_key = self.anthropic_key = ""
                self.preferred = "mock"

            def generate_json(self, *a, **k):
                raise ProviderUnavailableError("off")

        rt = OfficeLangRuntime(root=tempfile.mkdtemp(), analyzer=OfficeLangAnalyzer(Off()))
        server = create_server("127.0.0.1", 0, runtime=rt)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def call(path, payload=None, method=None):
            data = json.dumps(payload).encode() if payload is not None else None
            req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data else "GET"),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())

        try:
            first = call("/api/assistant", {"message": "회사어 사전 열어줘"})
            again = call("/api/assistant", {"message": "안녕", "chatId": first["chatId"]})
            self.assertEqual(first["chatId"], again["chatId"])
            pet = call("/api/assistant", {"message": "펫 대화", "save": False})
            self.assertNotIn("chatId", pet)
            chats = call("/api/chats")["chats"]
            self.assertEqual(len(chats), 1)
            self.assertEqual(chats[0]["count"], 4)
            chat = call(f"/api/chats/{first['chatId']}")["chat"]
            self.assertEqual(chat["messages"][1]["cards"][0]["type"], "view")
            self.assertTrue(call(f"/api/chats/{first['chatId']}", method="DELETE")["ok"])
            self.assertEqual(call("/api/chats")["chats"], [])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
