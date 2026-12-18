"""다중 LLM API 프로바이더(Gemini / OpenAI / Claude) 및 .env 로더.

Python 표준 라이브러리(urllib.request)만 사용해 추가 패키지 없이 동작합니다.
API 키가 없거나 네트워크/타임아웃 오류가 발생하면 예외를 던져 상위 analyzer가
무장애 Fallback 모드로 자동 전환하도록 합니다.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class ProviderUnavailableError(RuntimeError):
    """AI API 키 미설정 또는 호출 실패 시 발생하는 예외."""


def load_dotenv(env_path: Path | None = None) -> None:
    """외부 패키지 없이 .env 파일의 KEY=VALUE를 환경변수로 읽는다."""
    target = env_path or (Path(__file__).resolve().parent.parent / ".env")
    if not target.is_file():
        return
    try:
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        return


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if not text:
        raise ProviderUnavailableError("AI 응답이 비어 있습니다.")
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    else:
        first = text.find("{")
        last = text.rfind("}")
        if first != -1 and last != -1 and last > first:
            text = text[first : last + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderUnavailableError(f"AI JSON 파싱 실패: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ProviderUnavailableError("AI 응답이 JSON 객체가 아닙니다.")
    return parsed


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ProviderUnavailableError(f"API 호출 실패: {exc}") from exc


class AIProvider:
    """연결된 구독 ACP 엔진을 우선 사용하고, 없으면 환경변수 LLM API(Gemini/OpenAI/Claude)를 호출한다."""

    def __init__(self, timeout: float = 10.0, acp_manager: Any = None) -> None:
        load_dotenv()
        self.acp_manager = acp_manager
        self.timeout = float(os.environ.get("AI_TIMEOUT_SECONDS", timeout))
        self.gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        self.anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        self.gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
        self.openai_model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip()
        self.anthropic_model = os.environ.get("ANTHROPIC_MODEL", "claude-3-5-haiku-latest").strip()
        self.preferred = os.environ.get("AI_PROVIDER", "auto").strip().lower()

    def _acp_connected(self) -> tuple[bool, str | None]:
        mgr = getattr(self, "acp_manager", None)
        if not mgr:
            return False, None
        st = mgr.status()
        if st.get("connected") and st.get("engine"):
            return True, str(st["engine"])
        return False, None

    @property
    def active_provider(self) -> str:
        acp_ok, acp_name = self._acp_connected()
        if acp_ok and acp_name:
            return f"acp:{acp_name}"
        if self.preferred == "mock":
            return "fallback"
        if self.preferred == "gemini" and self.gemini_key:
            return "gemini"
        if self.preferred == "openai" and self.openai_key:
            return "openai"
        if self.preferred == "claude" and self.anthropic_key:
            return "claude"
        if self.gemini_key:
            return "gemini"
        if self.openai_key:
            return "openai"
        if self.anthropic_key:
            return "claude"
        return "fallback"

    def status(self) -> dict[str, Any]:
        active = self.active_provider
        acp_ok, acp_name = self._acp_connected()
        return {
            "provider": active,
            "aiConnected": acp_ok or active in ("gemini", "openai", "claude"),
            "subscriptionEngine": acp_name if acp_ok else None,
            "fallbackReady": True,
            "configuredProviders": {
                "subscription": acp_ok,
                "gemini": bool(self.gemini_key),
                "openai": bool(self.openai_key),
                "claude": bool(self.anthropic_key),
            },
        }

    def generate_json(self, system_prompt: str, user_prompt: str) -> tuple[dict[str, Any], str]:
        acp_ok, _ = self._acp_connected()
        if acp_ok and self.acp_manager:
            combined = f"{system_prompt}\n\n[입력]\n{user_prompt}\n\n오직 JSON 객체 하나만 출력하라."
            try:
                raw_text, engine_name = self.acp_manager.send_prompt(combined)
                return _extract_json_object(raw_text), f"구독:{engine_name}"
            except Exception as exc:
                raise ProviderUnavailableError(f"구독 엔진 호출 실패: {exc}") from exc

        active = self.active_provider
        if active == "gemini":
            return self._call_gemini(system_prompt, user_prompt), "gemini"
        if active == "openai":
            return self._call_openai(system_prompt, user_prompt), "openai"
        if active == "claude":
            return self._call_claude(system_prompt, user_prompt), "claude"
        raise ProviderUnavailableError("연결된 구독 엔진이나 API 키가 없어 스마트 룰+데모 모드로 동작합니다.")

    def _call_gemini(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.gemini_model}:generateContent?key={self.gemini_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
            },
        }
        data = _post_json(url, {"Content-Type": "application/json"}, payload, self.timeout)
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailableError(f"Gemini 응답 형식 오류: {exc}") from exc
        return _extract_json_object(text)

    def _call_openai(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.openai_key}",
        }
        payload = {
            "model": self.openai_model,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        data = _post_json(url, headers, payload, self.timeout)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailableError(f"OpenAI 응답 형식 오류: {exc}") from exc
        return _extract_json_object(text)

    def _call_claude(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.anthropic_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": self.anthropic_model,
            "max_tokens": 1200,
            "temperature": 0.3,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        data = _post_json(url, headers, payload, self.timeout)
        try:
            text = data["content"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailableError(f"Claude 응답 형식 오류: {exc}") from exc
        return _extract_json_object(text)
