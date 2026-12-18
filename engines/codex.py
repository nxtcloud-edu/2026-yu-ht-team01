"""Codex 엔진(codex-acp). 안전 모드와 샌드박스 설정을 유지한다."""

import json
import os
import re

from engines.base import AcpEngine

MANAGED = {
    "project_doc_max_bytes": "0",
    "web_search": '"disabled"',
    "features.apps": "false",
    "features.plugins": "false",
    "features.remote_plugin": "false",
    "features.memories": "false",
}
BEGIN, END = "# >>> officelang가 관리하는 설정. 실행할 때마다 다시 쓴다.", "# <<< officelang"


class CodexEngine(AcpEngine):
    name = "codex"
    command = ["npx", "-y", "@agentclientprotocol/codex-acp@2.2.2"]
    home_env = "CODEX_HOME"
    env = {"INITIAL_AGENT_MODE": "read-only"}
    safe_mode = "read-only"
    login = ["codex", "login", "--device-auth"]
    logout = ["codex", "logout"]
    status = ["codex", "login", "status"]
    login_mode = "device"

    @classmethod
    def sandbox_env(cls):
        env = super().sandbox_env()
        env.setdefault("npm_config_cache", os.path.join(os.path.expanduser("~"), ".npm"))
        env["HOME"] = str(cls.home())
        return env

    @classmethod
    def prepare_home(cls, home):
        path = home / "config.toml"
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(managed_config(old), encoding="utf-8")

    @classmethod
    def logged_in(cls, returncode, output):
        return returncode == 0 and "Not logged in" not in output

    def choose_option(self, options, allow):
        if not allow:
            decline = next((o["optionId"] for o in options if o.get("optionId") == "decline"), None)
            if decline:
                return decline
        return super().choose_option(options, allow)

    def command_text(self, value):
        text = super().command_text(value)
        if len(text) > 1 and text[0] == text[-1] == '"':
            try:
                text = json.loads(text, strict=False)
            except json.JSONDecodeError:
                pass
        return text


def managed_config(old):
    old = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "", old, flags=re.S)
    kept, in_table = [], False
    for line in old.splitlines():
        in_table = in_table or line.lstrip().startswith("[")
        key = line.split("=", 1)[0].strip()
        if not in_table and (key in MANAGED or line.startswith("# officelang:")):
            continue
        kept.append(line)
    block = [BEGIN] + [f"{key} = {value}" for key, value in MANAGED.items()] + [END]
    rest = "\n".join(kept).strip("\n")
    return "\n".join(block) + "\n" + (rest + "\n" if rest else "")
