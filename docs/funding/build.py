"""소개 페이지 빌드: 이미지·글꼴·지뢰 규칙을 HTML 한 파일 안에 넣는다.

실행: python3 docs/funding/build.py  →  docs/카에루_소개.html
"""
import base64, io, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from PIL import Image  # noqa: E402
from core.minefield_rules import RULES  # noqa: E402

HERE = pathlib.Path(__file__).parent
IMG = ROOT / "docs/report/img"


def webp(path, width=1280, quality=80):
    im = Image.open(path).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=quality, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def raw(path, mime):
    return f"data:{mime};base64," + base64.b64encode(pathlib.Path(path).read_bytes()).decode()


def hero():
    """앱 배경(호수)에 앱 화면의 3D 키로만 오려 붙인다. 시계·말풍선·입력창 같은 앱 UI는 넣지 않는다.

    배율 1.24, 위치 (-0.8, -73.4)는 섬 아래쪽 모양을 맞춰 찾은 값이다 (앱 화면 1280x860 기준).
    """
    from PIL import ImageDraw, ImageFilter
    s, ox, oy = 1.24, -0.8, -73.4
    day = Image.open(ROOT / "static/lake/day.webp").convert("RGB")
    home = Image.open(IMG / "home.png").convert("RGB")
    box = (450, 302, 830, 640)
    crop = home.crop(box).resize((round((box[2] - box[0]) * s), round((box[3] - box[1]) * s)), Image.LANCZOS)
    w, h = crop.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse((int(w * .08), int(h * .02), int(w * .92), int(h * .98)), fill=255)
    day.paste(crop, (round(box[0] * s + ox), round(box[1] * s + oy)), mask.filter(ImageFilter.GaussianBlur(28)))
    day = day.crop((0, 0, 1150, day.height))  # 키로가 오른쪽(약 69%)에 오도록 왼쪽 부분만 쓴다
    buf = io.BytesIO()
    day.save(buf, "WEBP", quality=82, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


images = {
    "home": hero(),
    "coach": webp(IMG / "coach.png"),
    "compose": webp(IMG / "compose.png"),
    "meeting": webp(IMG / "meeting.png"),
    "links": webp(IMG / "links.png"),
    "chatlink": webp(IMG / "chat-link.png"),
    "today": webp(IMG / "today.png"),
    "news": webp(IMG / "news.png"),
    "contacts": webp(IMG / "contacts.png"),
    "weekly": webp(IMG / "weekly.png"),
    "kiro": raw(ROOT / "static/pet/idle.webp", "image/webp"),
    "appicon": raw(ROOT / "static/app-icon.png", "image/png"),
}
# 체험 데모: 상사에게 보내는 메일 기준으로 적용되는 실제 룰만 넣는다
def js_pattern(p):
    """파이썬 인라인 플래그 (?i)는 브라우저 정규식 플래그로 옮긴다."""
    return (p[4:], "gi") if p.startswith("(?i)") else (p, "g")


rules = [{"p": js_pattern(r.pattern)[0], "fl": js_pattern(r.pattern)[1], "s": r.severity, "c": r.category, "r": r.reason, "f": r.suggestion, "n": r.min_count}
         for r in RULES if "boss" in r.senders and "email" in r.channels]

html = (HERE / "page.html").read_text(encoding="utf-8")
html = html.replace("{{FONT}}", raw(ROOT / "static/lake/Galmuri11-Bold.woff2", "font/woff2"))
html = html.replace("{{RULES}}", json.dumps(rules, ensure_ascii=False))
html = re.sub(r"\{\{IMG:(\w+)\}\}", lambda m: images[m.group(1)], html)
out = ROOT / "docs/카에루_소개.html"
out.write_text(html, encoding="utf-8")
print(out, f"{out.stat().st_size / 1024:.0f}KB, 룰 {len(rules)}개")
