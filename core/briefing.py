"""아침 브리핑: 매일 정해진 시각(기본 08:30)에 전날 메일·업무 연락과 오늘 일정을 모아 알려 준다."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import threading
import uuid
from typing import Any, Callable

from .calendar_service import extract_events
from .glossary import detect_glossary

DEFAULT_SETTINGS = {"enabled": True, "time": "08:30"}
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _urgency(text: str, tags: list[str] | None = None) -> tuple[str, list[str]]:
    hits = detect_glossary(text, limit=3)
    reasons = [h["term"] for h in hits]
    level = "low"
    if any(h["urgency"] == "high" for h in hits) or any("마감" in t or "회신" in t for t in (tags or [])):
        level = "high"
    elif hits:
        level = "medium"
    return level, reasons


def _is_recent(received: str, since: dt.datetime) -> bool:
    """'YYYY-MM-DD HH:MM'이면 전날 0시 이후만, 체험 데이터('오늘 11:20' 등)는 포함."""
    m = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})", received or "")
    if not m:
        return True
    try:
        return dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}") >= since
    except ValueError:
        return True


class BriefingService:
    def __init__(self, homes_dir: pathlib.Path | str, mails_fn: Callable[[], dict], slack_fn: Callable[[], list[dict]], calendar: Any) -> None:
        self.path = pathlib.Path(homes_dir) / "briefing.json"
        self.news: Any = None  # 관심 뉴스 (server.py에서 연결)
        self.todos: Any = None  # 할 일 목록 (server.py에서 연결)
        self.mails_fn = mails_fn
        self.slack_fn = slack_fn
        self.calendar = calendar
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._preview: tuple[float, dict[str, Any]] | None = None

    # ---- 저장 ----
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"settings": dict(DEFAULT_SETTINGS), "lastDate": "", "latest": None}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def settings(self) -> dict[str, Any]:
        with self.lock:
            return {**DEFAULT_SETTINGS, **self._load().get("settings", {})}

    def update_settings(self, enabled: Any = None, time: Any = None) -> dict[str, Any]:
        with self.lock:
            data = self._load()
            st = {**DEFAULT_SETTINGS, **data.get("settings", {})}
            if enabled is not None:
                st["enabled"] = bool(enabled)
            if time is not None:
                if not _TIME_RE.match(str(time)):
                    raise ValueError("시간은 HH:MM 형식이어야 합니다.")
                st["time"] = str(time)
                data["lastDate"] = ""  # 시각을 바꾸면 오늘 다시 받을 수 있게
            data["settings"] = st
            self._save(data)
            return st

    def latest(self) -> dict[str, Any] | None:
        with self.lock:
            return self._load().get("latest")

    def ack(self, briefing_id: str) -> None:
        with self.lock:
            data = self._load()
            latest = data.get("latest")
            if latest and latest.get("id") == briefing_id:
                latest["ack"] = True
                self._save(data)

    # ---- 생성 ----
    def build(self, now: dt.datetime | None = None) -> dict[str, Any]:
        now = now or dt.datetime.now()
        since = (now - dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        items: list[dict[str, Any]] = []
        suggested: list[dict[str, Any]] = []

        try:
            mails = (self.mails_fn() or {}).get("mails", [])
        except Exception:  # noqa: BLE001  (연동 오류가 있어도 브리핑은 계속)
            mails = []
        for m in mails:
            if m.get("automated") or m.get("fromMe") or m.get("kind", "normal") != "normal" or not _is_recent(m.get("receivedAt", ""), since):
                continue
            if m.get("read") and "회신 필요" not in (m.get("tags") or []):
                continue
            text = f"{m.get('subject', '')} {m.get('summary', '')}"
            level, reasons = _urgency(text, m.get("tags"))
            items.append(
                {"kind": "mail", "id": m.get("id"), "from": m.get("sender", ""), "title": m.get("subject", ""),
                 "preview": (m.get("summary") or "")[:110], "urgency": level, "reasons": reasons,
                 "receivedAt": m.get("receivedAt", ""), "senderRole": m.get("senderRole", "boss")}
            )
            suggested += extract_events(m.get("body") or text, now, source="mail")

        try:
            slack_msgs = self.slack_fn() or []
        except Exception:  # noqa: BLE001
            slack_msgs = []
        for sm in slack_msgs:
            level, reasons = _urgency(sm.get("text", ""))
            items.append(
                {"kind": "slack", "id": sm.get("ts"), "from": sm.get("user", ""), "title": f"{sm.get('channel', '')} 채널",
                 "preview": (sm.get("text") or "")[:110], "urgency": level, "reasons": reasons,
                 "receivedAt": sm.get("time", ""), "senderRole": sm.get("senderRole", "senior")}
            )
            suggested += extract_events(sm.get("text", ""), now, source="slack")

        rank = {"high": 0, "medium": 1, "low": 2}
        items.sort(key=lambda i: rank[i["urgency"]])
        today = now.date().isoformat()
        tomorrow = (now.date() + dt.timedelta(days=1)).isoformat()
        today_events = self.calendar.list(date=today)
        tomorrow_events = self.calendar.list(date=tomorrow)

        existing = {(e["date"], e["title"]) for e in self.calendar.list()}
        uniq, keys = [], set()
        for e in suggested:
            k = (e["date"], e["title"])
            if k in existing or k in keys:
                continue
            keys.add(k)
            uniq.append(e)

        news = []
        if self.news is not None:
            try:
                news = self.news.for_briefing()
            except Exception:  # noqa: BLE001  (뉴스가 없어도 브리핑은 계속)
                news = []

        todos: list[dict[str, Any]] = []
        if self.todos is not None:
            try:
                todos = self.todos.list(now.date())["open"]
            except Exception:  # noqa: BLE001
                todos = []
        due_now = [t for t in todos if t.get("dueState") in ("today", "overdue")]

        high = sum(1 for i in items if i["urgency"] == "high")
        parts = [f"어제부터 확인할 연락 {len(items)}건"]
        if high:
            parts.append(f"그중 급한 건 {high}건")
        parts.append(f"오늘 일정 {len(today_events)}건")
        if todos:
            parts.append(f"할 일 {len(todos)}건" + (f"(오늘까지 {len(due_now)}건)" if due_now else ""))
        if news:
            parts.append(f"관심 뉴스 {len(news)}개 주제")
        weekday = "월화수목금토일"[now.weekday()]
        return {
            "id": uuid.uuid4().hex[:10],
            "generatedAt": now.isoformat(timespec="minutes"),
            "date": today,
            "greeting": f"{now.month}월 {now.day}일 {weekday}요일, 좋은 아침이에요.",
            "summary": ", ".join(parts) + "입니다.",
            "items": items[:12],
            "todayEvents": today_events,
            "tomorrowEvents": tomorrow_events,
            "suggestedEvents": uniq[:6],
            "news": news,
            "todos": (due_now + [t for t in todos if t not in due_now])[:6],
            "ack": False,
        }

    def preview(self, max_age: float = 120.0, now: dt.datetime | None = None) -> dict[str, Any]:
        """첫 화면 숫자용: 저장하지 않고 지금 기준으로 다시 센다.

        저장하면 '오늘 브리핑은 보냄'으로 기록돼 아침 알림이 빠지므로, 여기서는 절대 저장하지 않는다.
        메일 조회를 줄이려고 max_age초 동안은 결과를 재사용한다.
        """
        import time

        if self._preview and time.time() - self._preview[0] < max_age:
            return self._preview[1]
        data = self.build(now)
        self._preview = (time.time(), data)
        return data

    def generate(self, now: dt.datetime | None = None) -> dict[str, Any]:
        if self.news is not None:  # 아침 브리핑 때 관심 뉴스를 새로 받아 둔다 (3시간 안이면 저장된 것)
            try:
                self.news.refresh()
            except Exception:  # noqa: BLE001
                pass
        briefing = self.build(now)
        with self.lock:
            data = self._load()
            data["latest"] = briefing
            data["lastDate"] = briefing["date"]
            self._save(data)
        return briefing

    # ---- 스케줄러 ----
    def due(self, now: dt.datetime) -> bool:
        with self.lock:
            data = self._load()
        st = {**DEFAULT_SETTINGS, **data.get("settings", {})}
        return bool(st["enabled"]) and data.get("lastDate") != now.date().isoformat() and now.strftime("%H:%M") >= st["time"]

    def start(self, interval: float = 30.0) -> None:
        if self._thread and self._thread.is_alive():
            return

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    now = dt.datetime.now()
                    if self.due(now):
                        self.generate(now)
                except Exception:  # noqa: BLE001
                    pass
                self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, daemon=True, name="briefing-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
