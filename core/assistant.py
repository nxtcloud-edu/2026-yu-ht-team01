"""AI 비서: 자연어 한 줄을 알맞은 기능(도구)으로 연결해 실행하고 결과 카드를 돌려준다.

AI가 연결돼 있으면 AI가 도구와 인자를 고르고, 아니면 키워드 규칙으로 같은 도구를 고른다.
어느 쪽이든 실행은 서버가 허용 목록 안의 도구로만 하며, AI가 만든 값은 모두 검증한다.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable

from .ai_provider import ProviderUnavailableError
from .calendar_service import extract_events, parse_date
from .glossary import list_glossary
from .meeting import summarize as summarize_meeting

VIEWS = {"today", "coach", "meeting", "calendar", "compose", "glossary", "slack", "mail", "drive", "links", "integrations", "notes"}
VIEW_NAMES = {
    "today": "오늘", "coach": "답장 코치", "meeting": "회의 녹음", "calendar": "캘린더", "compose": "새 메일 쓰기",
    "glossary": "회사어 사전", "slack": "슬랙", "mail": "받은 메일", "drive": "드라이브", "links": "링크 자료함",
    "integrations": "연동 설정", "notes": "실수 노트",
}
_OPEN_VERB = re.compile(r"켜|열어|열기|열래|띄워|보여|이동|들어가|가자|가줘|보기|시작")
_VIEW_WORDS = (
    ("compose", r"새\s*메일|메일\s*(?:쓰기|작성)"),
    ("mail", r"받은\s*메일|받은\s*편지|메일함|메일\s*(?:화면|탭)|^메일"),
    ("calendar", r"캘린더|일정표|달력"),
    ("slack", r"슬랙|slack"),
    ("drive", r"드라이브"),
    ("links", r"자료함|링크\s*(?:모음|목록|함)|스크랩"),
    ("meeting", r"녹음|회의\s*(?:녹음|기록)"),
    ("glossary", r"회사어\s*사전|사전"),
    ("coach", r"답장\s*코치|코치"),
    ("today", r"오늘\s*(?:화면|탭|브리핑\s*화면)"),
    ("integrations", r"연동|로그인\s*설정|계정\s*연결"),
    ("notes", r"실수\s*노트"),
)
# 화면에 보여 줄 기능 안내 (첫 화면 카드와 "뭐 할 수 있어?" 답변이 같은 목록을 쓴다)
FEATURES_GROUPS = [
    {"id": "day", "title": "하루 관리", "desc": "오늘 할 일과 일정을 챙겨요"},
    {"id": "comm", "title": "메일·메시지", "desc": "받은 연락을 이해하고 답장해요"},
    {"id": "docs", "title": "자료", "desc": "문서와 회사 표현을 찾아봐요"},
    {"id": "setup", "title": "설정", "desc": "계정 연결과 낮·밤 테마"},
]

FEATURES = [
    # 하루 관리
    {"id": "briefing", "group": "day", "view": "today", "title": "오늘 브리핑",
     "desc": "어제부터 온 메일·슬랙, 오늘 일정, 내 관심사 뉴스를 모아 보여 줘요. 매일 아침 8시 30분에 알려 줘요.", "example": "오늘 뭐 해야 해?"},
    {"id": "calendar", "group": "day", "view": "calendar", "title": "캘린더",
     "desc": "대화나 메일 속 날짜·시간을 찾아 일정으로 등록해 줘요. 직접 추가도 돼요.", "example": "내일 오후 3시에 주간 회의 잡아줘"},
    {"id": "meeting", "group": "day", "view": "meeting", "title": "회의 녹음",
     "desc": "녹음하는 동안 말한 내용이 글자로 적히고, 끝나면 요약·결정사항·할 일·일정을 정리해 줘요.", "example": "회의 녹음 켜줘"},
    # 메일·메시지
    {"id": "mail", "group": "comm", "view": "mail", "title": "받은 메일",
     "desc": "메일을 읽고 관련 자료를 찾아 답장 초안을 써 줘요. 광고·자동 메일은 알아서 걸러요.", "example": "받은 메일에 답장 초안 써줘"},
    {"id": "decode", "group": "comm", "view": "coach", "title": "답장 코치",
     "desc": "받은 메시지의 속뜻과 급한 정도를 풀어 주고, 내가 쓴 답장에서 위험한 표현을 찾아 고쳐 줘요.",
     "example": "이 메시지 무슨 뜻이야: 아 네, 확인했습니다."},
    {"id": "compose", "group": "comm", "view": "compose", "title": "새 메일 쓰기",
     "desc": "내 메일을 분석해 자주 보내는 사람을 등록해 두고, 받는 사람·참조 배치와 말머리·첨부 빠뜨림을 보내기 전에 점검해 줘요.", "example": "새 메일 쓰기 열어줘"},
    {"id": "slack", "group": "comm", "view": "slack", "title": "슬랙",
     "desc": "채널 메시지를 읽고 답장을 검수한 뒤 보낼 수 있어요.", "example": "슬랙 열어줘"},
    # 자료
    {"id": "drive", "group": "docs", "view": "drive", "title": "드라이브",
     "desc": "내 드라이브 문서를 보고, AI에게 폴더 정리를 맡길 수 있어요. 삭제는 하지 않고 되돌릴 수 있어요.", "example": "내 드라이브 정리해줘"},
    {"id": "links", "group": "docs", "view": "links", "title": "링크 자료함",
     "desc": "링크를 붙여넣으면 내용을 읽고 요약·카테고리·태그를 붙여 정리해 둬요. 여러 개를 한 번에 넣어도 돼요.",
     "example": "이 링크 정리해줘 https://..."},
    {"id": "glossary", "group": "docs", "view": "glossary", "title": "회사어 사전",
     "desc": "\"오늘 중으로\", \"방향성\" 같은 표현의 속뜻과 대응법을 찾아봐요.", "example": "회사어 사전 보여줘"},
    {"id": "notes", "group": "docs", "view": "notes", "title": "실수 노트",
     "desc": "답장 검수에서 자주 걸린 표현을 모아 보여 줘요.", "example": "실수 노트 보여줘"},
    # 설정
    {"id": "integrations", "group": "setup", "view": "integrations", "title": "계정 연결",
     "desc": "Google(메일·드라이브)과 Slack을 로그인 한 번으로 연결해요.", "example": "연동 설정 열어줘"},
]

TOOLS = (
    "add_event", "list_schedule", "briefing", "decode_message", "check_draft", "draft_reply",
    "summarize_meeting", "organize_drive", "save_links", "list_links", "glossary", "open_view", "set_theme", "weekly_report", "add_todo", "list_todos", "help", "chat",
)

SYSTEM_PROMPT = """당신은 신입사원의 업무 비서 '카에루'입니다. 사용자의 말을 읽고 알맞은 도구 하나를 골라 JSON 객체 하나만 출력하세요.
{"tool": "도구이름", "args": {...}, "reply": "사용자에게 건넬 한두 문장(존댓말, 친근하게)"}

