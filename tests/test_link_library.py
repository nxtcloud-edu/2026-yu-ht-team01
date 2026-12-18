"""링크 자료함: 주소 검사(내부망 차단), 본문 읽기, AI·규칙 분류, 수정·다시 분류·되돌리기, API, AI 비서 연결."""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.assistant import Assistant
from core.link_library import (LinkError, LinkLibrary, check_url, extract_urls, normalize_url, parse_html,
                               rule_category)

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731

PAGES = {
    "https://github.com/acme/tool": {"title": "acme/tool: 빌드 도구", "description": "빠른 빌드 도구", "site": "GitHub",
                                     "image": "", "text": "설치 방법과 API 문서", "finalUrl": "https://github.com/acme/tool", "kind": "web"},
    "https://news.example.com/a": {"title": "반도체 업계 동향", "description": "", "site": "",
                                   "image": "", "text": "기자가 보도했다. 업계 전망이 밝다고 밝혔다. 동향 분석.", "finalUrl": "https://news.example.com/a", "kind": "web"},
}


def fake_fetch(url):
    if url in PAGES:
        return PAGES[url]
    if "private" in url:
        raise LinkError(502, "사이트가 403 오류로 응답했어요. 로그인이 필요한 페이지일 수 있어요.")
    check_url(url, PUBLIC)
    raise LinkError(502, "사이트에 접속하지 못했어요.")


class _Offline(AIProvider):
    def __init__(self) -> None:
        self.gemini_key = self.openai_key = self.anthropic_key = ""
        self.preferred = "mock"

    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class _FakeAI:
    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def generate_json(self, system, user):
        self.prompts.append(user)
        return self.payload, "fake"


class UrlTests(unittest.TestCase):
    def test_blocks_internal_addresses(self):
        for url in ["http://127.0.0.1/", "http://10.1.2.3/x", "http://169.254.169.254/latest", "http://[::1]/",
                    "file:///etc/passwd", "ftp://example.com", "http://localhost/", "http://user:pw@example.com/",
                    "http://example.com:22/"]:
            with self.subTest(url=url), self.assertRaises(LinkError):
                check_url(url, PUBLIC)

    def test_blocks_hostname_resolving_to_private(self):
        with self.assertRaises(LinkError):
            check_url("https://evil.example.com/", lambda h: ["192.168.0.10"])
        with self.assertRaises(LinkError):
            check_url("https://mixed.example.com/", lambda h: ["93.184.216.34", "127.0.0.1"])

    def test_allows_public(self):
        self.assertEqual(check_url("https://example.com/a", PUBLIC), "https://example.com/a")

    def test_extract_and_normalize(self):
        urls = extract_urls("이거 봐 https://a.com/x?utm_source=kakao, 그리고 (https://b.com/y). https://a.com/x?utm_source=kakao")
        self.assertEqual(urls, ["https://a.com/x?utm_source=kakao", "https://b.com/y"])
        self.assertEqual(normalize_url("HTTPS://A.com/x/?utm_source=k&id=3"), "https://a.com/x?id=3")


