import datetime as dt
import tempfile
import unittest

from core.ai_provider import ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.assistant import Assistant
from core.briefing import BriefingService
from core.calendar_service import CalendarStore
from core.meeting import MeetingStore

NOW = dt.datetime(2026, 12, 17, 9, 0)
MAILS = {"mails": [
    {"id": "m1", "threadId": "t1", "sender": "김팀장 <kim@company.co.kr>", "subject": "주간 보고 검토", "summary": "오늘 중으로 한번 봐주세요~",
     "body": "오늘 중으로 한번 봐주실 수 있을까요? 급한 건 아니에요~", "read": False, "senderRole": "boss", "receivedAt": "어제 17:40", "replyTo": "kim@company.co.kr", "tags": []},
    {"id": "m2", "threadId": "t2", "sender": "최매니저 <choi@partner.kr>", "subject": "시안 피드백", "summary": "방향성만 조금 더", "body": "방향성만 조금 더 녹여주세요.",
     "read": False, "senderRole": "client", "receivedAt": "어제 10:00", "replyTo": "choi@partner.kr", "tags": []},
]}


class _Off:
    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class _AI:
    """AI가 연결된 상황을 흉내: 항상 일정 추가 계획을 돌려준다."""

    def generate_json(self, system, user):
        if "[사용자]" in user:
            return {"tool": "add_event", "args": {"events": [{"title": "시연 리허설", "date": "2026-12-18", "start": "14:00"}]}, "reply": "추가해 둘게요."}, "mock"
        raise ProviderUnavailableError("only routing")


def make(provider):
    cal = CalendarStore(tempfile.mkdtemp())
    analyzer = OfficeLangAnalyzer(provider)
    briefing = BriefingService(tempfile.mkdtemp(), lambda: MAILS, lambda: [], cal)
    return Assistant(lambda: provider, analyzer, cal, MeetingStore(tempfile.mkdtemp()), briefing, lambda: MAILS), cal


class AssistantRuleTests(unittest.TestCase):
    def setUp(self):
        self.a, self.cal = make(_Off())

    def ask(self, msg, **kw):
        return self.a.handle(msg, now=NOW, **kw)

    def test_add_event(self):
        r = self.ask("내일 오후 3시에 주간 회의 잡아줘")
        self.assertEqual(r["tool"], "add_event")
        self.assertEqual(self.cal.list(date="2026-12-18")[0]["start"], "15:00")

    def test_list_schedule(self):
        self.cal.add({"title": "회의", "date": "2026-12-18", "start": "10:00"})
        r = self.ask("내일 일정 뭐 있어?")
        self.assertEqual(r["tool"], "list_schedule")
        self.assertEqual(len(r["cards"][0]["events"]), 1)

    def test_briefing(self):
        r = self.ask("오늘 뭐 해야 해?")
        self.assertEqual(r["tool"], "briefing")
        self.assertTrue(r["cards"][0]["items"])

    def test_decode_with_quote(self):
        r = self.ask('이거 무슨 뜻이야? "아 네, 확인했습니다."')
        self.assertEqual(r["tool"], "decode_message")
        self.assertEqual(r["cards"][0]["type"], "decode")

    def test_draft_reply_matches_sender(self):
        r = self.ask("최매니저 메일 답장 초안 써줘")
        self.assertEqual(r["tool"], "draft_reply")
        card = r["cards"][0]
        self.assertEqual(card["mail"]["id"], "m2")
        self.assertEqual(len(card["replies"]), 3)

    def test_check_draft(self):
        r = self.ask("이 답장 괜찮아? : 넵 내일 드릴게요 수고하세요")
        self.assertEqual(r["tool"], "check_draft")
        self.assertTrue(r["cards"][0]["mines"])

    def test_customize_returns_ui(self):
        r = self.ask("다크 모드로 바꿔줘", ui={})
        self.assertEqual(r["tool"], "customize")
        self.assertEqual(r["ui"]["theme"], "dark")

    def test_open_view_and_chat(self):
        self.assertEqual(self.ask("회의 녹음 시작할래")["cards"][0]["view"], "meeting")
        self.assertEqual(self.ask("안녕")["tool"], "chat")

    def test_empty(self):
        self.assertEqual(self.ask("   ")["cards"], [])


