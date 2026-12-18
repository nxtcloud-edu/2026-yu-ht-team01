"""키로와 나눈 지난 대화를 이 컴퓨터(.homes/chats.json)에 저장한다.

데스크톱 앱은 켤 때마다 서버 포트가 바뀌어 브라우저 저장소가 초기화되므로 서버 쪽에 둔다.
- 대화 하나 = {id, title, createdAt, updatedAt, messages:[{role, text, cards, at}]}
- 최근 100개 대화, 대화당 메시지 200개까지만 남긴다. 결과 카드는 30KB가 넘으면 글만 남긴다.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import secrets
import threading
from typing import Any

MAX_CHATS = 100
MAX_MESSAGES = 200
MAX_CARD_BYTES = 30_000
MAX_TEXT = 8_000


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _title(text: str) -> str:
    t = " ".join(str(text or "").split())
    return (t[:38] + "…") if len(t) > 40 else (t or "새 대화")


class ChatHistory:
    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.path = pathlib.Path(homes_dir) / "chats.json"
        self.lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, chats: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(chats, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _clean_cards(cards: Any) -> list[dict[str, Any]]:
        if not isinstance(cards, list):
            return []
        try:
            raw = json.dumps(cards, ensure_ascii=False)
        except (TypeError, ValueError):
            return []
        return cards if len(raw.encode("utf-8")) <= MAX_CARD_BYTES else []

    def list(self) -> list[dict[str, Any]]:
        chats = self._load()  # 저장 순서가 곧 최근 순서 (방금 쓴 대화가 맨 앞)
        return [{"id": c["id"], "title": c.get("title", "대화"), "updatedAt": c.get("updatedAt", ""),
                 "count": len(c.get("messages", [])),
                 "preview": next((m["text"][:60] for m in reversed(c.get("messages", [])) if m.get("role") == "assistant"), "")}
                for c in chats]

    def get(self, chat_id: str) -> dict[str, Any] | None:
        return next((c for c in self._load() if c.get("id") == chat_id), None)

    def append(self, chat_id: str | None, user_text: str, reply: str, cards: Any = None) -> str:
        """대화에 질문·답 한 쌍을 더한다. chat_id가 없거나 모르는 값이면 새 대화를 만든다."""
        now = _now()
        with self.lock:
            chats = self._load()
            chat = next((c for c in chats if chat_id and c.get("id") == chat_id), None)
            if chat is None:
                chat = {"id": secrets.token_hex(6), "title": _title(user_text), "createdAt": now, "messages": []}
            else:
                chats.remove(chat)
            chats.insert(0, chat)
            chat["messages"].extend([
                {"role": "user", "text": str(user_text)[:MAX_TEXT], "at": now},
                {"role": "assistant", "text": str(reply or "")[:MAX_TEXT], "cards": self._clean_cards(cards), "at": now},
            ])
            chat["messages"] = chat["messages"][-MAX_MESSAGES:]
            chat["updatedAt"] = now
            self._save(chats[:MAX_CHATS])
            return chat["id"]

    def delete(self, chat_id: str) -> bool:
        with self.lock:
            chats = self._load()
            kept = [c for c in chats if c.get("id") != chat_id]
            if len(kept) == len(chats):
                return False
            self._save(kept)
            return True

    def clear(self) -> int:
        with self.lock:
            n = len(self._load())
            self._save([])
            return n
