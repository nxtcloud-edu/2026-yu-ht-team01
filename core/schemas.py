"""요청 검증 및 응답 스키마 정규화 모듈."""

from __future__ import annotations

from typing import Any

VALID_SENDERS = {
    "boss": "팀장·임원",
    "senior": "사수·선임",
    "peer": "타팀 동료",
    "client": "외부 거래처",
}

VALID_CHANNELS = {
    "slack": "슬랙·메신저",
    "email": "이메일",
}

VALID_TONES = {
    "safe": "정중·안전형",
    "proactive": "센스·적극형",
    "negotiate": "일정 조율형",
}


def clean_sender(value: Any) -> str:
    text = str(value or "boss").strip().lower()
    return text if text in VALID_SENDERS else "boss"


def clean_channel(value: Any) -> str:
    text = str(value or "slack").strip().lower()
    return text if text in VALID_CHANNELS else "slack"


def clean_tone(value: Any) -> str:
    text = str(value or "safe").strip().lower()
    return text if text in VALID_TONES else "safe"


def clamp_score(value: Any, default: int = 50) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        num = default
    return max(0, min(100, num))


def urgency_level(score: int) -> str:
    if score >= 75:
        return "high"
    if score >= 45:
        return "medium"
    return "low"


def safety_grade(score: int) -> str:
    if score >= 85:
        return "일잘러 안전"
    if score >= 65:
        return "보통·보완 권장"
    if score >= 45:
        return "주의 필요"
    return "위험"


def sender_honorific(sender: str) -> str:
    return {
        "boss": "팀장님",
        "senior": "선임님",
        "peer": "님",
        "client": "담당자님",
    }.get(sender, "님")


def normalize_decode_response(data: dict[str, Any], used_fallback: bool, provider: str) -> dict[str, Any]:
    surface = data.get("surfaceTone") if isinstance(data.get("surfaceTone"), dict) else {}
    urgency = data.get("realUrgency") if isinstance(data.get("realUrgency"), dict) else {}

    surface_score = clamp_score(surface.get("score"), 65)
    urgency_score = clamp_score(urgency.get("score"), 70)
    level = str(urgency.get("level") or urgency_level(urgency_score)).lower()
    if level not in ("low", "medium", "high"):
        level = urgency_level(urgency_score)

    raw_items = data.get("actionItems") if isinstance(data.get("actionItems"), list) else []
    action_items = []
    for idx, item in enumerate(raw_items[:5], start=1):
        if isinstance(item, dict) and str(item.get("task", "")).strip():
            action_items.append(
                {
                    "id": idx,
                    "task": str(item.get("task", "")).strip(),
                    "deadline": str(item.get("deadline", "가능한 빠르게")).strip() or "가능한 빠르게",
                }
            )
    if not action_items:
        action_items.append(
            {"id": 1, "task": "메시지 수신 확인 및 예상 회신 시각 공유하기", "deadline": "15분 이내"}
        )

    raw_replies = data.get("replies") if isinstance(data.get("replies"), list) else []
    default_labels = {
        "safe": "정중·안전형",
        "proactive": "센스·적극형",
        "negotiate": "일정 조율형",
    }
    replies = []
    for item in raw_replies[:3]:
        if isinstance(item, dict) and str(item.get("text", "")).strip():
            tone = clean_tone(item.get("tone"))
            replies.append(
                {
                    "tone": tone,
                    "label": str(item.get("label") or default_labels[tone]).strip(),
                    "summary": str(item.get("summary") or "상황에 맞춘 추천 답장입니다.").strip(),
                    "text": str(item.get("text")).strip(),
                }
            )

    return {
        "mode": "decode",
        "provider": provider,
        "usedFallback": used_fallback,
        "surfaceTone": {
            "label": str(surface.get("label") or "중립·완곡함").strip(),
            "score": surface_score,
        },
        "realUrgency": {
            "label": str(urgency.get("label") or "확인 필요").strip(),
            "score": urgency_score,
            "level": level,
        },
        "hiddenMeaning": str(data.get("hiddenMeaning") or "업무 진행 상황과 마감 시점을 명확히 확인하려는 메시지입니다.").strip(),
        "warningTip": str(data.get("warningTip") or "애매한 부분은 혼자 추측하지 말고 짧게 되물어 확인하는 편이 안전합니다.").strip(),
        "actionItems": action_items,
        "replies": replies,
    }
