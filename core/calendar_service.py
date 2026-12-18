"""캘린더: 일정 저장소 + 한국어 대화 속 일정(날짜·시간) 자동 추출."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import threading
import time
import uuid
from typing import Any

_WEEKDAYS = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
_EVENT_WORDS = (
    "회의", "미팅", "면담", "발표", "마감", "제출", "보고", "행사", "식사", "리뷰", "점검", "약속", "통화",
    "출장", "교육", "워크숍", "인터뷰", "시안", "공유", "회신", "납기", "전달", "검토", "시연", "오픈", "배포",
)
_DEADLINE_WORDS = ("마감", "제출", "까지", "납기", "회신", "전달", "공유")
_DATE_CUE = re.compile(
    r"오늘|내일|모레|글피|(?:이번|다음|다다음)\s*주|[월화수목금토일]요일|\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}/\d{1,2}|\d{1,2}\s*일(?![가-힣])"
)
_TIME_RE = re.compile(
    r"(?:(오전|오후|아침|저녁|점심|새벽|밤)\s*)?(\d{1,2})\s*(?:시\s*(반|\d{1,2}\s*분)?|:(\d{2}))"
)
_SPLIT = re.compile(r"(?<=[.!?。\n])\s+|\n+")


def _iso(d: dt.date) -> str:
    return d.isoformat()


def parse_date(text: str, today: dt.date) -> tuple[str | None, str]:
    """문장에서 첫 번째 날짜 표현을 찾아 (YYYY-MM-DD, 매칭된 원문)을 돌려준다."""
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text) or re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        try:
            d = dt.date(today.year, month, day)
            if d < today - dt.timedelta(days=30):
                d = dt.date(today.year + 1, month, day)
            return _iso(d), m.group(0)
        except ValueError:
            return None, ""
    for word, delta in (("글피", 3), ("모레", 2), ("내일", 1), ("오늘", 0)):
        if word in text:
            return _iso(today + dt.timedelta(days=delta)), word
    m = re.search(r"(이번|다음|다다음)\s*주\s*([월화수목금토일])요일", text)
    if m:
        week_shift = {"이번": 0, "다음": 1, "다다음": 2}[m.group(1)]
        monday = today - dt.timedelta(days=today.weekday())
        return _iso(monday + dt.timedelta(weeks=week_shift, days=_WEEKDAYS[m.group(2)])), m.group(0)
    m = re.search(r"(이번|다음|다다음)\s*주", text)
    if m:
        week_shift = {"이번": 0, "다음": 1, "다다음": 2}[m.group(1)]
        monday = today - dt.timedelta(days=today.weekday())
        return _iso(monday + dt.timedelta(weeks=week_shift, days=4)), m.group(0)  # 주 단위는 금요일로
    m = re.search(r"([월화수목금토일])요일", text)
    if m:
        target = _WEEKDAYS[m.group(1)]
        ahead = (target - today.weekday()) % 7 or 7
        return _iso(today + dt.timedelta(days=ahead)), m.group(0)
    m = re.search(r"(?<![\d월])(\d{1,2})\s*일(?![가-힣])", text)
    if m:
        day = int(m.group(1))
        try:
            d = dt.date(today.year, today.month, day)
            if d < today:
                month = today.month % 12 + 1
                d = dt.date(today.year + (1 if today.month == 12 else 0), month, day)
            return _iso(d), m.group(0)
        except ValueError:
            return None, ""
    return None, ""


def parse_time(text: str) -> tuple[str, str]:
    """첫 번째 시각 표현을 'HH:MM'으로. 없으면 ('', '')."""
    m = _TIME_RE.search(text)
    if not m:
        if "점심" in text:
            return "12:00", "점심"
        return "", ""
    period, hour_s, half_or_min, colon_min = m.group(1), int(m.group(2)), m.group(3), m.group(4)
    minute = 0
    if colon_min:
        minute = int(colon_min)
    elif half_or_min:
        minute = 30 if half_or_min == "반" else int(re.sub(r"\D", "", half_or_min) or 0)
    if hour_s > 24 or minute > 59:
        return "", ""
    if period in ("오후", "저녁", "밤") and hour_s < 12:
        hour_s += 12
    elif period in ("오전", "아침", "새벽") and hour_s == 12:
        hour_s = 0
    elif period is None and 1 <= hour_s <= 6:  # 보통 업무 시간대로 추정 (3시 → 15:00)
        hour_s += 12
    if hour_s >= 24:
        return "", ""
    return f"{hour_s:02d}:{minute:02d}", m.group(0)


def _make_title(sentence: str, date_text: str, time_text: str) -> str:
    cleaned = sentence
    for token in (date_text, time_text):
        if token:
            cleaned = cleaned.replace(token, " ")
    cleaned = re.sub(r"(?:오전|오후|아침|저녁|점심)\s*", " ", cleaned)
    cleaned = re.sub(r"^(?:다만|그리고|그런데|근데|혹시|또는|또|참고로)\s+", "", cleaned.strip())
    cleaned = re.sub(r"까지|부터|전까지|안으로", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.:;~!?-·")
    cue = re.search(r"([가-힣A-Za-z0-9&\[\] ]{0,14}?(?:%s)(?:서|안)?)" % "|".join(_EVENT_WORDS), cleaned)
    if cue:
        title = cue.group(1).strip()
        title = re.sub(r"^(?:에|은|는|이|가|을|를|도|께서|에서)\s+", "", title)
        if len(title) >= 2:
            return title[:30]
    return cleaned[:30] or "일정"


def extract_events(text: str, now: dt.datetime | None = None, source: str = "chat") -> list[dict[str, Any]]:
    """대화·메일 본문에서 일정 후보를 규칙 기반으로 뽑는다 (AI 없이 즉시 동작)."""
    now = now or dt.datetime.now()
    today = now.date()
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in _SPLIT.split(text or ""):
        sentence = raw.strip()
        if len(sentence) < 4:
            continue
        has_date_cue = bool(_DATE_CUE.search(sentence))
        date_s, date_text = parse_date(sentence, today)
        time_s, time_text = parse_time(sentence)
        has_event_word = any(w in sentence for w in _EVENT_WORDS)
        if not date_s and not time_s:
            continue
        if not has_event_word and not (date_s and time_s):
            continue
        if not date_s:
            date_s = _iso(today)
        if not has_date_cue and not time_s:
            continue
        kind = "deadline" if any(w in sentence for w in _DEADLINE_WORDS) and "회의" not in sentence and "미팅" not in sentence else "meeting"
        if "까지" in sentence and kind == "meeting" and not re.search(r"회의|미팅|면담|발표|인터뷰|교육", sentence):
            kind = "deadline"
        title = _make_title(sentence, date_text, time_text)
        if kind == "deadline" and "마감" not in title and "제출" not in title and "까지" not in title:
            title = f"{title} 마감"
        key = (date_s, time_s, title)
        if key in seen:
            continue
        seen.add(key)
        found.append(
            {
                "title": title,
                "date": date_s,
                "start": time_s,
                "end": "",
                "place": "",
                "note": "",
                "kind": kind,
                "source": source,
                "sourceText": sentence[:160],
            }
        )
    return found[:8]


def _clean_event(data: dict[str, Any]) -> dict[str, Any]:
    title = str(data.get("title") or "").strip()[:80]
    if not title:
        raise ValueError("일정 제목을 입력해 주세요.")
    date_s = str(data.get("date") or "").strip()
    try:
        dt.date.fromisoformat(date_s)
    except ValueError as exc:
        raise ValueError("날짜 형식이 올바르지 않습니다. (YYYY-MM-DD)") from exc

    def hhmm(v: Any) -> str:
        v = str(v or "").strip()
        if not v:
            return ""
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("시간 형식이 올바르지 않습니다. (HH:MM)")
        return v

    kind = data.get("kind") if data.get("kind") in ("meeting", "deadline", "task", "personal") else "meeting"
    return {
        "title": title,
        "date": date_s,
        "start": hhmm(data.get("start")),
        "end": hhmm(data.get("end")),
        "place": str(data.get("place") or "").strip()[:60],
        "note": str(data.get("note") or "").strip()[:300],
        "kind": kind,
        "source": str(data.get("source") or "manual")[:20],
    }


class CalendarStore:
    """일정을 .homes/calendar.json에 저장한다."""

    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.path = pathlib.Path(homes_dir) / "calendar.json"
        self.lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, events: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _sort_key(e: dict[str, Any]) -> tuple[str, str]:
        return (e["date"], e.get("start") or "99:99")

    def list(self, month: str = "", date: str = "") -> list[dict[str, Any]]:
        with self.lock:
            events = self._load()
        if date:
            events = [e for e in events if e["date"] == date]
        elif month:
            events = [e for e in events if e["date"].startswith(month)]
        return sorted(events, key=self._sort_key)

    def add(self, data: dict[str, Any]) -> dict[str, Any]:
        event = _clean_event(data)
        with self.lock:
            events = self._load()
            for existing in events:  # 같은 제목·날짜·시간은 중복 추가하지 않는다
                if all(existing.get(k) == event[k] for k in ("title", "date", "start")):
                    return existing
            event["id"] = uuid.uuid4().hex[:10]
            event["done"] = False
            events.append(event)
            self._save(events)
        return event

    def get(self, event_id: str) -> dict[str, Any] | None:
        with self.lock:
            return next((event for event in self._load() if event["id"] == event_id), None)

    def update(self, event_id: str, data: dict[str, Any], *, google_account: str = "") -> dict[str, Any]:
        with self.lock:
            events = self._load()
            for idx, existing in enumerate(events):
                if existing["id"] != event_id:
                    continue
                merged = {**existing, **{k: v for k, v in data.items() if k in existing or k == "done"}}
                cleaned = _clean_event(merged)
                cleaned["id"] = event_id
                cleaned["done"] = bool(merged.get("done", False))
                if existing.get("googleId"):
                    cleaned["googleId"] = existing["googleId"]
                if account := existing.get("googleAccount") or google_account:
                    cleaned["googleAccount"] = account
                events[idx] = cleaned
                self._save(events)
                return cleaned
        raise KeyError(event_id)

    def set_google_id(self, event_id: str, google_id: str, account: str = "") -> None:
        with self.lock:
            events = self._load()
            for e in events:
                if e["id"] == event_id:
                    e["googleId"] = google_id
                    if account:
                        e["googleAccount"] = account
            self._save(events)

    def delete(self, event_id: str) -> bool:
        with self.lock:
            events = self._load()
            kept = [e for e in events if e["id"] != event_id]
            if len(kept) == len(events):
                return False
            self._save(kept)
            return True


class MergedCalendar:
    """앱 일정과 Google 기본 캘린더의 일정을 조회하고 수정한다."""

    CACHE_SECONDS = 60
    LIVE_CACHE_SECONDS = 1
    BACKGROUND_SECONDS = 3
    BACKGROUND_RETRY_SECONDS = 15
    GOOGLE_EVENT_FIELDS = ("title", "date", "endDate", "start", "end", "place")

    def __init__(self, store: CalendarStore, google: Any) -> None:
        self.store = store
        self.google = google
        self._cache: dict[tuple[str, str, str], tuple[float, list[dict[str, Any]]]] = {}
        self._lock = threading.Lock()
        self._cache_generation = 0
        self._viewed_month: tuple[dt.date, dt.date] | None = None
        self._sync_stop = threading.Event()
        self._sync_thread: threading.Thread | None = None
        self.last_error = ""

    def google_state(self) -> dict[str, Any]:
        try:
            st = self.google.status()
        except Exception:  # noqa: BLE001
            return {"connected": False, "access": False, "account": "", "error": ""}
        return {"connected": bool(st.get("connected")), "access": bool(st.get("calendarAccess")),
                "account": st.get("activeEmail") or "", "error": self.last_error}

    def _google_events(
        self, start: dt.date, end: dt.date, account: str, fresh: bool, cached_only: bool,
    ) -> list[dict[str, Any]] | None:
        key = (account, start.isoformat(), end.isoformat())
        covering = [
            (stamp, events, k)
            for k, (stamp, events) in self._cache.items()
            if k[0] == account and k[1] <= key[1] and key[2] <= k[2]
        ]
        hit = max(covering, key=lambda entry: entry[0], default=None)
        cached = None
        if hit:
            cached = hit[1] if hit[2] == key else [event for event in hit[1] if self._overlaps(event, key[1], key[2])]
        if cached_only:
            return cached
        max_age = self.LIVE_CACHE_SECONDS if fresh else self.CACHE_SECONDS
        if fresh and self._sync_thread and self._sync_thread.is_alive():
            max_age = max(max_age, self.BACKGROUND_SECONDS + 1)
        if hit and time.monotonic() - hit[0] < max_age:
            return cached
        stamp = time.monotonic()
        try:
            events = self.google.list_calendar_events(start, end, account=account)
            self.last_error = ""
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)[:160]
            return cached
        self._cache[key] = (stamp, events)
        return events

    @staticmethod
    def _overlaps(event: dict[str, Any], start: str, end: str) -> bool:
        last_day = event.get("endDate") or event["date"]
        return event["date"] < end and (last_day > start or (
            last_day == start and (event["date"] == start or event.get("end") != "00:00")
        ))

    def _invalidate_google_cache(self) -> None:
        self._cache.clear()
        self._cache_generation += 1

    def _sync_google_in_background(self) -> bool:
        state = self.google_state()
        if not (state["connected"] and state["access"]):
            return True
        account = state["account"]
        today = dt.date.today()
        first, last = today - dt.timedelta(days=31), today + dt.timedelta(days=62)
        windows = [(first, last)]
        with self._lock:
            viewed = self._viewed_month
            generation = self._cache_generation
        if viewed and not (first <= viewed[0] and viewed[1] <= last):
            windows.append(viewed)
        for start, end in windows:
            if self._sync_stop.is_set():
                break
            key = (account, start.isoformat(), end.isoformat())
            stamp = time.monotonic()
            try:
                events = self.google.list_calendar_events(start, end, account=account)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    if generation == self._cache_generation and self.google_state()["account"] == account:
                        self.last_error = str(exc)[:160]
                return False
            with self._lock:
                if generation != self._cache_generation or self.google_state()["account"] != account:
                    return True
                hit = self._cache.get(key)
                if not hit or hit[0] <= stamp:
                    self._cache[key] = (stamp, events)
                self.last_error = ""
        return True

    def start_background_sync(self) -> None:
        if self._sync_thread and self._sync_thread.is_alive():
            return
        self._sync_stop.clear()

        def loop() -> None:
            while not self._sync_stop.is_set():
                ready = self._sync_google_in_background()
                delay = self.BACKGROUND_SECONDS if ready else self.BACKGROUND_RETRY_SECONDS
                self._sync_stop.wait(delay)

        self._sync_thread = threading.Thread(target=loop, name="google-calendar-sync", daemon=True)
        self._sync_thread.start()

    def stop_background_sync(self) -> None:
        self._sync_stop.set()

    @staticmethod
    def _linked_event(local: dict[str, Any], remote: dict[str, Any]) -> dict[str, Any]:
        return {**remote, **{key: local[key] for key in ("id", "kind", "note", "source", "done")}}

    def list(
        self, month: str = "", date: str = "", *, fresh: bool = False, cached_only: bool = False,
    ) -> list[dict[str, Any]]:
        if date:
            d = dt.date.fromisoformat(date)
            start, end = d, d + dt.timedelta(days=1)
        elif month:
            y, m = (int(x) for x in month.split("-"))
            start = dt.date(y, m, 1)
            end = dt.date(y + (m // 12), m % 12 + 1, 1)
        else:
            today = dt.date.today()
            start, end = today - dt.timedelta(days=1), today + dt.timedelta(days=60)
        with self._lock:
            if month and fresh and not date and not cached_only:
                self._viewed_month = (start, end)
            all_local = self.store.list()
            if date:
                local = [e for e in all_local if e["date"] == date]
            elif month:
                local = [e for e in all_local if e["date"].startswith(month)]
            else:
                local = all_local
            state = self.google_state()
            if not (state["connected"] and state["access"]):
                return local
            account = state["account"]
            remote = self._google_events(start, end, account, fresh, cached_only)
            if remote is None:
                return local

            links = {e["googleId"]: e for e in all_local
                     if e.get("googleId") and (e.get("googleAccount") or account) == account}
            # Google owns the times and existence of linked events. Keep local metadata for restored events.
            events = [e for e in local if e.get("googleId") not in links]
            events.extend(self._linked_event(links[e["googleId"]], e) if e["googleId"] in links else e for e in remote)
            return sorted(events, key=CalendarStore._sort_key)

    def add(self, data: dict[str, Any], sync_google: bool = True) -> dict[str, Any]:
        with self._lock:
            event = self.store.add(data)
            state = self.google_state()
            if sync_google and state["connected"] and state["access"] and not event.get("googleId"):
                try:
                    account = state["account"]
                    gid = self.google.create_calendar_event(event, account=account)
                    if not gid:
                        raise RuntimeError("Google 일정 ID를 받지 못했어요.")
                    self.store.set_google_id(event["id"], gid, account)
                    event.update(googleId=gid, googleAccount=account)
                    self._invalidate_google_cache()
                except Exception as exc:  # noqa: BLE001
                    self.last_error = str(exc)[:160]
                    event["googleSyncError"] = "Google 캘린더에는 추가하지 못했어요. 앱에는 저장됐어요."
            return event

    def _sync_account(self, event: dict[str, Any]) -> str:
        state = self.google_state()
        if not state["connected"] or not state["access"]:
            raise PermissionError("연결된 Google 일정이에요. Google 계정과 캘린더 권한을 다시 연결해 주세요.")
        account = state["account"]
        if event.get("googleAccount") and event["googleAccount"] != account:
            raise PermissionError("이 일정이 있는 Google 계정으로 전환해 주세요.")
        return account

    def _update_google_event(self, event_id: str, data: dict[str, Any]) -> dict[str, Any]:
        account = self._sync_account(data)
        existing = self.google.get_editable_calendar_event(event_id, account=account, etag=data.get("googleEtag", ""))
        fields = self.GOOGLE_EVENT_FIELDS
        changes = {key: data[key] for key in fields if key in data and data[key] != existing[key]}
        if not changes:
            return existing

        updated = {**existing, **changes}
        cleaned = _clean_event(updated)
        # 이미 Google에 저장된 긴 제목과 장소는 해당 필드를 수정할 때만 정리한다.
        updated.update({key: cleaned[key] for key in changes if key != "endDate"})
        day = dt.date.fromisoformat(updated["date"])
        if "endDate" in changes:
            end_day = dt.date.fromisoformat(updated["endDate"] or updated["date"])
        else:
            duration = dt.date.fromisoformat(existing["endDate"]) - dt.date.fromisoformat(existing["date"])
            end_day = day + duration
        updated["endDate"] = end_day.isoformat()
        if end_day < day:
            raise ValueError("종료 날짜는 시작 날짜보다 빠를 수 없어요.")
        if updated["end"] and not updated["start"]:
            raise ValueError("종료 시간을 쓰려면 시작 시간도 입력해 주세요.")
        if updated["start"] and not updated["end"] and end_day > day:
            raise ValueError("여러 날에 걸친 일정의 종료 시간을 입력해 주세요.")
        changed = {key for key in fields if updated[key] != existing[key]}
        if not changed:
            return existing
        saved = self.google.update_calendar_event(
            event_id, updated, changed, account=account, etag=existing["googleEtag"],
        )
        if not saved:
            raise RuntimeError("수정된 Google 일정을 확인하지 못했어요. 캘린더를 새로 열어 확인해 주세요.")
        return saved

    def update(self, event_id: str, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if event_id.startswith("g-"):
                try:
                    return self._update_google_event(event_id[2:], data)
                finally:
                    self._invalidate_google_cache()
            existing = self.store.get(event_id)
            if not existing:
                raise KeyError(event_id)
            google_id = existing.get("googleId")
            if not google_id or not any(field in data for field in self.GOOGLE_EVENT_FIELDS):
                return self.store.update(event_id, data)

            account = self._sync_account(existing)
            if data.get("googleAccount") and data["googleAccount"] != account:
                raise PermissionError("이 일정이 있는 Google 계정으로 전환해 주세요.")
            try:
                saved = self._update_google_event(google_id, {**data, "googleAccount": account})
                fields = {key: saved[key] for key in self.GOOGLE_EVENT_FIELDS if key != "endDate"}
                local = self.store.update(event_id, {**data, **fields}, google_account=account)
                return self._linked_event(local, saved)
            finally:
                self._invalidate_google_cache()

    def delete(self, event_id: str, data: dict[str, Any] | None = None) -> bool:
        with self._lock:
            if event_id.startswith("g-"):
                context = data or {}
                account = self._sync_account(context)
                google_id = event_id[2:]
                try:
                    event = self.google.get_editable_calendar_event(
                        google_id, account=account, etag=context.get("googleEtag", ""),
                    )
                    self.google.delete_calendar_event(google_id, account=account, etag=event["googleEtag"])
                finally:
                    self._invalidate_google_cache()
                return True
            event = self.store.get(event_id)
            if not event:
                return False
            if event.get("googleId"):
                account = self._sync_account(event)
                context = data or {}
                if context.get("googleAccount") and context["googleAccount"] != account:
                    raise PermissionError("이 일정이 있는 Google 계정으로 전환해 주세요.")
                try:
                    self.google.delete_calendar_event(event["googleId"], account=account, etag=context.get("googleEtag", ""))
                finally:
                    self._invalidate_google_cache()
            return self.store.delete(event_id)
