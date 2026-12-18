"""새 메일 쓰기 코치: 받는 사람(To)·참조(CC)·숨은참조(BCC) 배치, 호칭 순서, 제목 말머리, 첨부 누락, 서명을 발송 전에 점검한다.

기획서 4.3의 규칙을 따른다.
- To: 직접 처리할 담당자. 상급자·고객사가 앞에 오도록 정렬한다.
- CC: 공유 대상. 거래처에 보내면서 To에 함께 넣은 우리 쪽 상사, 또는 사용자가 지정한 '내 상사'는 CC로 옮긴다.
- BCC: 서로 주소가 보이면 안 되는 외부 다수. 사내 팀원을 BCC에 숨기면 CC로 옮긴다.
"""

from __future__ import annotations

import re
from email.utils import getaddresses
from typing import Any

from .ai_provider import ProviderUnavailableError
from .analyzer import structure_checks
from .minefield_rules import detect_rule_mines

# 직급이 높을수록 큰 값 (호칭 순서 정렬용)
_RANKS = (
    ("대표", 100), ("사장", 95), ("부사장", 90), ("전무", 85), ("상무", 80), ("이사", 75), ("본부장", 70),
    ("실장", 65), ("부장", 60), ("차장", 55), ("팀장", 50), ("파트장", 48), ("과장", 45), ("책임", 44),
    ("매니저", 40), ("대리", 35), ("선임", 32), ("주임", 30), ("사원", 20), ("인턴", 10),
    ("ceo", 100), ("cto", 95), ("director", 70), ("head", 60), ("lead", 50), ("manager", 40),
)
_BOSS_MIN_RANK = 50  # 팀장 이상을 '상사'로 본다
_ATTACH_WORDS = re.compile(
    r"첨부|붙임|동봉|파일\s*(?:을|를)?\s*(?:보내|전달|공유|드립|드려|첨부)|아래\s*자료|자료\s*(?:를|을)?\s*(?:첨부|보내|전달|드립)|attached|attachment",
    re.I,
)
_CC_MENTION = re.compile(r"참조|CC|공유\s*차|공유드|함께\s*공유")
_PREFIX_RULES = (
    ("[긴급]", r"긴급|급히|당일\s*필수|즉시"),
    ("[시안 전달]", r"시안|디자인\s*안|목업"),
    ("[일정 안내]", r"일정\s*(?:안내|공지)|미팅\s*일정|회의\s*일정|정기\s*미팅|공지"),
    ("[협조 요청]", r"협조|공유\s*부탁|주실\s*수|부탁드|보내\s*주|주세요"),
    ("[보고]", r"보고|결과|진행\s*현황|완료\s*되었"),
    ("[문의]", r"문의|궁금|여쭤|질문"),
    ("[공유]", r"공유|안내|참고"),
    ("[회신]", r"회신|답변"),
)


def parse_recipients(value: Any) -> list[dict[str, str]]:
    """'이름 <a@b.com>, c@d.com' 형태를 [{name,email}]로. 쉼표·세미콜론·줄바꿈 구분."""
    if isinstance(value, list):
        value = ",".join(str(v) for v in value)
    text = str(value or "").replace(";", ",").replace("\n", ",")
    out: list[dict[str, str]] = []
    for name, addr in getaddresses([text]):
        addr = addr.strip().lower()
        if addr:
            out.append({"name": name.strip(), "email": addr})
    return out


def _fmt(r: dict[str, str]) -> str:
    return f"{r['name']} <{r['email']}>" if r["name"] else r["email"]


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1] if "@" in addr else ""


def rank_of(r: dict[str, str]) -> int:
    hay = f"{r.get('name', '')} {r.get('email', '').split('@')[0]}".lower()
    best = 0
    for word, value in _RANKS:
        if word in hay:
            best = max(best, value)
    return best


def call_name(r: dict[str, str]) -> str:
    """인사말 호칭: '정팀장' → '정팀장님', 이름이 없으면 주소 앞부분."""
    name = re.sub(r"\([^)]*\)", "", r.get("name") or "").strip()
    if not name:
        return f"{r['email'].split('@')[0]}님"
    parts = name.split()
    # 주소록 형식 '김민수 팀장' → '김민수 팀장님' (직함은 살린다)
    if len(parts) >= 2 and re.fullmatch(r"(대표|사장|이사|상무|전무|본부장|실장|부장|팀장|센터장|원장|차장|과장|대리|선임|책임|수석|매니저|주임|사원|연구원)님?", parts[1]):
        name = f"{parts[0]} {parts[1]}"
    else:
        name = parts[0]
    return name if name.endswith("님") else f"{name}님"


