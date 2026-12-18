"""Kiro 엔진(kiro-cli acp). 안전 모드와 샌드박스 설정을 유지한다."""

import json

from engines.base import AcpEngine

SPEC = {
    "name": "engine",
    "description": "OfficeLang의 Kiro 엔진 설정. 플랫폼이 실행할 때마다 다시 쓴다.",
    "tools": ["read", "write", "shell", "web_fetch"],
    "allowedTools": ["read"],
    "resources": [],
    "mcpServers": {},
    "includeMcpJson": False,
    "hooks": {},
}


class KiroEngine(AcpEngine):
    name = "kiro"
    command = ["kiro-cli", "acp", "--agent", "engine"]
    home_env = "KIRO_HOME"
    expect_mode = "engine"
    login = ["kiro-cli", "login"]
    status = ["kiro-cli", "whoami"]
    login_mode = "terminal"

    @classmethod
    def prepare_home(cls, home):
        folder = home / "agents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "engine.json").write_text(json.dumps(SPEC, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        settings = home / "settings" / "cli.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if data.get("chat.disableInheritingDefaultResources") is not True:
            data["chat.disableInheritingDefaultResources"] = True
            settings.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def on_extension(self, method, params):
        if method == "_kiro.dev/metadata":
            for usage in params.get("meteringUsage", []):
                if usage.get("unit") == "credit":
                    self.credits += usage.get("value", 0)
