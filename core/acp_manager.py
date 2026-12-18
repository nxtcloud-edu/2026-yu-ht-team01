"""구독제 ACP 엔진 연결·로그인·세션 관리 모듈.

이 모듈은 플랫폼 층이므로 특정 엔진 이름을 문자열로 적지 않고 engines 패키지를 통해서만 다룬다.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import threading
from typing import Any

import engines
from engines import EngineError

ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]")
URL_RE = re.compile(r"https://[^\s\x07\x1b]+")
DEVICE_CODE_RE = re.compile(r"\b[A-Z0-9]{4}-[A-Z0-9]{4,5}\b")
LOGIN_WAIT_SECONDS = 900

OFFICELANG_PREAMBLE = (
    "너는 오피스랭(OfficeLang)의 한국어 실무 커뮤니케이션 분석 엔진이다. "
    "도구(파일 쓰기, 셸 실행, 웹 검색 등)를 호출하지 말고, 각 요청에서 지시한 JSON 객체 하나만 즉시 출력하라."
)


class AcpManagerError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class AcpManager:
    """구독제 ACP 엔진 목록·로그인·단일 활성 세션을 관리한다."""

    def __init__(
        self,
        root: pathlib.Path | str,
        client_factory=engines.make,
        load_engine=engines.get,
        list_names=engines.names,
    ) -> None:
        self.root = pathlib.Path(root)
        self.workspace = self.root / "workspace"
        self.client_factory = client_factory
        self.load_engine = load_engine
        self.list_names = list_names

        self.lock = threading.Lock()
        self.call_lock = threading.Lock()
        self.client = None
        self.engine_name: str | None = None
        self.state: str = "idle"  # idle | starting | ready | busy | error
        self.error_message: str = ""

        # 엔진별 로그인 진행 상태
        self.login_lock = threading.Lock()
        self.login_procs: dict[str, subprocess.Popen] = {}
        self.login_stopped: dict[str, str] = {}
        self.login_states: dict[str, dict[str, Any]] = {}

    def _get_engine_cls(self, name: str):
        try:
            return self.load_engine(name)
        except EngineError as err:
            raise AcpManagerError(400, str(err))

    def list_engines(self) -> dict[str, Any]:
        names = list(self.list_names())
        configs = {name: self.load_engine(name) for name in names}
        logged_results: dict[str, bool | None] = {}

        def check_one(name: str) -> None:
            cfg = configs[name]
            logged_results[name] = cfg.check_login() if cfg.installed() else None

        threads = [threading.Thread(target=check_one, args=(n,), daemon=True) for n in names]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        with self.login_lock:
            login_copy = {k: dict(v) for k, v in self.login_states.items()}

        items = []
        for name in names:
            cfg = configs[name]
            items.append(
                {
                    "name": name,
                    "installed": cfg.installed(),
                    "loggedIn": logged_results.get(name),
                    "loginMode": cfg.login_mode,
                    "loginCommand": " ".join(cfg.login),
                    "canLogout": bool(cfg.logout),
                    "connected": self.engine_name == name and self.state in ("ready", "busy"),
                    "loginFlow": login_copy.get(name),
                }
            )
        return {
            "engines": items,
            "activeEngine": self.engine_name,
            "state": self.state,
            "error": self.error_message,
        }

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.client is not None and self.state in ("ready", "busy"),
            "engine": self.engine_name,
            "state": self.state,
            "error": self.error_message,
        }

    def connect(self, name: str) -> dict[str, Any]:
        cfg = self._get_engine_cls(name)
        if not cfg.installed():
            raise AcpManagerError(400, f"{name} CLI가 설치되어 있지 않습니다. 설치 후 다시 시도해 주세요.")

        with self.lock:
            if self.state in ("starting", "busy"):
                raise AcpManagerError(409, "엔진이 연결 중이거나 분석을 처리하는 중입니다.")
            old_client = self.client
            self.client = None
            self.engine_name = name
            self.state = "starting"
            self.error_message = ""

        if old_client is not None:
            try:
                old_client.close()
            except Exception:
                pass

        self.workspace.mkdir(parents=True, exist_ok=True)
        try:
            client = self.client_factory(
                name,
                str(self.workspace),
                on_permission=lambda _req: False,
                preamble=OFFICELANG_PREAMBLE,
            )
            client.start()
        except Exception as err:
            with self.lock:
                self.client = None
                self.state = "error"
                self.error_message = str(err)
            raise AcpManagerError(502, f"{name} 엔진 연결 실패: {err}")

        with self.lock:
            self.client = client
            self.engine_name = name
            self.state = "ready"
            self.error_message = ""
        return self.status()

    def disconnect(self) -> dict[str, Any]:
        with self.lock:
            if self.state == "busy":
                raise AcpManagerError(409, "분석이 끝난 뒤 연결을 해제해 주세요.")
            old = self.client
            self.client = None
            self.engine_name = None
            self.state = "idle"
            self.error_message = ""
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        return self.status()

    def send_prompt(self, prompt_text: str) -> tuple[str, str]:
        """연결된 구독 엔진으로 프롬프트를 보내고 (응답 텍스트, 엔진명)을 반환한다."""
        with self.call_lock:
            with self.lock:
                client = self.client
                name = self.engine_name
                if client is None or not name or self.state != "ready":
                    raise EngineError("연결된 구독 엔진이 없습니다.")
                self.state = "busy"
            try:
                turn = client.send(prompt_text)
                return turn.text, name
            except Exception as err:
                with self.lock:
                    self.error_message = str(err)
                    self.state = "error"
                    try:
                        client.close()
                    except Exception:
                        pass
                    self.client = None
                raise EngineError(str(err))
            finally:
                with self.lock:
                    if self.client is not None and self.state == "busy":
                        self.state = "ready"

    # ---- 로그인 관리 (이미 로그인된 엔진은 절대 다시 시작하지 않음) ----

    def start_login(self, name: str) -> dict[str, Any]:
        cfg = self._get_engine_cls(name)
        mode = cfg.login_mode
        if mode == "terminal":
            raise AcpManagerError(400, f"{name}은 터미널에서 로그인합니다: {' '.join(cfg.login)}")
        executable = shutil.which(cfg.login[0]) if cfg.login else None
        if executable is None:
            raise AcpManagerError(400, f"{cfg.login[0]} 명령을 찾지 못했습니다.")
        if cfg.check_login() is True:
            raise AcpManagerError(409, f"{name}은 이미 로그인되어 있습니다. 계정을 바꾸려면 먼저 로그아웃하세요.")

        with self.login_lock:
            existing = self.login_procs.get(name)
            if existing and existing.poll() is None:
                raise AcpManagerError(409, "이미 로그인을 진행하는 중입니다.")
            proc = subprocess.Popen(
                [executable, *cfg.login[1:]],
                env=cfg.sandbox_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            self.login_procs[name] = proc
            self.login_states[name] = {"state": "started", "mode": mode, "url": "", "userCode": "", "message": ""}

        threading.Thread(target=self._watch_login, args=(name, proc, mode), daemon=True).start()
        return self.login_status(name)

    def _stop_login_proc(self, name: str, proc: subprocess.Popen, reason: str) -> None:
        self.login_stopped[name] = reason
        try:
            proc.kill()
        except OSError:
            pass

    def _watch_login(self, name: str, proc: subprocess.Popen, mode: str) -> None:
        timer = threading.Timer(LOGIN_WAIT_SECONDS, self._stop_login_proc, args=(name, proc, "timeout"))
        timer.start()
        url, code, tail = "", "", []
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = ANSI.sub("", line).strip()
            if not clean:
                continue
            tail = (tail + [clean])[-5:]
            found_url = URL_RE.search(clean)
            found_code = DEVICE_CODE_RE.search(URL_RE.sub("", clean))
            if (found_url and not url) or (found_code and not code):
                url = url or (found_url.group(0) if found_url else "")
                code = code or (found_code.group(0) if found_code else "")
                with self.login_lock:
                    self.login_states[name] = {
                        "state": "waiting",
                        "mode": mode,
                        "url": url,
                        "userCode": code,
                        "message": "",
                    }
        proc.wait()
        timer.cancel()
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream:
                    stream.close()
            except (OSError, ValueError):
                pass
        reason = self.login_stopped.pop(name, None)
        with self.login_lock:
            if proc.returncode == 0:
                self.login_states[name] = {"state": "done", "mode": mode, "url": url, "userCode": code, "message": ""}
            elif reason == "cancelled" or (reason is None and proc.returncode < 0):
                self.login_states[name] = {"state": "cancelled", "mode": mode, "url": "", "userCode": "", "message": "로그인을 취소했습니다."}
            else:
                msg = "로그인 시간이 초과되었습니다." if reason == "timeout" else " / ".join(tail)
                self.login_states[name] = {"state": "failed", "mode": mode, "url": url, "userCode": code, "message": msg}

    def submit_login_code(self, name: str, code: str) -> dict[str, Any]:
        with self.login_lock:
            proc = self.login_procs.get(name)
        if proc is None or proc.poll() is not None or proc.stdin is None:
            raise AcpManagerError(404, "진행 중인 로그인이 없습니다.")
        if not code.strip():
            raise AcpManagerError(400, "인증 코드를 입력해 주세요.")
        try:
            proc.stdin.write(code.strip() + "\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            raise AcpManagerError(404, "진행 중인 로그인이 없습니다.")
        with self.login_lock:
            if name in self.login_states:
                self.login_states[name]["state"] = "checking"
        return self.login_status(name)

    def cancel_login(self, name: str) -> dict[str, Any]:
        with self.login_lock:
            proc = self.login_procs.get(name)
        if proc is None or proc.poll() is not None:
            raise AcpManagerError(404, "진행 중인 로그인이 없습니다.")
        self._stop_login_proc(name, proc, "cancelled")
        return self.login_status(name)

    def logout(self, name: str) -> dict[str, Any]:
        cfg = self._get_engine_cls(name)
        if not cfg.logout:
            raise AcpManagerError(400, f"{name}은 컴퓨터 전체 로그인을 사용하므로 화면에서 로그아웃하지 않습니다.")
        executable = shutil.which(cfg.logout[0])
        if executable is None:
            raise AcpManagerError(400, f"{cfg.logout[0]} 명령을 찾지 못했습니다.")
        if self.engine_name == name:
            try:
                self.disconnect()
            except AcpManagerError:
                pass
        res = subprocess.run(
            [executable, *cfg.logout[1:]],
            env=cfg.sandbox_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        with self.login_lock:
            self.login_states[name] = {
                "state": "logged_out" if res.returncode == 0 else "failed",
                "mode": cfg.login_mode,
                "url": "",
                "userCode": "",
                "message": ANSI.sub("", res.stdout + res.stderr).strip()[-240:],
            }
        return self.login_status(name)

    def login_status(self, name: str) -> dict[str, Any]:
        with self.login_lock:
            return dict(self.login_states.get(name) or {"state": "idle", "url": "", "userCode": "", "message": ""})

    def close(self) -> None:
        try:
            self.disconnect()
        except Exception:
            pass
