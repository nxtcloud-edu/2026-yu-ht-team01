import json
import tempfile
import unittest

from core.ai_provider import ProviderUnavailableError
from core.drive_organizer import DriveOrganizer
from core.google_service import GoogleError


class FakeGoogle:
    """드라이브 API를 흉내 내는 메모리 구현."""

    def __init__(self, write=True, connected=True):
        self.write, self.connected = write, connected
        self.files = {
            "f1": {"id": "f1", "name": "주간 회의록 12월", "mimeType": "application/vnd.google-apps.document", "parents": ["root"], "capabilities": {"canEdit": True}},
            "f2": {"id": "f2", "name": "회의록 11월", "mimeType": "application/vnd.google-apps.document", "parents": ["root"], "capabilities": {"canEdit": True}},
            "f3": {"id": "f3", "name": "견적서.pdf", "mimeType": "application/pdf", "parents": ["root"], "capabilities": {"canEdit": True}},
            "f4": {"id": "f4", "name": "사진1.png", "mimeType": "image/png", "parents": ["root"], "capabilities": {"canEdit": True}},
            "f5": {"id": "f5", "name": "읽기전용", "mimeType": "application/pdf", "parents": ["root"], "capabilities": {"canEdit": False}},
        }
        self.calls = []
        self.n = 0

    def status(self):
        return {"connected": self.connected, "driveWrite": self.write}

    def _access_token(self):
        return "tok", "me@x.com"

    def http_json(self, url, method="GET", headers=None, data=None, form=None, timeout=20):
        self.calls.append((method, url))
        if method == "GET" and "mimeType = 'application/vnd.google-apps.folder'" in url:
            return {"files": []}
        if method == "GET":
            return {"files": list(self.files.values())}
        if method == "POST":
            self.n += 1
            fid = f"folder{self.n}"
            self.files[fid] = {"id": fid, "name": data["name"], "mimeType": data["mimeType"], "parents": data["parents"]}
            return {"id": fid}
        if method == "PATCH":
            fid = url.split("/files/")[1].split("?")[0]
            f = self.files[fid]
            if data and "name" in data:
                f["name"] = data["name"]
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(url).query)
            for p in (q.get("removeParents") or [""])[0].split(","):
                if p in f["parents"]:
                    f["parents"].remove(p)
            for p in (q.get("addParents") or [""])[0].split(","):
                if p:
                    f["parents"].append(p)
            return {"id": fid}
        raise AssertionError(method)


class Off:
    def generate_json(self, *a, **k):
        raise ProviderUnavailableError("off")


class AI:
    def generate_json(self, *a, **k):
        return {"folders": [{"name": "회의", "files": [0, 1, 99, "x"]}, {"name": "재무", "files": [2]}], "summary": "회의와 재무로 나눴어요"}, "mock"


def make(google, provider=None):
    return DriveOrganizer(google, lambda: provider, tempfile.mkdtemp())


class DriveOrganizerTests(unittest.TestCase):
    def test_requires_login_and_write_scope(self):
        with self.assertRaises(GoogleError):
            make(FakeGoogle(connected=False)).plan()
        with self.assertRaises(GoogleError) as cm:
            make(FakeGoogle(write=False)).plan()
        self.assertTrue(str(cm.exception).startswith("REAUTH:"))

    def test_plan_changes_nothing_and_skips_readonly(self):
        g = FakeGoogle()
        plan = make(g, Off()).plan("드라이브 정리해줘")
        self.assertFalse(any(m != "GET" for m, _ in g.calls))
        names = {n for grp in plan["groups"] for n in grp["files"]}
        self.assertNotIn("읽기전용", names)
        self.assertEqual(plan["moveCount"], 4)

    def test_ai_plan_validates_indices(self):
        plan = make(FakeGoogle(), AI()).plan()
        self.assertEqual(plan["moveCount"], 3)  # 99, "x" 같은 잘못된 번호는 무시

    def test_apply_moves_into_wrapper_and_undo(self):
        g = FakeGoogle()
        org = make(g, Off())
        plan = org.plan()
        res = org.apply(plan["id"])
        self.assertEqual(res["moved"], 4)
        self.assertEqual(res["failed"], [])
        self.assertNotIn("root", g.files["f3"]["parents"])
        self.assertEqual(g.files["f5"]["parents"], ["root"])  # 건드리지 않음
        self.assertTrue(org.can_undo())
        undone = org.undo()
        self.assertEqual(undone["restored"], 4)
        self.assertEqual(g.files["f3"]["parents"], ["root"])
        self.assertFalse(org.can_undo())

    def test_apply_once_only_and_unknown_plan(self):
        org = make(FakeGoogle(), Off())
        plan = org.plan()
        org.apply(plan["id"])
        with self.assertRaises(GoogleError):
            org.apply(plan["id"])
        with self.assertRaises(GoogleError):
            org.apply("forged")

    def test_no_delete_calls(self):
        g = FakeGoogle()
        org = make(g, Off())
        org.apply(org.plan()["id"])
        self.assertFalse(any(m == "DELETE" for m, _ in g.calls))
        self.assertFalse(any("trashed=true" in u or '"trashed": true' in u for _, u in g.calls))

    def test_rename_only_when_asked(self):
        self.assertEqual(make(FakeGoogle(), AI()).plan("드라이브 정리해줘")["renames"], [])


if __name__ == "__main__":
    unittest.main()
