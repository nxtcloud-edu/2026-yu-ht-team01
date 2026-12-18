"""회의 요약: 녹음(음성→텍스트) 결과를 요약·결정사항·할 일·일정으로 정리한다."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import threading
import uuid
from typing import Any

from .ai_provider import ProviderUnavailableError
from .calendar_service import extract_events, parse_date

SYSTEM_PROMPT = """당신은 신입사원의 회의록 정리 도우미입니다. 회의 녹취(음성 인식 결과라 오탈자가 있을 수 있음)를 읽고 JSON 객체 하나만 출력하세요.
{"title": "회의 제목(20자 이내)",
 "summary": ["핵심 요약 3~5줄"],
 "decisions": ["결정된 사항"],
 "actionItems": [{"task": "해야 할 일", "owner": "담당자 또는 '나'/'미정'", "due": "기한 문구 또는 ''"}],
 "followUp": "신입이 회의 직후 팀장에게 보낼 확인 메시지 1~2문장(존댓말)"}
녹취에 없는 내용은 지어내지 마세요."""

_DECISION = re.compile(r"하기로|결정|확정|합의|정했|진행합니다|가기로|채택")
_ACTION = re.compile(r"부탁|해\s*주세요|해주세요|하겠습니다|할게요|담당|제출|준비|확인해|공유해|작성|정리해|보내|전달|회신|검토|수정")
_SENT = re.compile(r"(?<=[.!?。])\s+|\n+")
_FILLER = re.compile(r"^(네|예|음|어|아|그|저기|자|그럼|그러면)[,. ]+")


def _sentences(text: str) -> list[str]:
    out = []
    for raw in _SENT.split(text or ""):
        s = _FILLER.sub("", raw.strip())
        if len(s) >= 6:
            out.append(s)
    return out


def _owner(sentence: str) -> str:
    m = re.search(r"([가-힣]{2,4})\s*(?:님|씨|대리|과장|팀장|매니저)", sentence)
    if m:
        return m.group(1)
    if re.search(r"제가|저는|제 쪽", sentence):
        return "나"
    return "미정"


def fallback_summary(transcript: str, now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now()
    sents = _sentences(transcript)
    decisions = [s for s in sents if _DECISION.search(s)][:5]
    actions = []
    for s in sents:
        if _ACTION.search(s) and not _DECISION.search(s):
            _, date_text = parse_date(s, now.date())
            actions.append({"task": s[:80], "owner": _owner(s), "due": date_text})
    actions = actions[:6]

    def score(s: str) -> int:
        return (3 if _DECISION.search(s) else 0) + (2 if _ACTION.search(s) else 0) + (1 if re.search(r"\d", s) else 0) + min(len(s) // 30, 2)

    ranked = sorted(range(len(sents)), key=lambda i: score(sents[i]), reverse=True)[:4]
    summary = [sents[i][:110] for i in sorted(ranked)] or [transcript.strip()[:110]]
    first = sents[0] if sents else "회의"
    title = re.sub(r"\s+", " ", first)[:20]
    follow = "오늘 회의 내용 정리해 보았습니다. 제가 이해한 할 일이 맞는지 확인 부탁드립니다."
    if actions:
        follow = f"오늘 회의에서 제가 맡은 부분({actions[0]['task'][:25]}…)을 정리해 진행하겠습니다. 이해한 내용이 맞는지 확인 부탁드립니다."
    return {"title": title, "summary": summary, "decisions": decisions, "actionItems": actions, "followUp": follow}


def _clean_list(value: Any, limit: int, size: int = 160) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip()[:size] for v in value if str(v).strip()][:limit]


def summarize(transcript: str, provider: Any | None, now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now()
    text = (transcript or "").strip()
    result: dict[str, Any] | None = None
    used_fallback = True
    provider_name = "fallback"
    if provider is not None:
        try:
            raw, provider_name = provider.generate_json(SYSTEM_PROMPT, f"[회의 녹취]\n{text[:12000]}")
            if isinstance(raw, dict) and raw.get("summary"):
                items = []
                for it in raw.get("actionItems") or []:
                    if isinstance(it, dict) and str(it.get("task") or "").strip():
                        items.append(
                            {
                                "task": str(it["task"]).strip()[:120],
                                "owner": str(it.get("owner") or "미정").strip()[:20],
                                "due": str(it.get("due") or "").strip()[:30],
                            }
                        )
                result = {
                    "title": str(raw.get("title") or "").strip()[:30],
                    "summary": _clean_list(raw.get("summary"), 6),
                    "decisions": _clean_list(raw.get("decisions"), 6),
                    "actionItems": items[:8],
                    "followUp": str(raw.get("followUp") or "").strip()[:300],
                }
                used_fallback = False
        except ProviderUnavailableError:
            pass
    if result is None:
        result = fallback_summary(text, now)
        provider_name = "fallback"
    result["title"] = result["title"] or f"회의 {now.strftime('%m/%d %H:%M')}"
    result["events"] = extract_events(text, now, source="meeting")
    # 할 일의 기한 문구도 일정 후보로
    for item in result["actionItems"]:
        if item["due"]:
            date_s, _ = parse_date(item["due"], now.date())
            if date_s and not any(e["date"] == date_s and e["title"] == item["task"][:30] for e in result["events"]):
                result["events"].append(
                    {"title": item["task"][:30], "date": date_s, "start": "", "end": "", "place": "", "note": "",
                     "kind": "task", "source": "meeting", "sourceText": item["task"]}
                )
    result["events"] = result["events"][:8]
    result["usedFallback"] = used_fallback
    result["provider"] = provider_name
    return result


class MeetingStore:
    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.path = pathlib.Path(homes_dir) / "meetings.json"
        self.lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            return self._load()

    def add(self, transcript: str, result: dict[str, Any], duration_sec: int = 0) -> dict[str, Any]:
        item = {
            "id": uuid.uuid4().hex[:10],
            "createdAt": dt.datetime.now().isoformat(timespec="minutes"),
            "durationSec": max(0, int(duration_sec)),
            "transcript": transcript[:20000],
            **result,
        }
        with self.lock:
            items = self._load()
            items.insert(0, item)
            self._save(items[:50])
        return item

    def delete(self, meeting_id: str) -> bool:
        with self.lock:
            items = self._load()
            kept = [m for m in items if m["id"] != meeting_id]
            if len(kept) == len(items):
                return False
            self._save(kept)
            return True
