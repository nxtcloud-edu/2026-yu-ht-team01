"""엔진 층의 바탕: ACP로 구독제 엔진 프로그램과 JSON-RPC 2.0으로 통신하는 공통 코드."""

import base64
import json
import mimetypes
import os
import pathlib
import re
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOMES = ROOT / ".homes"


class EngineError(Exception):
    """엔진을 실행하거나 통신하다 실패했을 때 발생한다."""


KIND_LABELS = {
    "execute": "명령 실행", "edit": "파일 쓰기", "delete": "파일 지우기", "move": "파일 옮기기",
    "read": "읽기", "search": "찾기", "fetch": "인터넷", "think": "생각", "other": "도구",
}

ACP_STOPS = {"end_turn": "done", "max_tokens": "limit", "max_turn_requests": "limit",
             "refusal": "refusal", "cancelled": "cancelled"}
STOP_LABELS = {"done": "끝", "limit": "한도에 닿아 멈춤", "refusal": "엔진이 답하지 않기로 함", "cancelled": "멈춤"}
URL = re.compile(r"https?://[^\s'\"<>|;)]+")
MAX_FOLLOWUPS = 3
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


class ToolRequest:
    """엔진이 쓰려는 도구 하나를 공통 형식으로 맞춘다."""

    def __init__(self, engine, kind, title="", command="", path="", url="", raw=None):
        self.engine, self.kind, self.title = engine, kind, title
        self.command, self.path, self.url = command, path, url
        self.raw = raw or {}

    @property
    def label(self):
        return KIND_LABELS.get(self.kind, "도구")

    @property
    def detail(self):
        return self.command or self.path or self.url or self.title

    def __repr__(self):
        return f"ToolRequest({self.engine}, {self.kind}, {self.detail!r})"


class TurnResult:
    """한 차례의 결과. 어느 엔진이 답했든 같은 꼴이다."""

    def __init__(self, engine, stop, segments, tools, refused, notices, usage):
        self.engine, self.stop = engine, stop
        self.segments = [s.strip() for s in segments if s.strip()]
        self.tools, self.refused, self.notices, self.usage = tools, refused, notices, usage

    @property
    def text(self):
        return "\n\n".join(self.segments)

    @property
    def stop_label(self):
        return STOP_LABELS.get(self.stop, self.stop)

    @property
    def usage_text(self):
        parts = []
        if self.usage.get("credits"):
            parts.append(f"크레딧 {self.usage['credits']:.3f}")
        if self.usage.get("contextTokens") is not None:
            parts.append(f"컨텍스트 {self.usage['contextTokens']:,}토큰")
        return ", ".join(parts) or "알 수 없음"


