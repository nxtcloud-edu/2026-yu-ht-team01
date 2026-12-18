"""하이브리드 분석 엔진: 1단계 룰 엔진 + 2단계 AI 문맥 분석 + 무장애 Fallback + Diff 생성."""

from __future__ import annotations

import difflib
import re
from datetime import datetime
from typing import Any

from .ai_provider import AIProvider, ProviderUnavailableError
from .glossary import detect_glossary
from .minefield_rules import deduplicate_spans, detect_rule_mines
from .presets import PRESET_DECODE_CACHE, PRESET_DRAFT_CACHE
from .prompts import (
    CHECK_DRAFT_SYSTEM_PROMPT,
    DECODE_SYSTEM_PROMPT,
    build_check_draft_user_prompt,
    build_decode_user_prompt,
)
from .schemas import (
    clean_channel,
    clean_sender,
    clean_tone,
    normalize_decode_response,
    safety_grade,
    sender_honorific,
    urgency_level,
)


def compute_diff_segments(original: str, improved: str) -> list[dict[str, str]]:
    """원문과 교정본 사이의 시각적 Diff 조각(equal / remove / add)을 계산한다."""
    orig_tokens = re.findall(r"\S+|\s+", original)
    impr_tokens = re.findall(r"\S+|\s+", improved)
    matcher = difflib.SequenceMatcher(None, orig_tokens, impr_tokens)
    segments: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            text = "".join(orig_tokens[i1:i2])
            if text:
                segments.append({"type": "equal", "text": text})
        elif tag == "delete":
            text = "".join(orig_tokens[i1:i2])
            if text:
                segments.append({"type": "remove", "text": text})
        elif tag == "insert":
            text = "".join(impr_tokens[j1:j2])
            if text:
                segments.append({"type": "add", "text": text})
        elif tag == "replace":
            rem = "".join(orig_tokens[i1:i2])
            add = "".join(impr_tokens[j1:j2])
            if rem:
                segments.append({"type": "remove", "text": rem})
            if add:
                segments.append({"type": "add", "text": add})
    return segments


def calculate_safety_score(mines: list[dict[str, Any]], text: str, channel: str) -> int:
    """탐지된 지뢰와 형식 완성도를 바탕으로 사회생활 안전 점수(0~100)를 산출한다."""
    high_cnt = sum(1 for m in mines if m.get("severity") == "high")
    med_cnt = sum(1 for m in mines if m.get("severity") != "high")
    penalty = high_cnt * 22 + med_cnt * 10
    if channel == "email" and len(text.strip()) >= 12:
        if "안녕" not in text and "감사" not in text and "드립니다" not in text:
            penalty += 6
    return max(8, min(100, 100 - penalty))


def structure_checks(text: str, sender: str, channel: str) -> list[dict[str, str]]:
    """문장 단위 지뢰 외에 글 전체 구조(인사·맺음말·두괄식·구체 시각)를 점검한다."""
    body = text.strip()
    if len(body) < 8:
        return []
    is_email = channel == "email"
    formal = sender in ("boss", "client")
    checks: list[dict[str, str]] = []

    def add(cid: str, ok: bool, label: str, hint: str) -> None:
        checks.append({"id": cid, "ok": ok, "label": label, "hint": "" if ok else hint})

    if is_email or formal:
        add("greeting", bool(re.search(r"안녕하세요|안녕하십니까", body)), "인사로 시작",
            "'안녕하세요 OOO님,'으로 시작하면 첫인상이 달라집니다.")
    if is_email or formal:
        add("closing", bool(re.search(r"감사합니다|부탁드립니다|드리겠습니다|바랍니다", body)), "맺음말",
            "'감사합니다.'로 끝맺으면 정중한 마무리가 됩니다.")
    promise = re.search(r"(?:드리겠습니다|드릴게요|보내겠습니다|전달하겠습니다|공유하겠습니다|회신하겠습니다)", body)
    if promise:
        has_time = bool(re.search(r"\d+\s*시|오전|오후|퇴근|월요일|화요일|수요일|목요일|금요일|\d+\s*월\s*\d+\s*일|까지", body))
        add("time", has_time, "약속에 구체 시각",
            "'언제까지'가 빠져 있습니다. '오늘 오후 4시까지'처럼 적어 주세요.")
    if len(body) > 160:
        add("length", False, "한눈에 읽히는 길이",
            "160자가 넘습니다. 결론을 첫 줄에 쓰고 나머지는 줄바꿈으로 나눠 보세요.")
    elif len(body) > 60:
        add("length", True, "한눈에 읽히는 길이", "")
    if re.search(r"(?:죄송|미안).{0,6}(?:합니다|해요)?[^.\n]*(?:는데|지만|으나)[^.\n]*$", body) and len(body) < 120:
        add("ending", False, "문장이 확실하게 끝남", "말끝을 흐리면 자신 없어 보입니다. 마지막은 '~하겠습니다.'로 닫아 보세요.")
    return checks


