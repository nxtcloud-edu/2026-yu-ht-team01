"""연동 준비 상태 점검: python3 check_setup.py  (민감한 값은 출력하지 않습니다)"""

import json
import os
import pathlib

root = pathlib.Path(__file__).resolve().parent
homes = root / ".homes"


def has_env(*keys):
    env = {}
    env_file = root / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return all((os.environ.get(k) or env.get(k)) for k in keys)


def json_ok(path, *keys):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        block = data.get("installed") or data.get("web") or data
        return all(block.get(k) for k in keys)
    except (OSError, ValueError, AttributeError):
        return False


google = has_env("GOOGLE_CLIENT_ID") or json_ok(root / "google_client.json", "client_id") or json_ok(homes / "google_oauth_client.json", "client_id")
slack = has_env("SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET") or json_ok(root / "slack_client.json", "client_id", "client_secret")
logged_in = False
try:
    logged_in = bool(json.loads((homes / "google_tokens.json").read_text(encoding="utf-8")).get("accounts"))
except (OSError, ValueError):
    pass

rows = [
    ("Google 로그인 설정 (Gmail·드라이브)", google, "google_client.json 을 프로젝트 루트에 두세요. docs/연동-설정-가이드.md 2번 참고"),
    ("Google 계정 로그인 완료", logged_in, "앱의 연동 설정에서 'Google로 로그인'을 누르세요"),
    ("Slack 로그인 설정", slack, "slack_client.json 을 두세요. docs/연동-설정-가이드.md 1번 참고"),
]
for label, ok, hint in rows:
    print(("[완료] " if ok else "[필요] ") + label + ("" if ok else f"\n        → {hint}"))
