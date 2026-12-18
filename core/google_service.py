"""Google OAuth(데스크톱 루프백 + PKCE) 및 Gmail·Google 드라이브 연동 모듈.

Python 표준 라이브러리만 사용한다. OAuth 클라이언트 설정과 토큰은 .homes/ 아래에 저장한다.
Google 계정 미연결 상태에서도 체험존에서 바로 시연할 수 있도록 시뮬레이션 메일·드라이브 문서를 제공한다.
"""

from __future__ import annotations

import base64
import datetime
import email.header
import email.mime.application
import email.mime.multipart
import email.mime.text
import email.utils
import hashlib
import html
import http.server
import json
import os
import pathlib
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v2/userinfo"
GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE_BASE = "https://www.googleapis.com/drive/v3"

SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive",  # 읽기 + 정리(이동·이름 변경). 삭제 기능은 쓰지 않는다.
    "https://www.googleapis.com/auth/calendar.events",  # 기본 캘린더 일정 조회 및 관리
]
CALENDAR_BASE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

KST = datetime.timezone(datetime.timedelta(hours=9))


class GoogleError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def _http_json(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: dict[str, Any] | None = None,
    form: dict[str, Any] | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    req_headers = dict(headers or {})
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        detail = raw[:300]
        try:
            parsed = json.loads(raw)
            err_obj = parsed.get("error")
            detail = (
                parsed.get("error_description")
                or (err_obj.get("message") if isinstance(err_obj, dict) else None)
                or detail
            )
        except json.JSONDecodeError:
            pass
        raise GoogleError(err.code, f"Google API 오류({err.code}): {detail}") from err
    except urllib.error.URLError as err:
        raise GoogleError(502, f"Google 서버에 연결하지 못했습니다: {err.reason}") from err


def _decode_mime_header(value: str) -> str:
    if not value:
        return ""
    parts = []
    for text, charset in email.header.decode_header(value):
        if isinstance(text, bytes):
            parts.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(text)
    return "".join(parts).strip()


def _extract_gmail_body(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return ""
    body_data = (payload.get("body") or {}).get("data")
    mime = payload.get("mimeType", "")
    if body_data and mime == "text/plain":
        pad = "=" * (-len(body_data) % 4)
        return base64.urlsafe_b64decode(body_data + pad).decode("utf-8", errors="replace").strip()
    for part in payload.get("parts") or []:
        found = _extract_gmail_body(part)
        if found:
            return found
    if body_data:
        pad = "=" * (-len(body_data) % 4)
        raw = base64.urlsafe_b64decode(body_data + pad).decode("utf-8", errors="replace")
        return re.sub(r"<[^>]+>", " ", raw).strip()
    return ""


def _headers_of(message: dict[str, Any]) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in (message.get("payload") or {}).get("headers") or []}


def _is_from(message: dict[str, Any], address: str) -> bool:
    return email.utils.parseaddr(_headers_of(message).get("from", ""))[1].lower() == address.lower()


def _infer_mail_tags(subject: str, snippet: str, unread: bool) -> list[str]:
    combined = f"{subject} {snippet}".lower()
    tags = []
    if any(k in combined for k in ("수정", "시안", "피드백", "방향")):
        tags.append("피드백·수정")
    if any(k in combined for k in ("마감", "오늘 중", "제출", "일정", "기한")):
        tags.append("마감 있음")
    if any(k in combined for k in ("문의", "회신", "답장", "확인 부탁", "검토")) or unread:
        tags.append("회신 필요")
    return tags or ["일반"]


def _parse_iso_to_kst(value: str | None) -> datetime.datetime | None:
    if not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=KST) if dt.tzinfo is None else dt.astimezone(KST)
    except ValueError:
        return None


