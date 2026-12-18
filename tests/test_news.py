"""관심 뉴스: RSS 해석, 링크 자료함에서 관심사 뽑기, 관심사 추가·빼기, 요약 검증, 아침 브리핑 연결."""

from __future__ import annotations

import datetime as dt
import tempfile
import unittest

from core.briefing import BriefingService
from core.news import NewsService, parse_rss

RSS = b"""<?xml version="1.0" encoding="UTF-8"?><rss><channel>
<item><title>AI \xeb\xb9\x84\xec\x84\x9c \xec\x8b\x9c\xec\x9e\xa5 \xec\xbb\xa4\xec\xa7\x84\xeb\x8b\xa4 - \xed\x95\x9c\xea\xb2\xbd</title>
<link>https://news.google.com/rss/articles/abc</link><pubDate>Fri, 18 Dec 2026 01:00:00 GMT</pubDate>
<description>&lt;a href="x"&gt;AI \xeb\xb9\x84\xec\x84\x9c \xec\x8b\x9c\xec\x9e\xa5 \xec\xbb\xa4\xec\xa7\x84\xeb\x8b\xa4&lt;/a&gt;</description><source url="https://h.com">\xed\x95\x9c\xea\xb2\xbd</source></item>
<item><title>bad</title><link>javascript:alert(1)</link></item>
</channel></rss>"""


def fake_fetch(keyword):
    return [{"title": f"{keyword} 소식 {i}", "url": f"https://news.google.com/rss/articles/{keyword}{i}", "source": "연합",
             "description": "", "publishedAt": f"2026-12-18T0{i}:00+09:00"} for i in range(5)]


class FakeLinks:
    def __init__(self, items):
        self.items = items

    def list(self):
        return {"items": self.items}


class FakeAI:
    def __init__(self, payloads):
        self.payloads = list(payloads)

    def generate_json(self, system, user):
        return self.payloads.pop(0), "fake"


LINKS = [{"category": "개발·기술", "title": "React 가이드", "tags": ["React", "프론트엔드"]},
         {"category": "개발·기술", "title": "React 훅", "tags": ["React", "프론트엔드"]},
         {"category": "디자인", "title": "Figma", "tags": ["Figma"]}]


class NewsTests(unittest.TestCase):
    def svc(self, links=LINKS, ai=None):
        return NewsService(tempfile.mkdtemp(), FakeLinks(links), lambda: ai, fetcher=fake_fetch)

    def test_parse_rss(self):
        items = parse_rss(RSS)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["title"], items[0]["source"]), ("AI 비서 시장 커진다", "한경"))
        self.assertTrue(items[0]["publishedAt"].startswith("2026-12-18T10:00"))

    def test_auto_interests_from_links_and_hide(self):
        s = self.svc()
        res = s.refresh(force=True)
        auto = [i["keyword"] for i in res["interests"] if i["source"] == "links"]
        self.assertIn("React", auto)
        self.assertTrue(all(len(g["items"]) == 3 for g in res["groups"]))
        self.assertEqual(res["groups"][0]["items"][0]["title"], f"{res['groups'][0]['interest']} 소식 4")  # 최신부터
        s.remove_interest("React")
        res = s.refresh(force=True)
        self.assertNotIn("React", [i["keyword"] for i in res["interests"]])

    def test_manual_interest(self):
        s = self.svc(links=[])
        with self.assertRaises(ValueError):
            s.add_interest("a")
        s.add_interest("생성형 AI")
        with self.assertRaises(ValueError):
            s.add_interest("생성형 ai")
        res = s.refresh(force=True)
        self.assertEqual([g["interest"] for g in res["groups"]], ["생성형 AI"])
        self.assertFalse(s.refresh()["stale"])  # 3시간 안에는 다시 받지 않음

    def test_ai_interest_and_summary_validated(self):
        ai = FakeAI([{"interests": ["프론트엔드 개발", "뉴스", "x" * 30]},
                     {"groups": [{"idx": 0, "summary": "프론트엔드\n소식이 이어졌다" + "가" * 200}, {"idx": 9, "summary": "없는 번호"}]}])
        res = self.svc(ai=ai).refresh(force=True)
        kws = [i["keyword"] for i in res["interests"]]
        self.assertEqual(kws[0], "프론트엔드 개발")
        self.assertNotIn("뉴스", kws)
        self.assertTrue(res["groups"][0]["usedAI"])
        self.assertLessEqual(len(res["groups"][0]["summary"]), 90)
        self.assertNotIn("\n", res["groups"][0]["summary"])

    def test_fetch_failure_does_not_break(self):
        def broken(keyword):
            raise TimeoutError()
        s = NewsService(tempfile.mkdtemp(), FakeLinks([]), lambda: None, fetcher=broken)
        s.add_interest("반도체")
        res = s.refresh(force=True)
        self.assertEqual(res["groups"], [])
        self.assertEqual(len(res["errors"]), 1)

    def test_briefing_includes_news(self):
        class Cal:
            def list(self, **k):
                return []
        homes = tempfile.mkdtemp()
        s = NewsService(homes, FakeLinks([]), lambda: None, fetcher=fake_fetch)
        s.add_interest("반도체")
        b = BriefingService(homes, lambda: {"mails": []}, lambda: [], Cal())
        b.news = s
        out = b.generate(dt.datetime(2026, 12, 18, 8, 30))
        self.assertEqual(out["news"][0]["interest"], "반도체")
        self.assertEqual(len(out["news"][0]["items"]), 2)
        self.assertIn("관심 뉴스 1개 주제", out["summary"])


if __name__ == "__main__":
    unittest.main()
