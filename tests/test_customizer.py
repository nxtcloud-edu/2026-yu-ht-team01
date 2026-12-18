import unittest

from core.ai_provider import ProviderUnavailableError
from core.customizer import DEFAULTS, customize, sanitize


class _Off:
    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class _Evil:
    def generate_json(self, *a, **k):
        return {"settings": {"accent": "red;}body{display:none", "fontScale": 99, "theme": "x",
                             "hiddenTabs": ["mail", "<script>"], "css": "a{}"}, "reply": "ok"}, "mock"


class CustomizerTests(unittest.TestCase):
    def test_keywords(self):
        r = customize("다크 모드로 하고 글씨 크게, 보라색으로", {}, _Off())
        s = r["settings"]
        self.assertEqual(s["theme"], "dark")
        self.assertGreater(s["fontScale"], 1.0)
        self.assertEqual(s["accent"], "#7c4fd5")

    def test_hide_and_show_tab(self):
        s = customize("슬랙 탭 숨겨줘", {}, _Off())["settings"]
        self.assertEqual(s["hiddenTabs"], ["slack"])
        s = customize("슬랙 탭 다시 보여줘", s, _Off())["settings"]
        self.assertEqual(s["hiddenTabs"], [])

    def test_reset(self):
        s = customize("다크 모드", {}, _Off())["settings"]
        self.assertEqual(customize("초기화", s, _Off())["settings"], DEFAULTS)

    def test_ai_output_is_sanitized(self):
        s = customize("아무거나", {}, _Evil())["settings"]
        self.assertEqual(s["accent"], DEFAULTS["accent"])
        self.assertEqual(s["fontScale"], 1.4)
        self.assertEqual(s["theme"], "light")
        self.assertEqual(s["hiddenTabs"], ["mail"])
        self.assertNotIn("css", s)

    def test_unknown_request(self):
        r = customize("로그인 기능 추가해줘", {}, _Off())
        self.assertEqual(r["settings"], DEFAULTS)

    def test_sanitize_garbage(self):
        self.assertEqual(sanitize("nope"), DEFAULTS)


if __name__ == "__main__":
    unittest.main()
