"""답장 초안을 쓰기 전에 관련 자료를 찾아본다: 내 드라이브 문서, 같은 사람과의 이전 메일, 캘린더 일정 충돌.

찾은 사실만 초안 근거로 쓰고, 어디서 찾았는지 출처를 함께 돌려준다.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import re
from typing import Any

from .calendar_service import extract_events

_STOP = set(
    "금일 오전 오후 파트 안녕하세요 감사합니다 부탁드립니다 부탁드려요 확인 메일 회신 문의 요청 관련 내용 검토 오늘 내일 모레 다음 이번 혹시 "
    "가능 하시면 주시면 있습니다 있으면 드립니다 드리겠습니다 바랍니다 입니다 합니다 대한 통해 위해 그리고 하지만 또는 "
    "re fwd the and for you your with this that have from please thanks thank regards hello dear".split()
)


def keywords(subject: str, body: str, limit: int = 4) -> list[str]:
    score: dict[str, int] = {}
    for weight, text in ((3, subject or ""), (1, (body or "")[:1500])):
        for tok in re.findall(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9\-]{2,}", text):
            t = re.sub(r"(?:에서|으로|에게|까지|부터|하고|이나|입니다|합니다|해주세요|드립니다|인가요|인데)$", "", tok)
            t = re.sub(r"(?<=[가-힣]{2})[은는이가을를의에도만과와]$", "", t)
            if len(t) < 2 or t.lower() in _STOP:
                continue
            score[t] = score.get(t, 0) + weight
    return [w for w, _ in sorted(score.items(), key=lambda x: (-x[1], -len(x[0])))[:limit]]


def _snippet(text: str, kws: list[str], size: int = 150) -> str:
    for line in re.split(r"[\n.]", text):
        if any(k.lower() in line.lower() for k in kws) and len(line.strip()) > 6:
            return line.strip()[:size]
    return re.sub(r"\s+", " ", text).strip()[:size]


def _to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def gather(mail: dict[str, Any], google: Any, calendar: Any, now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now()
    subject = mail.get("subject", "")
    body = mail.get("body") or mail.get("summary", "")
    kws = keywords(subject, body)
    sources: list[dict[str, str]] = []
    docs: list[str] = []

    from concurrent.futures import ThreadPoolExecutor

    # 1) 드라이브 문서 — 핵심어 검색과 문서 읽기를 동시에 한다 (결과 순서는 그대로)
    def drive_part() -> tuple[list[dict[str, str]], list[str]]:
        found, names = [], []
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                listings = list(pool.map(lambda kw: google.list_drive_files(query=kw, max_results=3).get("files", []), kws[:3]))
            seen: set[str] = set()
            picked = []
            for files in listings:
                for f in files:
                    if f["id"] in seen or f.get("mimeType") == "application/vnd.google-apps.folder":
                        continue
                    seen.add(f["id"])
                    picked.append(f)
            picked = picked[:2]

            def read(f):
                try:
                    return google.read_drive_doc(f["id"]).get("text", "")
                except Exception:  # noqa: BLE001
                    return ""

            with ThreadPoolExecutor(max_workers=2) as pool:
                texts = list(pool.map(read, picked))
            for f, text in zip(picked, texts):
                # 관련성 기준: 파일 이름에 핵심어가 있거나, 본문에 핵심어가 2개 이상 나올 때만 근거로 쓴다.
                low_name, low_text = f["name"].lower(), text.lower()
                name_hit = any(k.lower() in low_name for k in kws)
                text_hits = sum(1 for k in kws if k.lower() in low_text)
                if not (name_hit or text_hits >= 2):
                    continue
                found.append({"type": "drive", "title": f["name"], "snippet": _snippet(text, kws) if text else ""})
                names.append(f["name"])
        except Exception:  # noqa: BLE001  (권한·연결 문제여도 초안은 계속 만든다)
            pass
        return found, names

    # 2) 같은 사람과의 이전 메일
    def mail_part() -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        try:
            addr = email.utils.parseaddr(mail.get("replyTo") or mail.get("sender", ""))[1]
            if addr:
                for m in google.search_mails(f"from:{addr}", max_results=4):
                    if m.get("threadId") == mail.get("threadId"):
                        continue
                    hay = f"{m.get('subject', '')} {m.get('snippet', '')}".lower()
                    if kws and not any(k.lower() in hay for k in kws):
                        continue
                    found.append({"type": "mail", "title": m.get("subject", "(제목 없음)"), "snippet": (m.get("snippet") or "")[:150]})
                    if len(found) >= 2:
                        break
        except Exception:  # noqa: BLE001
            pass
        return found

    # 드라이브와 이전 메일은 서로 상관없으니 동시에 찾는다
    with ThreadPoolExecutor(max_workers=2) as pool:
        drive_job, mail_job = pool.submit(drive_part), pool.submit(mail_part)
        drive_sources, docs = drive_job.result()
        sources += drive_sources
        sources += mail_job.result()

    # 3) 캘린더 충돌: 메일이 제안한 날짜·시간에 이미 일정이 있는지
    conflicts: list[str] = []
    try:
        for ev in extract_events(f"{subject}. {body}", now, source="mail"):
            if not ev["start"]:
                continue
            start = _to_minutes(ev["start"])
            for existing in calendar.list(date=ev["date"]):
                if not existing.get("start") or existing.get("done"):
                    continue
                e_start = _to_minutes(existing["start"])
                e_end = _to_minutes(existing["end"]) if existing.get("end") else e_start + 60
                if e_start - 59 <= start < e_end:
                    d = dt.date.fromisoformat(ev["date"])
                    conflicts.append(f"{d.month}/{d.day} {ev['start']}에 '{existing['title']}' 일정이 있어요.")
    except Exception:  # noqa: BLE001
        pass
    for c in conflicts:
        sources.append({"type": "calendar", "title": "일정 충돌", "snippet": c})

    lines = [f"- [{s['type']}] {s['title']}: {s['snippet']}".rstrip(": ") for s in sources]
    return {"keywords": kws, "sources": sources, "docs": docs, "conflicts": conflicts, "contextText": "\n".join(lines)}