class AssistantAITests(unittest.TestCase):
    def test_ai_plan_executed_and_validated(self):
        a, cal = make(_AI())
        r = a.handle("리허설 14시에 넣어줘", now=NOW)
        self.assertFalse(r["usedFallback"])
        self.assertEqual(cal.list(date="2026-12-18")[0]["title"], "시연 리허설")

    def test_bad_ai_tool_falls_back_to_rules(self):
        class Bad:
            def generate_json(self, *a, **k):
                return {"tool": "rm -rf", "args": {}}, "mock"

        a, _ = make(Bad())
        self.assertTrue(a.handle("오늘 뭐 해야 해?", now=NOW)["usedFallback"])


if __name__ == "__main__":
    unittest.main()


class OpenViewTests(unittest.TestCase):
    def setUp(self):
        self.a, _ = make(_Off())

    def view(self, msg):
        r = self.a.handle(msg, now=NOW)
        return r["tool"], (r["cards"][0].get("view") if r["cards"] else None)

    def test_open_phrases(self):
        for msg, view in [
            ("캘린더 켜줘", "calendar"), ("받은 메일 보여줘", "mail"), ("슬랙 열어줘", "slack"),
            ("회의 녹음 켜줘", "meeting"), ("새 메일 쓰기 열어줘", "compose"), ("회사어 사전 보여줘", "glossary"),
            ("연동 설정 열어줘", "integrations"), ("실수 노트 보여줘", "notes"), ("드라이브 열어줘", "drive"),
        ]:
            self.assertEqual(self.view(msg), ("open_view", view), msg)

    def test_not_confused_with_other_tools(self):
        self.assertEqual(self.view("내일 오후 3시 회의 캘린더에 추가해줘")[0], "add_event")
        self.assertEqual(self.view("내일 일정 보여줘")[0], "list_schedule")

    def test_popup_flag(self):
        r = self.a.handle("캘린더 새 창으로 열어줘", now=NOW)
        self.assertTrue(r["cards"][0]["window"])
        self.assertFalse(self.a.handle("캘린더 열어줘", now=NOW)["cards"][0]["window"])


class HelpTests(unittest.TestCase):
    def test_help_lists_features_that_are_openable(self):
        from core.assistant import FEATURES, VIEWS

        a, _ = make(_Off())
        r = a.handle("뭐 할 수 있어?", now=NOW)
        self.assertEqual(r["tool"], "help")
        self.assertEqual(r["cards"][0]["type"], "features")
        for f in FEATURES:
            self.assertTrue(f["view"] in VIEWS or f["view"] == "customize", f["id"])
            self.assertTrue(f["example"] and f["desc"])

    def test_help_not_triggered_by_real_requests(self):
        a, _ = make(_Off())
        self.assertNotEqual(a.handle("내일 오후 3시에 기능 점검 회의 잡아줘", now=NOW)["tool"], "help")


class PetNameTests(unittest.TestCase):
    def test_calling_kiro_by_name_still_runs_the_task(self):
        a, cal = make(_Off())
        self.assertEqual(a.handle("키로, 내일 오후 3시에 주간 회의 잡아줘", now=NOW)["tool"], "add_event")
        self.assertEqual(a.handle("키로야 오늘 뭐 해야 해?", now=NOW)["tool"], "briefing")

    def test_pet_toggle_by_name(self):
        a, _ = make(_Off())
        r = a.handle("키로 숨겨줘", now=NOW, ui={})
        self.assertEqual(r["tool"], "customize")
        self.assertFalse(r["ui"]["pet"])