class AcpEngine:
    """ACP 엔진 하나와의 세션."""

    name = ""
    command = []
    home_env = ""
    env = {}
    expect_mode = None
    safe_mode = None
    login = []
    logout = []
    status = []
    login_mode = "terminal"
    max_image_bytes = 3_500_000

    def __init__(self, workspace, on_text=None, on_tool=None, on_permission=None, on_notice=None,
                 preamble=None, command=None, env=None):
        self.workspace = os.path.abspath(workspace)
        self.on_text = on_text or (lambda text: None)
        self.on_tool = on_tool or (lambda request: None)
        self.on_permission = on_permission or (lambda request: False)
        self.on_notice = on_notice or (lambda text: None)
        self.preamble = preamble
        self.command_override = command
        self.env_override = env
        self.process = None
        self.session_id = None
        self.credits = 0.0
        self.context_tokens = None
        self.prompt_capabilities = {}
        self._next_id = 0
        self._kinds = {}
        self._turn = None

    @classmethod
    def home(cls):
        return HOMES / cls.name

    @classmethod
    def prepare_home(cls, home):
        """샌드박스 홈에 엔진의 설정 파일을 쓴다."""

    @classmethod
    def sandbox_env(cls):
        home = cls.home()
        home.mkdir(parents=True, exist_ok=True)
        cls.prepare_home(home)
        env = dict(os.environ)
        env[cls.home_env] = str(home)
        env.update(cls.env)
        return env

    @classmethod
    def installed(cls):
        commands = [cls.command[0]] + [c[0] for c in (cls.login, cls.status) if c]
        return all(shutil.which(c) for c in commands)

    @classmethod
    def logged_in(cls, returncode, output):
        return returncode == 0

    @classmethod
    def check_login(cls):
        if not cls.status or shutil.which(cls.status[0]) is None:
            return None
        try:
            result = subprocess.run([shutil.which(cls.status[0]), *cls.status[1:]], env=cls.sandbox_env(),
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return cls.logged_in(result.returncode, result.stdout + result.stderr)

    def session_meta(self):
        return None

    def choose_option(self, options, allow):
        wanted = "allow_once" if allow else "reject_once"
        return next((o["optionId"] for o in options if o.get("kind") == wanted), None)

    def file_block(self, path):
        path = pathlib.Path(path)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        size = path.stat().st_size
        if mime in IMAGE_TYPES and self.prompt_capabilities.get("image"):
            if size <= self.max_image_bytes:
                return {"type": "image", "mimeType": mime, "data": base64.b64encode(path.read_bytes()).decode("ascii")}
            self._notice(f"사진 {path.name}이 커서({size / 1_000_000:.1f}MB) 파일 경로로 보냈다.")
        return {"type": "resource_link", "uri": path.resolve().as_uri(), "name": path.name, "mimeType": mime,
                "size": size}

    def refusal_followup(self, refused):
        items = "; ".join(f"{r.label} {r.detail.splitlines()[0][:80] if r.detail else ''}".strip() for r in refused)
        return (f"[플랫폼 알림] 방금 요청한 도구는 허락되지 않았다: {items}. "
                "도구를 쓰지 말고 요청받은 JSON 텍스트만 바로 출력하라.")

    def command_text(self, value):
        if isinstance(value, list):
            return " ".join(str(v) for v in value)
        return str(value or "")

    def tool_request(self, tool_call, known_kind=None):
        raw_input = tool_call.get("rawInput")
        raw_input = raw_input if isinstance(raw_input, dict) else {}
        kind = tool_call.get("kind") or known_kind or ""
        url = str(raw_input.get("url") or "")
        if url and kind in ("", "read", "other"):
            kind = "fetch"
        locations = tool_call.get("locations") or []
        diffs = [c for c in (tool_call.get("content") or []) if isinstance(c, dict) and c.get("path")]
        path = str((locations[0] or {}).get("path", "") if locations else "") \
            or str(raw_input.get("file_path") or raw_input.get("path") or "") \
            or str(diffs[0]["path"] if diffs else "")
        command_value = raw_input.get("command") or raw_input.get("cmd")
        if not kind:
            if command_value and not path:
                kind = "execute"
            elif path:
                kind = "edit" if any(k in raw_input for k in ("content", "new_string", "file_text")) else "read"
            else:
                kind = "other"
        command = self.command_text(command_value) if kind == "execute" else ""
        if command and not url:
            found = URL.search(command)
            url = found.group(0) if found else ""
        if path:
            try:
                path = pathlib.Path(path).resolve().relative_to(pathlib.Path(self.workspace).resolve()).as_posix()
            except ValueError:
                pass
        return ToolRequest(self.name, kind, title=str(tool_call.get("title") or ""),
                           command=command, path=path, url=url, raw=tool_call)

    def _fill_in(self, update):
        tools = self._turn["tools"]
        at = next((i for i, t in enumerate(tools) if t.raw.get("toolCallId") == update.get("toolCallId")), None)
        if at is None or not (update.get("rawInput") or update.get("locations")):
            return
        merged = dict(tools[at].raw)
        merged.update({k: v for k, v in update.items() if v not in (None, {}, [], "")})
        merged.pop("sessionUpdate", None)
        tools[at] = self.tool_request(merged, self._kinds.get(update.get("toolCallId")))

    def on_extension(self, method, params):
        """엔진별 확장 알림."""

    def start(self):
        command = self.command_override or self.command
        executable = shutil.which(command[0])
        if executable is None:
            raise EngineError(f"{command[0]}를 찾지 못했습니다. CLI가 설치되어 있는지 확인해 주세요.")
        env = self.env_override if self.env_override is not None else self.sandbox_env()
        self.process = subprocess.Popen(
            [executable, *command[1:]],
            cwd=self.workspace,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        result = self._request("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False},
                "terminal": False,
            },
            "clientInfo": {"name": "officelang", "version": "0.2.0"},
        })
        self.prompt_capabilities = (result.get("agentCapabilities") or {}).get("promptCapabilities") or {}
        params = {"cwd": self.workspace, "mcpServers": []}
        meta = self.session_meta()
        if meta:
            params["_meta"] = meta
        result = self._request("session/new", params)
        self.session_id = result["sessionId"]
        current = result.get("modes", {}).get("currentModeId")
        if self.expect_mode and current != self.expect_mode:
            raise EngineError(f"엔진 설정 '{self.expect_mode}'를 찾지 못했습니다(지금: {current}).")
        if self.safe_mode:
            self._request("session/set_mode", {"sessionId": self.session_id, "modeId": self.safe_mode})

    def send(self, text, files=()):
        if self.preamble:
            text, self.preamble = f"{self.preamble}\n\n{text}", None
        self._turn = {"segments": [""], "tools": [], "refused": [], "notices": []}
        stop, refused_before, followups = self._prompt(text, files), 0, 0
        while (stop == "cancelled" and len(self._turn["refused"]) > refused_before
               and followups < MAX_FOLLOWUPS):
            self._notice("엔진이 거절 뒤 차례를 멈춰서, 플랫폼이 이어서 답하게 했습니다.")
            self._turn["segments"].append("")
            refused_before, followups = len(self._turn["refused"]), followups + 1
            stop = self._prompt(self.refusal_followup(self._turn["refused"]))
        turn, self._turn = self._turn, None
        usage = {"credits": self.credits or None, "contextTokens": self.context_tokens}
        return TurnResult(self.name, stop, turn["segments"], turn["tools"], turn["refused"], turn["notices"], usage)

    def _prompt(self, text, files=()):
        blocks = [{"type": "text", "text": text}] + [self.file_block(path) for path in files]
        result = self._request("session/prompt", {"sessionId": self.session_id, "prompt": blocks})
        return ACP_STOPS.get(result.get("stopReason"), result.get("stopReason"))

    def _notice(self, text):
        if self._turn is not None:
            self._turn["notices"].append(text)
        self.on_notice(text)

    def close(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stream in (self.process.stdin, self.process.stdout):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        self.process = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def _send(self, message):
        message["jsonrpc"] = "2.0"
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def _request(self, method, params):
        self._next_id += 1
        request_id = self._next_id
        self._send({"id": request_id, "method": method, "params": params})
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise EngineError(f"{self.name} 엔진이 끝났습니다. 로그인 상태를 확인하세요(python3 login.py {self.name}).")
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "method" in message:
                self._handle(message)
            elif message.get("id") == request_id:
                if "error" in message:
                    error = message["error"]
                    detail = error.get("message", "")
                    if error.get("code") == -32000 or "auth" in detail.lower():
                        detail += f" (로그인이 필요하면: python3 login.py {self.name})"
                    raise EngineError(f"{method} 실패: {detail}")
                return message["result"]

    def _handle(self, message):
        method = message["method"]
        params = message.get("params", {})

        if method == "session/request_permission":
            tool_call = params.get("toolCall") or {}
            request = self.tool_request(tool_call, self._kinds.get(tool_call.get("toolCallId")))
            allowed = bool(self.on_permission(request))
            if not allowed and self._turn is not None:
                self._turn["refused"].append(request)
            option = self.choose_option(params.get("options", []), allowed)
            if option is None:
                outcome = {"outcome": "cancelled"}
            else:
                outcome = {"outcome": "selected", "optionId": option}
            self._send({"id": message["id"], "result": {"outcome": outcome}})
            return

        if "id" in message:
            self._send({"id": message["id"],
                        "error": {"code": -32601, "message": "Method not found"}})
            return

        if method.startswith("_"):
            self.on_extension(method, params)
            return

        if method == "session/update":
            update = params.get("update", {})
            kind = update.get("sessionUpdate")
            if kind == "agent_message_chunk":
                content = update.get("content", {})
                if content.get("type") == "text":
                    if self._turn is not None:
                        self._turn["segments"][-1] += content["text"]
                    self.on_text(content["text"])
            elif kind in ("tool_call", "tool_call_update"):
                if update.get("kind"):
                    self._kinds[update.get("toolCallId")] = update["kind"]
                if kind == "tool_call":
                    request = self.tool_request(update)
                    if self._turn is not None:
                        self._turn["tools"].append(request)
                        self._turn["segments"].append("")
                    self.on_tool(request)
                elif self._turn is not None:
                    self._fill_in(update)
            elif kind == "usage_update" and isinstance(update.get("used"), int):
                self.context_tokens = update["used"]
