"""할 일 목록: 회의 요약의 '해야 할 일', 키로에게 시킨 일, 직접 적은 일을 한곳에 모은다.

- 마감은 '12/19', '금요일까지', '내일' 같은 말에서 날짜를 찾아 둔다(못 찾으면 글자 그대로).
- 같은 내용의 열린 할 일은 두 번 넣지 않는다.
- 저장: .homes/todos.json (이 컴퓨터에만)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import secrets
import threading
from typing import Any

from .calendar_service import parse_date

MAX_TODOS = 300
SOURCES = {"manual": "직접", "meeting": "회의", "assistant": "키로", "mail": "메일"}


def _clean(v: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\r\n\t<>`]+", " ", str(v or ""))).strip()[:limit]


def _key(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


class TodoStore:
    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.path = pathlib.Path(homes_dir) / "todos.json"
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
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _decorate(t: dict[str, Any], today: dt.date) -> dict[str, Any]:
        state = ""
        if not t.get("done") and t.get("dueDate"):
            d = t["dueDate"]
            state = "overdue" if d < today.isoformat() else ("today" if d == today.isoformat() else "")
        return {**t, "dueState": state, "sourceLabel": SOURCES.get(t.get("source"), "직접")}

    def list(self, today: dt.date | None = None) -> dict[str, Any]:
        today = today or dt.date.today()
        items = [self._decorate(t, today) for t in self._load()]
        open_ = sorted((t for t in items if not t.get("done")),
                       key=lambda t: (t.get("dueDate") or "9999", t.get("createdAt", "")))
        done = sorted((t for t in items if t.get("done")), key=lambda t: t.get("doneAt", ""), reverse=True)
        return {"open": open_, "done": done[:30],
                "counts": {"open": len(open_), "overdue": sum(1 for t in open_ if t["dueState"] == "overdue"),
                           "today": sum(1 for t in open_ if t["dueState"] == "today"), "done": len(done)}}

    def add(self, text: str, due: str = "", source: str = "manual", ref: str = "", owner: str = "",
            today: dt.date | None = None) -> dict[str, Any] | None:
        """새 할 일. 같은 내용이 이미 열려 있으면 None."""
        today = today or dt.date.today()
        text = _clean(text, 120)
        if len(text) < 2:
            raise ValueError("할 일을 두 글자 이상 적어 주세요.")
        due = _clean(due, 30)
        due_date = ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            due_date = due
        elif due:
            due_date = parse_date(due, today)[0] or ""
        with self.lock:
            items = self._load()
            if any(not t.get("done") and _key(t["text"]) == _key(text) for t in items):
                return None
            t = {"id": secrets.token_hex(5), "text": text, "due": due, "dueDate": due_date, "done": False,
                 "source": source if source in SOURCES else "manual", "ref": _clean(ref, 60), "owner": _clean(owner, 20),
                 "createdAt": dt.datetime.now().isoformat(timespec="seconds")}
            items.append(t)
            self._save(items[-MAX_TODOS:])
            return self._decorate(t, today)

    def add_many(self, entries: list[dict[str, Any]], source: str, ref: str = "") -> list[dict[str, Any]]:
        out = []
        for e in entries[:20]:
            try:
                t = self.add(e.get("task") or e.get("text") or "", e.get("due") or "", source, ref, e.get("owner") or "")
            except ValueError:
                continue
            if t:
                out.append(t)
        return out

    def update(self, todo_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            items = self._load()
            t = next((x for x in items if x["id"] == todo_id), None)
            if t is None:
                raise KeyError(todo_id)
            if "done" in changes:
                t["done"] = bool(changes["done"])
                t["doneAt"] = dt.datetime.now().isoformat(timespec="seconds") if t["done"] else ""
            if "text" in changes and len(_clean(changes["text"], 120)) >= 2:
                t["text"] = _clean(changes["text"], 120)
            if "due" in changes:
                due = _clean(changes["due"], 30)
                t["due"] = due
                t["dueDate"] = due if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) else (parse_date(due, dt.date.today())[0] or "" if due else "")
            self._save(items)
            return self._decorate(t, dt.date.today())

    def delete(self, todo_id: str) -> bool:
        with self.lock:
            items = self._load()
            kept = [t for t in items if t["id"] != todo_id]
            if len(kept) == len(items):
                return False
            self._save(kept)
            return True

    def week(self, monday: dt.date) -> dict[str, list[dict[str, Any]]]:
        """주간 보고용: 이번 주에 끝낸 일과 아직 남은 일."""
        items = self._load()
        done = [t for t in items if t.get("done") and (t.get("doneAt") or "")[:10] >= monday.isoformat()]
        open_ = [t for t in items if not t.get("done")]
        return {"done": done, "open": sorted(open_, key=lambda t: t.get("dueDate") or "9999")}
