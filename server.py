"""카에루(Kaeru) 웹 서버 및 통합 REST JSON API.

실행:
    python3 server.py                 # http://127.0.0.1:8787
    python3 server.py --port 0        # 빈 포트 자동 할당 (Electron용)
    python3 server.py --no-browser    # 브라우저 자동 열기 끄기
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import mimetypes
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from core.acp_manager import AcpManager, AcpManagerError
from core.ai_provider import AIProvider
from core.analyzer import OfficeLangAnalyzer
from core.google_service import GoogleError, GoogleService
from core.presets import PRESETS
from core.assistant import FEATURES, FEATURES_GROUPS, Assistant
from core.briefing import BriefingService
from core.calendar_service import CalendarStore, MergedCalendar, extract_events
from core.drive_organizer import DriveOrganizer
from core.link_library import LinkError, LinkLibrary
from core.chat_history import ChatHistory
from core.contacts import ContactBook
from core.news import NewsService
from core.todos import TodoStore
from core.weekly_report import build as build_weekly_report
from core.mailcoach import coach_mail, suggest_subject_ai
from core.mailfilter import MailRules, annotate
from core.mailresearch import gather as research_mail
from core.meeting import MeetingStore, summarize as summarize_meeting
from core.transcriber import MAX_WAV_BYTES, Transcriber
from core.slack_service import SlackError, SlackService

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


class OfficeLangRuntime:
    """앱 서버가 공유하는 분석기, 구독 ACP 매니저, Slack·Google 연동 서비스 묶음."""

    def __init__(
        self,
        root: Path = BASE_DIR,
        analyzer: OfficeLangAnalyzer | None = None,
        acp: AcpManager | None = None,
        slack: SlackService | None = None,
        google: GoogleService | None = None,
    ) -> None:
        self.root = Path(root)
        self.homes = self.root / ".homes"
        self.acp = acp or AcpManager(self.root)
        self.analyzer = analyzer or OfficeLangAnalyzer(AIProvider(acp_manager=self.acp))
        self.slack = slack or SlackService(self.homes)
        self.google = google or GoogleService(self.homes)
        self._mail_lock = threading.Lock()
        self._mail_cache: tuple[str, float, dict] | None = None
        self._research_cache: dict[str, tuple[float, dict]] = {}
        self.transcriber = Transcriber(self.root, self.homes)
        self.demo = self._load_demo_flag()
        self.google.demo = self.slack.demo = self.demo
        self._build_profile(self.homes / "demo" if self.demo else self.homes)

    # ---- 시연 모드: 실제 계정·개인 데이터를 가리고 체험 데이터로 보여 준다 ----
    def _build_profile(self, data_dir: Path) -> None:
        """이 컴퓨터에 저장되는 개인 데이터(일정·회의·링크·대화·주소록·뉴스·브리핑)를 data_dir 기준으로 만든다."""
        if data_dir != self.homes and not data_dir.exists():
            self._seed_demo(data_dir)
        self.data_dir = data_dir
        self.mail_rules = MailRules(data_dir)
        self.calendar_store = CalendarStore(data_dir)
        self.calendar = MergedCalendar(self.calendar_store, self.google)  # 앱 일정 + Google 캘린더
        self.meetings = MeetingStore(data_dir)
        self.briefing = BriefingService(data_dir, self._briefing_mails, self._briefing_slack, self.calendar)
        self.drive_org = DriveOrganizer(self.google, lambda: self.analyzer.provider, data_dir)
        self.links = LinkLibrary(data_dir, lambda: self.analyzer.provider)
        self.chats = ChatHistory(data_dir)
        self.contacts = ContactBook(data_dir, self.google, lambda: self.analyzer.provider)
        self.news = NewsService(data_dir, self.links, lambda: self.analyzer.provider)
        self.todos = TodoStore(data_dir)
        self.briefing.news = self.news
        self.briefing.todos = self.todos
        self.assistant = Assistant(
            lambda: self.analyzer.provider, self.analyzer, self.calendar, self.meetings, self.briefing, self._briefing_mails,
            self.drive_org, self.google_research, self.links,
        )
        self.assistant.weekly_fn = self.weekly_report
        self.assistant.todos = self.todos

    def weekly_report(self, now: Any = None) -> dict:
        import datetime as _dt

        now = now or _dt.datetime.now()
        st = self.google.status()
        author = next((a["name"] for a in st.get("accounts", []) if a.get("active") and a.get("name") != a.get("email")), "")

        def sent(monday):  # 보낸 메일은 제목만
            if not st.get("connected"):
                return []
            return self.google.search_mails(f"in:sent after:{monday:%Y/%m/%d}", 12)

        return build_weekly_report(now, self.calendar, self.meetings, self.links, sent, self.analyzer.provider, author, self.todos)

    @staticmethod
    def _seed_demo(data_dir: Path) -> None:
        import shutil

        data_dir.mkdir(parents=True, exist_ok=True)
        seed = BASE_DIR / "core" / "demo_seed"
        for f in ("links.json", "meetings.json", "contacts.json"):
            if (seed / f).exists():
                shutil.copy(seed / f, data_dir / f)

    def _load_demo_flag(self) -> bool:
        try:
            return bool(json.loads((self.homes / "demo_mode.json").read_text(encoding="utf-8")).get("on"))
        except (OSError, json.JSONDecodeError):
            return False

    def start_scheduler(self) -> None:
        if not self.demo:  # 시연 중에는 아침 브리핑 알림을 만들지 않는다
            self.briefing.start()

    def set_demo(self, on: bool) -> dict:
        on = bool(on)
        if on != self.demo:
            self.briefing.stop()
            self.demo = on
            self.google.demo = self.slack.demo = on
            with self._mail_lock:
                self._mail_cache = None
            self._build_profile(self.homes / "demo" if on else self.homes)
            self.start_scheduler()
            try:
                self.homes.mkdir(parents=True, exist_ok=True)
                (self.homes / "demo_mode.json").write_text(json.dumps({"on": on}), encoding="utf-8")
            except OSError:
                pass
        return {"demo": self.demo}

    # 마지막으로 연결한 AI 엔진을 기억했다가 앱을 켤 때 다시 연결한다
    def remember_engine(self, name: str) -> None:
        path = self.homes / "engine.json"
        try:
            if name:
                self.homes.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"engine": name}), encoding="utf-8")
            elif path.exists():
                path.unlink()
        except OSError:
            pass

    def reconnect_engine(self) -> None:
        try:
            name = json.loads((self.homes / "engine.json").read_text(encoding="utf-8")).get("engine", "")
        except (OSError, json.JSONDecodeError):
            return
        if name:
            threading.Thread(target=lambda: self._safe_connect(name), daemon=True).start()

    def _safe_connect(self, name: str) -> None:
        try:
            self.acp.connect(name)
        except Exception:  # noqa: BLE001  (연결 실패 시 기본 모드로 계속 동작)
            pass

    def google_research(self, mail: dict) -> dict:
        """답장 근거 자료 찾기. 같은 메일은 10분 동안 다시 찾지 않는다 (자료 먼저 보여 주고 초안은 이어서 쓰기 위해)."""
        key = mail.get("id") or mail.get("threadId") or ""
        hit = self._research_cache.get(key)
        if hit and time.monotonic() - hit[0] < 600:
            return hit[1]
        facts = research_mail(mail, self.google, self.calendar)
        if key:
            self._research_cache[key] = (time.monotonic(), facts)
            if len(self._research_cache) > 50:
                self._research_cache.pop(next(iter(self._research_cache)))
        return facts

    def mails(self, refresh: bool = False) -> dict:
        """받은 메일 + 광고·자동 발송 분류. (kind: normal / ad / auto)

        Gmail은 목록 한 번에 API를 13번 부르므로, 브리핑·초안·메일 화면이 연달아 부를 때
        사용량 한도에 걸리지 않도록 20초 동안은 같은 결과를 다시 쓴다.
        """
        key = self.google.status().get("activeEmail") or ""
        with self._mail_lock:
            cached = self._mail_cache
            if not refresh and cached and cached[0] == key and time.monotonic() - cached[1] < 20:
                data = cached[2]
            else:
                data = self.google.list_mails()
                self._mail_cache = (key, time.monotonic(), data)
        mails = annotate(data.get("mails", []), self.mail_rules.load())
        me = (self.google.status().get("activeEmail") or "").lower() if data.get("source") != "demo" else ""
        for m in mails:  # 내가 나에게 보낸 메일은 답장·브리핑 대상이 아니다
            m["fromMe"] = bool(me) and str(m.get("replyTo", "")).lower() == me
        try:
            self.contacts.tag_mails(mails)  # 주소록 관계 → 해독·답장 초안 말투
        except Exception:  # noqa: BLE001
            pass
        return {**data, "mails": mails, "hiddenCount": sum(1 for m in mails if m["kind"] != "normal")}

    def _briefing_mails(self) -> dict:
        return self.mails()

    def _briefing_slack(self) -> list[dict]:
        """브리핑용: 채널별 최근 메시지를 모은다 (체험 모드는 데모 대화)."""
        out: list[dict] = []
        for ch in (self.slack.list_channels().get("channels") or [])[:4]:
            for msg in (self.slack.fetch_messages(ch["id"], limit=5).get("messages") or [])[-3:]:
                out.append({**msg, "channel": ch.get("name", "")})
        return out

    def close(self) -> None:
        self.calendar.stop_background_sync()
        self.briefing.stop()
        self.acp.close()
        self.google.cancel_auth()


def is_allowed_host(host_header: str, bound_host: str) -> bool:
    """DNS rebinding 방지: localhost, IP 주소, 바인딩한 이름으로 온 요청만 허용한다."""
    try:
        name = urlparse(f"//{host_header}").hostname or ""
    except ValueError:
        return False
    if name in ("localhost", bound_host.lower()):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def make_handler(runtime: OfficeLangRuntime, bound_host: str = "127.0.0.1"):
    class OfficeLangHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _is_trusted_request(self) -> bool:
            """다른 웹사이트가 로컬 API로 메일·슬랙을 보내거나 읽지 못하게 막는다."""
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            trusted = is_allowed_host(host, bound_host) and (origin is None or origin == f"http://{host}")
            if trusted and self.command == "POST":
                content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
                # 녹음 변환만 WAV 원본을 받는다. audio/wav도 다른 사이트가 사전 확인 없이 보낼 수 없는 형식이라 안전하다.
                allowed = {"application/json"}
                if urlparse(self.path).path == "/api/meetings/transcribe":
                    allowed.add("audio/wav")
                trusted = content_type in allowed
            if not trusted:
                self._send_json({"error": "허용되지 않은 출처의 요청입니다."}, HTTPStatus.FORBIDDEN)
            return trusted

        def _send_file(self, path: Path) -> None:
            resolved = path.resolve()
            if not resolved.is_file() or STATIC_DIR.resolve() not in resolved.parents:
                self._send_json({"error": "요청하신 페이지를 찾을 수 없습니다."}, HTTPStatus.NOT_FOUND)
                return
            data = resolved.read_bytes()
            content_type, _ = mimetypes.guess_type(str(resolved))
            if not content_type:
                content_type = "application/octet-stream"
            if content_type.startswith(("text/", "application/javascript", "application/json")):
                content_type = f"{content_type}; charset=utf-8"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self, allow_empty: bool = False, max_bytes: int = 300_000) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"error": "잘못된 요청 크기입니다."}, HTTPStatus.BAD_REQUEST)
                return None
            if length == 0 and allow_empty:
                return {}
            if length <= 0 or length > max_bytes:
                self._send_json({"error": "요청 본문이 비어 있거나 너무 큽니다."}, HTTPStatus.BAD_REQUEST)
                return None
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json({"error": "유효한 JSON 형식이 아닙니다."}, HTTPStatus.BAD_REQUEST)
                return None
            if not isinstance(parsed, dict):
                self._send_json({"error": "JSON 객체 형식으로 보내 주세요."}, HTTPStatus.BAD_REQUEST)
                return None
            return parsed

        def _handle_errors(self, fn):
            try:
                return fn()
            except (AcpManagerError, SlackError, GoogleError, LinkError) as err:
                self._send_json({"error": str(err)}, err.status)
            except Exception as exc:
                self._send_json({"error": f"서버 처리 중 오류가 발생했습니다: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_GET(self) -> None:  # noqa: N802
            if not self._is_trusted_request():
                return
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            def route():
                if path == "/api/health":
                    slack_st = runtime.slack.status()
                    google_st = runtime.google.status()
                    self._send_json(
                        {
                            "status": "ok",
                            **runtime.analyzer.provider.status(),
                            "acp": runtime.acp.status(),
                            "slackConnected": slack_st["connected"],
                            "slackMode": slack_st["mode"],
                            "googleConnected": google_st["connected"],
                            "googleEmail": google_st["activeEmail"],
                            "demoMode": runtime.demo,
                        }
                    )
                    return

                if path == "/api/stt/status":
                    self._send_json(runtime.transcriber.available())
                    return

                if path.startswith("/api/meetings/transcribe/"):
                    try:
                        self._send_json(runtime.transcriber.status(unquote(path.rsplit("/", 1)[-1])))
                    except KeyError:
                        self._send_json({"error": "변환 작업을 찾을 수 없어요."}, HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/features":
                    self._send_json({"features": FEATURES, "groups": FEATURES_GROUPS})
                    return

                if path == "/api/contacts":
                    self._send_json(runtime.contacts.list())
                    return
                if path == "/api/news":
                    self._send_json(runtime.news.get())
                    return
                if path == "/api/todos":
                    self._send_json(runtime.todos.list())
                    return
                if path == "/api/chats":
                    self._send_json({"chats": runtime.chats.list()})
                    return
                if path.startswith("/api/chats/"):
                    chat = runtime.chats.get(unquote(path.rsplit("/", 1)[-1]))
                    if chat is None:
                        self._send_json({"error": "대화를 찾을 수 없어요."}, HTTPStatus.NOT_FOUND)
                    else:
                        self._send_json({"chat": chat})
                    return

                if path == "/api/links":
                    self._send_json(runtime.links.list((qs.get("category") or [""])[0][:30], (qs.get("q") or [""])[0][:100]))
                    return

                if path == "/api/drive/organize/status":
                    self._send_json({"canUndo": runtime.drive_org.can_undo()})
                    return

                if path == "/api/calendar/events":
                    events = runtime.calendar.list(
                        month=qs.get("month", [""])[0], date=qs.get("date", [""])[0],
                        fresh=qs.get("refresh", [""])[0] == "1",
                        cached_only=qs.get("cached", [""])[0] == "1",
                    )
                    self._send_json({"events": events, "google": runtime.calendar.google_state()})
                    return

                if path == "/api/meetings":
                    self._send_json({"meetings": runtime.meetings.list()})
                    return

                if path == "/api/briefing/preview":
                    self._send_json({"briefing": runtime.briefing.preview()})
                    return

                if path == "/api/briefing/latest":
                    self._send_json({"briefing": runtime.briefing.latest(), "settings": runtime.briefing.settings()})
                    return

                if path == "/api/glossary":
                    from core.glossary import list_glossary

                    q = parse_qs(parsed.query).get("q", [""])[0]
                    self._send_json({"items": list_glossary(q)})
                    return

                if path == "/api/presets":
                    self._send_json({"presets": PRESETS})
                    return

                # 구독제 ACP 엔진 목록·상태
                if path == "/api/engines":
                    self._send_json(runtime.acp.list_engines())
                    return

                # Slack / Discord
                if path == "/api/slack/status":
                    self._send_json(runtime.slack.status())
                    return
                if path == "/api/slack/channels":
                    self._send_json(runtime.slack.list_channels())
                    return
                if path == "/api/slack/messages":
                    ch = (qs.get("channel") or [""])[0]
                    if not ch:
                        self._send_json({"error": "channel 파라미터가 필요합니다."}, HTTPStatus.BAD_REQUEST)
                        return
                    self._send_json(runtime.slack.fetch_messages(ch))
                    return

                # Google OAuth + Gmail + 드라이브
                if path == "/api/google/status":
                    self._send_json(runtime.google.status())
                    return
                if path == "/api/pet/inbox":
                    self._send_json(runtime.google.inbox_ids())
                    return
                if path == "/api/mail/list":
                    self._send_json(runtime.mails(refresh=(qs.get("refresh") or [""])[0] == "1"))
                    return
                if path == "/api/drive/files":
                    q = (qs.get("q") or [""])[0]
                    kind = (qs.get("kind") or ["all"])[0]
                    self._send_json(runtime.google.list_drive_files(query=q, kind=kind))
                    return
                if path.startswith("/api/drive/read/"):
                    file_id = unquote(path[len("/api/drive/read/") :]).strip()
                    if not file_id:
                        self._send_json({"error": "문서 ID가 필요합니다."}, HTTPStatus.BAD_REQUEST)
                        return
                    self._send_json(runtime.google.read_drive_doc(file_id))
                    return

                # 정적 페이지
                if path in ("/", "/app", "/index.html"):
                    self._send_file(STATIC_DIR / "index.html")
                    return
                if path in ("/landing", "/landing.html", "/intro"):
                    self._send_file(STATIC_DIR / "landing.html")
                    return
                if path.startswith("/static/"):
                    self._send_file(STATIC_DIR / path[len("/static/") :])
                    return

                self._send_json({"error": "존재하지 않는 경로입니다."}, HTTPStatus.NOT_FOUND)

            self._handle_errors(route)

        def do_POST(self) -> None:  # noqa: N802
            if not self._is_trusted_request():
                return
            parsed = urlparse(self.path)
            path = parsed.path

            def route():
                # 1) 핵심 분석 API
                if path == "/api/decode":
                    body = self._read_json_body()
                    if body is None:
                        return
                    text = str(body.get("text", "")).strip()
                    if not text:
                        self._send_json({"error": "해독할 메시지를 입력해 주세요."}, HTTPStatus.BAD_REQUEST)
                        return
                    result = runtime.analyzer.decode(
                        text=text,
                        sender=str(body.get("sender", "boss")),
                        channel=str(body.get("channel", "slack")),
                        context=str(body.get("context", "")),
                        sender_name=str(body.get("senderName", "")),
                    )
                    self._send_json(result)
                    return

                if path == "/api/check-draft":
                    body = self._read_json_body()
                    if body is None:
                        return
                    draft = str(body.get("draft", "")).strip()
                    if not draft:
                        self._send_json({"error": "검수할 답장 초안을 입력해 주세요."}, HTTPStatus.BAD_REQUEST)
                        return
                    result = runtime.analyzer.check_draft(
                        draft=draft,
                        sender=str(body.get("sender", "boss")),
                        channel=str(body.get("channel", "slack")),
                        target_tone=str(body.get("targetTone", "safe")),
                        received_message=str(body.get("receivedMessage", "")),
                        reference_doc=str(body.get("referenceDoc", "")),
                    )
                    self._send_json(result)
                    return

                if path == "/api/calendar/events":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json({"event": runtime.calendar.add(body, sync_google=body.get("syncGoogle", True) is not False)})
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/calendar/events/update":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json({"event": runtime.calendar.update(str(body.get("id", "")), body)})
                    except PermissionError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.FORBIDDEN)
                    except KeyError:
                        self._send_json({"error": "일정을 찾을 수 없습니다."}, HTTPStatus.NOT_FOUND)
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/calendar/extract":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json({"events": extract_events(str(body.get("text", "")), source=str(body.get("source", "chat")))})
                    return

                if path == "/api/meetings/transcribe":
                    # 녹음 파일(WAV)을 JSON이 아니라 그대로 받는다
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        length = 0
                    if length <= 0 or length > MAX_WAV_BYTES:
                        self._send_json({"error": "녹음 파일이 비어 있거나 너무 커요."}, HTTPStatus.BAD_REQUEST)
                        return
                    wav = self.rfile.read(length)
                    try:
                        self._send_json(runtime.transcriber.start(wav))
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    except RuntimeError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.SERVICE_UNAVAILABLE)
                    return

                if path == "/api/meetings/summarize":
                    body = self._read_json_body()
                    if body is None:
                        return
                    transcript = str(body.get("transcript", "")).strip()
                    if len(transcript) < 10:
                        self._send_json({"error": "요약할 회의 내용이 너무 짧습니다. 녹음하거나 내용을 붙여넣어 주세요."}, HTTPStatus.BAD_REQUEST)
                        return
                    result = summarize_meeting(transcript, runtime.analyzer.provider)
                    if str(body.get("title", "")).strip():
                        result["title"] = str(body["title"]).strip()[:30]
                    self._send_json({"meeting": runtime.meetings.add(transcript, result, int(body.get("durationSec") or 0))})
                    return

                if path == "/api/briefing/settings":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json(
                            {"settings": runtime.briefing.update_settings(body.get("enabled"), body.get("time"))}
                        )
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/briefing/generate":
                    self._send_json({"briefing": runtime.briefing.generate(), "settings": runtime.briefing.settings()})
                    return

                if path == "/api/briefing/ack":
                    body = self._read_json_body()
                    if body is None:
                        return
                    runtime.briefing.ack(str(body.get("id", "")))
                    self._send_json({"ok": True})
                    return

                if path == "/api/drive/organize/apply":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(runtime.drive_org.apply(str(body.get("planId", ""))))
                    return

                if path == "/api/links":
                    body = self._read_json_body()
                    if body is None:
                        return
                    text = str(body.get("text") or body.get("url") or "")[:20_000]
                    hint = body.get("hint") if isinstance(body.get("hint"), dict) else None
                    self._send_json(runtime.links.add(text, str(body.get("memo") or ""), str(body.get("category") or ""), hint))
                    return

                if path == "/api/links/update":
                    body = self._read_json_body()
                    if body is None:
                        return
                    changes = {k: body[k] for k in ("category", "tags", "memo", "title") if k in body}
                    self._send_json({"item": runtime.links.update(str(body.get("id") or ""), changes)})
                    return

                if path == "/api/links/regroup":
                    body = self._read_json_body(allow_empty=True)
                    if body is None:
                        return
                    self._send_json(runtime.links.regroup(str(body.get("request") or "")[:300]))
                    return

                if path == "/api/links/regroup/undo":
                    self._send_json(runtime.links.undo_regroup())
                    return

                if path == "/api/drive/organize/undo":
                    self._send_json(runtime.drive_org.undo())
                    return

                if path == "/api/mail/rules":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json({"rules": runtime.mail_rules.set(str(body.get("sender", "")), str(body.get("action", "")))})
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/mail/research":
                    body = self._read_json_body()
                    if body is None:
                        return
                    mail = next((m for m in runtime.mails()["mails"] if m["id"] == str(body.get("mailId", ""))), None)
                    if mail is None:
                        self._send_json({"error": "메일을 찾을 수 없어요. 새로고침 후 다시 시도해 주세요."}, HTTPStatus.NOT_FOUND)
                        return
                    facts = runtime.google_research(mail) if mail["kind"] == "normal" else {"sources": [], "conflicts": []}
                    self._send_json({"sources": facts.get("sources", []), "conflicts": facts.get("conflicts", [])})
                    return

                if path == "/api/mail/draft":
                    body = self._read_json_body()
                    if body is None:
                        return
                    mail = next((m for m in runtime.mails()["mails"] if m["id"] == str(body.get("mailId", ""))), None)
                    if mail is None:
                        self._send_json({"error": "메일을 찾을 수 없어요. 새로고침 후 다시 시도해 주세요."}, HTTPStatus.NOT_FOUND)
                        return
                    if mail["kind"] != "normal":
                        self._send_json({"skipped": True, "reason": mail["kindReason"], "replies": [], "sources": [], "conflicts": []})
                        return
                    facts = runtime.google_research(mail)
                    res = runtime.analyzer.decode(
                        mail.get("body") or mail.get("summary", ""), mail.get("senderRole", "boss"), "email",
                        f"메일 제목: {mail.get('subject', '')}", sender_name=mail.get("sender", ""), facts=facts,
                    )
                    self._send_json({**{k: res.get(k) for k in ("replies", "hiddenMeaning", "actionItems")},
                                     "sources": facts["sources"], "conflicts": facts["conflicts"], "skipped": False})
                    return

                if path == "/api/assistant":
                    body = self._read_json_body()
                    if body is None:
                        return
                    history = body.get("history") if isinstance(body.get("history"), list) else []
                    ui = body.get("ui") if isinstance(body.get("ui"), dict) else {}
                    message = str(body.get("message", ""))
                    result = runtime.assistant.handle(message, history, ui)
                    # 지난 대화 저장 (펫 대화창처럼 저장하지 않을 때는 save:false)
                    if body.get("save", True) is not False and message.strip():
                        result["chatId"] = runtime.chats.append(str(body.get("chatId") or "") or None, message,
                                                                result.get("reply", ""), result.get("cards"))
                    self._send_json(result)
                    return

                if path == "/api/contacts":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json({"contact": runtime.contacts.upsert(body)})
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/demo":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(runtime.set_demo(bool(body.get("on"))))
                    return

                if path == "/api/todos":
                    body = self._read_json_body()
                    if body is None:
                        return
                    source, ref = str(body.get("source") or "manual"), str(body.get("ref") or "")
                    try:
                        if isinstance(body.get("items"), list):
                            added = runtime.todos.add_many([i for i in body["items"] if isinstance(i, dict)], source, ref)
                        else:
                            one = runtime.todos.add(str(body.get("text") or ""), str(body.get("due") or ""), source, ref)
                            added = [one] if one else []
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                        return
                    self._send_json({"added": added, **runtime.todos.list()})
                    return

                if path == "/api/todos/update":
                    body = self._read_json_body()
                    if body is None:
                        return
                    changes = {k: body[k] for k in ("done", "text", "due") if k in body}
                    try:
                        self._send_json({"todo": runtime.todos.update(str(body.get("id") or ""), changes)})
                    except KeyError:
                        self._send_json({"error": "할 일을 찾을 수 없어요."}, HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/news/refresh":
                    body = self._read_json_body(allow_empty=True)
                    if body is None:
                        return
                    self._send_json(runtime.news.refresh(force=bool(body.get("force"))))
                    return

                if path == "/api/news/interests":
                    body = self._read_json_body()
                    if body is None:
                        return
                    try:
                        self._send_json(runtime.news.add_interest(str(body.get("keyword") or "")))
                    except ValueError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/contacts/analyze":
                    self._send_json(runtime.contacts.analyze())
                    return

                if path == "/api/mail-coach":
                    body = self._read_json_body()
                    if body is None:
                        return
                    body = runtime.contacts.enrich_coach(body)  # 주소록 이름·직함, 상사 목록
                    if not body.get("myDomain"):
                        active = (runtime.google.status().get("activeEmail") or "")
                        body["myDomain"] = active.rsplit("@", 1)[-1] if "@" in active else "company.co.kr"
                        body.setdefault("me", active)
                    result = coach_mail(body)
                    jobs: dict[str, Any] = {}

                    def improve_body() -> None:
                        # 본문에 지뢰가 있으면 교정 엔진(AI 또는 룰)으로 고친 뒤, 호칭·참조·서명을 다시 입힌다
                        improved = runtime.analyzer.check_draft(str(body.get("body", "")), result["senderRole"], "email")["improvedText"]
                        improved = re.sub(r"^\s*안녕하(?:세요|십니까)[^\n]*\n?", "", improved).strip()
                        jobs["body"] = re.sub(r"^네,\s*", "", improved)  # 인사말 뒤에 남는 '네,' 제거

                    def rewrite_subject() -> None:
                        jobs["subject"] = suggest_subject_ai(
                            runtime.analyzer.provider, result["suggestion"]["subject"], str(body.get("body", ""))
                        )

                    threads = []
                    if result["mines"]:
                        threads.append(threading.Thread(target=improve_body))
                    if str(body.get("body", "")).strip():
                        threads.append(threading.Thread(target=rewrite_subject))
                    for t in threads:
                        t.start()
                    for t in threads:
                        t.join(timeout=90)
                    if jobs.get("body"):
                        again = coach_mail({**body, "body": jobs["body"]})
                        result["suggestion"]["body"] = again["suggestion"]["body"]
                        result["changed"] = True
                        result["bodyImproved"] = True
                    if jobs.get("subject") and jobs["subject"] != str(body.get("subject", "")).strip():
                        result["suggestion"]["subject"] = jobs["subject"]
                        result["changed"] = True
                        result["subjectByAI"] = True
                    self._send_json(result)
                    return

                if path == "/api/scan":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(
                        runtime.analyzer.scan(
                            draft=str(body.get("draft", "")),
                            sender=str(body.get("sender", "boss")),
                            channel=str(body.get("channel", "slack")),
                        )
                    )
                    return

                if path == "/api/convert-channel":
                    body = self._read_json_body()
                    if body is None:
                        return
                    text = str(body.get("text", "")).strip()
                    if not text:
                        self._send_json({"error": "변환할 문장을 입력해 주세요."}, HTTPStatus.BAD_REQUEST)
                        return
                    result = runtime.analyzer.convert_channel(
                        text=text,
                        sender=str(body.get("sender", "boss")),
                        target_channel=str(body.get("targetChannel", "email")),
                    )
                    self._send_json(result)
                    return

                # 2) 구독제 ACP 엔진 연결·로그인·로그아웃
                if path == "/api/engines/connect":
                    body = self._read_json_body()
                    if body is None:
                        return
                    name = str(body.get("engine", "")).strip()
                    if not name:
                        self._send_json({"error": "연결할 엔진을 선택해 주세요."}, HTTPStatus.BAD_REQUEST)
                        return
                    result = runtime.acp.connect(name)
                    if result.get("connected"):
                        runtime.remember_engine(name)
                    self._send_json(result)
                    return

                if path == "/api/engines/disconnect":
                    runtime.remember_engine("")
                    self._send_json(runtime.acp.disconnect())
                    return

                if path.startswith("/api/engines/login/") and path.endswith("/code"):
                    name = unquote(path[len("/api/engines/login/") : -len("/code")]).strip("/")
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(runtime.acp.submit_login_code(name, str(body.get("code", ""))))
                    return

                if path.startswith("/api/engines/login/"):
                    name = unquote(path[len("/api/engines/login/") :]).strip("/")
                    self._send_json(runtime.acp.start_login(name), HTTPStatus.ACCEPTED)
                    return

                if path.startswith("/api/engines/logout/"):
                    name = unquote(path[len("/api/engines/logout/") :]).strip("/")
                    self._send_json(runtime.acp.logout(name))
                    return

                # 3) Slack / Discord
                if path == "/api/slack/config":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(
                        runtime.slack.save_config(
                            bot_token=body.get("botToken") if "botToken" in body else None,
                            slack_webhook=body.get("slackWebhook") if "slackWebhook" in body else None,
                            discord_webhook=body.get("discordWebhook") if "discordWebhook" in body else None,
                        )
                    )
                    return

                if path == "/api/slack/auth/start":
                    self._send_json(runtime.slack.start_auth())
                    return

                if path == "/api/slack/auth/cancel":
                    self._send_json(runtime.slack.cancel_auth())
                    return

                if path == "/api/slack/disconnect":
                    self._send_json(runtime.slack.disconnect())
                    return

                if path == "/api/slack/send":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(
                        runtime.slack.send_message(
                            text=str(body.get("text", "")),
                            target=str(body.get("target", "slack")),
                            channel_id=str(body.get("channelId", "")),
                            thread_ts=str(body.get("threadTs", "")),
                        )
                    )
                    return

                # 4) Google OAuth + Gmail
                if path == "/api/google/client":
                    body = self._read_json_body()
                    if body is None:
                        return
                    payload = body.get("clientJson") if "clientJson" in body and body.get("clientJson") else body
                    self._send_json(runtime.google.save_client(payload))
                    return

                if path == "/api/google/auth/start":
                    self._send_json(runtime.google.start_auth())
                    return

                if path == "/api/google/auth/cancel":
                    self._send_json(runtime.google.cancel_auth())
                    return

                if path == "/api/google/account/select":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(runtime.google.select_account(str(body.get("email", ""))))
                    return

                if path == "/api/google/account/disconnect":
                    body = self._read_json_body(allow_empty=True) or {}
                    self._send_json(runtime.google.disconnect(body.get("email")))
                    return

                if path == "/api/mail/read":
                    body = self._read_json_body()
                    if body is None:
                        return
                    self._send_json(runtime.google.mark_mail_read(str(body.get("threadId", ""))))
                    return

                if path == "/api/mail/send":
                    body = self._read_json_body(max_bytes=26_000_000)  # 첨부파일 포함 (base64)
                    if body is None:
                        return
                    self._send_json(
                        runtime.google.send_mail(
                            to_addr=str(body.get("to", "")),
                            subject=str(body.get("subject", "")),
                            body=str(body.get("body", "")),
                            thread_id=str(body.get("threadId", "")),
                            cc=str(body.get("cc", "")),
                            bcc=str(body.get("bcc", "")),
                            attachments=body.get("attachments") if isinstance(body.get("attachments"), list) else [],
                        )
                    )
                    return

                self._send_json({"error": "지원하지 않는 API 경로입니다."}, HTTPStatus.NOT_FOUND)

            self._handle_errors(route)

        def do_DELETE(self) -> None:  # noqa: N802
            if not self._is_trusted_request():
                return
            parsed = urlparse(self.path)
            path = parsed.path

            def route():
                if path.startswith("/api/engines/login/"):
                    name = unquote(path[len("/api/engines/login/") :]).strip("/")
                    self._send_json(runtime.acp.cancel_login(name))
                    return
                if path.startswith("/api/calendar/events/"):
                    context = self._read_json_body(allow_empty=True)
                    if context is None:
                        return
                    try:
                        ok = runtime.calendar.delete(unquote(path.rsplit("/", 1)[-1]), context)
                    except PermissionError as err:
                        self._send_json({"error": str(err)}, HTTPStatus.FORBIDDEN)
                        return
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                if path.startswith("/api/todos/"):
                    ok = runtime.todos.delete(unquote(path.rsplit("/", 1)[-1]))
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                if path.startswith("/api/news/interests/"):
                    self._send_json(runtime.news.remove_interest(unquote(path.rsplit("/", 1)[-1])))
                    return
                if path.startswith("/api/contacts/"):
                    ok = runtime.contacts.delete(unquote(path.rsplit("/", 1)[-1]))
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                if path == "/api/chats":
                    self._send_json({"deleted": runtime.chats.clear()})
                    return
                if path.startswith("/api/chats/"):
                    ok = runtime.chats.delete(unquote(path.rsplit("/", 1)[-1]))
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                if path.startswith("/api/links/"):
                    ok = runtime.links.delete(unquote(path.rsplit("/", 1)[-1]))
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                if path.startswith("/api/meetings/"):
                    ok = runtime.meetings.delete(unquote(path.rsplit("/", 1)[-1]))
                    self._send_json({"ok": ok}, HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"error": "지원하지 않는 경로입니다."}, HTTPStatus.NOT_FOUND)

            self._handle_errors(route)

    return OfficeLangHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    analyzer: OfficeLangAnalyzer | None = None,
    runtime: OfficeLangRuntime | None = None,
) -> ThreadingHTTPServer:
    rt = runtime or OfficeLangRuntime(analyzer=analyzer)
    server = ThreadingHTTPServer((host, port), make_handler(rt, host))
    server.runtime = rt  # type: ignore[attr-defined]
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="카에루(Kaeru) 웹 서버 실행")
    parser.add_argument("--host", default="127.0.0.1", help="바인딩 주소 (기본: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="포트 번호 (기본: 8787)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 끄기")
    args = parser.parse_args()

    runtime = OfficeLangRuntime()
    server = create_server(args.host, args.port, runtime=runtime)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"
    landing_url = f"{url}/landing"
    runtime.calendar.start_background_sync()
    runtime.start_scheduler()
    runtime.reconnect_engine()
    print(f"READY {url}", flush=True)
    print("카에루(Kaeru) 서버가 시작되었습니다.", flush=True)
    print(f"  - 실제 앱 체험:   {url}", flush=True)
    print(f"  - 소개 페이지:    {landing_url}", flush=True)
    print("  - 종료하려면 Ctrl+C를 누르세요.", flush=True)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        runtime.close()
        server.server_close()


if __name__ == "__main__":
    main()
