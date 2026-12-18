"""캘린더·회의 요약·아침 브리핑·메일 쓰기 코치 테스트."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.request

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.briefing import BriefingService
from core.calendar_service import CalendarStore, extract_events
from core.google_service import CALENDAR_BASE, GoogleError, GoogleService
from core.mailcoach import coach_mail
from core.meeting import fallback_summary, summarize
from server import OfficeLangRuntime, create_server

NOW = dt.datetime(2026, 12, 17, 9, 0)  # 목요일


class _Offline(AIProvider):
    def __init__(self) -> None:
        self.gemini_key = self.openai_key = self.anthropic_key = ""
        self.preferred = "mock"

    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class ExtractTests(unittest.TestCase):
    def test_relative_dates_and_time(self):
        ev = extract_events("내일 오후 3시에 주간 회의 있습니다.", NOW)[0]
        self.assertEqual((ev["date"], ev["start"], ev["title"]), ("2026-12-18", "15:00", "주간 회의"))

    def test_weekday_and_deadline(self):
        ev = extract_events("금요일까지 시안 전달 부탁드립니다.", NOW)[0]
        self.assertEqual(ev["date"], "2026-12-18")
        self.assertEqual(ev["kind"], "deadline")

    def test_next_week_monday(self):
        ev = extract_events("다음 주 월요일 오전 10시 거래처 미팅", NOW)[0]
        self.assertEqual((ev["date"], ev["start"]), ("2026-12-21", "10:00"))

    def test_no_event(self):
        self.assertEqual(extract_events("그냥 안부 인사입니다. 점심 드셨어요?", NOW), [])


class StoreTests(unittest.TestCase):
    def test_add_dedupe_update_delete(self):
        store = CalendarStore(tempfile.mkdtemp())
        a = store.add({"title": "회의", "date": "2026-12-18", "start": "15:00"})
        b = store.add({"title": "회의", "date": "2026-12-18", "start": "15:00"})
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(store.list(month="2026-12")), 1)
        store.update(a["id"], {"done": True})
        self.assertTrue(store.list(date="2026-12-18")[0]["done"])
        self.assertTrue(store.delete(a["id"]))
        self.assertEqual(store.list(), [])

    def test_validation(self):
        store = CalendarStore(tempfile.mkdtemp())
        with self.assertRaises(ValueError):
            store.add({"title": "", "date": "2026-12-18"})
        with self.assertRaises(ValueError):
            store.add({"title": "x", "date": "12/18"})
        with self.assertRaises(ValueError):
            store.add({"title": "x", "date": "2026-12-18", "start": "25:00"})


TRANSCRIPT = (
    "오늘 회의 시작하겠습니다. 이번 캠페인 랜딩 페이지는 다음 주 월요일 오전 10시에 오픈하기로 결정했습니다. "
    "김대리님이 금요일까지 시안 최종본을 제출해 주세요. 제가 거래처 일정은 내일 오후 2시에 확인하겠습니다. "
    "예산은 지난달과 동일하게 가기로 합의했습니다."
)


class MeetingTests(unittest.TestCase):
    def test_fallback_extracts_structure(self):
        r = fallback_summary(TRANSCRIPT, NOW)
        self.assertTrue(r["decisions"])
        self.assertTrue(any("김대리" == a["owner"] for a in r["actionItems"]))
        self.assertTrue(any(a["owner"] == "나" for a in r["actionItems"]))

    def test_summarize_adds_events(self):
        r = summarize(TRANSCRIPT, _Offline(), NOW)
        self.assertTrue(r["usedFallback"])
        self.assertTrue(any(e["date"] == "2026-12-21" for e in r["events"]))


class BriefingTests(unittest.TestCase):
    def _svc(self, mails=None, slack=None):
        cal = CalendarStore(tempfile.mkdtemp())
        cal.add({"title": "팀 회의", "date": NOW.date().isoformat(), "start": "10:00"})
        mails = mails if mails is not None else [
            {"id": "m1", "subject": "오늘 중으로 검토 부탁", "summary": "오늘 중으로 한번 봐주세요. 급한 건 아니에요", "body": "내일 오후 3시 회의 참석 바랍니다.",
             "sender": "김팀장", "receivedAt": "2026-12-16 17:40", "read": False, "tags": ["회신 필요"]},
            {"id": "m0", "subject": "오래된 메일", "summary": "지난주", "receivedAt": "2026-12-01 10:00", "read": False, "tags": []},
        ]
        return BriefingService(tempfile.mkdtemp(), lambda: {"mails": mails}, lambda: slack or [], cal)

    def test_build_filters_and_ranks(self):
        b = self._svc().build(NOW)
        self.assertEqual(len(b["items"]), 1)
        self.assertEqual(b["items"][0]["urgency"], "high")
        self.assertEqual(len(b["todayEvents"]), 1)
        self.assertTrue(b["suggestedEvents"])

    def test_schedule_due_once_per_day(self):
        svc = self._svc()
        self.assertFalse(svc.due(NOW.replace(hour=8, minute=29)))
        self.assertTrue(svc.due(NOW.replace(hour=8, minute=30)))
        svc.generate(NOW.replace(hour=8, minute=30))
        self.assertFalse(svc.due(NOW.replace(hour=9)))
        self.assertTrue(svc.due(NOW + dt.timedelta(days=1, hours=0)))

    def test_settings_and_ack(self):
        svc = self._svc()
        self.assertEqual(svc.update_settings(time="07:50")["time"], "07:50")
        with self.assertRaises(ValueError):
            svc.update_settings(time="8시")
        b = svc.generate(NOW)
        svc.ack(b["id"])
        self.assertTrue(svc.latest()["ack"])

    def test_broken_integration_does_not_break(self):
        def boom():
            raise RuntimeError("x")

        svc = BriefingService(tempfile.mkdtemp(), boom, boom, CalendarStore(tempfile.mkdtemp()))
        self.assertEqual(svc.build(NOW)["items"], [])


class MailCoachTests(unittest.TestCase):
    BASE = {"myDomain": "company.co.kr", "me": "me@company.co.kr"}

    def ids(self, **kw):
        return {i["id"] for i in coach_mail({**self.BASE, **kw})["issues"]}

    def test_external_exposed_moves_to_bcc(self):
        r = coach_mail({**self.BASE, "to": "a@x.com, b@y.com, c@z.com", "subject": "[공유] 행사", "body": "안녕하세요. 행사 안내드립니다. 감사합니다."})
        self.assertIn("ext_exposed", {i["id"] for i in r["issues"]})
        self.assertEqual(r["suggestion"]["to"], "me@company.co.kr")
        self.assertIn("a@x.com", r["suggestion"]["bcc"])

    def test_my_boss_in_to_moves_to_cc_and_mentions(self):
        r = coach_mail({**self.BASE, "to": "김팀장 <kim.lead@company.co.kr>, 박대리 <park@company.co.kr>", "bosses": "kim.lead@company.co.kr",
                        "subject": "[요청] 자료", "body": "안녕하세요. 자료 부탁드립니다."})
        self.assertIn("boss_in_to", {i["id"] for i in r["issues"]})
        self.assertEqual(r["suggestion"]["to"], "박대리 <park@company.co.kr>")
        self.assertIn("참조드렸습니다", r["suggestion"]["body"])

    # ---- 기획서 4.3 ④ Before → After 예시 ----
    def test_plan_example1_client_mail_with_my_boss(self):
        r = coach_mail({**self.BASE, "to": "최매니저 <choi@partner-brand.kr>, 김팀장 <kim.lead@company.co.kr>",
                        "subject": "시안 보냅니다", "body": "넵 수정 시안 첨부합니다 수고하세요~"})
        s = r["suggestion"]
        self.assertEqual(s["to"], "최매니저 <choi@partner-brand.kr>")
        self.assertEqual(s["cc"], "김팀장 <kim.lead@company.co.kr>")
        self.assertTrue(s["subject"].startswith("[시안 전달]"))
        self.assertTrue(s["body"].startswith("안녕하세요 최매니저님."))
        self.assertIn("업무 공유차 김팀장님 참조드렸습니다.", s["body"])
        ids = {i["id"] for i in r["issues"]}
        self.assertTrue({"missing_attachment", "body_mines"} <= ids)

    def test_plan_example2_many_vendors_go_to_bcc(self):
        r = coach_mail({**self.BASE, "to": "a@vendor1.kr, b@vendor2.kr, c@vendor3.kr", "subject": "정기 미팅 일정 공지", "body": "12월 정기 미팅 일정 안내드립니다."})
        s = r["suggestion"]
        self.assertEqual(s["to"], "me@company.co.kr")
        self.assertEqual(s["bcc"], "a@vendor1.kr, b@vendor2.kr, c@vendor3.kr")
        self.assertTrue(s["subject"].startswith("[일정 안내]"))

    def test_plan_example3_other_team_lead_stays_and_rank_order(self):
        r = coach_mail({**self.BASE, "to": "박대리 <park@company.co.kr>, 정팀장 <jung@company.co.kr>", "bcc": "김팀장 <kim.lead@company.co.kr>",
                        "subject": "데이터", "body": "죄송한데 이 데이터 오늘 빨리 주세요!"})
        s = r["suggestion"]
        self.assertEqual(s["to"], "정팀장 <jung@company.co.kr>, 박대리 <park@company.co.kr>")  # 타팀 팀장은 To 유지, 상급자 먼저
        self.assertEqual(s["cc"], "김팀장 <kim.lead@company.co.kr>")  # BCC → CC
        self.assertEqual(s["bcc"], "")
        self.assertTrue(s["subject"].startswith("[협조 요청]"))
        self.assertTrue(s["body"].startswith("안녕하세요 정팀장님, 박대리님."))
        ids = {i["id"] for i in r["issues"]}
        self.assertIn("rank_order", ids)
        self.assertNotIn("boss_in_to", ids)

    def test_signature_appended(self):
        r = coach_mail({**self.BASE, "to": "a@company.co.kr", "subject": "[공유] 자료", "body": "안녕하세요 a님. 자료 공유드립니다.",
                        "signature": {"name": "김신입", "team": "마케팅팀", "phone": "010-0000-0000"}})
        self.assertTrue(r["suggestion"]["body"].endswith("김신입 드림\n마케팅팀 | 010-0000-0000"))
        r2 = coach_mail({**self.BASE, "to": "a@company.co.kr", "subject": "[공유] 자료", "body": "자료 공유드립니다.\n김신입 드림",
                         "signature": {"name": "김신입"}})
        self.assertNotIn("no_signature", {i["id"] for i in r2["issues"]})

    def test_attachment_words_from_plan(self):
        for body in ("아래 자료 확인 부탁드립니다.", "파일 보내드립니다.", "자료 첨부드립니다."):
            self.assertIn("missing_attachment", self.ids(to="a@company.co.kr", subject="[공유] x", body=body), body)
        self.assertNotIn("missing_attachment", self.ids(to="a@company.co.kr", subject="[공유] x", body="파일 확인했습니다."))

    def test_missing_attachment_and_prefix(self):
        ids = self.ids(to="a@company.co.kr", subject="자료", body="자료 첨부드립니다.", attachments=0)
        self.assertIn("missing_attachment", ids)
        self.assertIn("no_prefix", ids)
        self.assertNotIn("missing_attachment", self.ids(to="a@company.co.kr", subject="[요청] 자료", body="자료 첨부드립니다.", attachments=1))

    def test_internal_bcc_and_bad_email(self):
        ids = self.ids(to="a@company.co.kr", bcc="b@company.co.kr, nope", subject="[공유] x", body="안녕하세요 감사합니다")
        self.assertIn("internal_bcc", ids)
        self.assertIn("bad_email", ids)

    def test_clean_mail_scores_high(self):
        r = coach_mail({**self.BASE, "to": "a@company.co.kr", "subject": "[요청] 주간보고 검토",
                        "body": "안녕하세요. 내일 오전 10시까지 검토 부탁드립니다. 감사합니다.\n김신입 드림"})
        self.assertGreaterEqual(r["score"], 90)
        self.assertFalse(r["changed"])


class WorkdayApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        rt = OfficeLangRuntime(root=cls.tmp, analyzer=OfficeLangAnalyzer(_Offline()))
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
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_calendar_flow(self):
        st, res = self.call("POST", "/api/calendar/events", {"title": "시연", "date": "2026-12-20", "start": "14:00"})
        self.assertEqual(st, 200)
        st, res2 = self.call("GET", "/api/calendar/events?month=2026-12")
        self.assertTrue(any(e["title"] == "시연" for e in res2["events"]))
        self.assertEqual(self.call("DELETE", f"/api/calendar/events/{res['event']['id']}")[0], 200)
        self.assertEqual(self.call("POST", "/api/calendar/events", {"title": "", "date": "x"})[0], 400)

    def test_extract_and_meeting(self):
        _, res = self.call("POST", "/api/calendar/extract", {"text": "내일 오후 3시 주간 회의"})
        self.assertTrue(res["events"])
        st, res = self.call("POST", "/api/meetings/summarize", {"transcript": TRANSCRIPT})
        self.assertEqual(st, 200)
        self.assertTrue(res["meeting"]["summary"])
        self.assertEqual(self.call("POST", "/api/meetings/summarize", {"transcript": "짧음"})[0], 400)

    def test_briefing_and_mailcoach(self):
        st, res = self.call("POST", "/api/briefing/generate", {})
        self.assertEqual(st, 200)
        self.assertTrue(res["briefing"]["items"])  # 체험 모드 메일·슬랙 데모 데이터
        self.assertEqual(self.call("GET", "/api/briefing/latest")[1]["briefing"]["id"], res["briefing"]["id"])
        st, res = self.call("POST", "/api/mail-coach", {"to": "a@x.com", "subject": "", "body": ""})
        self.assertEqual(st, 200)
        self.assertIn("no_subject", {i["id"] for i in res["issues"]})
        # 본문 지뢰는 교정 엔진으로 고쳐서 제안한다
        st, res = self.call("POST", "/api/mail-coach", {"to": "최매니저 <choi@partner-brand.kr>", "subject": "시안 보냅니다",
                                                        "body": "넵 수정 시안 첨부합니다 수고하세요~", "myDomain": "company.co.kr"})
        self.assertTrue(res.get("bodyImproved"))
        self.assertNotIn("수고하세요", res["suggestion"]["body"])
        self.assertNotIn("넵", res["suggestion"]["body"])
        self.assertTrue(res["suggestion"]["body"].startswith("안녕하세요 최매니저님."))


if __name__ == "__main__":
    unittest.main()


class MailDraftTests(unittest.TestCase):
    def test_automated_detection(self):
        from core.google_service import is_automated_mail

        self.assertTrue(is_automated_mail("AWS <no-reply@signin.aws>", "Password updated"))
        self.assertTrue(is_automated_mail("GitHub <notifications@github.com>", "xx invited you to repo"))
        self.assertFalse(is_automated_mail("김팀장 <kim@company.co.kr>", "주간 보고 검토 부탁드립니다"))

    def test_briefing_skips_automated(self):
        cal = CalendarStore(tempfile.mkdtemp())
        mails = [{"id": "a", "subject": "Password updated", "summary": "x", "receivedAt": "2026-12-16 10:00", "read": False, "automated": True, "tags": []}]
        svc = BriefingService(tempfile.mkdtemp(), lambda: {"mails": mails}, lambda: [], cal)
        self.assertEqual(svc.build(NOW)["items"], [])

    def test_draft_uses_sender_name_and_subject(self):
        a = OfficeLangAnalyzer(_Offline())
        res = a.decode("검토 부탁드립니다", "boss", "email", "메일 제목: Re: [검토 요청] 주간 보고", sender_name="김팀장 <kim@company.co.kr>")
        text = res["replies"][0]["text"]
        self.assertIn("김팀장님", text)
        self.assertIn("주간 보고", text)
        self.assertNotIn("팀장님 팀장님", text)

    def test_english_sender_falls_back_to_role(self):
        a = OfficeLangAnalyzer(_Offline())
        res = a.decode("Please review", "client", "email", "", sender_name="xxrthscrclz <x@y.com>")
        self.assertNotIn("xxrthscrclz", res["replies"][0]["text"])


class SubjectAITests(unittest.TestCase):
    def test_ai_subject_validated(self):
        from core.mailcoach import suggest_subject_ai

        class Good:
            def generate_json(self, *a, **k):
                return {"subject": "[시안 전달] 12월 캠페인 2차 수정 시안 공유드립니다"}, "mock"

        class Bad:
            def generate_json(self, *a, **k):
                return {"subject": "시안 왔어요!!!"}, "mock"

        self.assertEqual(suggest_subject_ai(Good(), "[시안 전달] 시안", "2차 수정 시안 첨부합니다"), "[시안 전달] 12월 캠페인 2차 수정 시안 공유드립니다")
        self.assertEqual(suggest_subject_ai(Bad(), "[시안 전달] 시안", "본문"), "")
        self.assertEqual(suggest_subject_ai(_Offline(), "[요청] x", "본문"), "")


class MergedCalendarTests(unittest.TestCase):
    class FakeGoogle:
        def __init__(self, access=True, fail=False):
            self.access, self.fail, self.created = access, fail, []
            self.account = "first@example.com"
            self.updated = []
            self.deleted = []
            self.events = {}

        def status(self):
            return {"connected": True, "calendarAccess": self.access, "activeEmail": self.account}

        def list_calendar_events(self, start, end, *, account=""):
            if self.fail:
                raise RuntimeError("403 Calendar API disabled")
            example = {"id": "g-1", "googleId": "1", "title": "고객 미팅", "date": "2026-12-18", "start": "10:00", "end": "11:00",
                       "place": "", "note": "", "kind": "meeting", "source": "google", "readOnly": True, "done": False, "link": ""}
            return [e.copy() for e in [example, *self.events.values()] if start.isoformat() <= e["date"] < end.isoformat()]

        def create_calendar_event(self, ev, *, account=""):
            self.created.append(ev["title"])
            self.add_link("new-1", ev)
            return "new-1"

        def add_link(self, gid, event):
            self.events[gid] = {**event, "id": f"g-{gid}", "googleId": gid, "googleAccount": self.account,
                                "source": "google", "endDate": event["date"], "googleEtag": '"initial"'}

        def get_editable_calendar_event(self, gid, *, account="", etag=""):
            if self.fail:
                raise GoogleError(403, "Google request failed")
            if gid not in self.events:
                raise PermissionError("Google 일정에 수정 권한이 없어요.")
            event = self.events[gid]
            if etag and etag != event["googleEtag"]:
                raise GoogleError(409, "Google event changed")
            return event.copy()

        def update_calendar_event(self, gid, event, changed, *, account="", etag=""):
            if self.fail:
                raise GoogleError(403, "Google request failed")
            self.updated.append((gid, event["title"], changed, account))
            self.events[gid] = {**event, "googleEtag": '"updated"'}
            return self.events[gid].copy()

        def delete_calendar_event(self, gid, *, account="", etag=""):
            if self.fail:
                raise GoogleError(403, "Google request failed")
            self.deleted.append((gid, account))
            self.events.pop(gid, None)

    def make(self, **kw):
        from core.calendar_service import MergedCalendar

        g = self.FakeGoogle(**kw)
        return MergedCalendar(CalendarStore(tempfile.mkdtemp()), g), g

    def test_merges_google_events_read_only(self):
        cal, _ = self.make()
        cal.add({"title": "내 일정", "date": "2026-12-18", "start": "15:00"}, sync_google=False)
        titles = [e["title"] for e in cal.list(date="2026-12-18")]
        self.assertEqual(titles, ["고객 미팅", "내 일정"])
        with self.assertRaises(PermissionError):
            cal.delete("g-1")

    def test_add_syncs_to_google_and_is_not_duplicated(self):
        cal, g = self.make()
        ev = cal.add({"title": "주간 회의", "date": "2026-12-18", "start": "15:00"})
        self.assertEqual(g.created, ["주간 회의"])
        self.assertEqual(ev["googleId"], "new-1")
        cal.update(ev["id"], {"done": True})
        self.assertEqual(cal.store.list(date="2026-12-18")[0]["googleId"], "new-1")  # 수정해도 연결 유지
        self.assertEqual(g.updated, [])

    def test_existing_linked_event_syncs_rename_and_delete(self):
        cal, g = self.make()
        ev = cal.store.add({"title": "기존 회의", "date": "2026-12-18", "start": "15:00"})
        cal.store.set_google_id(ev["id"], "existing-id")
        g.add_link("existing-id", ev)
        updated = cal.update(ev["id"], {"title": "수정한 회의", "place": "회의실"})
        self.assertEqual(g.updated, [("existing-id", "수정한 회의", {"title", "place"}, g.account)])
        self.assertEqual(updated["googleAccount"], g.account)
        self.assertTrue(cal.delete(ev["id"]))
        self.assertEqual(g.deleted, [("existing-id", g.account)])
        self.assertIsNone(cal.store.get(ev["id"]))

    def test_live_view_tracks_google_edits_moves_and_deletions_for_linked_events(self):
        cal, google = self.make()
        cal.LIVE_CACHE_SECONDS = 0
        item = cal.add({"title": "초기 일정", "date": "2026-12-18", "note": "앱 메모", "kind": "task"})
        cal.update(item["id"], {"done": True})
        gid = item["googleId"]
        day = item["date"]
        self.assertIn("초기 일정", [e["title"] for e in cal.list(date=day)])
        google.events[gid].update(title="Google에서 수정", place="새 장소", googleEtag='"remote"')
        self.assertIn("초기 일정", [e["title"] for e in cal.list(date=day)])
        updated = next(e for e in cal.list(date=day, fresh=True) if e["id"] == item["id"])
        self.assertEqual((updated["title"], updated["place"], updated["googleEtag"]),
                         ("Google에서 수정", "새 장소", '"remote"'))
        self.assertEqual((updated["note"], updated["kind"], updated["done"]), ("앱 메모", "task", True))
        google.events[gid].update(date="2027-01-04", endDate="2027-01-04")
        self.assertFalse(any(e.get("googleId") == gid for e in cal.list(date=day, fresh=True)))
        self.assertEqual(cal.list(month="2027-01", fresh=True)[0]["id"], item["id"])
        google.events.pop(gid)
        self.assertEqual(cal.list(month="2027-01", fresh=True), [])
        self.assertIsNotNone(cal.store.get(item["id"]))  # 휴지통 복구 시 앱 메모도 다시 표시된다

    def test_background_sync_updates_cache_without_a_live_calendar_view(self):
        cal, google = self.make()
        day = dt.date.today().isoformat()
        google.add_link("background-id", {"title": "원래 일정", "date": day, "start": "14:00", "end": "15:00"})

        def cached_titles():
            return [event["title"] for event in cal.list(date=day, cached_only=True)
                    if event.get("googleId") == "background-id"]

        self.assertEqual(cached_titles(), [])
        self.assertTrue(cal._sync_google_in_background())
        self.assertEqual(cached_titles(), ["원래 일정"])
        google.events["background-id"]["title"] = "Google에서 수정"
        self.assertEqual(cached_titles(), ["원래 일정"])
        self.assertTrue(cal._sync_google_in_background())
        self.assertEqual(cached_titles(), ["Google에서 수정"])
        google.events.pop("background-id")
        self.assertTrue(cal._sync_google_in_background())
        self.assertEqual(cached_titles(), [])

    def test_google_failure_or_wrong_account_keeps_original(self):
        cal, g = self.make()
        ev = cal.add({"title": "원래 일정", "date": "2026-12-18"})
        g.fail = True
        with self.assertRaises(GoogleError):
            cal.update(ev["id"], {"title": "수정됨"})
        with self.assertRaises(GoogleError):
            cal.delete(ev["id"])
        self.assertEqual(cal.store.get(ev["id"])["title"], "원래 일정")
        g.fail = False
        g.account = "second@example.com"
        with self.assertRaises(PermissionError):
            cal.delete(ev["id"])
        self.assertEqual(g.deleted, [])
        self.assertIsNotNone(cal.store.get(ev["id"]))

    def test_local_only_event_does_not_sync_changes(self):
        cal, g = self.make()
        ev = cal.add({"title": "앱 일정", "date": "2026-12-18"}, sync_google=False)
        cal.update(ev["id"], {"title": "수정"})
        cal.delete(ev["id"])
        self.assertEqual(g.updated, [])
        self.assertEqual(g.deleted, [])

    def test_no_access_or_failure_falls_back_to_local(self):
        cal, g = self.make(access=False)
        cal.add({"title": "x", "date": "2026-12-18"})
        self.assertEqual(g.created, [])
        self.assertEqual([e["title"] for e in cal.list(date="2026-12-18")], ["x"])
        cal2, _ = self.make(fail=True)
        self.assertEqual(cal2.list(date="2026-12-18"), [])
        self.assertIn("403", cal2.google_state()["error"])

    def test_conflict_check_sees_google_events(self):
        from core.mailresearch import gather

        class NoDocs:
            def list_drive_files(self, **k):
                return {"files": []}

            def search_mails(self, *a, **k):
                return []

        cal, _ = self.make()
        mail = {"subject": "미팅 요청", "body": "내일 오전 10시에 미팅 가능하세요?", "threadId": "t", "sender": "a <a@b.c>"}
        self.assertIn("고객 미팅", gather(mail, NoDocs(), cal, NOW)["conflicts"][0])

    def test_google_owned_instance_uses_version_and_preserves_all_day_span(self):
        from core.calendar_service import MergedCalendar

        event = {
            "id": "series_20261218", "recurringEventId": "series", "etag": '"original"',
            "summary": "Google 일정", "organizer": {"self": True}, "start": {"date": "2026-12-18"},
            "end": {"date": "2026-12-20"},
        }
        writes = []

        def http_json(url, method="GET", headers=None, data=None):
            if url.startswith(CALENDAR_BASE + "?"):
                return {"items": [event.copy()]}
            self.assertIn(CALENDAR_BASE + "/series_20261218", url)
            if method == "GET":
                return event.copy()
            writes.append((method, headers["If-Match"], data))
            if method == "PATCH":
                event.update(data, etag='"revised"')
                return event.copy()
            event["status"] = "cancelled"
            return {}

        with tempfile.TemporaryDirectory() as scratch:
            google = GoogleService(scratch, http_json=http_json)
            google._access_token = lambda: ("fixture-token", "owner@example.com")
            google.status = lambda: {"connected": True, "calendarAccess": True, "activeEmail": "owner@example.com"}
            cal = MergedCalendar(CalendarStore(scratch), google)
            item = cal.list(date="2026-12-18")[0]
            self.assertFalse(item["readOnly"])
            self.assertTrue(item["recurring"])
            saved = cal.update(item["id"], {"date": "2026-12-20", "googleEtag": item["googleEtag"]})
            self.assertEqual(saved["endDate"], "2026-12-21")
            self.assertEqual(event["end"]["date"], "2026-12-22")
            with self.assertRaises(GoogleError) as conflict:
                cal.delete(item["id"], {"googleEtag": item["googleEtag"]})
            self.assertEqual(conflict.exception.status, 409)
            self.assertTrue(cal.delete(item["id"], {"googleEtag": saved["googleEtag"]}))
            self.assertEqual([(method, version) for method, version, _ in writes],
                             [("PATCH", '"original"'), ("DELETE", '"revised"')])
            self.assertEqual(cal.store.list(), [])


class BriefingPreviewTests(unittest.TestCase):
    def test_preview_does_not_block_morning_briefing(self):
        calls = []
        cal = CalendarStore(tempfile.mkdtemp())

        def mails():
            calls.append(1)
            return {"mails": []}

        svc = BriefingService(tempfile.mkdtemp(), mails, lambda: [], cal)
        svc.preview(now=NOW.replace(hour=7))
        self.assertTrue(svc.due(NOW.replace(hour=8, minute=30)))  # 미리보기는 '보냄'으로 기록하지 않음
        self.assertIsNone(svc.latest())
        svc.preview(now=NOW.replace(hour=7))
        self.assertEqual(len(calls), 1)  # 2분 안에는 메일을 다시 조회하지 않음
