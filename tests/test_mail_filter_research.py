import datetime as dt
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.request

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.calendar_service import CalendarStore
from core.mailfilter import MailRules, annotate, classify
from core.mailresearch import gather, keywords
from server import OfficeLangRuntime, create_server

NOW = dt.datetime(2026, 12, 17, 9, 0)


class ClassifyTests(unittest.TestCase):
    def test_ad_by_prefix_and_words(self):
        self.assertEqual(classify({"sender": "a@shop.kr", "subject": "(광고) 특가", "summary": ""})["kind"], "ad")
        self.assertEqual(classify({"sender": "a@shop.kr", "subject": "12월 할인 쿠폰 이벤트", "summary": "수신거부"})["kind"], "ad")

    def test_ad_by_gmail_label_and_bulk(self):
        self.assertEqual(classify({"sender": "a@x.com", "subject": "hi", "labels": ["CATEGORY_PROMOTIONS"]})["kind"], "ad")
        self.assertEqual(classify({"sender": "a@x.com", "subject": "소식", "summary": "혜택 안내", "bulk": True})["kind"], "ad")

    def test_normal_work_mail_not_blocked(self):
        m = {"sender": "김팀장 <kim@company.co.kr>", "subject": "이벤트 행사 일정 확인 부탁드립니다", "summary": "다음 주 행사 관련 회의 일정입니다."}
        self.assertEqual(classify(m)["kind"], "normal")  # '이벤트' 한 단어만으로는 광고가 아님

    def test_auto_and_bulk(self):
        self.assertEqual(classify({"sender": "n@x.com", "subject": "x", "automated": True})["kind"], "auto")
        self.assertEqual(classify({"sender": "n@x.com", "subject": "Weekly", "bulk": True})["kind"], "auto")

    def test_user_rules_override(self):
        m = {"sender": "A <a@shop.kr>", "subject": "(광고) 특가", "summary": ""}
        self.assertEqual(classify(m, {"allow": ["a@shop.kr"]})["kind"], "normal")
        n = {"sender": "B <b@x.com>", "subject": "안녕하세요", "summary": ""}
        self.assertEqual(classify(n, {"block": ["b@x.com"]})["kind"], "ad")
        self.assertEqual(classify(n, {"block": ["@x.com"]})["kind"], "ad")  # 도메인 차단

    def test_rules_store(self):
        r = MailRules(tempfile.mkdtemp())
        r.set("Shop <ad@shop.kr>", "block")
        self.assertEqual(r.load()["block"], ["ad@shop.kr"])
        r.set("ad@shop.kr", "allow")
        self.assertEqual((r.load()["block"], r.load()["allow"]), ([], ["ad@shop.kr"]))
        r.set("ad@shop.kr", "clear")
        self.assertEqual(r.load(), {"block": [], "allow": []})
        with self.assertRaises(ValueError):
            r.set("x@y.com", "delete")


class FakeGoogle:
    def list_drive_files(self, query="", kind="all", max_results=25):
        files = [{"id": "d1", "name": "12월 주간 보고 양식", "mimeType": "application/vnd.google-apps.document"}]
        return {"files": files if "보고" in query else []}

    def read_drive_doc(self, fid):
        return {"text": "주간 보고는 매주 금요일 오후 5시까지 제출합니다.\n지표 요약은 필수입니다."}

    def search_mails(self, q, max_results=5):
        return [{"threadId": "old", "subject": "지난주 보고 피드백", "snippet": "지표 파트를 보강해 주세요"}, {"threadId": "t1", "subject": "현재 메일", "snippet": ""}]


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.cal = CalendarStore(tempfile.mkdtemp())
        self.mail = {"subject": "주간 보고 검토", "body": "내일 오후 3시에 보고 리뷰 가능하세요?", "threadId": "t1", "sender": "김팀장 <kim@c.kr>", "replyTo": "kim@c.kr"}

    def test_keywords_prefer_subject_and_drop_stopwords(self):
        kws = keywords("주간 보고 검토", "안녕하세요 감사합니다 보고서")
        self.assertIn("주간", kws)
        self.assertNotIn("안녕하세요", kws)

    def test_gathers_drive_mail_and_conflict(self):
        self.cal.add({"title": "팀 회의", "date": "2026-12-18", "start": "15:00", "end": "16:00"})
        r = gather(self.mail, FakeGoogle(), self.cal, NOW)
        types = {s["type"] for s in r["sources"]}
        self.assertEqual(types, {"drive", "mail", "calendar"})
        self.assertIn("팀 회의", r["conflicts"][0])
        self.assertEqual(r["docs"], ["12월 주간 보고 양식"])
        self.assertFalse(any(s["title"] == "현재 메일" for s in r["sources"]))  # 지금 메일은 제외

    def test_no_conflict_when_free(self):
        self.assertEqual(gather(self.mail, FakeGoogle(), self.cal, NOW)["conflicts"], [])

    def test_failures_do_not_break_draft(self):
        class Broken:
            def __getattr__(self, name):
                raise RuntimeError("down")

        r = gather(self.mail, Broken(), self.cal, NOW)
        self.assertEqual(r["sources"], [])

    def test_facts_flow_into_draft(self):
        class Off(AIProvider):
            def __init__(self):
                self.gemini_key = self.openai_key = self.anthropic_key = ""
                self.preferred = "mock"

            def generate_json(self, *a, **k):
                raise ProviderUnavailableError("off")

        self.cal.add({"title": "팀 회의", "date": "2026-12-18", "start": "15:00"})
        facts = gather(self.mail, FakeGoogle(), self.cal, NOW)
        res = OfficeLangAnalyzer(Off()).decode(self.mail["body"], "boss", "email", "메일 제목: 주간 보고 검토", sender_name=self.mail["sender"], facts=facts)
        safe, negotiate = res["replies"][0]["text"], res["replies"][2]["text"]
        self.assertIn("12월 주간 보고 양식", safe)
        self.assertIn("팀 회의", negotiate)


class FilterApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Off(AIProvider):
            def __init__(self):
                self.gemini_key = self.openai_key = self.anthropic_key = ""
                self.preferred = "mock"

            def generate_json(self, *a, **k):
                raise ProviderUnavailableError("off")

        rt = OfficeLangRuntime(root=pathlib.Path(tempfile.mkdtemp()), analyzer=OfficeLangAnalyzer(Off()))
        cls.server = create_server("127.0.0.1", 0, runtime=rt)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as resp:
            return json.loads(resp.read())

    def test_list_marks_ads_and_draft_skips_them(self):
        data = self.call("GET", "/api/mail/list")
        kinds = {m["id"]: m["kind"] for m in data["mails"]}
        self.assertEqual(kinds["demo-mail-ad"], "ad")
        self.assertEqual(kinds["demo-mail-1"], "normal")
        self.assertGreaterEqual(data["hiddenCount"], 1)
        self.assertTrue(self.call("POST", "/api/mail/draft", {"mailId": "demo-mail-ad"})["skipped"])
        draft = self.call("POST", "/api/mail/draft", {"mailId": "demo-mail-1"})
        self.assertFalse(draft["skipped"])
        self.assertEqual(len(draft["replies"]), 3)
        self.assertIn("김팀장님", draft["replies"][0]["text"])

    def test_block_rule_applies(self):
        self.call("POST", "/api/mail/rules", {"sender": "choi@partner-brand.kr", "action": "block"})
        kinds = {m["id"]: m["kind"] for m in self.call("GET", "/api/mail/list")["mails"]}
        self.assertEqual(kinds["demo-mail-2"], "ad")
        self.call("POST", "/api/mail/rules", {"sender": "choi@partner-brand.kr", "action": "clear"})
        kinds = {m["id"]: m["kind"] for m in self.call("GET", "/api/mail/list")["mails"]}
        self.assertEqual(kinds["demo-mail-2"], "normal")


if __name__ == "__main__":
    unittest.main()


class RelevanceTests(unittest.TestCase):
    def test_unrelated_drive_doc_is_not_used(self):
        class Noisy(FakeGoogle):
            def list_drive_files(self, query="", kind="all", max_results=25):
                return {"files": [{"id": "x", "name": "별이 빛나는 날에 시놉시스", "mimeType": "application/vnd.google-apps.document"}]}

            def read_drive_doc(self, fid):
                return {"text": "이야기 속에 보고라는 단어가 한 번 나온다."}

        mail = {"subject": "주간 보고 검토", "body": "봐주세요", "threadId": "t", "sender": "a <a@b.c>", "replyTo": "a@b.c"}
        r = gather(mail, Noisy(), CalendarStore(tempfile.mkdtemp()), NOW)
        self.assertEqual(r["docs"], [])

    def test_unrelated_previous_mail_is_not_used(self):
        class OldMail(FakeGoogle):
            def search_mails(self, q, max_results=5):
                return [{"threadId": "z", "subject": "점심 메뉴 투표", "snippet": "오늘 뭐 먹을까요"}]

        mail = {"subject": "주간 보고 검토", "body": "봐주세요", "threadId": "t", "sender": "a <a@b.c>", "replyTo": "a@b.c"}
        r = gather(mail, OldMail(), CalendarStore(tempfile.mkdtemp()), NOW)
        self.assertFalse([s for s in r["sources"] if s["type"] == "mail"])

    def test_subject_topic_has_no_double_geon(self):
        from core.analyzer import clean_subject

        self.assertEqual(clean_subject("Re: 에스파이온 코리아 채용 면접 제안 건"), "에스파이온 코리아 채용 면접 제안")