def _locate_ai_mines(draft: str, raw_ai_mines: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_ai_mines, list):
        return []
    located: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_ai_mines):
        if not isinstance(item, dict):
            continue
        phrase = str(item.get("phrase", "")).strip()
        if not phrase:
            continue
        start = draft.find(phrase)
        if start == -1:
            continue
        severity = str(item.get("severity", "medium")).lower()
        if severity not in ("high", "medium"):
            severity = "medium"
        located.append(
            {
                "id": f"ai-{idx}-{start}",
                "phrase": phrase,
                "start": start,
                "end": start + len(phrase),
                "severity": severity,
                "category": str(item.get("category") or "문맥 주의 표현").strip(),
                "reason": str(item.get("reason") or "상대방에게 부담이나 오해를 줄 수 있는 표현입니다.").strip(),
                "suggestion": str(item.get("suggestion") or "좀 더 구체적이고 정중한 표현으로 다듬어 보세요.").strip(),
                "source": "ai",
            }
        )
    return located


def _delay_to_question(match: re.Match[str]) -> str:
    """일방 지연 통보를 질문형으로 바꾸되, 사용자가 말한 시점은 바꾸지 않는다."""
    when = re.sub(r"\s+", " ", match.group(1))
    lead = {"내일": "내일 오전 10시까지", "모레": "모레 오전 10시까지", "나중에": "정리되는 대로"}.get(when, when)
    return f"{lead} 정리해 전달드려도 괜찮을까요? "


_DEADLINE_RE = re.compile(
    r"(?:(?:오늘|금일|내일|모레|이번\s*주|다음\s*주)\s*)?"
    r"(?:(?:월|화|수|목|금)요일\s*)?"
    r"(?:(?:오전|오후)\s*)?"
    r"(?:\d{1,2}시(?:\s*(?:\d{1,2}분|반))?|\d{1,2}월\s*\d{1,2}일|(?:월|화|수|목|금)요일|퇴근\s*(?:시간\s*)?|점심\s*)"
    r"\s*(?:전\s*)?(?:까지|전)"
)


def find_deadline(text: str) -> str | None:
    """메시지에 명시된 마감 표현(예: '금요일까지', '오후 3시 전')을 찾는다."""
    match = _DEADLINE_RE.search(text)
    return re.sub(r"\s+", " ", match.group(0)).strip() if match else None


def suggest_reply_time(now: datetime) -> str:
    """지금 시각 기준으로 지킬 수 있는 회신 약속 시각을 고른다."""
    if now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 16):
        return "월요일 오전 10시"
    if now.hour < 9:
        return "오늘 오전 11시"
    if now.hour < 16:
        hour = now.hour + 2
        return f"오늘 {'오전' if hour < 12 else '오후'} {hour if hour <= 12 else hour - 12}시"
    return "내일 오전 10시"


def display_honorific(raw_name: str, fallback: str) -> str:
    """'김팀장 <a@b.com>' 같은 보낸 사람 표기에서 호칭('김팀장님')을 만든다. 한글 이름이 없으면 기본 호칭."""
    name = re.sub(r"<[^>]*>|\([^)]*\)|[\"']", " ", raw_name or "").strip()
    name = re.sub(r"\s+", " ", name)
    if not re.search(r"[가-힣]{2,}", name):
        return fallback
    name = name.split(" ")[0]
    return name if name.endswith("님") else f"{name}님"


