"""Slack (Bot Token 양방향 · Incoming Webhook) 및 Discord Webhook 연동 모듈.

Python 표준 라이브러리(urllib.request)만 사용하며, 토큰/웹훅 설정은 .homes/slack_config.json(0600)에 저장한다.
토큰이 연결되지 않았을 때도 체험존에서 바로 흐름을 시연할 수 있도록 '체험 시뮬레이션' 워크스페이스를 제공한다.
"""

from __future__ import annotations

import datetime
import html
import http.server
import secrets
import json
import os
import pathlib
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

SLACK_API = "https://slack.com/api"
SLACK_AUTHORIZE = "https://slack.com/oauth/v2/authorize"
# Slack은 리디렉션 주소가 앱 설정과 정확히 같아야 하므로 포트를 고정한다 (SLACK_OAUTH_PORT로 변경 가능)
DEFAULT_OAUTH_PORT = 53682
BOT_SCOPES = "channels:read,channels:history,groups:read,groups:history,chat:write,chat:write.public,users:read"
KST = datetime.timezone(datetime.timedelta(hours=9))


class SlackError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _slack_api(method: str, token: str, params: dict[str, Any] | None = None, post_json: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{SLACK_API}/{method}"
    headers = {"Authorization": f"Bearer {token}"}
    body = None
    http_method = "GET"
    if post_json is not None:
        http_method = "POST"
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(post_json, ensure_ascii=False).encode("utf-8")
    elif params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, data=body, headers=headers, method=http_method)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise SlackError(502, f"Slack API 연결 실패: {exc}") from exc
    if not data.get("ok"):
        err = data.get("error", "unknown_error")
        raise SlackError(400, f"Slack 오류({err}): 토큰 권한(channels:read, channels:history, chat:write)을 확인해 주세요.")
    return data


def _plain_text(text: str) -> str:
    """Slack 마크업(<@U1>, <url|이름>, &lt;)을 사람이 읽는 글로 바꾼다."""
    text = re.sub(r"<(?:@|!subteam\^)[^>|]+(?:\|([^>]*))?>", lambda m: "@" + (m.group(1) or "멤버").lstrip("@"), text)
    text = re.sub(r"<!(here|channel|everyone)(?:\|[^>]*)?>", r"@\1", text)
    text = re.sub(r"<#[^>|]+\|?([^>]*)>", lambda m: "#" + (m.group(1) or "채널"), text)
    text = re.sub(r"<([^>|]+)\|([^>]*)>", r"\2 (\1)", text)
    text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)
    return html.unescape(text)


def _post_webhook(url: str, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "Kaeru/0.2"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            if resp.status >= 400:
                raise SlackError(resp.status, f"웹훅 전송 실패({resp.status})")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:200]
        raise SlackError(err.code, f"웹훅 전송 실패({err.code}): {detail}") from err
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SlackError(502, f"웹훅 서버 연결 실패: {exc}") from exc


def _demo_channels() -> list[dict[str, Any]]:
    return [
        {"id": "demo-boss-dm", "name": "팀장님-dm", "kind": "dm", "senderRole": "boss", "topic": "김팀장님과의 1:1 DM (체험 시뮬레이션)"},
        {"id": "demo-intern-team", "name": "인턴-업무방", "kind": "channel", "senderRole": "senior", "topic": "신입·인턴 프로젝트 데일리 채널"},
        {"id": "demo-client-coop", "name": "외부-거래처-공유", "kind": "channel", "senderRole": "client", "topic": "브랜드 시안·일정 조율 공유 채널"},
    ]