def suggest_prefix(subject: str, body: str) -> str:
    text = f"{subject} {body}"
    for prefix, pat in _PREFIX_RULES:
        if re.search(pat, text):
            return prefix
    return "[요청]"


SUBJECT_PROMPT = """당신은 한국 직장 메일 제목을 다듬는 도우미입니다. JSON 객체 하나만 출력하세요: {"subject": "새 제목"}
규칙: [말머리]로 시작, 전체 40자 이내, 무엇을 왜 보내는지 핵심이 드러나게, 본문에 없는 날짜·숫자·이름은 지어내지 말 것, 느낌표·이모티콘 금지."""


def suggest_subject_ai(provider: Any, current: str, body: str) -> str:
    """AI가 연결돼 있으면 말머리 + 핵심 요약 제목을 제안한다. 없거나 실패하면 빈 문자열."""
    if provider is None or not (body or "").strip():
        return ""
    try:
        raw, _ = provider.generate_json(SUBJECT_PROMPT, f"현재 제목(말머리 추천 포함): {current}\n본문:\n{body[:1500]}")
    except ProviderUnavailableError:
        return ""
    except Exception:  # noqa: BLE001
        return ""
    subject = re.sub(r"\s+", " ", str((raw or {}).get("subject") or "")).strip()
    if not subject.startswith("[") or len(subject) > 60 or re.search(r"!{1,}|ㅋ|ㅠ", subject):
        return ""
    return subject


def _signature_text(sig: Any) -> str:
    if isinstance(sig, dict):
        name = str(sig.get("name") or "").strip()
        team = str(sig.get("team") or "").strip()
        phone = str(sig.get("phone") or "").strip()
        if not name:
            return ""
        lines = [f"{name} 드림"]
        tail = " | ".join(p for p in (team, phone) if p)
        if tail:
            lines.append(tail)
        return "\n".join(lines)
    return str(sig or "").strip()[:200]