도구:
- add_event: 일정 추가. args={"events":[{"title","date":"YYYY-MM-DD","start":"HH:MM 또는 ''","end":"","place":""}]}
- list_schedule: 일정 조회. args={"from":"YYYY-MM-DD","to":"YYYY-MM-DD"}
- briefing: 오늘 할 일·전날 메일/연락 요약. args={}
- decode_message: 받은 메시지의 속뜻 해독과 답장 추천. args={"text":"메시지 원문","sender":"boss|senior|peer|client","channel":"slack|email"}
- check_draft: 내가 쓴 답장 검수. args={"text":"답장 초안","sender":"...","channel":"..."}
- draft_reply: 받은 메일에 대한 답장 초안 작성. args={"query":"보낸 사람이나 제목 키워드(없으면 '')"}
- summarize_meeting: 회의 내용 요약. args={"transcript":"회의 내용"}
- organize_drive: 구글 드라이브 파일 정리(폴더로 분류). args={"request":"사용자 요청 원문"}
- save_links: 사용자가 보낸 링크(URL)를 읽고 요약·분류해 자료함에 저장. args={"memo":"사용자가 덧붙인 메모(없으면 '')","category":"사용자가 직접 정한 카테고리(없으면 '')"}
- list_links: 저장해 둔 링크 찾기·보기. args={"query":"검색어(없으면 '')","category":"카테고리(없으면 '')"}
- glossary: 회사어 뜻 검색. args={"query":"표현"}
- open_view: 화면 열기("캘린더 켜줘", "새 창으로 메일 열어줘" 등). 새 창/따로 창을 원하면 args에 "window":true. args={"view":"today|coach|meeting|calendar|compose|glossary|slack|mail|drive|links|integrations|notes"}
- add_todo: 할 일 목록에 추가. args={"items":[{"text":"할 일","due":"마감(예: 12/19, 금요일, 없으면 '')"}]}
- list_todos: 남은 할 일 보기. args={}
- weekly_report: 이번 주 주간 업무 보고 초안 쓰기(금주 실적·이슈·차주 계획). args={}
- set_theme: 낮/밤(라이트/다크) 화면 테마 바꾸기. args={"theme":"dark|light"}
- help: 무엇을 할 수 있는지, 기능·사용법 안내 요청. args={}
- chat: 위 어디에도 맞지 않는 질문·인사·직장 고민 상담. args={} 이고 reply에 답을 직접 쓰기.

