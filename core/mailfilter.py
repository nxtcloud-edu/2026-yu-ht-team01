"""메일 분류: 광고·자동 발송 메일을 걸러 목록·브리핑·답장 초안에서 빼고, 사용자가 직접 차단/허용할 수 있게 한다.

원본 Gmail 메일은 건드리지 않는다(삭제·이동 없음). 앱 안에서 숨길 뿐이다.
"""

from __future__ import annotations

import email.utils
import json
import os
import pathlib
import re
import threading
from typing import Any

_AD_WORDS = re.compile(
    r"광고|할인|쿠폰|특가|이벤트|프로모션|무료\s*체험|수신\s*거부|구독\s*취소|구독취소|혜택|적립|최대\s*\d+\s*%|"
    r"\d+\s*%\s*(?:off|할인)|unsubscribe|promotion|promo\b|\bsale\b|limited[- ]time|special offer|discount|coupon",
    re.I,
)
_AD_PREFIX = re.compile(r"^\s*[\[(（]\s*(?:광고|AD|Ad|ad)\s*[\])）]")
_PROMO_LABELS = {"SPAM": "Gmail이 스팸으로 분류", "CATEGORY_PROMOTIONS": "Gmail 프로모션 분류", "CATEGORY_SOCIAL": "소셜·SNS 알림"}


def sender_address(mail: dict[str, Any]) -> str:
    raw = mail.get("replyTo") or mail.get("sender") or ""
    addr = email.utils.parseaddr(raw)[1].lower()
    if not addr:
        addr = email.utils.parseaddr(mail.get("sender", ""))[1].lower()
    return addr


def classify(mail: dict[str, Any], rules: dict[str, list[str]] | None = None) -> dict[str, str]:
    """{'kind': 'normal'|'ad'|'auto', 'reason': 사람이 읽을 수 있는 근거}"""
    rules = rules or {}
    addr = sender_address(mail)
    domain = addr.rsplit("@", 1)[-1] if "@" in addr else ""
    if addr in rules.get("allow", []):
        return {"kind": "normal", "reason": "직접 허용한 보낸 사람"}
    if addr in rules.get("block", []) or (domain and f"@{domain}" in rules.get("block", [])):
        return {"kind": "ad", "reason": "직접 차단한 보낸 사람"}

    for label in mail.get("labels") or []:
        if label in _PROMO_LABELS:
            return {"kind": "ad", "reason": _PROMO_LABELS[label]}

    subject = mail.get("subject", "")
    text = f"{subject} {mail.get('summary', '')} {(mail.get('body') or '')[:1500]}"
    if _AD_PREFIX.match(subject):
        return {"kind": "ad", "reason": "제목에 (광고) 표시"}
    hits = len(set(m.group(0).lower() for m in _AD_WORDS.finditer(text)))
    bulk = bool(mail.get("bulk"))
    if hits >= 3 or (bulk and hits >= 1):
        return {"kind": "ad", "reason": "광고성 표현이 많음" if not bulk else "대량 발송 + 광고성 표현"}

    if mail.get("automated"):
        return {"kind": "auto", "reason": "자동 발송 알림 (답장 불필요)"}
    if bulk:
        return {"kind": "auto", "reason": "구독·대량 발송 메일"}
    return {"kind": "normal", "reason": ""}


class MailRules:
    """사용자가 정한 차단/허용 목록 (.homes/mail_rules.json)."""

    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.path = pathlib.Path(homes_dir) / "mail_rules.json"
        self.lock = threading.Lock()

    def load(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {"block": list(data.get("block", [])), "allow": list(data.get("allow", []))}
        except (OSError, json.JSONDecodeError, AttributeError):
            return {"block": [], "allow": []}

    def set(self, sender: str, action: str) -> dict[str, list[str]]:
        addr = email.utils.parseaddr(sender or "")[1].lower() or (sender or "").strip().lower()
        if not re.fullmatch(r"@?[^@\s]*@?[^@\s]+", addr) or not addr:
            raise ValueError("보낸 사람 주소를 확인할 수 없어요.")
        if action not in ("block", "allow", "clear"):
            raise ValueError("지원하지 않는 동작이에요.")
        with self.lock:
            rules = self.load()
            for key in ("block", "allow"):
                rules[key] = [a for a in rules[key] if a != addr]
            if action in ("block", "allow"):
                rules[action].append(addr)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
            return rules


def annotate(mails: list[dict[str, Any]], rules: dict[str, list[str]]) -> list[dict[str, Any]]:
    out = []
    for m in mails:
        c = classify(m, rules)
        out.append({**m, "kind": c["kind"], "kindReason": c["reason"]})
    return out