def clean_subject(subject: str) -> str:
    sub = re.sub(r"^(?:\s*(?:re|fwd?|회신|답장)\s*:\s*|\s*\[[^\]]{1,12}\]\s*)+", "", subject or "", flags=re.I).strip()
    sub = re.sub(r"\s*(?:건|관련|문의|요청|안내)$", "", sub).strip()  # "…제안 건" + "건 확인" 중복 방지
    return sub[:36]


def _fallback_decode(
    text: str, sender: str, channel: str, now: datetime | None = None, name: str = "", subject: str = "",
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned in PRESET_DECODE_CACHE:
        return dict(PRESET_DECODE_CACHE[cleaned])

    honorific = display_honorific(name, sender_honorific(sender))
    topic = clean_subject(subject)
    ack = f"보내주신 '{topic}' 건 잘 확인했습니다." if topic else "전달 주신 내용 잘 확인했습니다."
    facts = facts or {}
    doc_line = f" 관련해서 '{facts['docs'][0]}' 문서를 참고해 정리하겠습니다." if facts.get("docs") else ""
    is_email = channel == "email"
    greet = f"안녕하세요 {honorific}, " if is_email else f"안녕하세요 {honorific}! "
    closing = "\n감사합니다." if is_email else ""

    urgency_score = 62
    surface_score = 72
    surface_label = "정중·완곡함"
    hidden = f"{honorific}이 업무 진행 현황이나 검토 결과를 가능한 빠르게 확인하고 싶어 하는 메시지입니다."
    tip = "애매한 마감 시점은 추측하지 말고, 내가 완료할 수 있는 구체 시각을 먼저 제안하는 것이 안전합니다."
    actions = [
        {"id": 1, "task": "메시지 수신 확인과 예상 회신 시각을 10분 안에 먼저 알리기", "deadline": "10분 이내"},
        {"id": 2, "task": "핵심 결과물 또는 중간 진행 현황 정리해 공유하기", "deadline": "오늘 퇴근 전"},
    ]

    if any(k in cleaned for k in ("오늘 중", "금일", "퇴근 전", "바로", "급한 건 아니")):
        urgency_score = 86
        surface_score = 82 if ("~" in cleaned or "^^" in cleaned or "혹시" in cleaned) else 55
        surface_label = "부드럽지만 마감 압박" if surface_score >= 70 else "직접적·긴급"
        hidden = "부드럽게 표현했지만 실제로는 오늘 퇴근(17:30) 전까지 1차 결과물이나 회신이 반드시 필요하다는 뜻입니다."
        tip = "'급한 건 아니에요'를 믿고 내일로 넘기면 우선순위 감각이 부족해 보일 수 있습니다."
        actions = [
            {"id": 1, "task": "지금 바로 수신 확인 및 예상 전달 시각(예: 오후 4시) 답장하기", "deadline": "10분 이내"},
            {"id": 2, "task": "완벽한 최종본보다 핵심이 담긴 1차 초안 우선 공유하기", "deadline": "오늘 17:00 전"},
        ]
    elif any(k in cleaned for k in ("방향", "고민", "조금 더", "느낌", "수정", "보완", "다시")):
        urgency_score = 80
        surface_score = 78
        surface_label = "완곡한 수정 요청"
        hidden = "칭찬으로 시작했더라도 핵심은 '현재 안을 그대로 쓰기 어려우니 방향을 보완해 달라'는 수정 요청입니다."
        tip = "바로 전면 수정에 들어가기 전, 상대가 원하는 핵심 포인트 2가지를 먼저 확인하면 재작업을 줄일 수 있습니다."
        actions = [
            {"id": 1, "task": "원하는 핵심 방향·레퍼런스를 2가지 선택지로 되물어 합의하기", "deadline": "1시간 이내"},
            {"id": 2, "task": "합의된 방향 기준으로 수정 일정 재안내하기", "deadline": "오늘 중"},
        ]
    elif any(k in cleaned for k in ("확인했습니다", "알겠습니다", "넵", "네.")) and len(cleaned) <= 22:
        urgency_score = 72
        surface_score = 42
        surface_label = "짧고 건조함"
        hidden = "단순 확인일 수도 있지만, 빠진 내용이나 다음 진행 일정에 대한 선제 안내를 기다리고 있을 가능성이 큽니다."
        tip = "짧은 답장 뒤에는 '다음 액션과 예상 일정'을 한 줄 덧붙여 주도적인 인상을 남기세요."
        actions = [
            {"id": 1, "task": "방금 보낸 내용에 누락된 파일·결론·기한이 없는지 10초 점검하기", "deadline": "지금 바로"},
            {"id": 2, "task": "추가 수정 필요 여부 확인 및 다음 단계 일정 공유하기", "deadline": "30분 이내"},
        ]
    elif any(k in cleaned for k in ("편하실 때", "시간 되실 때", "한번 봐")):
        urgency_score = 74
        surface_score = 85
        surface_label = "매우 완곡·배려형"
        hidden = "말은 '편하실 때'지만 직장에서는 보통 당일 오후나 늦어도 내일 오전까지 확인해 달라는 완곡한 부탁입니다."
        tip = "언제까지 확인 가능한지 스스로 마감 시각을 정해 답장하면 프로답게 보입니다."

    now = now or datetime.now()
    deadline = find_deadline(cleaned)
    reply_time = suggest_reply_time(now)
    promise = f"말씀하신 {deadline.removesuffix('까지').removesuffix('전').strip()} 전까지" if deadline else f"{reply_time}까지"
    if deadline:
        actions = [
            {"id": 1, "task": "수신 확인과 마감 준수 여부를 먼저 답장하기", "deadline": "10분 이내"},
            {"id": 2, "task": "결과물을 정리해 요청받은 마감 전에 공유하기", "deadline": deadline},
        ]
    later = "월요일 오전 10시" if now.weekday() >= 4 else "내일 오전 10시"
    conflict_line = ""
    if facts.get("conflicts"):
        conflict_line = f"말씀 주신 시간에는 다른 일정이 있어({facts['conflicts'][0].rstrip('.')}) 조율을 부탁드립니다. "

    urgency_label = (
        "높음 · 당일 대응 권장"
        if urgency_score >= 80
        else ("중간 · 빠른 확인 필요" if urgency_score >= 60 else "여유 · 일정 내 처리")
    )

    replies = [
        {
            "tone": "safe",
            "label": "정중·안전형",
            "summary": "수신 확인과 명확한 회신 시각을 함께 전달",
            "text": f"{greet}{ack}{doc_line} 꼼꼼히 정리해서 {promise} 회신드리겠습니다.{closing}",
        },
        {
            "tone": "proactive",
            "label": "센스·적극형",
            "summary": "핵심 포인트를 먼저 확인해 재작업 방지",
            "text": f"{greet}{ack} 혹시 이번 건에서 특히 중점적으로 반영해야 할 포인트가 있을까요? 우선 1차 정리 후 {promise} 공유드리겠습니다.{closing}",
        },
        {
            "tone": "negotiate",
            "label": "일정 조율형",
            "summary": "현재 업무 상황을 알리고 현실적인 대안 시각 제안",
            "text": f"{greet}{ack} {conflict_line}현재 진행 중인 기존 업무 마감 작업으로 인해 {later}까지 정리해 전달드려도 괜찮을까요? 급히 필요한 부분이 있다면 우선순위 조정해 진행하겠습니다.{closing}",
        },
    ]

    return {
        "surfaceTone": {"label": surface_label, "score": surface_score},
        "realUrgency": {
            "label": urgency_label,
            "score": urgency_score,
            "level": urgency_level(urgency_score),
        },
        "hiddenMeaning": hidden,
        "warningTip": tip,
        "actionItems": actions,
        "replies": replies,
    }


def _fallback_improve_draft(
    draft: str,
    mines: list[dict[str, Any]],
    sender: str,
    channel: str,
    target_tone: str,
) -> tuple[str, str]:
    cleaned = draft.strip()
    if cleaned in PRESET_DRAFT_CACHE:
        cached = PRESET_DRAFT_CACHE[cleaned]
        return cached["improvedText"], cached["coachComment"]

    honorific = sender_honorific(sender)
    is_email = channel == "email"

    if not mines:
        if is_email and "안녕" not in cleaned:
            improved = f"안녕하세요 {honorific},\n{cleaned}\n감사합니다."
            return improved, "지뢰 표현이 없는 깔끔한 초안입니다. 이메일 형식에 맞게 인사와 맺음말만 더했습니다."
        return cleaned, "사회생활 지뢰 표현이 발견되지 않은 안정적인 답장입니다. 바로 보내셔도 좋습니다!"

    text = cleaned
    replacements = [
        (r"수고하(?:세요|십시오|셨습니다|셨어요|시구요|시길)[!~.\s]*", ""),
        (r"고생하(?:세요|십시오|시길)[!~.\s]*", ""),
        (r"(?<![가-힣A-Za-z0-9])(?:넵|넹|네엡|ㅇㅋ|오키)(?![가-힣A-Za-z0-9])", "네,"),
        (r"(?<![가-힣A-Za-z0-9])감사요(?![가-힣A-Za-z0-9])", "감사합니다"),
        (r"(?<![가-힣A-Za-z0-9])죄송요(?![가-힣A-Za-z0-9])", "죄송합니다"),
        (
            r"(?:제가\s*)?(?:오늘\s*)?(?:좀\s*)?(?:너무\s*)?(?:바빠서|정신이\s*없어서|시간이\s*(?:좀\s*)?없어서)",
            "현재 진행 중인 기존 업무 마감 작업으로 인해",
        ),
        (
            r"(내일|모레|다음\s*주에|나중에)\s*(?:드릴게요|드리겠습니다|보낼게요|보내겠습니다|보내드릴게요|보내드리겠습니다|할게요|하겠습니다|전달할게요|전달하겠습니다|전달드릴게요|전달드리겠습니다)[!~.\s]*",
            _delay_to_question,
        ),
        (
            r"(?:잘\s*)?모르겠(?:는데|습니다|어요|네요|는\s*부분은|지만)[^\n.!?,]*",
            "확인이 필요한 부분은 임의로 판단하지 않고 먼저 여쭙겠습니다.",
        ),
        (
            r"알아서\s*(?:해볼게요|해보겠습니다|할게요|하겠습니다|처리할게요)|대충\s*(?:해|정리|맞춰)[^\n.!?,]*",
            "초안 방향을 먼저 공유드린 뒤 진행하겠습니다.",
        ),
        (
            r"(?:그건|이건)?\s*(?:제|저희)\s*(?:담당|업무|소관)이?\s*아(?:니|닌)[^\n.!?,]*",
            "해당 부분은 담당자분 확인 후 빠르게 연결해 드리겠습니다.",
        ),
        (
            r"(?:미리\s*)?말씀(?:이|을)?\s*(?:안\s*주셔서|없으셔서|안\s*해\s*주셔서)|공유(?:가|를)\s*못\s*받아서",
            "제가 미처 확인하지 못한 부분이 있었습니다. 바로 확인해",
        ),
        (
            r"(?:어쩔\s*수\s*없|그건\s*(?:좀\s*)?안\s*될\s*것\s*같|불가능할\s*것\s*같|힘들\s*것\s*같)(?:습니다|아요|네요|은데요)?",
            "요청 주신 일정으로는 어렵지만, 대안 일정으로 진행하는 것은 가능합니다",
        ),
        (
            r"(?:빨리|얼른)\s*(?:주세요|보내주세요|확인해\s*주세요|부탁드립니다|해\s*주세요)|급해요[!~]*",
            "공유 부탁드려도 괜찮을까요?",
        ),
        (r"(?:혹시\s*)?(?:보셨나요|확인하셨나요|읽으셨나요)\??", "바쁘시겠지만 혹시 확인 가능하실지 조심스레 여쭙습니다."),
        (r"(?<![가-힣])(?:죄송한데|미안한데|미안하지만)(?![가-힣])", "죄송하지만"),
        (r"(?<![가-힣])알았어(?![가-힣요])", "알겠습니다"),
        (r"(?<![가-힣])(?:몰라)(?![가-힣요])", "확인이 필요합니다"),
        (r"(?i)asap|최대한\s*빨리|가능한\s*빨리|되도록\s*빨리", "오늘 중으로"),
        (r"(?:그건|그게|그렇게는)\s*아닌\s*것\s*같(?:은데요|아요|습니다)?", "한 번 더 확인해 보고 싶은 부분이 있습니다"),
        (r"(?<![가-힣])(?:아무튼|어쨌든|암튼)\s*", "정리하면, "),
        (r"그럼\s*이만[.\s!~]*", ""),
        (r"(?:ㅋㅋ+|ㅎㅎ+|ㅠㅠ+|ㅜㅜ+|\^\^)", ""),
        (r"~+", "."),
        (r"[!]{2,}", "."),
        (r"[?]{2,}", "?"),
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text)

    text = re.sub(r"\s{2,}", " ", text).strip()
    text = re.sub(r"([.?!])[.!?~]+", r"\1", text)  # '감사하겠습니다.!' 같은 겹친 문장부호 정리
    text = re.sub(r"^네,\s*(?=(팀장님|선임님|담당자님))", "", text).strip()
    text = re.sub(r"\.\.+", ".", text)
    if text and text[-1] not in ".?!":
        text += "."

    tone_extra = ""
    if target_tone == "proactive":
        tone_extra = " 추가로 우선 반영해야 할 포인트가 있다면 편하게 말씀해 주세요."
    elif target_tone == "negotiate" and "괜찮을까요" not in text:
        tone_extra = " 일정 조율이 필요하시면 편하신 시간대를 알려주시면 맞춰 진행하겠습니다."

    if is_email:
        header = f"안녕하세요 {honorific}," if "안녕" not in text else ""
        footer = "감사합니다." if "감사" not in text else ""
        parts = [p for p in (header, text + tone_extra, footer) if p]
        improved = "\n".join(parts)
    else:
        prefix = f"안녕하세요 {honorific}! " if "안녕" not in text and sender in ("boss", "client") else ""
        suffix = " 감사합니다." if "감사" not in text and sender in ("boss", "client") else ""
        improved = f"{prefix}{text}{tone_extra}{suffix}".strip()

    categories = list(dict.fromkeys(m["category"] for m in mines))
    cat_summary = ", ".join(categories[:3])
    comment = (
        f"탐지된 지뢰 {len(mines)}건({cat_summary})을 제거하고 "
        f"{'공식 이메일' if is_email else '비즈니스 메신저'} 격식에 맞춰 정중하게 교정했습니다."
    )
    return improved, comment


class OfficeLangAnalyzer:
    """속뜻 해독, 지뢰 탐지, 채널 변환을 총괄한다."""

    def __init__(self, provider: AIProvider | None = None) -> None:
        self.provider = provider or AIProvider()

    def decode(
        self, text: str, sender: str = "boss", channel: str = "slack", context: str = "", sender_name: str = "",
        facts: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        s = clean_sender(sender)
        c = clean_channel(channel)
        cleaned_text = text.strip()
        subject_match = re.search(r"메일 제목:\s*(.+)", context or "")
        subject = subject_match.group(1).strip() if subject_match else ""
        if sender_name:
            context = f"{context}\n보낸 사람 이름: {sender_name}"
        if facts and facts.get("contextText"):
            context = f"{context}\n[참고 자료]\n{facts['contextText']}"

        used_fallback = False
        provider_name = "fallback"
        try:
            raw, provider_name = self.provider.generate_json(
                DECODE_SYSTEM_PROMPT,
                build_decode_user_prompt(cleaned_text, s, c, context),
            )
            result = normalize_decode_response(raw, used_fallback=False, provider=provider_name)
            if not result["replies"]:
                fallback_data = _fallback_decode(cleaned_text, s, c, name=sender_name, subject=subject, facts=facts)
                result["replies"] = fallback_data["replies"]
            result["phrases"] = detect_glossary(cleaned_text)
            return result
        except ProviderUnavailableError:
            used_fallback = True
            fallback_data = _fallback_decode(cleaned_text, s, c, name=sender_name, subject=subject, facts=facts)
            result = normalize_decode_response(fallback_data, used_fallback=used_fallback, provider="fallback")
            result["phrases"] = detect_glossary(cleaned_text)
            return result

    def check_draft(
        self,
        draft: str,
        sender: str = "boss",
        channel: str = "slack",
        target_tone: str = "safe",
        received_message: str = "",
        reference_doc: str = "",
    ) -> dict[str, Any]:
        s = clean_sender(sender)
        c = clean_channel(channel)
        t = clean_tone(target_tone)
        cleaned_draft = draft.strip()

        rule_mines = detect_rule_mines(cleaned_draft, sender=s, channel=c)
        ai_mines: list[dict[str, Any]] = []
        improved_text = ""
        coach_comment = ""
        used_fallback = False
        provider_name = "fallback"

        try:
            raw, provider_name = self.provider.generate_json(
                CHECK_DRAFT_SYSTEM_PROMPT,
                build_check_draft_user_prompt(cleaned_draft, s, c, t, received_message, reference_doc),
            )
            ai_mines = _locate_ai_mines(cleaned_draft, raw.get("mines"))
            improved_text = str(raw.get("improvedText") or "").strip()
            coach_comment = str(raw.get("coachComment") or "").strip()
        except ProviderUnavailableError:
            used_fallback = True
            if cleaned_draft in PRESET_DRAFT_CACHE:
                cached = PRESET_DRAFT_CACHE[cleaned_draft]
                ai_mines = _locate_ai_mines(cleaned_draft, cached.get("aiMines"))

        merged_mines = deduplicate_spans(rule_mines + ai_mines)
        for idx, mine in enumerate(merged_mines, start=1):
            mine["id"] = f"m{idx}"

        if not improved_text:
            improved_text, fallback_comment = _fallback_improve_draft(cleaned_draft, merged_mines, s, c, t)
            if not coach_comment:
                coach_comment = fallback_comment

        safety_score = calculate_safety_score(merged_mines, cleaned_draft, c)
        recheck_mines = detect_rule_mines(improved_text, sender=s, channel=c)
        improved_score = max(92, calculate_safety_score(recheck_mines, improved_text, c)) if not recheck_mines else max(
            safety_score + 10, calculate_safety_score(recheck_mines, improved_text, c)
        )
        improved_score = max(min(99, improved_score), safety_score)

        return {
            "mode": "check_draft",
            "provider": provider_name,
            "usedFallback": used_fallback,
            "originalText": cleaned_draft,
            "safetyScore": safety_score,
            "safetyGrade": safety_grade(safety_score),
            "mines": merged_mines,
            "improvedText": improved_text,
            "improvedScore": improved_score,
            "improvedGrade": safety_grade(improved_score),
            "diffSegments": compute_diff_segments(cleaned_draft, improved_text),
            "structureChecks": structure_checks(cleaned_draft, s, c),
            "coachComment": coach_comment
            or "사회생활 실수 표현을 다듬어 한층 신뢰감 있는 답장으로 교정했습니다.",
        }

    def scan(self, draft: str, sender: str = "boss", channel: str = "slack") -> dict[str, Any]:
        """AI 호출 없이 룰 엔진만 돌리는 빠른 검사 (입력 중 표시·전송 전 확인용)."""
        s = clean_sender(sender)
        c = clean_channel(channel)
        text = draft.strip()
        mines = detect_rule_mines(text, sender=s, channel=c)
        return {"originalText": text, "mines": mines, "safetyScore": calculate_safety_score(mines, text, c)}

    def convert_channel(self, text: str, sender: str = "boss", target_channel: str = "email") -> dict[str, Any]:
        """완성된 답장을 슬랙 ↔ 이메일 형식으로 즉시 변환한다."""
        s = clean_sender(sender)
        c = clean_channel(target_channel)
        honorific = sender_honorific(s)
        body = text.strip()

        # 기존 인사/맺음말을 부드럽게 정리
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        core_lines = []
        for ln in lines:
            if re.match(r"^안녕하세요[\s,!.가-힣]*$", ln):
                continue
            if re.match(r"^(감사합니다|확인 감사합니다|고맙습니다|좋은 하루 보내세요)[.\s!]*$", ln):
                continue
            core_lines.append(ln)
        core = "\n".join(core_lines) if core_lines else body

        if c == "email":
            subject = f"[업무 회신] 요청 주신 내용 확인 및 일정 공유드립니다"
            converted = (
                f"제목: {subject}\n\n"
                f"안녕하세요 {honorific},\n\n"
                f"{core}\n\n"
                f"추가로 필요하신 사항이 있으면 언제든 말씀해 주세요.\n"
                f"감사합니다."
            )
        else:
            one_line = re.sub(r"^제목:.*\n+", "", core).strip()
            one_line = re.sub(r"\n+", " ", one_line)
            converted = f"안녕하세요 {honorific}! {one_line} 감사합니다."

        return {
            "targetChannel": c,
            "convertedText": converted,
        }