규칙: 날짜는 아래 '오늘' 기준으로 계산해 절대 날짜로 쓰세요. 사용자가 붙여넣은 원문은 그대로 args에 넣으세요. 없는 정보를 지어내지 마세요."""

_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
_QUOTE = re.compile(r"[\"“”'‘’「」『』](.{4,})[\"“”'‘’「」『』]", re.S)
_ROLE = (("boss", r"팀장|부장|이사|대표|임원"), ("senior", r"사수|선임|선배|대리|과장"), ("client", r"거래처|고객|클라이언트|협력사|외부"), ("peer", r"동료|타팀|옆팀"))


def _guess_sender(text: str) -> str:
    for role, pat in _ROLE:
        if re.search(pat, text):
            return role
    return "boss"


def _payload_text(message: str) -> str:
    """'...: 본문' 또는 따옴표 안의 본문을 꺼낸다. 없으면 빈 문자열."""
    m = _QUOTE.search(message)
    if m:
        return m.group(1).strip()
    if ":" in message or "：" in message:
        tail = re.split(r"[:：]", message, maxsplit=1)[1].strip()
        if len(tail) >= 4:
            return tail
    return ""


class Assistant:
    def __init__(
        self,
        provider_fn: Callable[[], Any],
        analyzer: Any,
        calendar: Any,
        meetings: Any,
        briefing: Any,
        mails_fn: Callable[[], dict],
        drive_org: Any = None,
        research_fn: Callable[[dict], dict] | None = None,
        links: Any = None,
    ) -> None:
        self.links = links
        self.drive_org = drive_org
        self.research_fn = research_fn
        self.provider_fn = provider_fn
        self.analyzer = analyzer
        self.calendar = calendar
        self.meetings = meetings
        self.briefing = briefing
        self.mails_fn = mails_fn

    # ---------- 진입점 ----------
    def handle(self, message: str, history: list[dict[str, str]] | None = None, ui: dict[str, Any] | None = None,
               now: dt.datetime | None = None) -> dict[str, Any]:
        now = now or dt.datetime.now()
        text = (message or "").strip()[:4000]
        if not text:
            return {"reply": "무엇을 도와드릴까요?", "cards": [], "tool": "chat", "usedFallback": True}

        plan = self._plan_with_ai(text, history or [], now)
        used_fallback = plan is None
        if plan is None:
            plan = self._plan_by_rules(text, now)
        elif _URL.search(text) and plan["tool"] in ("chat", "decode_message", "summarize_meeting") and self.links is not None:
            plan = {"tool": "save_links", "args": {"memo": ""}, "reply": ""}
        try:
            result = self._run(plan["tool"], plan.get("args") or {}, text, ui or {}, now)
        except Exception as exc:  # noqa: BLE001  (한 도구가 실패해도 대화는 이어진다)
            return {"reply": f"처리 중 문제가 생겼어요: {exc}", "cards": [], "tool": plan["tool"], "usedFallback": used_fallback}
        lead = (plan.get("reply") or "").strip()
        reply = (lead or result.get("reply") or "") if plan["tool"] == "chat" else (result.get("reply") or lead)
        return {"reply": reply, "cards": result.get("cards", []), "tool": plan["tool"], "usedFallback": used_fallback,
                "ui": result.get("ui")}

    # ---------- 1) 계획: AI 또는 규칙 ----------
    def _plan_with_ai(self, text: str, history: list[dict[str, str]], now: dt.datetime) -> dict[str, Any] | None:
        provider = self.provider_fn()
        if provider is None:
            return None
        recent = "\n".join(f"{h.get('role')}: {str(h.get('text'))[:200]}" for h in history[-6:] if isinstance(h, dict))
        today = f"{now.date().isoformat()} ({'월화수목금토일'[now.weekday()]}요일) {now.strftime('%H:%M')}"
        try:
            raw, _ = provider.generate_json(SYSTEM_PROMPT, f"오늘: {today}\n[이전 대화]\n{recent}\n[사용자]\n{text}")
        except ProviderUnavailableError:
            return None
        if not isinstance(raw, dict) or raw.get("tool") not in TOOLS:
            return None
        args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
        return {"tool": raw["tool"], "args": args, "reply": str(raw.get("reply") or "")[:400]}

    def _plan_by_rules(self, text: str, now: dt.datetime) -> dict[str, Any]:
        if _URL.search(text):
            memo = _URL.sub(" ", text)
            memo = re.sub(r"(이\s*)?(링크|주소|자료|글|기사|사이트)(들)?(을|를|좀)?|정리해\s*줘?|저장해\s*줘?|분류해\s*줘?|분석해\s*줘?|스크랩해\s*줘?|해\s*줘|요약해\s*줘?", " ", memo)
            return {"tool": "save_links", "args": {"memo": re.sub(r"\s+", " ", memo).strip(" ,.")[:200]}}
        if (re.search(r"저장한\s*링크|스크랩한|링크\s*(?:중에|찾아)", text)
                or (re.search(r"자료함|링크\s*(?:모음|목록)", text) and not _OPEN_VERB.search(text))):
            q = re.sub(r"자료함|저장한|링크|모음|목록|스크랩한|에서|중에|찾아\s*줘?|보여\s*줘?|알려\s*줘?|뭐\s*있어|있어", " ", text)
            return {"tool": "list_links", "args": {"query": re.sub(r"\s+", " ", q).strip()}}
        body = _payload_text(text)
        if (
            re.search(r"뭐\s*(?:할\s*수|가능|해줄|도와)|무엇을\s*할\s*수|도움말|사용법|어떻게\s*써|뭘\s*할\s*수|할\s*수\s*있는|"
                      r"기능\s*(?:알려|뭐|목록|소개|설명)|무슨\s*기능|어떤\s*기능", text)
            and len(text) < 40
            and not re.search(r"\d\s*시|내일|모레|추가|잡아|등록|정리해", text)
        ):
            return {"tool": "help", "args": {}}
        if re.search(r"드라이브|파일|문서함|폴더", text) and re.search(r"정리|분류|정돈|나눠|묶어", text):
            return {"tool": "organize_drive", "args": {"request": text}}
        if _OPEN_VERB.search(text) and not re.search(r"\d\s*시|내일|모레|추가|잡아|등록", text):
            for view, pat in _VIEW_WORDS:
                if re.search(pat, text):
                    return {"tool": "open_view", "args": {"view": view}}
        has_cue = bool(re.search(r"오늘|내일|모레|[월화수목금토일]요일|\d+\s*시|\d+월\s*\d+일|다음\s*주", text))
        if re.search(r"할\s*일\s*(?:목록|리스트)|투두|to-?do|남은\s*할\s*일|할\s*일\s*(?:뭐\s*남|보여)", text, re.I) and not re.search(r"추가|넣어|등록|담아", text):
            return {"tool": "list_todos", "args": {}}
        if re.search(r"할\s*일(?:에|로|\s*목록에)?\s*(?:추가|넣어|등록|담아)|투두(?:에)?\s*(?:추가|넣어)", text, re.I):
            task = re.sub(r"(?:을|를)?\s*(?:내\s*)?할\s*일(?:\s*목록)?(?:에|로)?\s*(?:추가|넣어|등록|담아)\s*(?:해\s*)?(?:줘|주세요|줄래)?[.!]?", "", text)
            task = re.sub(r"투두(?:에)?\s*(?:추가|넣어)\s*(?:줘)?", "", task).strip(" ,.")
            d, word = parse_date(task, now.date())
            due = word if d else ""
            if re.search(r"(?:까지)", task):
                m = re.search(r"(\S+)\s*까지", task)
                due = m.group(1) if m and not due else due
            return {"tool": "add_todo", "args": {"items": [{"text": task, "due": due}]}}
        if re.search(r"주간\s*(?:업무\s*)?보고|위클리|이번\s*주\s*(?:한\s*일|업무)\s*(?:정리|보고)", text):
            return {"tool": "weekly_report", "args": {}}
        if re.search(r"다크|라이트|밤\s*모드|낮\s*모드|어둡게|밝게", text) and len(text) < 40 and not body:
            dark = bool(re.search(r"다크|밤|어둡", text)) and not re.search(r"(?:다크|밤)\s*(?:모드)?\s*(?:꺼|끄|해제)", text)
            return {"tool": "set_theme", "args": {"theme": "dark" if dark else "light"}}
        if re.search(r"브리핑|오늘\s*(?:뭐|무슨|할\s*일)|할\s*일\s*(?:알려|뭐)|어제.*(?:연락|메일)|새로\s*온", text):
            return {"tool": "briefing", "args": {}}
        if has_cue and re.search(r"잡아|추가|등록|넣어|만들어|예약|기억", text):
            return {"tool": "add_event", "args": {"text": text}}
        if re.search(r"일정|스케줄|약속", text) and re.search(r"뭐|보여|알려|있어|확인|언제", text):
            return {"tool": "list_schedule", "args": {"text": text}}
        if re.search(r"요약", text) and (len(body) >= 40 or len(text) >= 80):
            return {"tool": "summarize_meeting", "args": {"transcript": body or text}}
        if re.search(r"답장.*(?:써|작성|초안)|초안.*(?:써|작성)|메일.*답", text):
            return {"tool": "draft_reply", "args": {"query": re.sub(r"(답장|초안|메일|써줘|써\s*줘|작성|해줘|에|좀|에게)", " ", text).strip()}}
        if re.search(r"검수|검사|괜찮(?:아|을까)|보내도|지뢰", text) and (body or len(text) > 30):
            return {"tool": "check_draft", "args": {"text": body or text, "sender": _guess_sender(text)}}
        if re.search(r"속뜻|무슨\s*(?:뜻|말)|해독|뭐라는|의미", text) or (body and len(body) >= 6):
            return {"tool": "decode_message", "args": {"text": body or text, "sender": _guess_sender(text)}}
        if re.search(r"사전|뜻이?\s*뭐|란\s*뭐", text):
            return {"tool": "glossary", "args": {"query": re.sub(r"(사전|뜻이?\s*뭐야?|란\s*뭐야?|알려줘)", "", text).strip()}}
        if re.search(r"새\s*메일|메일\s*쓰|cc|참조|숨은참조|bcc", text, re.I):
            return {"tool": "open_view", "args": {"view": "compose"}}
        if re.search(r"녹음|회의\s*시작", text):
            return {"tool": "open_view", "args": {"view": "meeting"}}
        if len(text) >= 25:
            return {"tool": "decode_message", "args": {"text": text, "sender": _guess_sender(text)}}
        return {"tool": "chat", "args": {}, "reply": ""}

    # ---------- 2) 실행 ----------
    def _run(self, tool: str, args: dict[str, Any], original: str, ui: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
        fn = getattr(self, f"_t_{tool}", None)
        if fn is None:
            return self._t_chat(args, original, ui, now)
        return fn(args, original, ui, now)

    def _t_help(self, args, original, ui, now):
        return {"reply": "키로가 도와드리는 일이에요. 눌러서 바로 열거나, 예시를 눌러 말로 시켜 보세요.",
                "cards": [{"type": "features", "items": FEATURES, "groups": FEATURES_GROUPS}]}

    def _t_chat(self, args, original, ui, now):
        return {
            "reply": "이런 걸 말로 시켜 보세요. “내일 오후 3시 회의 잡아줘”, “오늘 뭐 해야 해?”, “이 메시지 무슨 뜻이야: …”, "
                     "“김팀장 메일 답장 초안 써줘”, “이 링크 정리해줘 https://…”.",
            "cards": [],
        }

    def _t_add_event(self, args, original, ui, now):
        events = args.get("events") if isinstance(args.get("events"), list) else []
        if not events:  # AI 없이: 문장에서 추출
            events = extract_events(str(args.get("text") or original), now, source="assistant")
        added = []
        for ev in events[:5]:
            try:
                added.append(self.calendar.add({**ev, "source": "assistant"}))
            except (ValueError, TypeError):
                continue
        if not added:
            return {"reply": "날짜나 시간을 찾지 못했어요. “내일 오후 3시 주간 회의”처럼 말해 주세요.", "cards": []}
        first = added[0]
        when = f"{first['date']}{(' ' + first['start']) if first['start'] else ''}"
        more = f" 외 {len(added) - 1}건" if len(added) > 1 else ""
        return {"reply": f"캘린더에 추가했어요: {first['title']}{more} ({when})", "cards": [{"type": "events", "events": added}]}

    def _t_list_schedule(self, args, original, ui, now):
        start = str(args.get("from") or "")
        end = str(args.get("to") or "")
        if not start:
            d, word = parse_date(str(args.get("text") or original), now.date())
            start = d or now.date().isoformat()
            end = start
            if re.search(r"이번\s*주|이번주", original):
                monday = now.date() - dt.timedelta(days=now.date().weekday())
                start, end = monday.isoformat(), (monday + dt.timedelta(days=6)).isoformat()
        end = end or start
        events = [e for e in self.calendar.list() if start <= e["date"] <= end]
        if not events:
            return {"reply": "그 기간에는 등록된 일정이 없어요.", "cards": []}
        return {"reply": f"일정이 {len(events)}건 있어요.", "cards": [{"type": "events", "events": events}]}

    def _t_briefing(self, args, original, ui, now):
        b = self.briefing.generate(now)
        self.briefing.ack(b["id"])
        top = b["items"][:5]
        return {"reply": f"{b['greeting']} {b['summary']}",
                "cards": [{"type": "briefing", "items": top, "events": b["todayEvents"], "suggested": b["suggestedEvents"], "news": b.get("news", []), "todos": b.get("todos", [])}]}

    def _t_decode_message(self, args, original, ui, now):
        text = str(args.get("text") or _payload_text(original) or original).strip()
        sender = args.get("sender") if args.get("sender") in ("boss", "senior", "peer", "client") else _guess_sender(original)
        channel = "email" if args.get("channel") == "email" else "slack"
        data = self.analyzer.decode(text, sender, channel)
        suggested = extract_events(text, now, source="chat")
        cards = [{"type": "decode", "data": {k: data.get(k) for k in ("surfaceTone", "realUrgency", "hiddenMeaning", "warningTip", "actionItems", "replies", "phrases")}}]
        if suggested:
            cards.append({"type": "events", "events": suggested, "suggest": True})
        return {"reply": data.get("hiddenMeaning") or "해독했어요.", "cards": cards}

    def _t_check_draft(self, args, original, ui, now):
        text = str(args.get("text") or _payload_text(original) or original).strip()
        sender = args.get("sender") if args.get("sender") in ("boss", "senior", "peer", "client") else _guess_sender(original)
        channel = "email" if args.get("channel") == "email" else "slack"
        data = self.analyzer.check_draft(text, sender, channel)
        mines = [{k: m.get(k) for k in ("phrase", "reason", "suggestion", "severity")} for m in data["mines"][:6]]
        msg = (f"고칠 표현이 {len(mines)}건 있어요. 안전 점수 {data['safetyScore']}점 → 교정 후 {data['improvedScore']}점."
               if mines else "이대로 보내도 좋은 답장이에요.")
        return {"reply": msg, "cards": [{"type": "check", "score": data["safetyScore"], "improvedScore": data["improvedScore"],
                                         "mines": mines, "improvedText": data["improvedText"], "original": text}]}

    def _t_draft_reply(self, args, original, ui, now):
        all_mails = (self.mails_fn() or {}).get("mails", [])
        mails = [m for m in all_mails if not m.get("automated") and m.get("kind", "normal") == "normal" and not m.get("fromMe")]
        if not all_mails:
            return {"reply": "받은 메일이 없어요.", "cards": []}
        if not mails:
            return {"reply": "답장이 필요한 메일이 없어요. 받은 메일이 모두 광고나 자동 발송 알림이에요.", "cards": []}
        query = str(args.get("query") or "").strip()
        words = [w for w in re.split(r"\s+", query) if len(w) >= 2]
        scored = []
        for m in mails:
            hay = f"{m.get('sender', '')} {m.get('subject', '')} {m.get('summary', '')}"
            score = sum(1 for w in words if w in hay) * 3 + (0 if m.get("read") else 1)
            scored.append((score, m))
        scored.sort(key=lambda x: -x[0])
        mail = scored[0][1]
        facts = {}
        if self.research_fn is not None:
            try:
                facts = self.research_fn(mail)
            except Exception:  # noqa: BLE001  (자료 검색이 실패해도 초안은 만든다)
                facts = {}
        data = self.analyzer.decode(mail.get("body") or mail.get("summary", ""), mail.get("senderRole", "boss"), "email",
                                    f"메일 제목: {mail.get('subject', '')}", sender_name=mail.get("sender", ""), facts=facts)
        card = {"type": "mail", "mail": {k: mail.get(k) for k in ("id", "sender", "subject", "receivedAt", "replyTo", "threadId", "senderRole")},
                "preview": (mail.get("summary") or "")[:160], "replies": data.get("replies", []),
                "sources": facts.get("sources", []), "conflicts": facts.get("conflicts", []),
                "hiddenMeaning": data.get("hiddenMeaning", "")}
        return {"reply": f"{mail.get('sender', '')}의 “{mail.get('subject', '')}” 메일에 대한 답장 초안이에요. 읽어 보고 조금만 고쳐서 보내세요.", "cards": [card]}

    def _t_summarize_meeting(self, args, original, ui, now):
        transcript = str(args.get("transcript") or _payload_text(original) or original).strip()
        if len(transcript) < 10:
            return {"reply": "요약할 회의 내용이 짧아요. 내용을 붙여넣거나 ‘회의 녹음’ 화면에서 녹음해 주세요.", "cards": []}
        result = summarize_meeting(transcript, self.provider_fn(), now)
        meeting = self.meetings.add(transcript, result)
        return {"reply": f"회의를 정리했어요: {meeting['title']}", "cards": [{"type": "meeting", "meeting": meeting}]}

    def _t_organize_drive(self, args, original, ui, now):
        from .google_service import GoogleError

        if self.drive_org is None:
            return {"reply": "드라이브 정리 기능을 쓸 수 없어요.", "cards": []}
        try:
            plan = self.drive_org.plan(str(args.get("request") or original))
        except GoogleError as err:
            msg = str(err)
            if msg.startswith("REAUTH:"):
                return {"reply": msg[len("REAUTH:"):], "cards": [{"type": "reauth", "label": "드라이브 권한 추가하고 다시 로그인"}]}
            return {"reply": msg, "cards": []}
        return {"reply": f"{plan['summary']} 아직 아무것도 바꾸지 않았어요. 아래 계획을 보고 괜찮으면 적용해 주세요.",
                "cards": [{"type": "drive_plan", "plan": plan}]}

    def _t_save_links(self, args, original, ui, now):
        from .link_library import LinkError

        if self.links is None:
            return {"reply": "링크 자료함을 쓸 수 없어요.", "cards": []}
        if not _URL.search(original):
            return {"reply": "저장할 링크가 보이지 않아요. https://로 시작하는 주소를 함께 보내 주세요.",
                    "cards": [{"type": "view", "view": "links", "label": "링크 자료함", "window": False}]}
        try:
            res = self.links.add(original, str(args.get("memo") or ""), str(args.get("category") or ""))
        except LinkError as err:
            return {"reply": str(err), "cards": []}
        added = res["added"]
        if not added:
            first = res["failed"][0]["error"] if res["failed"] else "링크를 읽지 못했어요."
            return {"reply": first, "cards": []}
        cats = sorted({i["category"] for i in added})
        reply = (f"‘{added[0]['title'][:40]}’을(를) ‘{added[0]['category']}’에 정리했어요."
                 if len(added) == 1 else f"링크 {len(added)}개를 {', '.join(cats)}(으)로 나눠 정리했어요.")
        if any(i.get("updated") for i in added):
            reply += " 이미 저장된 링크는 새로 읽어 갱신했어요."
        if res["failed"]:
            reply += f" {len(res['failed'])}개는 저장하지 않았어요: {res['failed'][0]['error']}"
        return {"reply": reply, "cards": [{"type": "links", "items": added}]}

    def _t_list_links(self, args, original, ui, now):
        if self.links is None:
            return {"reply": "링크 자료함을 쓸 수 없어요.", "cards": []}
        query = str(args.get("query") or "").strip()[:60]
        category = str(args.get("category") or "").strip()[:20]
        res = self.links.list(category, query)
        if not res["items"] and query and not category:  # 검색어가 카테고리 이름일 수 있다
            names = [c["name"] for c in res["categories"]]
            hit = next((n for n in names if query in n or n in query), "")
            if hit:
                res = self.links.list(hit, "")
        if not res["total"]:
            return {"reply": "아직 저장한 링크가 없어요. 링크를 붙여넣고 “정리해줘”라고 말해 보세요.", "cards": []}
        if not res["items"]:
            return {"reply": "조건에 맞는 링크를 찾지 못했어요.",
                    "cards": [{"type": "view", "view": "links", "label": "링크 자료함", "window": False}]}
        summary = ", ".join(f"{c['name']} {c['count']}" for c in res["categories"][:6])
        return {"reply": f"{len(res['items'])}개를 찾았어요. (전체 {res['total']}개 · {summary})",
                "cards": [{"type": "links", "items": res["items"][:8], "more": max(0, len(res["items"]) - 8)}]}

    def _t_glossary(self, args, original, ui, now):
        items = list_glossary(str(args.get("query") or ""))[:4]
        if not items:
            return {"reply": "사전에서 찾지 못했어요. 그 표현이 들어간 메시지를 붙여넣어 주시면 속뜻을 풀어 드릴게요.", "cards": []}
        return {"reply": f"사전에서 {len(items)}개를 찾았어요.", "cards": [{"type": "glossary", "items": items}]}

    weekly_fn: Callable[[dt.datetime], dict] | None = None  # server.py에서 연결
    todos: Any = None  # 할 일 목록 (server.py에서 연결)

    def _t_add_todo(self, args, original, ui, now):
        if self.todos is None:
            return {"reply": "할 일 목록을 쓸 수 없어요.", "cards": []}
        items = [i for i in (args.get("items") or []) if isinstance(i, dict) and str(i.get("text") or "").strip()][:10]
        if not items:
            return {"reply": "어떤 일을 적을까요? “금요일까지 시안 제출 할 일에 추가해줘”처럼 말해 주세요.", "cards": []}
        added = self.todos.add_many(items, "assistant")
        listing = self.todos.list(now.date())
        if not added:
            return {"reply": "이미 할 일 목록에 있는 일이에요.", "cards": [{"type": "todos", "items": listing["open"][:8], "counts": listing["counts"]}]}
        first = added[0]
        when = f" (마감 {first['due'] or first['dueDate']})" if (first.get("due") or first.get("dueDate")) else ""
        more = f" 외 {len(added) - 1}건" if len(added) > 1 else ""
        return {"reply": f"할 일에 담았어요: {first['text']}{when}{more}",
                "cards": [{"type": "todos", "items": listing["open"][:8], "counts": listing["counts"]}]}

    def _t_list_todos(self, args, original, ui, now):
        if self.todos is None:
            return {"reply": "할 일 목록을 쓸 수 없어요.", "cards": []}
        listing = self.todos.list(now.date())
        c = listing["counts"]
        if not c["open"]:
            return {"reply": "남은 할 일이 없어요. 회의 요약의 '해야 할 일'을 담거나 “○○ 할 일에 추가해줘”라고 말해 보세요.", "cards": []}
        extra = []
        if c["overdue"]:
            extra.append(f"마감 지난 일 {c['overdue']}건")
        if c["today"]:
            extra.append(f"오늘 마감 {c['today']}건")
        return {"reply": f"남은 할 일이 {c['open']}건이에요." + (f" ({', '.join(extra)})" if extra else ""),
                "cards": [{"type": "todos", "items": listing["open"][:10], "counts": c}]}

    def _t_weekly_report(self, args, original, ui, now):
        if self.weekly_fn is None:
            return {"reply": "주간 보고를 쓸 수 없어요.", "cards": []}
        r = self.weekly_fn(now)
        c = r["counts"]
        basis = f"일정 {c['events']}건, 회의 {c['meetings']}건, 보낸 메일 {c['sent']}건, 모은 자료 {c['links']}건"
        return {"reply": f"이번 주 주간 보고 초안이에요. ({basis}을 바탕으로 썼어요) 고칠 곳만 손보고 보내세요.",
                "cards": [{"type": "report", **r}]}

    def _t_set_theme(self, args, original, ui, now):
        theme = "dark" if args.get("theme") == "dark" else "light"
        return {"reply": "밤 테마(다크 모드)로 바꿨어요." if theme == "dark" else "낮 테마(라이트 모드)로 바꿨어요.",
                "cards": [], "ui": {"theme": theme}}

    def _t_open_view(self, args, original, ui, now):
        view = args.get("view") if args.get("view") in VIEWS else "today"
        popup = bool(args.get("window")) or bool(re.search(r"새\s*창|별도\s*창|따로\s*창|팝업|분리", original))
        where = "새 창으로 " if popup else ""
        return {"reply": f"{VIEW_NAMES[view]} 화면을 {where}열게요.",
                "cards": [{"type": "view", "view": view, "label": VIEW_NAMES[view], "window": popup}]}

