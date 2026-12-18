"""주소록: 메일 헤더 분석, 자동 메일 제외, AI 추정 검증, 직접 등록 보호, 메일 코치 연결."""

from __future__ import annotations

import tempfile
import unittest

from core.contacts import ContactBook, address_line, rule_role
from core.mailcoach import call_name, coach_mail

ME = "me@company.co.kr"


class FakeGoogle:
    def __init__(self, rows, connected=True):
        self.rows, self.connected = rows, connected

    def status(self):
        return {"connected": self.connected, "activeEmail": ME if self.connected else None}

    def mail_headers(self):
        return self.rows

    def list_mails(self):
        return {"mails": [{"sender": "김팀장 <kim.lead@company.co.kr>"}, {"sender": "김팀장 <kim.lead@company.co.kr>"}]}


ROWS = (
    [{"dir": "sent", "from": ME, "to": "김민수 팀장 <kim@company.co.kr>", "cc": "이선임 <lee@company.co.kr>"}] * 4
    + [{"dir": "sent", "from": ME, "to": "최매니저 <choi@partner.kr>", "cc": ""}] * 2
    + [{"dir": "received", "from": "최매니저 <choi@partner.kr>", "to": ME, "cc": ""}] * 3
    + [{"dir": "received", "from": "GitHub <noreply@github.com>", "to": ME, "cc": ""}] * 9
    + [{"dir": "received", "from": "한번만 <once@else.com>", "to": ME, "cc": ""}]
)


class FakeAI:
    def __init__(self, payload):
        self.payload = payload

    def generate_json(self, system, user):
        self.user = user
        return self.payload, "fake"


class ContactTests(unittest.TestCase):
    def book(self, ai=None, rows=ROWS, connected=True):
        return ContactBook(tempfile.mkdtemp(), FakeGoogle(rows, connected), lambda: ai)

    def test_rule_analysis_ranks_and_skips_automated(self):
        b = self.book()
        res = b.analyze()
        emails = [c["email"] for c in res["contacts"]]
        self.assertEqual(emails[0], "kim@company.co.kr")
        self.assertNotIn("noreply@github.com", emails)
        self.assertNotIn("once@else.com", emails)  # 한 번 받은 메일은 '자주'가 아님
        roles = {c["email"]: c["role"] for c in res["contacts"]}
        self.assertEqual(roles["kim@company.co.kr"], "boss")
        self.assertEqual(roles["lee@company.co.kr"], "senior")
        self.assertEqual(roles["choi@partner.kr"], "client")
        self.assertEqual(res["myDomain"], "company.co.kr")
        self.assertFalse(res["usedAI"])

    def test_ai_guess_is_validated(self):
        ai = FakeAI({"people": [{"idx": 0, "name": "김민수", "title": "팀장", "role": "boss", "org": "마케팅팀"},
                                {"idx": 1, "name": "이<b>선임", "title": "x" * 40, "role": "hacker"},
                                {"idx": 99, "name": "없음"}]})
        res = self.book(ai).analyze()
        c = {x["email"]: x for x in res["contacts"]}
        self.assertTrue(res["usedAI"])
        self.assertEqual((c["kim@company.co.kr"]["org"], c["kim@company.co.kr"]["source"]), ("마케팅팀", "ai"))
        second = next(x for x in res["contacts"] if x["name"].startswith("이"))
        self.assertEqual(second["role"], "other")
        self.assertEqual(len(second["title"]), 20)
        self.assertNotIn("<", second["name"])
        self.assertNotIn("me@company.co.kr", ai.user.split("[사람 목록]")[1])

    def test_manual_entry_survives_reanalysis_and_delete_hides(self):
        b = self.book()
        b.analyze()
        b.upsert({"email": "kim@company.co.kr", "name": "김민수", "title": "본부장", "role": "boss", "pinned": True})
        b.analyze()
        kim = next(c for c in b.list()["contacts"] if c["email"] == "kim@company.co.kr")
        self.assertEqual((kim["title"], kim["source"], kim["sent"]), ("본부장", "manual", 4))
        self.assertTrue(b.delete("choi@partner.kr"))
        b.analyze()
        self.assertNotIn("choi@partner.kr", [c["email"] for c in b.list()["contacts"]])

    def test_upsert_validation(self):
        b = self.book()
        with self.assertRaises(ValueError):
            b.upsert({"email": "not-an-email"})
        c = b.upsert({"email": "New@Mail.com", "name": "박대리", "role": "senior"})
        self.assertEqual(c["email"], "new@mail.com")
        b.upsert({"originalEmail": "new@mail.com", "email": "park@mail.com", "name": "박대리", "role": "senior"})
        self.assertEqual([x["email"] for x in b.list()["contacts"]], ["park@mail.com"])

    def test_demo_mode_uses_demo_inbox(self):
        res = self.book(connected=False).analyze()
        self.assertTrue(res["demo"])
        self.assertEqual(res["contacts"][0]["email"], "kim.lead@company.co.kr")

    def test_coach_uses_contacts(self):
        b = self.book()
        b.analyze()
        body = b.enrich_coach({"to": "choi@partner.kr, kim@company.co.kr", "cc": "", "bosses": ""})
        self.assertIn("최매니저 <choi@partner.kr>", body["to"])
        self.assertIn("kim@company.co.kr", body["bosses"])
        result = coach_mail({**body, "subject": "시안", "body": "시안 첨부드립니다.", "myDomain": "company.co.kr"})
        self.assertIn("kim@company.co.kr", result["suggestion"]["cc"])
        self.assertIn("최매니저님", result["suggestion"]["body"])

    def test_tag_mails_uses_contacts_then_rules(self):
        b = self.book()
        b.upsert({"email": "kim@company.co.kr", "name": "김민수", "title": "팀장", "role": "boss"})
        mails = [{"sender": "김민수 <kim@company.co.kr>", "replyTo": "kim@company.co.kr", "senderRole": "client"},
                 {"sender": "박과장 <park@other.com>", "replyTo": "park@other.com", "senderRole": "boss"},
                 {"sender": "동료 <peer@company.co.kr>", "replyTo": "peer@company.co.kr", "senderRole": "boss"}]
        b.tag_mails(mails)
        self.assertEqual((mails[0]["senderRole"], mails[0]["relation"]["from"]), ("boss", "주소록"))
        self.assertEqual(mails[1]["senderRole"], "client")  # 다른 회사 → 거래처
        self.assertEqual(mails[2]["senderRole"], "peer")    # 같은 회사, 직함 없음 → 동료

    def test_names(self):
        self.assertEqual(address_line({"email": "a@b.c", "name": "김민수", "title": "팀장"}), "김민수 팀장 <a@b.c>")
        self.assertEqual(address_line({"email": "a@b.c", "name": "김팀장", "title": "팀장"}), "김팀장 <a@b.c>")
        self.assertEqual(call_name({"name": "김민수 팀장", "email": "a@b.c"}), "김민수 팀장님")
        self.assertEqual(call_name({"name": "정팀장", "email": "a@b.c"}), "정팀장님")
        self.assertEqual(rule_role("홍길동", "h@gmail.com", "company.co.kr"), ("other", ""))


if __name__ == "__main__":
    unittest.main()