def _parse_oauth_client_payload(raw: Any) -> dict[str, str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GoogleError(400, "OAuth JSON 형식이 올바르지 않습니다.") from exc
    if not isinstance(raw, dict):
        raise GoogleError(400, "OAuth 설정은 JSON 객체여야 합니다.")
    block = raw.get("installed") or raw.get("web") or raw
    client_id = str(block.get("client_id") or block.get("clientId") or "").strip()
    client_secret = str(block.get("client_secret") or block.get("clientSecret") or "").strip()
    if not client_id:
        raise GoogleError(400, "Google OAuth Client ID가 비어 있습니다.")
    return {"client_id": client_id, "client_secret": client_secret}


_AUTO_LOCAL = re.compile(r"(?:^|[._-])(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?|alerts?|mailer-daemon|newsletter|bounce|noreply|updates?|billing|receipts?)(?:$|[._-])", re.I)
_AUTO_SUBJECT = re.compile(
    r"password|verification code|security alert|sign-?in|invited you|you shared|receipt|invoice|your (?:order|account|subscription)|"
    r"비밀번호|인증\s*(?:번호|코드|메일)|영수증|결제|알림|초대|로그인",
    re.I,
)


def is_automated_mail(sender: str, subject: str, reply_to: str = "") -> bool:
    """답장이 필요 없는 자동 발송 메일(비밀번호 재설정, 초대, 영수증 등)인지 추정한다."""
    for raw in (reply_to, sender):
        addr = email.utils.parseaddr(raw or "")[1]
        if addr and _AUTO_LOCAL.search(addr.split("@")[0]):
            return True
    return bool(_AUTO_SUBJECT.search(subject or "")) and not re.search(r"[가-힣]{2,4}\s*(?:님|팀장|대리|과장|매니저)", sender or "")


MAX_ATTACH_FILES = 10
MAX_ATTACH_BYTES = 18 * 1024 * 1024  # Gmail 한도(25MB)보다 여유 있게


def _decode_attachments(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """[{name, mimeType, data(base64)}] → 검증된 첨부 목록. 개수·용량·이름을 확인한다."""
    if len(items) > MAX_ATTACH_FILES:
        raise GoogleError(400, f"첨부파일은 {MAX_ATTACH_FILES}개까지 보낼 수 있어요.")
    out, total = [], 0
    for item in items:
        if not isinstance(item, dict):
            continue
        name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", str(item.get("name") or "첨부파일")).strip()[:120] or "첨부파일"
        mime = str(item.get("mimeType") or "application/octet-stream")
        if not re.fullmatch(r"[\w.+-]+/[\w.+-]+", mime):
            mime = "application/octet-stream"
        try:
            data = base64.b64decode(str(item.get("data") or ""), validate=True)
        except (ValueError, TypeError) as exc:
            raise GoogleError(400, f"첨부파일 '{name}'을 읽지 못했어요.") from exc
        total += len(data)
        if total > MAX_ATTACH_BYTES:
            raise GoogleError(400, "첨부파일 용량이 너무 커요. 합계 18MB 이하로 보내 주세요.")
        out.append({"name": name, "mime": mime, "data": data})
    return out


def _initial_demo_mails() -> list[dict[str, Any]]:
    return [
        {
            "id": "demo-mail-1",
            "threadId": "demo-thr-1",
            "source": "demo",
            "sender": "김팀장 <kim.lead@company.co.kr>",
            "replyTo": "kim.lead@company.co.kr",
            "senderRole": "boss",
            "subject": "[검토 요청] 금일 오후 주간 업무 보고 초안 확인 부탁드립니다",
            "receivedAt": "오늘 11:20",
            "tags": ["마감 있음", "회신 필요"],
            "summary": "혹시 바쁘실 텐데 오늘 중으로 자료 한번만 봐주실 수 있을까요? 급한 건 아니지만 오후 회의 전 공유되면 좋겠습니다.",
            "body": "안녕하세요 신입님,\n\n어제 정리해 주신 주간 보고 초안 잘 받아봤습니다.\n혹시 바쁘실 텐데 오늘 중으로 지표 요약 파트만 한번 더 봐주실 수 있을까요?^^\n급한 건 아니에요~ 다만 오후 5시 팀장 회의 전에 공유되면 감사하겠습니다.\n\n김팀장 드림",
            "read": False,
            "sentReplies": [],
        },
        {
            "id": "demo-mail-2",
            "threadId": "demo-thr-2",
            "source": "demo",
            "sender": "최매니저 (거래처) <choi@partner-brand.kr>",
            "replyTo": "choi@partner-brand.kr",
            "senderRole": "client",
            "subject": "Re: [시안 전달] 12월 신규 캠페인 랜딩 페이지 1차 시안",
            "receivedAt": "오늘 10:05",
            "tags": ["피드백·수정", "회신 필요"],
            "summary": "보내주신 시안 잘 받았습니다. 전반적으로 깔끔한데 저희 브랜드 방향성만 조금 더 녹여주시면 완벽할 것 같습니다.",
            "body": "안녕하세요 담당자님,\n\n보내주신 시안 잘 받았습니다.\n전반적으로 깔끔한데 저희 브랜드 방향성만 조금 더 녹여주시면 완벽할 것 같습니다.\n수정 가능 일정 확인 후 회신 부탁드립니다.\n\n감사합니다.\n최매니저 드림",
            "read": False,
            "sentReplies": [],
        },
        {
            "id": "demo-mail-3",
            "threadId": "demo-thr-3",
            "source": "demo",
            "sender": "이선임 <lee.senior@company.co.kr>",
            "replyTo": "lee.senior@company.co.kr",
            "senderRole": "senior",
            "subject": "인턴 온보딩 문서 링크 및 다음 주 발표 일정 공유",
            "receivedAt": "어제 17:40",
            "tags": ["일반"],
            "summary": "공유 드라이브에 사내 커뮤니케이션 가이드와 프로젝트 일정표를 올려 두었습니다. 확인 부탁드립니다.",
            "body": "안녕하세요! 공유 드라이브에 '신입·인턴 커뮤니케이션 가이드'와 '12월 프로젝트 마감 일정표'를 올려 두었습니다.\n거래처 메일 회신하실 때 브랜드 가이드 문서 참고해서 답변 주시면 훨씬 정확합니다.\n궁금한 점 있으면 편하게 슬랙 주세요!",
            "read": True,
            "sentReplies": [],
        },
        _demo_ad_mail(),
    ]


def _demo_ad_mail() -> dict[str, Any]:
    return {
        "id": "demo-mail-ad", "threadId": "demo-thr-ad", "source": "demo",
        "sender": "쇼핑몰 마케팅 <marketing@shopmall.co.kr>", "replyTo": "marketing@shopmall.co.kr", "senderRole": "client",
        "subject": "(광고) 12월 연말 특가 최대 70% 할인 쿠폰 도착", "receivedAt": "오늘 08:02", "tags": [],
        "summary": "연말 맞이 특가 이벤트! 지금 쿠폰을 받으세요. 수신거부는 하단 링크를 이용하세요.",
        "body": "연말 맞이 특가 이벤트! 최대 70% 할인 쿠폰을 드립니다.\n수신거부: 하단 링크", "read": False, "sentReplies": [],
        "labels": ["CATEGORY_PROMOTIONS"], "bulk": True,
    }


def _demo_drive_files() -> list[dict[str, Any]]:
    return [
        {
            "id": "demo-doc-1",
            "name": "신입·인턴 사내 커뮤니케이션 가이드",
            "mimeType": "application/vnd.google-apps.document",
            "modifiedAt": "2026-12-16 14:20",
            "webViewLink": "",
            "owner": "인사팀 · 온보딩",
            "source": "demo",
            "content": (
                "[사내 커뮤니케이션 핵심 원칙]\n"
                "1. 상사·거래처에게는 '수고하세요' 대신 '감사합니다 / 고생 많으셨습니다' 사용.\n"
                "2. 일정 지연 시 사유('바빠서' 금지) 대신 현재 진행 업무와 구체적인 대안 시각(예: 내일 오전 10시)을 질문형으로 조율.\n"
                "3. 외부 이메일에는 제목 태그([회신], [공유], [검토 요청])와 맺음말 서명을 필수 기재.\n"
                "4. '오늘 중으로' 요청은 특별한 안내가 없으면 당일 17:00 기준 1차 공유가 원칙."
            ),
        },
        {
            "id": "demo-doc-2",
            "name": "거래처 브랜드 톤앤매너 & 시안 체크리스트",
            "mimeType": "application/vnd.google-apps.document",
            "modifiedAt": "2026-12-15 18:05",
            "webViewLink": "",
            "owner": "디자인팀 · 최선임",
            "source": "demo",
            "content": (
                "[거래처 브랜드 핵심 키워드]\n"
                "- 핵심 톤: 신뢰감, 차분한 네이비/화이트, 과장 없는 명확한 수치 강조\n"
                "- 금지 요소: 과도한 원색 배너, 장난스러운 이모지 남용\n"
                "- 수정 프로세스: 1차 피드백 수령 후 레퍼런스 2종(A안: 차분한 신뢰형 / B안: 모던 강조형) 먼저 합의 뒤 본 작업 진행."
            ),
        },
        {
            "id": "demo-doc-3",
            "name": "12월 팀 프로젝트 마감 일정표",
            "mimeType": "application/vnd.google-apps.spreadsheet",
            "modifiedAt": "2026-12-17 09:30",
            "webViewLink": "",
            "owner": "김팀장",
            "source": "demo",
            "content": (
                "항목,담당,마감일,상태\n"
                "주간 업무 보고 지표 요약,인턴(나),12/17 16:30,진행중\n"
                "거래처 12월 캠페인 시안 2차 수정,디자인+인턴,12/18 15:00,피드백 대기\n"
                "월말 성과 리포트 초안,전원,12/23 17:00,예정"
            ),
        },
    ]


class GoogleService:
    """Google OAuth 다중 계정, Gmail 조회/발송, Google 드라이브 조회/미리보기를 담당한다."""

    def __init__(self, homes_dir: pathlib.Path | str, http_json=_http_json) -> None:
        self.homes = pathlib.Path(homes_dir)
        self.client_path = self.homes / "google_oauth_client.json"
        self.tokens_path = self.homes / "google_tokens.json"
        self.http_json = http_json
        self.lock = threading.Lock()
        self.pending_auth: dict[str, Any] | None = None
        self._demo_mails = _initial_demo_mails()
        self._demo_drive = _demo_drive_files()

    def _read_client(self) -> dict[str, str] | None:
        env_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
        env_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
        if env_id:
            return {"client_id": env_id, "client_secret": env_secret, "source": "env"}
        # 사용자가 저장한 설정 → 앱에 함께 배포한 기본 클라이언트(google_client.json) 순
        bundled = pathlib.Path(__file__).resolve().parent.parent / "google_client.json"
        for path, source in ((self.client_path, "file"), (bundled, "bundled")):
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                parsed = _parse_oauth_client_payload(data)
                return {**parsed, "source": source}
            except (OSError, json.JSONDecodeError, GoogleError):
                continue
        return None

    def save_client(self, payload: Any) -> dict[str, Any]:
        parsed = _parse_oauth_client_payload(payload)
        self.homes.mkdir(parents=True, exist_ok=True)
        self.client_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(self.client_path, 0o600)
        except OSError:
            pass
        return self.status()

    def _load_store(self) -> dict[str, Any]:
        if self.tokens_path.is_file():
            try:
                data = json.loads(self.tokens_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("accounts"), dict):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {"active": None, "accounts": {}}

    def _save_store(self, store: dict[str, Any]) -> None:
        self.homes.mkdir(parents=True, exist_ok=True)
        tmp = self.tokens_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.tokens_path)
        try:
            os.chmod(self.tokens_path, 0o600)
        except OSError:
            pass

    demo = False  # 시연 모드: 로그인 정보는 그대로 두고 연결 안 된 것처럼(체험 데이터) 동작

    def status(self) -> dict[str, Any]:
        if self.demo:
            return {"driveWrite": False, "calendarAccess": False, "configured": self._read_client() is not None,
                    "clientSource": "", "clientIdHint": "", "connected": False, "activeEmail": None, "accounts": [],
                    "scopes": [], "auth": None, "demo": True}
        with self.lock:
            client = self._read_client()
            store = self._load_store()
            active_email = store.get("active")
            accounts = [
                {
                    "email": addr,
                    "name": info.get("name") or addr,
                    "active": addr == active_email,
                    "connectedAt": info.get("connectedAt") or "",
                }
                for addr, info in store.get("accounts", {}).items()
            ]
            auth_info = None
            if self.pending_auth:
                auth_info = {
                    "state": self.pending_auth["status"],
                    "url": self.pending_auth.get("url", ""),
                    "error": self.pending_auth.get("error", ""),
                    "email": self.pending_auth.get("email", ""),
                }
            active_scope = ((store.get("accounts") or {}).get(active_email) or {}).get("scope", "") if active_email else ""
            return {
                "driveWrite": "auth/drive " in (active_scope + " ") or active_scope.endswith("auth/drive"),
                "calendarAccess": "auth/calendar" in active_scope,
                "configured": client is not None,
                "clientSource": client.get("source", "") if client else "",
                "clientIdHint": (client["client_id"][:14] + "…") if client else "",
                "connected": bool(active_email and active_email in store.get("accounts", {})),
                "activeEmail": active_email,
                "accounts": accounts,
                "scopes": ["Gmail 읽기·답장 발송", "Google 드라이브 조회·읽기·정리"],
                "auth": auth_info,
            }

    def select_account(self, email_addr: str) -> dict[str, Any]:
        with self.lock:
            store = self._load_store()
            if email_addr not in store["accounts"]:
                raise GoogleError(404, "연결된 Google 계정을 찾지 못했습니다.")
            store["active"] = email_addr
            self._save_store(store)
        return self.status()

    def disconnect(self, email_addr: str | None = None) -> dict[str, Any]:
        with self.lock:
            store = self._load_store()
            target = email_addr or store.get("active")
            if target and target in store["accounts"]:
                del store["accounts"][target]
            if store.get("active") == target:
                store["active"] = next(iter(store["accounts"]), None)
            self._save_store(store)
        return self.status()

    # ---- OAuth 2.0 루프백 로그인 ----

    def start_auth(self) -> dict[str, Any]:
        client = self._read_client()
        if not client:
            raise GoogleError(400, "먼저 Google OAuth Client ID 설정(JSON 또는 ID/Secret)을 저장해 주세요.")
        self.cancel_auth()
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        service = self

        class CallbackHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/oauth2callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                params = urllib.parse.parse_qs(parsed.query)
                if params.get("error"):
                    err_msg = params["error"][0]
                    service._finish_auth(state, error=f"Google 로그인이 취소되었습니다: {err_msg}")
                    self._html(400, "Google 로그인이 취소되었습니다. 이 창을 닫아 주세요.")
                    return
                if (params.get("state") or [""])[0] != state:
                    service._finish_auth(state, error="보안 검증(state)에 실패했습니다.")
                    self._html(400, "보안 검증에 실패했습니다. 앱에서 다시 시도해 주세요.")
                    return
                code = (params.get("code") or [""])[0]
                try:
                    addr = service._exchange_code(code, verifier, redirect_uri, client)
                    service._finish_auth(state, email_addr=addr)
                    self._html(200, f"{addr} 계정을 연결했습니다. 이 창을 닫고 카에루 앱으로 돌아가 주세요.")
                except Exception as exc:
                    service._finish_auth(state, error=str(exc))
                    self._html(500, f"로그인 처리 중 오류가 발생했습니다: {exc}")

            def _html(self, code: int, message: str) -> None:
                page = (
                    "<!doctype html><html lang='ko'><meta charset='utf-8'>"
                    "<body style='font-family:-apple-system,sans-serif;background:#0b1120;color:#f1f5f9;"
                    "display:grid;place-items:center;height:100vh;margin:0'>"
                    "<div style='background:#121a2e;border:1px solid #24324f;border-radius:16px;padding:28px 32px;max-width:440px;text-align:center'>"
                    "<h2 style='margin:0 0 10px;color:#3b82f6'>카에루 (Kaeru)</h2>"
                    f"<p style='margin:0;line-height:1.6'>{html.escape(message)}</p></div></body></html>"
                ).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/oauth2callback"
        query = urllib.parse.urlencode(
            {
                "client_id": client["client_id"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(SCOPES),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "select_account consent",
            }
        )
        auth_url = f"{AUTH_ENDPOINT}?{query}"

        with self.lock:
            self.pending_auth = {
                "state": state,
                "verifier": verifier,
                "redirect_uri": redirect_uri,
                "server": server,
                "url": auth_url,
                "status": "waiting",
                "error": "",
                "email": "",
            }

        def serve_once() -> None:
            server.timeout = 300
            try:
                server.handle_request()
            finally:
                try:
                    server.server_close()
                except OSError:
                    pass

        threading.Thread(target=serve_once, daemon=True).start()
        return {"url": auth_url, "redirectUri": redirect_uri, "status": self.status()}

    def _finish_auth(self, state: str, email_addr: str = "", error: str = "") -> None:
        with self.lock:
            if not self.pending_auth or self.pending_auth["state"] != state:
                return
            self.pending_auth["status"] = "failed" if error else "done"
            self.pending_auth["error"] = error
            self.pending_auth["email"] = email_addr

    def cancel_auth(self) -> dict[str, Any]:
        with self.lock:
            pending = self.pending_auth
            self.pending_auth = None
        if pending and pending.get("server"):
            try:
                pending["server"].server_close()
            except OSError:
                pass
        return self.status()

    def _exchange_code(self, code: str, verifier: str, redirect_uri: str, client: dict[str, str]) -> str:
        form = {
            "code": code,
            "client_id": client["client_id"],
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }
        if client.get("client_secret"):
            form["client_secret"] = client["client_secret"]
        tokens = self.http_json(TOKEN_ENDPOINT, method="POST", form=form)
        access_token = tokens.get("access_token")
        if not access_token:
            raise GoogleError(400, "액세스 토큰을 받지 못했습니다.")
        profile = self.http_json(USERINFO_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"})
        email_addr = profile.get("email")
        if not email_addr:
            raise GoogleError(400, "Google 계정 이메일을 확인하지 못했습니다.")
        expires_in = int(tokens.get("expires_in") or 3600)
        expires_at = (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=expires_in - 60)
        ).isoformat()
        with self.lock:
            store = self._load_store()
            prev = store["accounts"].get(email_addr, {})
            store["accounts"][email_addr] = {
                "email": email_addr,
                "name": profile.get("name") or email_addr,
                "access_token": access_token,
                "refresh_token": tokens.get("refresh_token") or prev.get("refresh_token") or "",
                "expires_at": expires_at,
                "connectedAt": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
                "scope": tokens.get("scope") or "",
            }
            store["active"] = email_addr
            self._save_store(store)
        return email_addr

    def _access_token(self) -> tuple[str, str]:
        if self.demo:
            raise GoogleError(401, "시연 모드에서는 실제 Google 계정을 쓰지 않아요.")
        with self.lock:
            store = self._load_store()
            active = store.get("active")
            acc = store["accounts"].get(active) if active else None
            if not acc:
                raise GoogleError(401, "먼저 Google 계정에 로그인해 주세요.")
            exp = _parse_iso_to_kst(acc.get("expires_at"))
            now = datetime.datetime.now(KST)
            if exp and exp > now and acc.get("access_token"):
                return acc["access_token"], active
            refresh = acc.get("refresh_token")
            client = self._read_client()
        if not refresh or not client:
            raise GoogleError(401, "Google 로그인 세션이 만료되었습니다. 다시 로그인해 주세요.")
        form = {
            "client_id": client["client_id"],
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        }
        if client.get("client_secret"):
            form["client_secret"] = client["client_secret"]
        refreshed = self.http_json(TOKEN_ENDPOINT, method="POST", form=form)
        new_token = refreshed.get("access_token")
        if not new_token:
            raise GoogleError(401, "토큰을 갱신하지 못했습니다. 다시 로그인해 주세요.")
        expires_in = int(refreshed.get("expires_in") or 3600)
        expires_at = (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=expires_in - 60)
        ).isoformat()
        with self.lock:
            store = self._load_store()
            if active in store["accounts"]:
                store["accounts"][active]["access_token"] = new_token
                store["accounts"][active]["expires_at"] = expires_at
                self._save_store(store)
        return new_token, active

    # ---- Gmail 조회 · 읽음 처리 · 발송 ----

    def inbox_ids(self) -> dict[str, Any]:
        """Pet notifications need identifiers only, never the body or sender."""
        if not self.status()["connected"]:
            return {"account": "", "ids": []}
        token, account = self._access_token()
        result = self.http_json(
            f"{GMAIL_BASE}/messages?labelIds=INBOX&maxResults=30&fields=messages(id)",
            headers={"Authorization": f"Bearer {token}"},
        )
        return {"account": account, "ids": [m["id"] for m in result.get("messages", []) if m.get("id")]}

    def list_mails(self, max_results: int = 12) -> dict[str, Any]:
        if not self.status()["connected"]:
            return {"source": "demo", "account": "체험 시뮬레이션 메일함", "mails": self._demo_mails}

        token, active_email = self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        listing = self.http_json(f"{GMAIL_BASE}/threads?maxResults={int(max_results)}", headers=headers)
        from concurrent.futures import ThreadPoolExecutor

        def fetch(item: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            # 한 스레드가 실패해도 나머지 메일은 보여 준다
            try:
                return item["id"], self.http_json(f"{GMAIL_BASE}/threads/{item['id']}?format=full", headers=headers)
            except GoogleError:
                return item["id"], {}

        # 스레드 12개를 4개씩 동시에 읽는다 (차례로 읽으면 7초 가까이 걸림). 순서는 목록 순서 그대로.
        with ThreadPoolExecutor(max_workers=4) as pool:
            threads = list(pool.map(fetch, listing.get("threads") or []))
        mails = []
        for tid, thread in threads:
            messages = thread.get("messages") or []
            if not messages:
                continue
            # 내가 마지막으로 답한 스레드에서도 답장 대상은 상대방이어야 한다.
            latest = next((m for m in reversed(messages) if not _is_from(m, active_email)), messages[-1])
            hdrs = _headers_of(latest)
            sender = _decode_mime_header(hdrs.get("from", ""))
            subject = _decode_mime_header(hdrs.get("subject", "(제목 없음)"))
            date_hdr = hdrs.get("date", "")
            received = ""
            try:
                parsed_dt = email.utils.parsedate_to_datetime(date_hdr)
                if parsed_dt:
                    if parsed_dt.tzinfo is None:
                        parsed_dt = parsed_dt.replace(tzinfo=KST)
                    received = parsed_dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                received = date_hdr[:20]
            unread = "UNREAD" in (latest.get("labelIds") or [])
            snippet = latest.get("snippet") or ""
            body = _extract_gmail_body(latest.get("payload")) or snippet
            raw_target = hdrs.get("reply-to") or hdrs.get("from", "")
            if _is_from(latest, active_email):
                raw_target = hdrs.get("to", "")
            reply_to = email.utils.parseaddr(raw_target)[1]
            mails.append(
                {
                    "id": f"gmail-{tid}",
                    "threadId": tid,
                    "source": "gmail",
                    "account": active_email,
                    "sender": sender or "(발신자 없음)",
                    "replyTo": reply_to,
                    "senderRole": "client" if "partner" in reply_to or "client" in reply_to else "boss",
                    "subject": subject,
                    "receivedAt": received,
                    "tags": _infer_mail_tags(subject, snippet, unread),
                    "summary": snippet[:180] or body[:180],
                    "body": body[:3000],
                    "read": not unread,
                    "labels": latest.get("labelIds") or [],
                    "bulk": bool(hdrs.get("list-unsubscribe") or hdrs.get("list-id"))
                    or hdrs.get("precedence", "").lower() in ("bulk", "list", "junk"),
                    "automated": is_automated_mail(sender, subject, reply_to),
                    "sentReplies": [],
                }
            )
        return {"source": "gmail", "account": active_email, "mails": mails}

    def search_mails(self, query: str, max_results: int = 5) -> list[dict[str, Any]]:
        """같은 사람·주제의 이전 메일을 찾는다 (제목·보낸 사람·요약만, 본문 전체는 읽지 않음)."""
        q = (query or "").strip()
        if not q:
            return []
        if not self.status()["connected"]:
            needle = q.replace("from:", "").lower()
            return [
                {"threadId": m["threadId"], "subject": m["subject"], "sender": m["sender"], "snippet": m["summary"]}
                for m in self._demo_mails if needle in (m["sender"] + m["subject"] + m["summary"]).lower()
            ][:max_results]
        token, _ = self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        params = urllib.parse.urlencode({"q": q, "maxResults": int(max_results)})
        found = []
        from concurrent.futures import ThreadPoolExecutor

        items = (self.http_json(f"{GMAIL_BASE}/threads?{params}", headers=headers).get("threads") or [])[:max_results]

        def meta(item):
            try:
                return item, self.http_json(
                    f"{GMAIL_BASE}/threads/{item['id']}?format=metadata&metadataHeaders=Subject&metadataHeaders=From", headers=headers)
            except GoogleError:
                return item, {}

        with ThreadPoolExecutor(max_workers=4) as pool:
            fetched = list(pool.map(meta, items))
        for item, thread in fetched:
            msgs = thread.get("messages") or []
            if not msgs:
                continue
            hdrs = _headers_of(msgs[-1])
            found.append(
                {"threadId": item["id"], "subject": _decode_mime_header(hdrs.get("subject", "")),
                 "sender": _decode_mime_header(hdrs.get("from", "")), "snippet": msgs[-1].get("snippet", "")}
            )
        return found

    def mail_headers(self, sent: int = 150, received: int = 100) -> list[dict[str, str]]:
        """주소록 분석용: 최근 메일의 보낸 사람·받는 사람·참조 헤더만 읽는다 (본문은 읽지 않음)."""
        from concurrent.futures import ThreadPoolExecutor

        token, _ = self._access_token()
        headers = {"Authorization": f"Bearer {token}"}

        def ids(q: str, n: int) -> list[str]:
            out, page = [], ""
            while len(out) < n:
                params = {"q": q, "maxResults": min(100, n - len(out))}
                if page:
                    params["pageToken"] = page
                res = self.http_json(f"{GMAIL_BASE}/messages?" + urllib.parse.urlencode(params), headers=headers)
                out += [m["id"] for m in res.get("messages") or []]
                page = res.get("nextPageToken") or ""
                if not page:
                    break
            return out[:n]

        jobs = [(i, "sent") for i in ids("in:sent newer_than:1y", sent)]
        jobs += [(i, "received") for i in ids("in:inbox newer_than:1y -category:promotions -category:social", received)]

        def head(job: tuple[str, str]) -> dict[str, str] | None:
            mid, direction = job
            try:
                msg = self.http_json(
                    f"{GMAIL_BASE}/messages/{mid}?format=metadata&metadataHeaders=From&metadataHeaders=To&metadataHeaders=Cc",
                    headers=headers)
            except GoogleError:
                return None
            h = _headers_of(msg)
            return {"dir": direction, "from": _decode_mime_header(h.get("from", "")),
                    "to": _decode_mime_header(h.get("to", "")), "cc": _decode_mime_header(h.get("cc", ""))}

        with ThreadPoolExecutor(max_workers=4) as pool:  # Gmail 사용량 한도를 넘지 않도록 4개씩
            return [r for r in pool.map(head, jobs) if r]

    def mark_mail_read(self, thread_id: str) -> dict[str, Any]:
        if thread_id.startswith("demo-"):
            for m in self._demo_mails:
                if m["threadId"] == thread_id or m["id"] == thread_id:
                    m["read"] = True
            return {"ok": True, "source": "demo"}
        token, _ = self._access_token()
        self.http_json(
            f"{GMAIL_BASE}/threads/{urllib.parse.quote(thread_id)}/modify",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            data={"removeLabelIds": ["UNREAD"]},
        )
        return {"ok": True, "source": "gmail"}

    def send_mail(
        self, to_addr: str, subject: str, body: str, thread_id: str = "", cc: str = "", bcc: str = "",
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        to_clean = re.sub(r"[\r\n]+", " ", to_addr).strip()
        cc_clean = re.sub(r"[\r\n]+", " ", cc).strip()
        bcc_clean = re.sub(r"[\r\n]+", " ", bcc).strip()
        subj_clean = subject.strip() or "(제목 없음)"
        body_clean = body.strip()
        if not to_clean and not bcc_clean:
            raise GoogleError(400, "받는 사람 이메일 주소를 입력해 주세요.")
        if not body_clean:
            raise GoogleError(400, "메일 본문을 입력해 주세요.")
        files = _decode_attachments(attachments or [])

        if not self.status()["connected"] or thread_id.startswith("demo-"):
            now = datetime.datetime.now(KST).strftime("%H:%M")
            for m in self._demo_mails:
                if m["threadId"] == thread_id:
                    m["read"] = True
                    m.setdefault("sentReplies", []).append({"at": now, "to": to_clean, "body": body_clean})
            names = f" (첨부 {len(files)}개)" if files else ""
            return {
                "sent": True,
                "mode": "demo",
                "message": f"{to_clean}{names} 앞으로 체험 시뮬레이션 발송을 완료했습니다. (실제 Gmail 발송은 '연동 설정'에서 Google 계정을 연결하세요)",
            }

        token, active_email = self._access_token()
        if files:
            msg = email.mime.multipart.MIMEMultipart()
            msg.attach(email.mime.text.MIMEText(body_clean, _subtype="plain", _charset="utf-8"))
            for f in files:
                part = email.mime.application.MIMEApplication(f["data"], Name=f["name"])
                part.replace_header("Content-Type", f'{f["mime"]}; name="{email.header.Header(f["name"], "utf-8").encode()}"')
                part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", f["name"]))
                msg.attach(part)
        else:
            msg = email.mime.text.MIMEText(body_clean, _subtype="plain", _charset="utf-8")
        msg["To"] = to_clean or "undisclosed-recipients:;"
        if cc_clean:
            msg["Cc"] = cc_clean
        if bcc_clean:
            msg["Bcc"] = bcc_clean
        msg["Subject"] = re.sub(r"[\r\n]+", " ", subj_clean)
        if thread_id:
            # 상대방 메일함에서도 같은 대화로 묶이도록 원본 Message-ID를 참조한다.
            thread = self.http_json(
                f"{GMAIL_BASE}/threads/{urllib.parse.quote(thread_id)}?format=metadata&metadataHeaders=Message-ID",
                headers={"Authorization": f"Bearer {token}"},
            )
            ids = [_headers_of(m).get("message-id", "").strip() for m in thread.get("messages") or []]
            ids = [i for i in ids if i]
            if ids:
                msg["In-Reply-To"] = ids[-1]
                msg["References"] = " ".join(ids)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        payload: dict[str, Any] = {"raw": raw}
        if thread_id:
            payload["threadId"] = thread_id
        self.http_json(
            f"{GMAIL_BASE}/messages/send",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            data=payload,
        )
        return {
            "sent": True,
            "mode": "gmail",
            "account": active_email,
            "message": f"{to_clean or '숨은참조 수신자'} 앞으로 Gmail을 발송했습니다." + (f" (첨부 {len(files)}개)" if files else ""),
        }

    # ---- Google 캘린더 (기본 캘린더) ----

    def _calendar_headers(self, account: str) -> dict[str, str]:
        token, active = self._access_token()
        if account and active != account:
            raise GoogleError(409, "Google 계정이 바뀌었어요. 계정을 확인한 뒤 다시 시도해 주세요.")
        return {"Authorization": f"Bearer {token}"}

    def list_calendar_events(self, start: datetime.date, end: datetime.date, *, account: str = "") -> list[dict[str, Any]]:
        """지정한 범위의 기본 캘린더 일정을 개별 일정과 반복 회차로 반환한다."""
        params = {
            "timeMin": datetime.datetime.combine(start, datetime.time.min, KST).isoformat(),
            "timeMax": datetime.datetime.combine(end, datetime.time.min, KST).isoformat(),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 250,
        }
        headers = self._calendar_headers(account)
        events = []
        while True:
            res = self.http_json(f"{CALENDAR_BASE}?{urllib.parse.urlencode(params)}", headers=headers)
            for item in res.get("items") or []:
                event = self._calendar_event_from_google(item, account)
                if event:
                    events.append(event)
            if not res.get("nextPageToken"):
                return events
            params["pageToken"] = res["nextPageToken"]

    @staticmethod
    def _calendar_event_from_google(item: dict[str, Any], account: str) -> dict[str, Any] | None:
        event_id = item.get("id")
        if not event_id or item.get("status") == "cancelled":
            return None
        start_info, end_info = item.get("start") or {}, item.get("end") or {}
        if start_info.get("dateTime"):
            start_dt = datetime.datetime.fromisoformat(start_info["dateTime"]).astimezone(KST)
            end_dt = datetime.datetime.fromisoformat(end_info.get("dateTime") or start_info["dateTime"]).astimezone(KST)
            day, end_day = start_dt.date(), end_dt.date()
            start_time, end_time = start_dt.strftime("%H:%M"), end_dt.strftime("%H:%M")
        elif start_info.get("date"):
            day = datetime.date.fromisoformat(start_info["date"])
            exclusive_end = datetime.date.fromisoformat(end_info.get("date") or start_info["date"])
            end_day = max(day, exclusive_end - datetime.timedelta(days=1))
            start_time, end_time = "", ""
        else:
            return None

        editable = (
            (item.get("organizer") or {}).get("self") is True
            and item.get("eventType", "default") == "default"
            and not item.get("locked")
            and not item.get("recurrence")
        )
        return {
            "id": f"g-{event_id}", "googleId": event_id, "googleAccount": account,
            "googleEtag": item.get("etag", ""), "title": item.get("summary") or "(제목 없음)",
            "date": day.isoformat(), "endDate": end_day.isoformat(), "start": start_time, "end": end_time,
            "place": item.get("location") or "", "note": "", "kind": "meeting",
            "source": "google", "readOnly": not editable, "done": False,
            "recurring": bool(item.get("recurringEventId")), "link": item.get("htmlLink", ""),
        }

    def get_editable_calendar_event(self, event_id: str, *, account: str, etag: str = "") -> dict[str, Any]:
        url = f"{CALENDAR_BASE}/{urllib.parse.quote(event_id, safe='')}"
        item = self.http_json(url, headers=self._calendar_headers(account))
        event = self._calendar_event_from_google(item, account)
        if not event:
            raise GoogleError(404, "Google 캘린더에서 이 일정을 찾을 수 없어요.")
        if event["readOnly"]:
            raise PermissionError("이 일정은 Google 캘린더에서 관리해 주세요.")
        if etag and event["googleEtag"] != etag:
            raise GoogleError(409, "Google에서 일정이 변경됐어요. 캘린더를 새로 열고 다시 시도해 주세요.")
        return event

    @staticmethod
    def _calendar_event_times(ev: dict[str, Any]) -> dict[str, Any]:
        end_date = ev.get("endDate") or ev["date"]
        if ev.get("start"):
            start = datetime.datetime.fromisoformat(f"{ev['date']}T{ev['start']}").replace(tzinfo=KST)
            end = (datetime.datetime.fromisoformat(f"{end_date}T{ev['end']}").replace(tzinfo=KST)
                   if ev.get("end") else start + datetime.timedelta(hours=1))
            if end <= start:
                raise ValueError("종료 시간은 시작 시간보다 늦어야 해요.")
            return {
                "start": {"dateTime": start.isoformat(), "timeZone": "Asia/Seoul"},
                "end": {"dateTime": end.isoformat(), "timeZone": "Asia/Seoul"},
            }
        day = datetime.date.fromisoformat(ev["date"])
        last_day = datetime.date.fromisoformat(end_date)
        if last_day < day:
            raise ValueError("종료 날짜는 시작 날짜보다 빠를 수 없어요.")
        return {"start": {"date": day.isoformat()}, "end": {"date": (last_day + datetime.timedelta(days=1)).isoformat()}}

    def create_calendar_event(self, ev: dict[str, Any], *, account: str = "") -> str:
        """앱 일정을 Google 기본 캘린더에 추가하고 Google 일정 ID를 돌려준다."""
        body = {"summary": ev["title"], "description": "카에루에서 추가한 일정", **self._calendar_event_times(ev)}
        if ev.get("place"):
            body["location"] = ev["place"]
        res = self.http_json(CALENDAR_BASE, method="POST", headers=self._calendar_headers(account), data=body)
        return str(res.get("id") or "")

    def update_calendar_event(
        self, event_id: str, ev: dict[str, Any], changed: set[str], *, account: str = "", etag: str = "",
    ) -> dict[str, Any] | None:
        body: dict[str, Any] = {}
        if "title" in changed:
            body["summary"] = ev["title"]
        if "place" in changed:
            body["location"] = ev["place"]
        if changed.intersection(("date", "endDate", "start", "end")):
            times = self._calendar_event_times(ev)
            # PATCH는 중첩 필드를 유지하므로 종일과 시간 지정 간 전환 때 이전 형식을 지운다.
            for value in times.values():
                if "date" in value:
                    value.update(dateTime=None, timeZone=None)
                else:
                    value["date"] = None
            body.update(times)
        url = f"{CALENDAR_BASE}/{urllib.parse.quote(event_id, safe='')}?sendUpdates=none"
        item = self._calendar_write(url, method="PATCH", account=account, etag=etag, data=body)
        return self._calendar_event_from_google(item, account)

    def delete_calendar_event(self, event_id: str, *, account: str = "", etag: str = "") -> None:
        url = f"{CALENDAR_BASE}/{urllib.parse.quote(event_id, safe='')}?sendUpdates=none"
        try:
            self._calendar_write(url, method="DELETE", account=account, etag=etag)
        except GoogleError as err:
            if err.status != 410:
                raise

    def _calendar_write(
        self, url: str, *, method: str, account: str, etag: str, data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = self._calendar_headers(account)
        if etag:
            headers["If-Match"] = etag
        try:
            return self.http_json(url, method=method, headers=headers, data=data)
        except GoogleError as err:
            if err.status == 412:
                raise GoogleError(409, "Google에서 일정이 변경됐어요. 캘린더를 새로 열고 다시 시도해 주세요.") from err
            raise

    # ---- Google 드라이브 조회 · 검색 · 문서 텍스트 읽기 ----

    def list_drive_files(self, query: str = "", kind: str = "all", max_results: int = 25) -> dict[str, Any]:
        if not self.status()["connected"]:
            q = query.strip().lower()
            mime_map = {
                "document": "application/vnd.google-apps.document",
                "spreadsheet": "application/vnd.google-apps.spreadsheet",
                "pdf": "application/pdf",
                "folder": "application/vnd.google-apps.folder",
            }
            files = []
            for f in self._demo_drive:
                if kind in mime_map and f["mimeType"] != mime_map[kind]:
                    continue
                if q and q not in f["name"].lower() and q not in f["content"].lower():
                    continue
                files.append({k: v for k, v in f.items() if k != "content"})
            return {"source": "demo", "account": "체험 시뮬레이션 드라이브", "files": files}

        token, active_email = self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        q_parts = ["trashed = false"]
        clean_q = str(query or "").replace("'", "\\'").strip()
        if clean_q:
            q_parts.append(f"(name contains '{clean_q}' or fullText contains '{clean_q}')")
        mime_map = {
            "document": "mimeType = 'application/vnd.google-apps.document'",
            "folder": "mimeType = 'application/vnd.google-apps.folder'",
            "spreadsheet": "mimeType = 'application/vnd.google-apps.spreadsheet'",
            "pdf": "mimeType = 'application/pdf'",
        }
        if kind in mime_map:
            q_parts.append(mime_map[kind])
        params = urllib.parse.urlencode(
            {
                "q": " and ".join(q_parts),
                "pageSize": min(50, max(1, int(max_results))),
                "orderBy": "modifiedTime desc",
                "fields": "files(id,name,mimeType,modifiedTime,webViewLink,owners(displayName,emailAddress))",
            }
        )
        res = self.http_json(f"{DRIVE_BASE}/files?{params}", headers=headers)
        files = []
        for f in res.get("files") or []:
            mod = _parse_iso_to_kst(f.get("modifiedTime"))
            owners = f.get("owners") or []
            owner = owners[0].get("displayName") or owners[0].get("emailAddress") if owners else ""
            files.append(
                {
                    "id": f["id"],
                    "name": f.get("name", "(이름 없음)"),
                    "mimeType": f.get("mimeType", ""),
                    "modifiedAt": mod.strftime("%Y-%m-%d %H:%M") if mod else "",
                    "webViewLink": f.get("webViewLink", ""),
                    "owner": owner,
                    "source": "drive",
                }
            )
        return {"source": "drive", "account": active_email, "files": files}

    def read_drive_doc(self, file_id: str) -> dict[str, Any]:
        if file_id.startswith("demo-"):
            for f in self._demo_drive:
                if f["id"] == file_id:
                    return {
                        "source": "demo",
                        "meta": {k: v for k, v in f.items() if k != "content"},
                        "text": f["content"],
                    }
            raise GoogleError(404, "문서를 찾지 못했습니다.")

        token, _ = self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        meta = self.http_json(
            f"{DRIVE_BASE}/files/{urllib.parse.quote(file_id)}?fields=id,name,mimeType,webViewLink",
            headers=headers,
        )
        mime = meta.get("mimeType", "")
        if mime == "application/vnd.google-apps.document":
            url = f"{DRIVE_BASE}/files/{urllib.parse.quote(file_id)}/export?mimeType=text/plain"
        elif mime == "application/vnd.google-apps.spreadsheet":
            url = f"{DRIVE_BASE}/files/{urllib.parse.quote(file_id)}/export?mimeType=text/csv"
        elif mime.startswith("text/") or mime == "application/json":
            url = f"{DRIVE_BASE}/files/{urllib.parse.quote(file_id)}?alt=media"
        else:
            return {
                "source": "drive",
                "meta": meta,
                "text": "이 파일 형식은 텍스트 미리보기를 지원하지 않습니다. '드라이브에서 열기'로 확인해 주세요.",
            }
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                text = resp.read().decode("utf-8", errors="replace")[:8000]
        except urllib.error.HTTPError as err:
            raise GoogleError(err.code, f"드라이브 문서를 읽지 못했습니다({err.code}).") from err
        return {"source": "drive", "meta": meta, "text": text}