class ParseTests(unittest.TestCase):
    def test_meta_and_body(self):
        page = parse_html("""<html><head><title>원래 제목</title><meta property="og:title" content="OG 제목">
            <meta name="description" content="설명입니다"><script>var x='숨김';</script></head>
            <body><nav>메뉴</nav><p>본문 첫 문단</p><p>둘째 &amp; 문단</p></body></html>""")
        self.assertEqual(page["title"], "OG 제목")
        self.assertEqual(page["description"], "설명입니다")
        self.assertIn("본문 첫 문단", page["text"])
        self.assertIn("둘째 & 문단", page["text"])
        self.assertNotIn("숨김", page["text"])
        self.assertNotIn("메뉴", page["text"])

    def test_rule_category(self):
        self.assertEqual(rule_category("https://www.youtube.com/watch?v=1"), "영상")
        self.assertEqual(rule_category("https://github.com/a/b"), "개발·기술")
        self.assertEqual(rule_category("https://docs.google.com/document/d/1"), "업무 참고")
        self.assertEqual(rule_category("https://x.com/p", "2027 신입 채용 공고", "채용 일정과 면접 안내"), "채용·커리어")
        self.assertEqual(rule_category("https://x.com/p", "제목", "아무 내용"), "기타")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_rule_fallback_and_blocked(self):
        lib = LinkLibrary(self.dir, lambda: None, fetcher=fake_fetch)
        res = lib.add("https://github.com/acme/tool https://news.example.com/a http://127.0.0.1/x", memo="참고용")
        self.assertEqual([i["category"] for i in res["added"]], ["개발·기술", "뉴스·업계 동향"])
        self.assertEqual(len(res["failed"]), 1)
        self.assertFalse(res["usedAI"])
        self.assertEqual(res["added"][0]["memo"], "참고용")
        self.assertEqual(lib.list()["total"], 2)

    def test_unreadable_page_saved_with_title_only(self):
        lib = LinkLibrary(self.dir, lambda: None, fetcher=fake_fetch)
        res = lib.add("https://corp.example.com/private/doc")
        self.assertEqual(len(res["added"]), 1)
        self.assertIn("403", res["added"][0]["readError"])
        self.assertIn("제목으로만", res["added"][0]["summary"])

    def test_ai_result_is_validated(self):
        ai = _FakeAI({"items": [
            {"idx": 0, "category": "개발 도구<script>", "tags": ["#빌드", "x" * 40, 3], "summary": "요약\n문장", "points": ["설치", "API"]},
            {"idx": 9, "category": "없는 번호"},
            "garbage",
        ]})
        lib = LinkLibrary(self.dir, lambda: ai, fetcher=fake_fetch)
        item = lib.add("https://github.com/acme/tool")["added"][0]
        self.assertEqual(item["category"], "개발 도구 script")
        self.assertEqual(item["tags"], ["빌드", "x" * 12])
        self.assertEqual(item["summary"], "요약 문장")
        self.assertTrue(item["usedAI"])
        self.assertIn("기존 카테고리", ai.prompts[0])

    def test_duplicate_updates_and_keeps_user_category(self):
        lib = LinkLibrary(self.dir, lambda: None, fetcher=fake_fetch)
        first = lib.add("https://github.com/acme/tool")["added"][0]
        lib.update(first["id"], {"category": "우리 팀 도구", "memo": "중요"})
        again = lib.add("https://github.com/acme/tool/?utm_source=slack")["added"][0]
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(again["category"], "우리 팀 도구")
        self.assertEqual(again["memo"], "중요")
        self.assertEqual(lib.list()["total"], 1)

    def test_filter_search_delete(self):
        lib = LinkLibrary(self.dir, lambda: None, fetcher=fake_fetch)
        lib.add("https://github.com/acme/tool https://news.example.com/a")
        self.assertEqual(len(lib.list("뉴스·업계 동향")["items"]), 1)
        self.assertEqual(len(lib.list("", "빌드")["items"]), 1)
        item = lib.list("", "빌드")["items"][0]
        self.assertTrue(lib.delete(item["id"]))
        self.assertFalse(lib.delete(item["id"]))
        with self.assertRaises(LinkError):
            lib.update("nope", {"memo": "x"})

    def test_regroup_and_undo(self):
        ai = _FakeAI({"items": [{"idx": 0, "category": "읽을거리"}, {"idx": 1, "category": "읽을거리"}], "summary": "하나로 묶었어요"})
        provider = {"p": None}
        lib = LinkLibrary(self.dir, lambda: provider["p"], fetcher=fake_fetch)
        lib.add("https://github.com/acme/tool https://news.example.com/a")
        provider["p"] = ai
        res = lib.regroup("읽을거리로 묶어줘")
        self.assertEqual(res["changed"], 2)
        self.assertEqual([c["name"] for c in res["categories"]], ["읽을거리"])
        self.assertTrue(lib.list()["canUndo"])
        self.assertEqual(lib.undo_regroup()["restored"], 2)
        self.assertEqual(sorted(c["name"] for c in lib.list()["categories"]), ["개발·기술", "뉴스·업계 동향"])
        with self.assertRaises(LinkError):
            lib.undo_regroup()


class AssistantLinkTests(unittest.TestCase):
    def setUp(self):
        self.lib = LinkLibrary(tempfile.mkdtemp(), lambda: None, fetcher=fake_fetch)
        self.bot = Assistant(lambda: None, None, None, None, None, lambda: {}, links=self.lib)
        self.now = dt.datetime(2026, 12, 18, 9, 0)

    def test_url_message_saves(self):
        res = self.bot.handle("이 링크 정리해줘 https://github.com/acme/tool 다음 주 회의 참고", now=self.now)
        self.assertEqual(res["tool"], "save_links")
        self.assertEqual(res["cards"][0]["type"], "links")
        self.assertIn("개발·기술", res["reply"])
        self.assertIn("다음 주 회의 참고", self.lib.list()["items"][0]["memo"])

    def test_list_saved_links(self):
        self.bot.handle("https://news.example.com/a", now=self.now)
        res = self.bot.handle("저장한 링크 중에 뉴스 보여줘", now=self.now)
        self.assertEqual(res["tool"], "list_links")
        self.assertEqual(len(res["cards"][0]["items"]), 1)

    def test_open_view(self):
        res = self.bot.handle("링크 자료함 열어줘", now=self.now)
        self.assertEqual(res["cards"][0]["view"], "links")

    def test_ai_chat_plan_with_url_is_redirected(self):
        ai = _FakeAI({"tool": "chat", "args": {}, "reply": "좋은 글이네요"})
        bot = Assistant(lambda: ai, None, None, None, None, lambda: {}, links=self.lib)
        res = bot.handle("https://github.com/acme/tool", now=self.now)
        self.assertEqual(res["tool"], "save_links")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server import OfficeLangRuntime, create_server

        cls.tmp = tempfile.mkdtemp()
        rt = OfficeLangRuntime(root=cls.tmp, analyzer=OfficeLangAnalyzer(_Offline()))
        rt.links.fetcher = fake_fetch
        cls.server = create_server("127.0.0.1", 0, runtime=rt)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _req(self, path, payload=None, method=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method or ("POST" if data else "GET"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_flow(self):
        status, res = self._req("/api/links", {"text": "https://github.com/acme/tool"})
        self.assertEqual(status, 200)
        item = res["added"][0]
        status, res = self._req("/api/links/update", {"id": item["id"], "category": "팀 도구"})
        self.assertEqual(res["item"]["category"], "팀 도구")
        status, res = self._req("/api/links?category=" + urllib.request.quote("팀 도구"))
        self.assertEqual(len(res["items"]), 1)
        status, res = self._req("/api/links", {"text": "링크 없음"})
        self.assertEqual(status, 400)
        status, res = self._req(f"/api/links/{item['id']}", method="DELETE")
        self.assertTrue(res["ok"])
        status, res = self._req("/api/features")
        self.assertIn("links", [f["id"] for f in res["features"]])


if __name__ == "__main__":
    unittest.main()
