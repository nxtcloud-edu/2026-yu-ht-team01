"""1단계 결정론적 한국어 직장 '사회생활 지뢰' 탐지 룰 엔진."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MineRule:
    rule_id: str
    pattern: str
    severity: str  # "high" | "medium"
    category: str
    reason: str
    suggestion: str
    senders: tuple[str, ...] = ("boss", "senior", "peer", "client")
    channels: tuple[str, ...] = ("slack", "email")
    min_count: int = 1


RULES: list[MineRule] = [
    MineRule(
        rule_id="sugo_boss",
        pattern=r"수고하(?:세요|십시오|셨습니다|셨어요|시구요|시길)[!~.\s]*",
        severity="high",
        category="윗사람 금지 표현",
        reason="'수고하세요'는 윗사람이 아랫사람에게 쓰는 표현으로, 상사·거래처에게 쓰면 대표적인 직장 말실수입니다.",
        suggestion="감사합니다. / 고생 많으셨습니다.",
        senders=("boss", "senior", "client"),
    ),
    MineRule(
        rule_id="gosaeng_boss",
        pattern=r"고생하(?:세요|십시오|시길)[!~.\s]*",
        severity="high",
        category="윗사람 부적절 인사",
        reason="윗사람이나 거래처에게 '고생하세요'라고 하면 위에서 내려다보는 듯한 뉘앙스로 들릴 수 있습니다.",
        suggestion="감사합니다. 편안한 하루 보내세요.",
        senders=("boss", "client"),
    ),
    MineRule(
        rule_id="slang_email_or_formal",
        pattern=r"(?<![가-힣A-Za-z0-9])(?:넵|넹|네엡|ㅇㅋ|오키|감사요|죄송요|알겠슴다|고맙습니다요)(?![가-힣A-Za-z0-9])",
        severity="medium",
        category="과도한 축약·구어체",
        reason="공식 업무 메일이나 상사·거래처 대상 메시지에서는 메신저 축약어가 가벼운 인상을 줍니다.",
        suggestion="네, 알겠습니다. / 감사합니다.",
        senders=("boss", "senior", "peer", "client"),
        channels=("email",),
    ),
    MineRule(
        rule_id="slang_boss_slack",
        pattern=r"(?<![가-힣A-Za-z0-9])(?:넵|넹|네엡|ㅇㅋ|오키|감사요|죄송요)(?![가-힣A-Za-z0-9])",
        severity="medium",
        category="비격식 축약어",
        reason="팀장·임원이나 외부 거래처에게는 슬랙에서도 '넵' 대신 정중한 '네, 확인했습니다'가 훨씬 안전합니다.",
        suggestion="네, 확인했습니다",
        senders=("boss", "client"),
        channels=("slack",),
    ),
    MineRule(
        rule_id="busy_excuse",
        pattern=r"(?:제가\s*)?(?:오늘\s*)?(?:좀\s*)?(?:너무\s*)?(?:바빠서|정신이\s*없어서|시간이\s*(?:좀\s*)?없어서)",
        severity="high",
        category="개인 사정 지연 핑계",
        reason="구체적인 업무 근거 없이 '바빠서'라고 하면 우선순위 관리가 안 되거나 협조 의지가 없어 보입니다.",
        suggestion="현재 진행 중인 기존 업무 마감 작업 중이라",
    ),
    MineRule(
        rule_id="unilateral_delay",
        pattern=r"(?:내일|모레|다음\s*주에|나중에)\s*(?:드릴게요|드리겠습니다|보낼게요|보내겠습니다|보내드릴게요|보내드리겠습니다|할게요|하겠습니다|전달할게요|전달하겠습니다|전달드릴게요|전달드리겠습니다)(?![?？])",
        severity="high",
        category="일방적 일정 지연 통보",
        reason="상대방 동의 없이 일정을 미루고 구체 시각도 없으면 책임감이 부족해 보입니다. 의문형으로 조율하세요.",
        suggestion="내일 오전 10시까지 전달드려도 괜찮을까요?",
        senders=("boss", "senior", "client"),
    ),
    MineRule(
        rule_id="dont_know",
        pattern=r"(?:잘\s*)?모르겠(?:는데|습니다|어요|네요|는\s*부분은|지만)",
        severity="high",
        category="대안 없는 '모르겠습니다'",
        reason="단순히 모른다고만 답하면 업무를 떠넘기는 인상을 줍니다. 어디까지 확인했고 무엇이 필요한지 적으세요.",
        suggestion="이 부분은 먼저 확인해 본 뒤 방향성 여쭙겠습니다",
    ),
    MineRule(
        rule_id="handle_myself_vague",
        pattern=r"알아서\s*(?:해볼게요|해보겠습니다|할게요|하겠습니다|처리할게요)|대충\s*(?:해|정리|맞춰)",
        severity="high",
        category="독단·막연한 진행 표현",
        reason="'알아서/대충 해보겠다'는 보고 누락과 방향 오류를 부르는 표현입니다. 기준을 먼저 합의하세요.",
        suggestion="초안 방향을 먼저 정리해 공유드린 뒤 진행하겠습니다",
    ),
    MineRule(
        rule_id="not_my_job",
        pattern=r"(?:그건|이건)?\s*(?:제|저희)\s*(?:담당|업무|소관)이?\s*아(?:니|닌)[^\n.!?,]*",
        severity="high",
        category="방어적 책임 회피",
        reason="딱 잘라 '내 일이 아니다'라고 하면 협업 태도가 거칠어 보입니다. 담당자 연결 의사를 함께 밝히세요.",
        suggestion="해당 내용은 담당자분께 확인 후 빠르게 연결해 드리겠습니다",
    ),
    MineRule(
        rule_id="blame_other",
        pattern=r"(?:미리\s*)?말씀(?:이|을)?\s*(?:안\s*주셔서|없으셔서|안\s*해\s*주셔서)|공유(?:가|를)\s*못\s*받아서",
        severity="high",
        category="상대방 탓 뉘앙스",
        reason="사실이라도 상대를 탓하는 문장은 갈등을 키웁니다. 확인 누락을 부드럽게 넘기고 해결책에 집중하세요.",
        suggestion="제가 미처 확인하지 못한 부분이 있었습니다. 바로 반영하겠습니다",
    ),
    MineRule(
        rule_id="flat_refusal",
        pattern=r"(?:어쩔\s*수\s*없|그건\s*(?:좀\s*)?안\s*될\s*것\s*같|불가능할\s*것\s*같|힘들\s*것\s*같)(?:습니다|아요|네요|은데요)?",
        severity="high",
        category="대안 없는 단정 거절",
        reason="안 된다는 결론만 말하면 협조가 막힙니다. 가능한 범위나 대체 일정을 반드시 함께 제안하세요.",
        suggestion="요청 주신 일정은 어렵지만, [대안 시각/범위]로 진행해 드릴 수 있습니다",
        senders=("boss", "senior", "client"),
    ),
    MineRule(
        rule_id="rude_push",
        pattern=r"(?:빨리|얼른)\s*(?:주세요|보내주세요|확인해\s*주세요|부탁드립니다|해\s*주세요)|급해요[!~]*",
        severity="high",
        category="직설적 재촉 표현",
        reason="'빨리/급해요'는 상대방에게 불쾌한 압박감을 줍니다. 마감 이유와 희망 시각을 정중히 안내하세요.",
        suggestion="후속 일정 진행을 위해 오늘 오후 3시까지 회신 부탁드려도 될까요?",
        senders=("boss", "senior", "client"),
    ),
    MineRule(
        rule_id="check_pressure",
        pattern=r"(?:혹시\s*)?(?:보셨나요|확인하셨나요|읽으셨나요)\??",
        severity="medium",
        category="추궁하는 듯한 확인 질문",
        reason="짧은 '확인하셨나요?'는 재촉·추궁으로 읽힐 수 있습니다. 배려 문구를 앞에 덧붙이세요.",
        suggestion="바쁘시겠지만 혹시 확인 가능하실지 조심스레 여쭙습니다.",
        senders=("boss", "client"),
    ),
    MineRule(
        rule_id="casual_sorry",
        pattern=r"(?<![가-힣])(?:죄송한데|미안한데|미안하지만)(?![가-힣])",
        severity="medium",
        category="구어체 사과 표현",
        reason="'죄송한데'는 말로 할 때 쓰는 구어체라 글에서는 가벼워 보입니다.",
        suggestion="죄송하지만 / 번거로우시겠지만",
        senders=("boss", "senior", "client"),
    ),
    MineRule(
        rule_id="emoticon_slang",
        pattern=r"(?:ㅋㅋ+|ㅎㅎ+|ㅠㅠ+|ㅜㅜ+|\^\^)",
        severity="high",
        category="비즈니스 부적절 이모티콘",
        reason="상사·거래처 메시지나 이메일에 자음/기호 이모티콘을 쓰면 격식이 크게 떨어집니다.",
        suggestion="이모티콘을 빼고 정중한 문장으로 마무리하세요.",
        senders=("boss", "client"),
    ),
    MineRule(
        rule_id="emoticon_email",
        pattern=r"(?:ㅋㅋ+|ㅎㅎ+|ㅠㅠ+|ㅜㅜ+|\^\^)",
        severity="high",
        category="이메일 이모티콘 사용",
        reason="이메일에서는 동료 사이라도 자음 이모티콘(ㅋㅋ, ㅠㅠ 등)을 피하는 것이 기본 예절입니다.",
        suggestion="이모티콘 없이 담백하게 작성하세요.",
        senders=("senior", "peer"),
        channels=("email",),
    ),
    MineRule(
        rule_id="tilde_email",
        pattern=r"~+",
        severity="medium",
        category="이메일 물결표(~) 사용",
        reason="이메일에서 물결표는 공식 문서의 신뢰감과 진중함을 떨어뜨립니다.",
        suggestion="마침표(.)로 깔끔하게 마무리하세요.",
        channels=("email",),
    ),
    MineRule(
        rule_id="tilde_boss_slack",
        pattern=r"~+",
        severity="medium",
        category="상사·거래처 물결표(~)",
        reason="팀장·거래처에게 물결표를 쓰면 긴장감이 부족하거나 가볍게 보일 수 있습니다.",
        suggestion="마침표(.)로 단정하게 표현하세요.",
        senders=("boss", "client"),
        channels=("slack",),
    ),
    MineRule(
        rule_id="multi_punct",
        pattern=r"[!]{2,}|[?]{2,}",
        severity="medium",
        category="문장부호 과다 사용",
        reason="느낌표·물음표를 연달아 쓰면 감정이 앞서거나 다그치는 인상을 줍니다.",
        suggestion="문장부호는 1개 이하로 절제하세요.",
    ),
    MineRule(
        rule_id="abrupt_closing",
        pattern=r"그럼\s*이만[.\s!~]*",
        severity="medium",
        category="성의 없는 끝인사",
        reason="'그럼 이만'은 비즈니스 메일 맺음말로 무성의하게 느껴집니다.",
        suggestion="감사합니다. 좋은 하루 보내세요.",
        channels=("email",),
    ),
    MineRule(
        rule_id="banmal_ending",
        pattern=r"(?<![가-힣])(?:알았어|몰라|했어|맞아|됐어|싫어|그래)(?![가-힣요])",
        severity="high",
        category="반말 어미",
        reason="상사·거래처에게 반말 어미는 가장 큰 실례입니다. 해요체나 합쇼체로 바꾸세요.",
        suggestion="알겠습니다. / 확인했습니다.",
        senders=("boss", "client", "senior"),
    ),
    MineRule(
        rule_id="vague_asap",
        pattern=r"(?i)asap|최대한\s*빨리|가능한\s*빨리|되도록\s*빨리",
        severity="medium",
        category="막연한 기한 표현",
        reason="'최대한 빨리'는 기준이 사람마다 달라 오해를 부릅니다. 구체 시각을 쓰세요.",
        suggestion="오늘 오후 3시까지 드리겠습니다.",
    ),
    MineRule(
        rule_id="blunt_disagree",
        pattern=r"(?:그건|그게|그렇게는)\s*아닌\s*것\s*같|(?:그건|그게)\s*틀렸",
        severity="high",
        category="직설적 반박",
        reason="상사 의견을 바로 부정하면 방어적인 반응을 부릅니다. 먼저 수용한 뒤 근거를 제안하세요.",
        suggestion="말씀 주신 방향 이해했습니다. 다만 ~ 부분은 한 번 더 확인해 봐도 될까요?",
        senders=("boss", "client", "senior"),
    ),
    MineRule(
        rule_id="over_apology",
        pattern=r"(?:죄송|송구)[^\n]{0,40}(?:죄송|송구)",
        severity="medium",
        category="과도한 사과 반복",
        reason="사과가 반복되면 자신감 없이 보입니다. 한 번 분명히 사과하고 해결책을 제시하세요.",
        suggestion="죄송합니다. 바로 ~까지 조치하겠습니다.",
    ),
    MineRule(
        rule_id="so_what_ending",
        pattern=r"(?:아무튼|어쨌든|암튼)\s*",
        severity="medium",
        category="대화체 접속어",
        reason="'아무튼/어쨌든'은 상대 말을 끊고 넘기는 느낌을 줍니다.",
        suggestion="정리하면, / 우선,",
        senders=("boss", "client", "senior"),
    ),
]


def detect_rule_mines(text: str, sender: str = "boss", channel: str = "slack") -> list[dict[str, Any]]:
    """원문에서 1단계 룰 엔진 기반 사회생활 지뢰를 탐지한다."""
    if not text or not text.strip():
        return []

    found: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int]] = set()

    for rule in RULES:
        if sender not in rule.senders or channel not in rule.channels:
            continue
        matches = list(re.finditer(rule.pattern, text))
        if len(matches) < rule.min_count:
            continue
        for match in matches:
            raw_phrase = match.group(0)
            trimmed = raw_phrase.strip()
            if not trimmed:
                continue
            lead_spaces = len(raw_phrase) - len(raw_phrase.lstrip())
            start = match.start() + lead_spaces
            end = start + len(trimmed)
            span = (start, end)
            if span in seen_spans:
                continue
            seen_spans.add(span)
            found.append(
                {
                    "id": f"rule-{rule.rule_id}-{start}",
                    "phrase": trimmed,
                    "start": start,
                    "end": end,
                    "severity": rule.severity,
                    "category": rule.category,
                    "reason": rule.reason,
                    "suggestion": rule.suggestion,
                    "source": "rule",
                }
            )

    found.sort(key=lambda item: (item["start"], -(item["end"] - item["start"])))
    return deduplicate_spans(found)


def deduplicate_spans(mines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """겹치는 구간(start~end)을 정리해 하이라이트 충돌을 방지한다."""
    severity_rank = {"high": 2, "medium": 1, "low": 0}
    ordered = sorted(
        mines,
        key=lambda item: (
            item["start"],
            -severity_rank.get(item.get("severity", "medium"), 1),
            -(item["end"] - item["start"]),
        ),
    )
    merged: list[dict[str, Any]] = []
    for item in ordered:
        if not merged:
            merged.append(item)
            continue
        prev = merged[-1]
        if item["start"] < prev["end"]:
            prev_rank = severity_rank.get(prev.get("severity", "medium"), 1)
            cur_rank = severity_rank.get(item.get("severity", "medium"), 1)
            if cur_rank > prev_rank or (
                cur_rank == prev_rank and item.get("source") == "ai" and prev.get("source") == "rule"
            ):
                merged[-1] = item
        else:
            merged.append(item)
    return merged