def _initial_demo_messages() -> dict[str, list[dict[str, Any]]]:
    return {
        "demo-boss-dm": [
            {
                "ts": "1734409200.000100",
                "user": "김팀장",
                "senderRole": "boss",
                "time": "10:15",
                "text": "아 네, 확인했습니다.",
            },
            {
                "ts": "1734414000.000200",
                "user": "김팀장",
                "senderRole": "boss",
                "time": "11:40",
                "text": "오전에 공유해 주신 주간 보고서 잘 봤어요. 방향은 좋은데 핵심 지표 부분만 조금 더 고민해 보면 어떨까요?",
            },
        ],
        "demo-intern-team": [
            {
                "ts": "1734419400.000100",
                "user": "이선임 (사수)",
                "senderRole": "senior",
                "time": "13:10",
                "text": "혹시 바쁘실 텐데 오늘 중으로 자료 한번만 봐주실 수 있을까요?^^ 급한 건 아니에요~",
            },
            {
                "ts": "1734421200.000200",
                "user": "박대리",
                "senderRole": "peer",
                "time": "13:45",
                "text": "어제 회의록 정리 감사해요! 혹시 오후 3시 전까지 공유 드라이브 폴더에 올려주실 수 있을까요?",
            },
        ],
        "demo-client-coop": [
            {
                "ts": "1734417600.000100",
                "user": "최매니저 (거래처)",
                "senderRole": "client",
                "time": "12:35",
                "text": "보내주신 시안 잘 받았습니다. 전반적으로 깔끔한데 저희 브랜드 방향성만 조금 더 녹여주시면 완벽할 것 같습니다.",
            }
        ],
    }