def coach_mail(data: dict[str, Any]) -> dict[str, Any]:
    to = parse_recipients(data.get("to"))
    cc = parse_recipients(data.get("cc"))
    bcc = parse_recipients(data.get("bcc"))
    my_domain = str(data.get("myDomain") or "").strip().lower().lstrip("@")
    me = str(data.get("me") or "").strip().lower()
    bosses = {r["email"] for r in parse_recipients(data.get("bosses"))}
    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "").strip()
    attach_count = int(data.get("attachments") or 0)
    signature = _signature_text(data.get("signature"))

    issues: list[dict[str, str]] = []

    def add(severity: str, cid: str, title: str, detail: str, fix: str = "") -> None:
        issues.append({"id": cid, "severity": severity, "title": title, "detail": detail, "fix": fix})

    def external(r: dict[str, str]) -> bool:
        return bool(my_domain) and _domain(r["email"]) != my_domain

    def is_my_boss(r: dict[str, str]) -> bool:
        return r["email"] in bosses

    # 0) 기본 형식
    for r in to + cc + bcc:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", r["email"]):
            add("high", "bad_email", f"메일 주소 형식 오류: {r['email']}", "주소를 다시 확인해 주세요. 잘못된 주소는 발송이 실패하거나 엉뚱한 사람에게 갑니다.")
    if not to and not bcc:
        add("high", "no_to", "받는 사람(To)이 비어 있어요", "직접 답해야 할 주 담당자를 To에 넣어 주세요.")

    # 1) 중복
    seen: dict[str, str] = {}
    for label, group in (("To", to), ("CC", cc), ("BCC", bcc)):
        for r in group:
            if r["email"] in seen:
                add("medium", f"dup_{r['email']}", f"{r['email']}이(가) {seen[r['email']]}와 {label}에 모두 있어요", "한 곳에만 넣어도 충분합니다.")
            else:
                seen[r["email"]] = label

    new_to, new_cc, new_bcc = list(to), list(cc), list(bcc)

    # 2) 외부 다수 노출 (개인정보 사고)
    ext_visible = [r for r in to + cc if external(r)]
    ext_domains = {_domain(r["email"]) for r in ext_visible}
    if my_domain and (len(ext_visible) >= 3 or (len(ext_visible) >= 2 and len(ext_domains) >= 2)):
        add(
            "high", "ext_exposed", "외부 수신자들의 메일 주소가 서로 노출돼요",
            f"서로 다른 외부 수신자 {len(ext_visible)}명이 To/CC에 함께 있습니다. 개인정보 노출 사고로 이어질 수 있어요.",
            "To에는 본인을 두고, 외부 수신자는 모두 BCC로 옮기세요.",
        )
        ext_set = {r["email"] for r in ext_visible}
        new_to = [r for r in new_to if r["email"] not in ext_set]
        new_cc = [r for r in new_cc if r["email"] not in ext_set]
        new_bcc = new_bcc + ext_visible
        if me and not new_to:
            new_to = [{"name": "", "email": me}]

    # 3) 공유용 상사가 To에 함께 있음 → CC
    #    - 사용자가 '내 상사'로 지정한 사람, 또는
    #    - 거래처(외부)에 보내면서 To에 같이 넣은 우리 쪽 팀장급
    #    타팀 팀장처럼 '실제 처리 담당'인 사내 상급자는 To에 두고 순서만 앞으로 둔다.
    has_ext_in_to = any(external(r) for r in to)
    sharing = [
        r for r in to
        if len(to) > 1 and (is_my_boss(r) or (has_ext_in_to and not external(r) and rank_of(r) >= _BOSS_MIN_RANK))
    ]
    if sharing:
        names = ", ".join(_fmt(r) for r in sharing)
        add("medium", "boss_in_to", "공유용 상사가 To에 있어요", f"{names}은(는) 직접 처리 대상이 아니라 보고·공유 대상이라 CC가 맞습니다.", "상사는 CC로 옮기고 To에는 실제 담당자만 남기세요.")
        ids = {r["email"] for r in sharing}
        new_to = [r for r in new_to if r["email"] not in ids]
        new_cc = new_cc + sharing

    # 4) 서로 다른 외부 거래처가 To에 나란히
    ext_to = [r for r in to if external(r)]
    if my_domain and len({_domain(r["email"]) for r in ext_to}) >= 2 and "ext_exposed" not in {i["id"] for i in issues}:
        add("high", "multi_client_to", "서로 다른 거래처가 To에 나란히 있어요", "거래처끼리 서로의 연락처와 거래 사실을 알게 됩니다.", "거래처별로 따로 보내거나 BCC로 보내세요.")

    # 5) BCC에 사내 팀원 → CC
    internal_bcc = [r for r in bcc if my_domain and not external(r)]
    if internal_bcc:
        add("medium", "internal_bcc", "사내 팀원이 BCC에 있어요", "'전체 답장'이 눌리면 민망한 상황이 생길 수 있어요. 사내 공유는 CC가 투명합니다.", "사내 공유 대상은 CC로 옮기세요.")
        ids = {r["email"] for r in internal_bcc}
        new_bcc = [r for r in new_bcc if r["email"] not in ids]
        new_cc = new_cc + internal_bcc

    # 6) 호칭·직급 순서: 고객사(외부) 먼저, 그다음 직급 높은 순
    def order(group: list[dict[str, str]]) -> list[dict[str, str]]:
        return sorted(group, key=lambda r: (0 if external(r) else 1, -rank_of(r)))

    ordered_to, ordered_cc = order(new_to), order(new_cc)
    if [r["email"] for r in ordered_to] != [r["email"] for r in new_to] or [r["email"] for r in ordered_cc] != [r["email"] for r in new_cc]:
        add("low", "rank_order", "받는 사람 순서를 바꾸는 게 좋아요", "고객사와 상급자를 앞에 두는 것이 예의입니다.",
            "추천: " + ", ".join(call_name(r) for r in ordered_to + ordered_cc))
    new_to, new_cc = ordered_to, ordered_cc

    # 7) 본문: 인사말(호칭 순서대로) + 참조 언급 + 서명
    lines = body.split("\n") if body else []
    greet_names = [call_name(r) for r in new_to if r["email"] != me]
    has_greeting = bool(lines) and bool(re.match(r"\s*안녕하(?:세요|십니까)", lines[0]))
    if body and not has_greeting:
        greet = f"안녕하세요 {', '.join(greet_names)}." if greet_names and len(greet_names) <= 3 else "안녕하세요."
        add("low", "no_greeting", "인사말이 없어요", "업무 메일은 받는 분 호칭으로 시작하면 훨씬 정중해 보여요.", f"'{greet}'로 시작해 보세요.")
        lines.insert(0, greet)
        has_greeting = True
    if new_cc and not _CC_MENTION.search(body):
        names = ", ".join(call_name(r) for r in new_cc[:3])
        line = f"업무 공유차 {names} 참조드렸습니다."
        add("low", "cc_unmentioned", "CC로 넣은 분이 본문에 언급되지 않았어요", "받는 분이 왜 참조가 걸렸는지 궁금해할 수 있어요.", f"본문에 '{line}'를 추가하세요.")
        lines.insert(1 if has_greeting else 0, line)
    if signature:
        first_sig_line = signature.split("\n")[0].replace(" 드림", "")
        if first_sig_line and first_sig_line not in body:
            add("low", "no_signature", "서명이 빠졌어요", "이름·소속·연락처가 있으면 받는 분이 바로 연락할 수 있어요.", "저장해 둔 서명을 끝에 붙였어요.")
            lines += ["", signature]
    elif body and not re.search(r"드림|올림|배상", body):
        add("low", "signature_tip", "서명을 저장해 두면 편해요", "'더 정확하게 점검하기'에 이름·팀·연락처를 저장하면 메일 끝에 자동으로 붙여 드려요.")
    new_body = "\n".join(lines).strip()

    # 8) 제목
    new_subject = subject
    if not subject:
        add("high", "no_subject", "제목이 비어 있어요", "제목 없는 메일은 스팸처럼 보이고 우선순위에서 밀립니다.", "핵심을 담은 제목을 쓰세요. 예: [요청] 12월 주간보고 검토")
        new_subject = f"{suggest_prefix('', body)} "
    else:
        if not re.match(r"^\s*(?:re|fwd?)\s*:|^\s*\[", subject, re.I):
            pre = suggest_prefix(subject, body)
            add("low", "no_prefix", "제목에 말머리가 없어요", "[시안 전달]·[협조 요청]·[일정 안내] 같은 말머리가 있으면 받는 사람이 용건을 바로 알아봅니다.", f"'{pre} {subject}'처럼 바꿔 보세요.")
            new_subject = f"{pre} {subject}"
        if len(subject) > 50:
            add("low", "long_subject", "제목이 너무 길어요", "모바일에서 잘립니다. 50자 안쪽으로 줄이세요.")
        if re.search(r"!{2,}|급해|ㅠ|ㅋ", subject):
            add("medium", "loud_subject", "제목 어투가 가벼워요", "느낌표 여러 개나 감정 표현은 공식 메일에서 신뢰를 떨어뜨립니다.")

    # 9) 첨부 누락
    if _ATTACH_WORDS.search(body) and attach_count == 0:
        add("high", "missing_attachment", "본문에 첨부를 언급했는데 첨부파일이 없어요", "'첨부드립니다'라고 쓰고 파일을 빠뜨리는 것이 가장 흔한 실수입니다.", "아래 '첨부파일'에서 파일을 붙여 주세요.")
    elif attach_count > 0 and not _ATTACH_WORDS.search(body):
        add("low", "unmentioned_attachment", "첨부파일이 있는데 본문에 언급이 없어요", "'자료를 첨부드립니다'처럼 한 줄 알려 주면 놓치지 않아요.")

    # 10) 본문 표현 (기존 룰 엔진 재사용)
    any_ext = any(external(r) for r in to + cc + bcc)
    sender_role = "client" if any_ext else ("boss" if any(rank_of(r) >= _BOSS_MIN_RANK for r in to) else "senior")
    mines = detect_rule_mines(body, sender=sender_role, channel="email") if body else []
    structure = structure_checks(body, sender_role, "email") if body else []
    if mines:
        add("medium", "body_mines", f"본문에 고칠 표현이 {len(mines)}건 있어요", "답장 코치의 지뢰 검수와 같은 기준입니다: " + ", ".join(f"'{m['phrase']}'" for m in mines[:4]))

    penalty = {"high": 22, "medium": 10, "low": 4}
    score = max(8, 100 - sum(penalty[i["severity"]] for i in issues))
    suggestion = {
        "to": ", ".join(_fmt(r) for r in new_to),
        "cc": ", ".join(_fmt(r) for r in new_cc),
        "bcc": ", ".join(_fmt(r) for r in new_bcc),
        "subject": new_subject,
        "body": new_body,
    }
    original = {"to": ", ".join(_fmt(r) for r in to), "cc": ", ".join(_fmt(r) for r in cc),
                "bcc": ", ".join(_fmt(r) for r in bcc), "subject": subject, "body": body}
    return {
        "score": score,
        "issues": issues,
        "mines": mines,
        "structureChecks": structure,
        "senderRole": sender_role,
        "suggestion": suggestion,
        "changed": suggestion != original,
    }
