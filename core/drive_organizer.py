"""드라이브 정리: 계획을 먼저 보여 주고, 확인 후에만 폴더 생성·이동(·이름 변경)을 하며 되돌릴 수 있게 기록한다.

안전 원칙: 삭제는 하지 않는다 / 내 드라이브 최상위의 '내' 파일만 대상 / 계획은 서버가 만든 것만 적용(파일 ID를 클라이언트에서 받지 않음).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import secrets
import threading
import urllib.parse
from typing import Any, Callable

from .ai_provider import ProviderUnavailableError
from .google_service import DRIVE_BASE, GoogleError

FOLDER = "application/vnd.google-apps.folder"
WRAPPER = "오피스랭 정리"
MAX_FILES = 100

SYSTEM_PROMPT = """당신은 구글 드라이브 정리 도우미입니다. 번호가 붙은 파일 목록을 보고 폴더로 묶는 계획을 JSON 객체 하나만 출력하세요.
{"folders":[{"name":"폴더 이름(15자 이내)","files":[파일 번호,...]}],
 "renames":[{"idx":파일 번호,"to":"새 이름"}],
 "summary":"한 문장 설명"}
규칙: 폴더는 3~8개. 한 파일은 한 폴더에만. 성격이 모호한 파일은 '기타'에 넣거나 빼세요. 이름 변경은 사용자가 이름 정리를 요청했을 때만 제안하고, 확장자와 의미를 바꾸지 마세요. 없는 번호를 쓰지 마세요. 삭제는 절대 제안하지 마세요."""

_RULES = (
    ("회의·보고", r"회의|미팅|보고|리포트|report|meeting"),
    ("기획·설계", r"기획|설계|prd|아이디어|계획|plan|design|spec|제안"),
    ("계약·재무", r"계약|견적|청구|세금|인보이스|영수증|invoice|receipt|정산|예산"),
    ("발표 자료", r"발표|ppt|slide|슬라이드|deck"),
    ("이력·학업", r"이력서|자소서|자기소개|과제|수업|강의|학점|논문"),
)
_BY_MIME = (
    ("문서", ("document", "word", "text/plain", "markdown")),
    ("스프레드시트", ("spreadsheet", "excel", "csv")),
    ("발표 자료", ("presentation", "powerpoint")),
    ("PDF", ("pdf",)),
    ("이미지", ("image/",)),
    ("영상·음악", ("video/", "audio/")),
    ("압축·코드", ("zip", "json", "javascript", "x-python")),
)


def _bucket(f: dict[str, Any]) -> str:
    name = f["name"].lower()
    for label, pat in _RULES:
        if re.search(pat, name, re.I):
            return label
    mime = f.get("mimeType", "")
    for label, keys in _BY_MIME:
        if any(k in mime for k in keys):
            return label
    return "기타"


def _clean_name(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\r\n]+", " ", str(name)).strip()[:60]


class DriveOrganizer:
    def __init__(self, google: Any, provider_fn: Callable[[], Any], homes_dir: pathlib.Path | str) -> None:
        self.google = google
        self.provider_fn = provider_fn
        self.undo_path = pathlib.Path(homes_dir) / "drive_undo.json"
        self.plans: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    # ---------- 공통 ----------
    def _auth(self) -> dict[str, str]:
        st = self.google.status()
        if not st["connected"]:
            raise GoogleError(401, "먼저 Google 계정에 로그인해 주세요. (체험 데이터는 정리할 수 없어요)")
        if not st.get("driveWrite"):
            raise GoogleError(403, "REAUTH:드라이브를 정리하려면 쓰기 권한이 필요해요. 한 번만 다시 로그인해 주세요.")
        token, _ = self.google._access_token()
        return {"Authorization": f"Bearer {token}"}

    def _http(self, url: str, headers: dict[str, str], method: str = "GET", data: dict | None = None) -> dict:
        return self.google.http_json(url, method=method, headers=headers, data=data)

    # ---------- 1) 계획 ----------
    def plan(self, request: str = "") -> dict[str, Any]:
        headers = self._auth()
        params = urllib.parse.urlencode({
            "q": "'root' in parents and trashed = false and 'me' in owners",
            "pageSize": MAX_FILES,
            "orderBy": "modifiedTime desc",
            "fields": "files(id,name,mimeType,parents,capabilities(canEdit,canRename))",
        })
        listing = self._http(f"{DRIVE_BASE}/files?{params}", headers).get("files") or []
        folders = {f["name"]: f["id"] for f in listing if f.get("mimeType") == FOLDER}
        files = [f for f in listing if f.get("mimeType") != FOLDER and (f.get("capabilities") or {}).get("canEdit", True)]
        if not files:
            raise GoogleError(404, "내 드라이브 맨 위에 정리할 파일이 없어요. 이미 정리돼 있는 것 같아요.")

        want_rename = bool(re.search(r"이름|제목|파일명", request or ""))
        groups, renames, summary, used_ai = self._ai_groups(files, request, want_rename)
        if groups is None:
            groups = {}
            for f in files:
                groups.setdefault(_bucket(f), []).append(f)
            renames, summary = [], ""
        # 1개짜리 폴더는 '기타'로 합친다
        small = [k for k, v in groups.items() if len(v) == 1 and k != "기타"]
        for k in small:
            groups.setdefault("기타", []).extend(groups.pop(k))

        moves = [{"fileId": f["id"], "name": f["name"], "parents": list(f.get("parents") or ["root"]), "folder": folder}
                 for folder, fs in groups.items() for f in fs]
        plan = {
            "id": secrets.token_urlsafe(10),
            "createdAt": dt.datetime.now().isoformat(timespec="seconds"),
            "wrapper": WRAPPER,
            "existingFolders": folders,
            "moves": moves,
            "renames": renames,
            "summary": summary or f"파일 {len(moves)}개를 {len(groups)}개 폴더로 나눠요.",
            "usedAI": used_ai,
            "applied": False,
        }
        with self.lock:
            self.plans = {plan["id"]: plan}  # 최신 계획 하나만 유지
        return self.public(plan)

    def _ai_groups(self, files, request, want_rename):
        provider = self.provider_fn()
        if provider is None:
            return None, [], "", False
        listing = "\n".join(f"{i}: {f['name']} ({f.get('mimeType', '').split('/')[-1][:30]})" for i, f in enumerate(files))
        try:
            raw, _ = provider.generate_json(SYSTEM_PROMPT, f"[요청]\n{request or '드라이브 정리해줘'}\n이름 변경 허용: {want_rename}\n[파일 목록]\n{listing}")
        except ProviderUnavailableError:
            return None, [], "", False
        if not isinstance(raw, dict) or not isinstance(raw.get("folders"), list):
            return None, [], "", False
        groups: dict[str, list] = {}
        seen: set[int] = set()
        for g in raw["folders"][:10]:
            name = _clean_name((g or {}).get("name", ""))
            if not name or name == WRAPPER:
                continue
            for idx in (g.get("files") or []):
                if isinstance(idx, int) and 0 <= idx < len(files) and idx not in seen:
                    seen.add(idx)
                    groups.setdefault(name, []).append(files[idx])
        if not groups:
            return None, [], "", False
        renames = []
        if want_rename:
            for r in (raw.get("renames") or [])[:30]:
                idx, to = (r or {}).get("idx"), _clean_name((r or {}).get("to", ""))
                if isinstance(idx, int) and 0 <= idx < len(files) and to and to != files[idx]["name"]:
                    renames.append({"fileId": files[idx]["id"], "from": files[idx]["name"], "to": to})
        return groups, renames, str(raw.get("summary") or "")[:200], True

    @staticmethod
    def public(plan: dict[str, Any]) -> dict[str, Any]:
        grouped: dict[str, list[str]] = {}
        for m in plan["moves"]:
            grouped.setdefault(m["folder"], []).append(m["name"])
        return {
            "id": plan["id"], "summary": plan["summary"], "wrapper": plan["wrapper"], "usedAI": plan["usedAI"],
            "applied": plan["applied"], "moveCount": len(plan["moves"]),
            "groups": [{"folder": k, "files": v[:6], "count": len(v)} for k, v in grouped.items()],
            "renames": [{"from": r["from"], "to": r["to"]} for r in plan["renames"][:10]],
        }

    # ---------- 2) 적용 ----------
    def _ensure_folder(self, name: str, parent: str, headers: dict[str, str], cache: dict[str, str], created: list[str]) -> str:
        key = f"{parent}/{name}"
        if key in cache:
            return cache[key]
        q = f"name = '{name.replace(chr(39), chr(92) + chr(39))}' and mimeType = '{FOLDER}' and '{parent}' in parents and trashed = false and 'me' in owners"
        found = self._http(f"{DRIVE_BASE}/files?" + urllib.parse.urlencode({"q": q, "fields": "files(id)", "pageSize": 1}), headers).get("files")
        if found:
            cache[key] = found[0]["id"]
        else:
            made = self._http(f"{DRIVE_BASE}/files?fields=id", headers, "POST", {"name": name, "mimeType": FOLDER, "parents": [parent]})
            cache[key] = made["id"]
            created.append(made["id"])
        return cache[key]

    def apply(self, plan_id: str) -> dict[str, Any]:
        with self.lock:
            plan = self.plans.get(plan_id)
        if not plan:
            raise GoogleError(404, "정리 계획을 찾을 수 없어요. 다시 '드라이브 정리해줘'라고 말해 주세요.")
        if plan["applied"]:
            raise GoogleError(409, "이미 적용한 계획이에요.")
        headers = self._auth()
        cache: dict[str, str] = {}
        created: list[str] = []
        wrapper_id = self._ensure_folder(plan["wrapper"], "root", headers, cache, created)
        done, failed, undo = 0, [], []
        for m in plan["moves"]:
            try:
                dest = self._ensure_folder(_clean_name(m["folder"]) or "기타", wrapper_id, headers, cache, created)
                remove = ",".join(m["parents"])
                url = f"{DRIVE_BASE}/files/{urllib.parse.quote(m['fileId'])}?" + urllib.parse.urlencode(
                    {"addParents": dest, "removeParents": remove, "fields": "id"})
                self._http(url, headers, "PATCH", {})
                undo.append({"fileId": m["fileId"], "name": m["name"], "newParent": dest, "oldParents": m["parents"]})
                done += 1
            except GoogleError as err:
                failed.append(f"{m['name']}: {err}")
        renamed = 0
        for r in plan["renames"]:
            try:
                self._http(f"{DRIVE_BASE}/files/{urllib.parse.quote(r['fileId'])}?fields=id", headers, "PATCH", {"name": r["to"]})
                undo.append({"fileId": r["fileId"], "oldName": r["from"]})
                renamed += 1
            except GoogleError as err:
                failed.append(f"{r['from']}: {err}")
        plan["applied"] = True
        self._save_undo({"at": dt.datetime.now().isoformat(timespec="seconds"), "ops": undo, "createdFolders": created})
        return {"moved": done, "renamed": renamed, "failed": failed[:5], "folders": len(cache) - 1 if cache else 0,
                "wrapper": plan["wrapper"]}

    # ---------- 3) 되돌리기 ----------
    def _save_undo(self, data: dict[str, Any]) -> None:
        self.undo_path.parent.mkdir(parents=True, exist_ok=True)
        self.undo_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(self.undo_path, 0o600)
        except OSError:
            pass

    def can_undo(self) -> bool:
        try:
            return bool(json.loads(self.undo_path.read_text(encoding="utf-8")).get("ops"))
        except (OSError, json.JSONDecodeError):
            return False

    def undo(self) -> dict[str, Any]:
        try:
            log = json.loads(self.undo_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise GoogleError(404, "되돌릴 기록이 없어요.") from exc
        headers = self._auth()
        restored, failed = 0, []
        for op in reversed(log.get("ops") or []):
            try:
                fid = urllib.parse.quote(op["fileId"])
                if "newParent" in op:
                    url = f"{DRIVE_BASE}/files/{fid}?" + urllib.parse.urlencode(
                        {"addParents": ",".join(op["oldParents"]), "removeParents": op["newParent"], "fields": "id"})
                    self._http(url, headers, "PATCH", {})
                else:
                    self._http(f"{DRIVE_BASE}/files/{fid}?fields=id", headers, "PATCH", {"name": op["oldName"]})
                restored += 1
            except GoogleError as err:
                failed.append(str(err))
        self._save_undo({"at": log.get("at"), "ops": [], "createdFolders": log.get("createdFolders", [])})
        return {"restored": restored, "failed": failed[:5], "note": "만들어진 폴더는 비어 있는 채로 남아 있어요. 필요 없으면 직접 지워 주세요."}
