import unittest

from core.analyzer import OfficeLangAnalyzer, structure_checks
from core.glossary import detect_glossary, list_glossary
from core.minefield_rules import detect_rule_mines


class _NoAI:
    def generate_json(self, *a, **k):
        from core.ai_provider import ProviderUnavailableError

        raise ProviderUnavailableError("off")


class GlossaryTests(unittest.TestCase):
    def test_detects_phrases(self):
        found = detect_glossary("급한 건 아니에요~ 오늘 중으로 한번만 봐주세요")
        terms = {f["term"] for f in found}
        self.assertIn("오늘 중으로", terms)
        self.assertIn("급한 건 아니에요", terms)

    def test_search(self):
        self.assertTrue(list_glossary("방향"))
        self.assertEqual(list_glossary("zzzz없는말"), [])

    def test_decode_includes_phrases(self):
        res = OfficeLangAnalyzer(provider=_NoAI()).decode("오늘 중으로 봐주세요~")
        self.assertTrue(res["phrases"])


class NewRuleTests(unittest.TestCase):
    def test_banmal_not_haeyo(self):
        self.assertTrue(detect_rule_mines("알았어", "boss", "slack"))
        self.assertFalse([m for m in detect_rule_mines("알았어요", "boss", "slack") if m["category"] == "반말 어미"])

    def test_vague_asap(self):
        self.assertTrue(detect_rule_mines("ASAP 부탁드립니다", "peer", "slack"))


class StructureTests(unittest.TestCase):
    def test_email_missing_greeting(self):
        checks = {c["id"]: c for c in structure_checks("자료 내일 오전 10시까지 보내드리겠습니다", "boss", "email")}
        self.assertFalse(checks["greeting"]["ok"])
        self.assertTrue(checks["time"]["ok"])

    def test_check_draft_returns_structure(self):
        res = OfficeLangAnalyzer(provider=_NoAI()).check_draft("자료 보내드리겠습니다", "boss", "email")
        self.assertIn("structureChecks", res)


if __name__ == "__main__":
    unittest.main()
