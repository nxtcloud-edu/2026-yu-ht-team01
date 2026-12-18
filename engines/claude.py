"""Claude 엔진(claude-agent-acp, Claude Code). 안전 모드와 샌드박스 설정을 유지한다."""

from engines.base import AcpEngine

SETTINGS = {
    "disableBundledSkills": True,
    "autoMemoryEnabled": False,
    "syncClaudeAiSkills": False,
    "syncClaudeAiPlugins": False,
    "enabledPlugins": {"plugin-authoring@builtin": False},
}


class ClaudeEngine(AcpEngine):
    name = "claude"
    command = ["npx", "-y", "@agentclientprotocol/claude-agent-acp@0.94.0"]
    home_env = "CLAUDE_CONFIG_DIR"
    env = {"CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    safe_mode = "default"
    login = ["claude", "auth", "login"]
    logout = ["claude", "auth", "logout"]
    status = ["claude", "auth", "status"]
    login_mode = "code"

    def session_meta(self):
        return {"claudeCode": {"options": {"settingSources": [], "settings": dict(SETTINGS)}}}

    @classmethod
    def logged_in(cls, returncode, output):
        return returncode == 0 and '"loggedIn": false' not in output
