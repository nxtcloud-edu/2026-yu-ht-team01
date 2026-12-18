"""대화로 화면 꾸미기: 자연어 요청을 '허용된 설정값'으로만 바꿔 준다 (임의 CSS/JS는 절대 받지 않음)."""

from __future__ import annotations

import re
from typing import Any

from .ai_provider import ProviderUnavailableError

DEFAULTS: dict[str, Any] = {
    "theme": "light",  # light | dark
    "accent": "#167859",
    "fontScale": 1.0,  # 0.85 ~ 1.4
    "density": "comfortable",  # compact | comfortable | spacious
    "radius": "round",  # sharp | round | pill
    "font": "sans",  # sans | serif | mono
    "layout": "side",  # side(좌우) | stack(위아래)
    "hiddenTabs": [],  # glossary | slack | mail | drive
    "hidePresets": False,
    "pet": True,  # 오른쪽 아래 AI 펫 표시
}

_ENUMS = {
    "theme": {"light", "dark"},
    "density": {"compact", "comfortable", "spacious"},
    "radius": {"sharp", "round", "pill"},
    "font": {"sans", "serif", "mono"},
    "layout": {"side", "stack"},
}
_TABS = {"glossary", "slack", "mail", "drive"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

SYSTEM_PROMPT = """당신은 '오피스랭' 앱의 화면 꾸미기 도우미입니다. 사용자의 말을 읽고 아래 허용된 설정만 바꿉니다.
반드시 JSON 객체 하나만 출력하세요: {"settings": {바꿀 키만}, "reply": "한두 문장 한국어 안내"}

허용 설정 (이 외의 키는 무시됨):
- theme: "light" | "dark"
- accent: "#rrggbb" (포인트 색)
- fontScale: 0.85~1.4 (글자·화면 크기 배율, 기본 1.0)
- density: "compact"(촘촘) | "comfortable" | "spacious"(넓게)
- radius: "sharp"(각지게) | "round" | "pill"(아주 둥글게)
- font: "sans" | "serif"(명조) | "mono"(고정폭)
- layout: "side"(입력 왼쪽·결과 오른쪽) | "stack"(위아래)
- hiddenTabs: ["glossary","slack","mail","drive"] 중 숨길 탭 전체 목록 (현재 목록을 기준으로 추가·제거한 최종 목록)
- hidePresets: true | false (예시 버튼 숨김)
- pet: true | false (오른쪽 아래 작은 AI 펫 봇 표시)

"원래대로/초기화"라면 {"reset": true}를 settings에 넣으세요.
지원하지 않는 요청(기능 추가, 코드 수정 등)은 settings를 비우고 reply로 가능한 범위를 알려 주세요.
CSS·HTML·JS 코드는 절대 출력하지 마세요."""

_COLORS = {
    "파랑": "#2f6fed", "파란": "#2f6fed", "하늘": "#38a3e8", "빨강": "#e0566b", "빨간": "#e0566b",
    "초록": "#2f9e6e", "녹색": "#2f9e6e", "보라": "#7c4fd5", "주황": "#f08a24", "노랑": "#e0a800",
    "분홍": "#e86aa6", "핑크": "#e86aa6", "검정": "#2b2f3a", "민트": "#1fb5a5", "남색": "#2f3f9e",
}
_TAB_WORDS = {"사전": "glossary", "회사어": "glossary", "슬랙": "slack", "메일": "mail", "gmail": "mail", "드라이브": "drive"}


def sanitize(raw: Any, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """어떤 입력이 와도 허용 범위의 설정만 남긴다."""
    out = dict(DEFAULTS)
    if isinstance(base, dict):
        out.update({k: v for k, v in base.items() if k in DEFAULTS})
    if not isinstance(raw, dict):
        return _clean(out)
    if raw.get("reset") is True:
        return dict(DEFAULTS)
    for key in DEFAULTS:
        if key in raw:
            out[key] = raw[key]
    return _clean(out)


def _clean(s: dict[str, Any]) -> dict[str, Any]:
    res = dict(DEFAULTS)
    for key, allowed in _ENUMS.items():
        if s.get(key) in allowed:
            res[key] = s[key]
    if isinstance(s.get("accent"), str) and _HEX.match(s["accent"]):
        res["accent"] = s["accent"].lower()
    try:
        res["fontScale"] = round(min(1.4, max(0.85, float(s.get("fontScale", 1.0)))), 2)
    except (TypeError, ValueError):
        pass
    tabs = s.get("hiddenTabs")
    if isinstance(tabs, list):
        res["hiddenTabs"] = [t for t in dict.fromkeys(tabs) if t in _TABS]
    res["hidePresets"] = bool(s.get("hidePresets", False))
    res["pet"] = bool(s.get("pet", True))
    return res


def _keyword_update(message: str, current: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """AI 없이도 동작하는 한국어 키워드 해석."""
    m = message.lower()
    upd: dict[str, Any] = {}
    notes: list[str] = []

    if re.search(r"초기화|원래대로|처음대로|리셋", m):
        return {"reset": True}, "처음 모습으로 되돌렸어요."

    if re.search(r"다크|어둡|밤|검은 ?배경", m):
        upd["theme"] = "dark"; notes.append("다크 모드로 바꿨어요")
    elif re.search(r"라이트|밝게|밝은|환하게|흰 ?배경", m):
        upd["theme"] = "light"; notes.append("밝은 화면으로 바꿨어요")

    for word, color in _COLORS.items():
        if word in m:
            upd["accent"] = color; notes.append(f"포인트 색을 {word}색 계열로 바꿨어요"); break
    hexm = re.search(r"#[0-9a-f]{6}", m)
    if hexm:
        upd["accent"] = hexm.group(0); notes.append("포인트 색을 적용했어요")

    scale = float(current.get("fontScale", 1.0))
    if re.search(r"(글씨|글자|폰트|화면).{0,6}(크게|키워|커|확대)|크게 ?(해|보여|만들)", m):
        upd["fontScale"] = min(1.4, scale + 0.15); notes.append("글씨를 키웠어요")
    elif re.search(r"(글씨|글자|폰트|화면).{0,6}(작게|줄여|축소)|작게 ?(해|보여|만들)", m):
        upd["fontScale"] = max(0.85, scale - 0.1); notes.append("글씨를 줄였어요")

    if re.search(r"촘촘|빽빽|좁게|컴팩트", m):
        upd["density"] = "compact"; notes.append("간격을 촘촘하게 했어요")
    elif re.search(r"넓게|여유|널찍|시원", m):
        upd["density"] = "spacious"; notes.append("간격을 넓혔어요")

    if re.search(r"각지|네모|직각|딱딱", m):
        upd["radius"] = "sharp"; notes.append("모서리를 각지게 했어요")
    elif re.search(r"아주 ?둥|동글|알약|캡슐", m):
        upd["radius"] = "pill"; notes.append("모서리를 아주 둥글게 했어요")
    elif re.search(r"둥글", m):
        upd["radius"] = "round"; notes.append("모서리를 둥글게 했어요")

    if re.search(r"명조|세리프|바탕체", m):
        upd["font"] = "serif"; notes.append("글꼴을 명조 계열로 바꿨어요")
    elif re.search(r"고정폭|코딩|모노", m):
        upd["font"] = "mono"; notes.append("글꼴을 고정폭으로 바꿨어요")
    elif re.search(r"고딕|기본 ?글꼴", m):
        upd["font"] = "sans"; notes.append("기본 고딕 글꼴로 돌렸어요")

    if re.search(r"위아래|세로로|세로 ?배치|한 ?줄로|쌓아", m):
        upd["layout"] = "stack"; notes.append("입력과 결과를 위아래로 배치했어요")
    elif re.search(r"좌우|가로로|양옆|나란히", m):
        upd["layout"] = "side"; notes.append("입력과 결과를 좌우로 배치했어요")

    hidden = list(current.get("hiddenTabs", []))
    show = re.search(r"보여|다시 ?띄|복구|켜", m)
    hide = re.search(r"숨겨|숨기|없애|지워|감춰|빼", m)
    if hide or (show and any(w in m for w in _TAB_WORDS)):
        for word, tab in _TAB_WORDS.items():
            if word in m:
                if show and not hide and tab in hidden:
                    hidden.remove(tab); notes.append(f"{word} 탭을 다시 보여 드릴게요")
                elif hide and tab not in hidden:
                    hidden.append(tab); notes.append(f"{word} 탭을 숨겼어요")
        if hidden != current.get("hiddenTabs", []):
            upd["hiddenTabs"] = hidden

    if re.search(r"펫|마스코트|봇|캐릭터|키로(?!톤)|버디|오피(?!스)|개구리", m) and (hide or show):
        upd["pet"] = bool(show and not hide)
        notes.append("펫을 다시 불렀어요" if upd["pet"] else "펫을 숨겼어요")

    if re.search(r"예시|프리셋|처음이세요", m):
        if hide:
            upd["hidePresets"] = True; notes.append("예시 버튼을 숨겼어요")
        elif show:
            upd["hidePresets"] = False; notes.append("예시 버튼을 다시 보여 드려요")

    if not upd:
        return {}, "이렇게 말해 보세요: '다크 모드로', '글씨 크게', '보라색으로', '슬랙 탭 숨겨줘', '위아래로 배치', '초기화'"
    return upd, ". ".join(notes) + "."


def customize(message: str, current: Any, provider: Any | None) -> dict[str, Any]:
    """대화 한 턴을 처리해 새 설정 전체와 안내 문구를 돌려준다."""
    base = sanitize(current)
    text = (message or "").strip()[:500]
    if not text:
        return {"settings": base, "reply": "원하는 화면 모양을 말해 주세요.", "usedFallback": True}

    if provider is not None:
        try:
            raw, _ = provider.generate_json(
                SYSTEM_PROMPT,
                f"현재 설정: {base}\n사용자 요청: {text}",
            )
            changes = raw.get("settings") if isinstance(raw, dict) else None
            reply = str(raw.get("reply") or "").strip()[:200] if isinstance(raw, dict) else ""
            if isinstance(changes, dict):
                return {
                    "settings": sanitize(changes, base),
                    "reply": reply or ("적용했어요." if changes else "그건 아직 바꿀 수 없어요."),
                    "usedFallback": False,
                }
        except ProviderUnavailableError:
            pass

    changes, reply = _keyword_update(text, base)
    return {"settings": sanitize(changes, base), "reply": reply, "usedFallback": True}