class SlackService:
    """Slack Bot Token / Incoming Webhook / Discord Webhook 연동을 관리한다."""

    def __init__(self, homes_dir: pathlib.Path | str) -> None:
        self.homes = pathlib.Path(homes_dir)
        self.config_path = self.homes / "slack_config.json"
        self.lock = threading.Lock()
        self._user_cache: dict[str, str] = {}
        self._demo_messages = _initial_demo_messages()
        self.pending_auth: dict[str, Any] | None = None
        self.oauth_port = int(os.environ.get("SLACK_OAUTH_PORT", DEFAULT_OAUTH_PORT))

    def _load(self) -> dict[str, Any]:
        if getattr(self, "demo", False):
            return {}  # 시연 모드: 저장된 토큰을 쓰지 않는다(체험 채널)
        if self.config_path.is_file():
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "botToken": os.environ.get("SLACK_BOT_TOKEN", "").strip(),
            "slackWebhook": os.environ.get("SLACK_WEBHOOK_URL", "").strip(),
            "discordWebhook": os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
            "teamName": "",
            "botUser": "",
        }

    def _save(self, data: dict[str, Any]) -> None:
        if getattr(self, "demo", False):
            raise SlackError(409, "시연 모드에서는 Slack 설정을 바꿀 수 없어요. 시연 모드를 끈 뒤 다시 해 주세요.")
        self.homes.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.config_path)
        try:
            os.chmod(self.config_path, 0o600)
        except OSError:
            pass

    def status(self) -> dict[str, Any]:
        with self.lock:
            cfg = self._load()
        bot = bool(cfg.get("botToken"))
        sw = bool(cfg.get("slackWebhook"))
        dw = bool(cfg.get("discordWebhook"))
        return {
            "botConnected": bot,
            "slackWebhookConfigured": sw,
            "discordWebhookConfigured": dw,
            "connected": bot or sw or dw,
            "mode": "live" if bot else ("webhook" if (sw or dw) else "demo"),
            "teamName": cfg.get("teamName") or ("연동됨" if bot else ""),
            "botUser": cfg.get("botUser") or "",
            "botTokenHint": (cfg["botToken"][:10] + "…") if bot else "",
            "slackWebhookHint": (cfg["slackWebhook"][:34] + "…") if sw else "",
            "discordWebhookHint": (cfg["discordWebhook"][:34] + "…") if dw else "",
            "oauthConfigured": self._read_client() is not None,
            "redirectUri": self._redirect_uri(),
            "auth": self._auth_info(),
        }

    def save_config(
        self,
        bot_token: str | None = None,
        slack_webhook: str | None = None,
        discord_webhook: str | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            cfg = self._load()

        if bot_token is not None:
            token = bot_token.strip()
            if token:
                if not token.startswith(("xoxb-", "xoxp-")):
                    raise SlackError(400, "Slack Bot Token은 'xoxb-'로 시작해야 합니다.")
                auth = _slack_api("auth.test", token)
                cfg["botToken"] = token
                cfg["teamName"] = str(auth.get("team") or "")
                cfg["botUser"] = str(auth.get("user") or "")
            else:
                cfg["botToken"] = ""
                cfg["teamName"] = ""
                cfg["botUser"] = ""

        if slack_webhook is not None:
            sw = slack_webhook.strip()
            if sw and not sw.startswith("https://hooks.slack.com/"):
                raise SlackError(400, "Slack Webhook 주소는 'https://hooks.slack.com/'으로 시작해야 합니다.")
            cfg["slackWebhook"] = sw

        if discord_webhook is not None:
            dw = discord_webhook.strip()
            if dw and not dw.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
                raise SlackError(400, "Discord Webhook 주소 형식이 올바르지 않습니다.")
            cfg["discordWebhook"] = dw

        with self.lock:
            self._save(cfg)
        return self.status()

    # ---- Slack 로그인 (OAuth v2) ----
    def _redirect_uri(self) -> str:
        return f"http://localhost:{self.oauth_port}/slack/callback"

    def _read_client(self) -> dict[str, str] | None:
        cid = os.environ.get("SLACK_CLIENT_ID", "").strip()
        secret = os.environ.get("SLACK_CLIENT_SECRET", "").strip()
        if cid and secret:
            return {"client_id": cid, "client_secret": secret}
        bundled = pathlib.Path(__file__).resolve().parent.parent / "slack_client.json"
        for path in (self.homes / "slack_oauth_client.json", bundled):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("client_id") and data.get("client_secret"):
                    return {"client_id": str(data["client_id"]), "client_secret": str(data["client_secret"])}
            except (OSError, json.JSONDecodeError, AttributeError):
                continue
        return None

    def _auth_info(self) -> dict[str, Any] | None:
        with self.lock:
            pa = self.pending_auth
            if not pa:
                return None
            return {"state": pa["status"], "url": pa["url"], "error": pa["error"], "team": pa["team"]}

    def start_auth(self) -> dict[str, Any]:
        client = self._read_client()
        if not client:
            raise SlackError(400, "이 앱에 Slack 로그인 설정이 없습니다. SLACK_CLIENT_ID/SLACK_CLIENT_SECRET을 먼저 등록해 주세요.")
        self.cancel_auth()
        state = secrets.token_urlsafe(24)
        redirect_uri = self._redirect_uri()
        service = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/slack/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                params = urllib.parse.parse_qs(parsed.query)
                if params.get("error"):
                    service._finish_auth(state, error="Slack 로그인이 취소되었습니다.")
                    self._html(400, "Slack 로그인이 취소되었습니다. 이 창을 닫아 주세요.")
                    return
                if (params.get("state") or [""])[0] != state:
                    service._finish_auth(state, error="보안 검증(state)에 실패했습니다.")
                    self._html(400, "보안 검증에 실패했습니다. 앱에서 다시 시도해 주세요.")
                    return
                try:
                    team = service._exchange_code((params.get("code") or [""])[0], redirect_uri, client)
                    service._finish_auth(state, team=team)
                    self._html(200, f"Slack 워크스페이스 '{team}'을(를) 연결했습니다. 이 창을 닫고 카에루로 돌아가 주세요.")
                except Exception as exc:  # noqa: BLE001
                    service._finish_auth(state, error=str(exc))
                    self._html(500, f"로그인 처리 중 오류가 발생했습니다: {exc}")

            def _html(self, code: int, message: str) -> None:
                page = (
                    "<!doctype html><html lang='ko'><meta charset='utf-8'>"
                    "<body style='font-family:-apple-system,sans-serif;background:#faf8f5;color:#1f2430;"
                    "display:grid;place-items:center;height:100vh;margin:0'>"
                    "<div style='background:#fff;border:1px solid #ebe5dc;border-radius:20px;padding:28px 32px;max-width:440px;text-align:center'>"
                    "<h2 style='margin:0 0 10px;color:#4f5bd5'>카에루</h2>"
                    f"<p style='margin:0;line-height:1.6'>{html.escape(message)}</p></div></body></html>"
                ).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        try:
            server = http.server.HTTPServer(("127.0.0.1", self.oauth_port), Handler)
        except OSError as exc:
            raise SlackError(500, f"로그인 대기 포트({self.oauth_port})를 열 수 없습니다: {exc}") from exc

        query = urllib.parse.urlencode(
            {"client_id": client["client_id"], "scope": BOT_SCOPES, "redirect_uri": redirect_uri, "state": state}
        )
        auth_url = f"{SLACK_AUTHORIZE}?{query}"
        with self.lock:
            self.pending_auth = {
                "state": state, "server": server, "url": auth_url,
                "status": "waiting", "error": "", "team": "",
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
        return {"url": auth_url, "status": self.status()}

    def _exchange_code(self, code: str, redirect_uri: str, client: dict[str, str]) -> str:
        if not code:
            raise SlackError(400, "Slack 인증 코드가 없습니다.")
        form = urllib.parse.urlencode(
            {"code": code, "client_id": client["client_id"], "client_secret": client["client_secret"], "redirect_uri": redirect_uri}
        ).encode()
        req = urllib.request.Request(f"{SLACK_API}/oauth.v2.access", data=form, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise SlackError(502, f"Slack 토큰 교환 실패: {exc}") from exc
        if not data.get("ok") or not data.get("access_token"):
            raise SlackError(400, f"Slack 로그인 실패({data.get('error', 'unknown_error')})")
        with self.lock:
            cfg = self._load()
            cfg["botToken"] = data["access_token"]
            cfg["teamName"] = str((data.get("team") or {}).get("name") or "")
            cfg["botUser"] = str(data.get("bot_user_id") or "")
            self._save(cfg)
        return cfg["teamName"] or "Slack"

    def _finish_auth(self, state: str, team: str = "", error: str = "") -> None:
        with self.lock:
            if not self.pending_auth or self.pending_auth["state"] != state:
                return
            self.pending_auth["status"] = "failed" if error else "done"
            self.pending_auth["error"] = error
            self.pending_auth["team"] = team

    def cancel_auth(self) -> dict[str, Any]:
        with self.lock:
            pa = self.pending_auth
            self.pending_auth = None
        if pa and pa.get("server"):
            try:
                pa["server"].server_close()
            except OSError:
                pass
        return {"ok": True}

    def disconnect(self) -> dict[str, Any]:
        with self.lock:
            self._save(
                {"botToken": "", "slackWebhook": "", "discordWebhook": "", "teamName": "", "botUser": ""}
            )
            self._user_cache.clear()
        return self.status()

    def list_channels(self) -> dict[str, Any]:
        with self.lock:
            cfg = self._load()
        token = cfg.get("botToken", "")
        if not token:
            return {"source": "demo", "channels": _demo_channels()}

        res = _slack_api(
            "conversations.list",
            token,
            params={"types": "public_channel,private_channel", "exclude_archived": "true", "limit": 40},
        )
        channels = []
        for ch in res.get("channels") or []:
            channels.append(
                {
                    "id": ch["id"],
                    "name": ch.get("name") or ch["id"],
                    "kind": "private" if ch.get("is_private") else "channel",
                    "senderRole": "senior",
                    "topic": ((ch.get("topic") or {}).get("value") or "")[:100],
                }
            )
        return {"source": "live", "channels": channels}

    def _resolve_user(self, token: str, user_id: str) -> str:
        if not user_id:
            return "워크스페이스 멤버"
        if user_id in self._user_cache:
            return self._user_cache[user_id]
        try:
            res = _slack_api("users.info", token, params={"user": user_id})
            user = res.get("user") or {}
            profile = user.get("profile") or {}
            name = profile.get("display_name") or user.get("real_name") or user.get("name") or user_id
        except SlackError:
            name = user_id
        self._user_cache[user_id] = name
        return name

    def fetch_messages(self, channel_id: str, limit: int = 15) -> dict[str, Any]:
        with self.lock:
            cfg = self._load()
        token = cfg.get("botToken", "")
        if not token or channel_id.startswith("demo-"):
            msgs = list(self._demo_messages.get(channel_id) or [])
            return {"source": "demo", "channelId": channel_id, "messages": msgs}

        res = _slack_api(
            "conversations.history",
            token,
            params={"channel": channel_id, "limit": min(30, max(1, int(limit)))},
        )
        messages = []
        for item in reversed(res.get("messages") or []):
            # 채널 참여·나감·이름 변경 같은 시스템 메시지는 사람이 보낸 연락이 아니므로 뺀다
            if item.get("subtype") not in (None, "thread_broadcast", "file_share"):
                continue
            text = _plain_text(str(item.get("text") or "")).strip()
            if not text:
                continue
            ts = str(item.get("ts") or "")
            time_str = ""
            try:
                dt = datetime.datetime.fromtimestamp(float(ts), tz=KST)
                time_str = dt.strftime("%m/%d %H:%M")
            except (ValueError, OSError):
                pass
            uid = str(item.get("user") or "")
            user_name = self._resolve_user(token, uid) if uid else str(item.get("username") or "봇")
            messages.append(
                {
                    "ts": ts,
                    "user": user_name,
                    "senderRole": "senior",
                    "time": time_str,
                    "text": text,
                }
            )
        return {"source": "live", "channelId": channel_id, "messages": messages}

    def send_message(
        self,
        text: str,
        target: str = "slack",
        channel_id: str = "",
        thread_ts: str = "",
    ) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            raise SlackError(400, "보낼 메시지가 비어 있습니다.")

        with self.lock:
            cfg = self._load()

        if target == "discord":
            dw = cfg.get("discordWebhook", "")
            if not dw:
                raise SlackError(400, "Discord Webhook 주소가 설정되지 않았습니다. '연동 설정'에서 입력해 주세요.")
            _post_webhook(dw, {"content": cleaned})
            return {"sent": True, "mode": "live", "target": "discord", "message": "Discord 채널로 전송했습니다."}

        token = cfg.get("botToken", "")
        if token and channel_id and not channel_id.startswith("demo-"):
            payload: dict[str, Any] = {"channel": channel_id, "text": cleaned}
            if thread_ts:
                payload["thread_ts"] = thread_ts
            res = _slack_api("chat.postMessage", token, post_json=payload)
            return {
                "sent": True,
                "mode": "live",
                "target": "slack-bot",
                "channelId": channel_id,
                "ts": res.get("ts", ""),
                "message": "Slack 채널로 전송했습니다.",
            }

        sw = cfg.get("slackWebhook", "")
        if sw:
            _post_webhook(sw, {"text": cleaned})
            return {"sent": True, "mode": "live", "target": "slack-webhook", "message": "Slack 웹훅으로 전송했습니다."}

        # 체험 시뮬레이션 채널에 기록해 시연 흐름 완결
        demo_ch = channel_id if channel_id in self._demo_messages else "demo-boss-dm"
        now = datetime.datetime.now(KST).strftime("%H:%M")
        entry = {
            "ts": str(datetime.datetime.now().timestamp()),
            "user": "나 (카에루 교정 발송)",
            "senderRole": "self",
            "time": now,
            "text": cleaned,
        }
        with self.lock:
            self._demo_messages.setdefault(demo_ch, []).append(entry)
        return {
            "sent": True,
            "mode": "demo",
            "target": "slack-demo",
            "channelId": demo_ch,
            "message": "체험 시뮬레이션 슬랙 채널에 전송했습니다. (실제 전송은 '연동 설정'에서 Slack 토큰·웹훅을 연결하세요)",
        }
