import io
import json
import pathlib
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from core.ai_provider import AIProvider, ProviderUnavailableError
from core.analyzer import OfficeLangAnalyzer
from core.transcriber import Transcriber
from server import OfficeLangRuntime, create_server

FAKE_WORKER = r'''
import json, sys
print(json.dumps({"type": "info", "duration": 4.0}), flush=True)
print(json.dumps({"type": "segment", "start": 0.0, "end": 2.0, "text": "오늘 회의 시작하겠습니다."}), flush=True)
print(json.dumps({"type": "segment", "start": 2.0, "end": 4.0, "text": "금요일까지 제출해 주세요."}), flush=True)
print(json.dumps({"type": "done"}), flush=True)
'''
FAIL_WORKER = 'import json; print(json.dumps({"type": "error", "message": "모델 없음"}), flush=True)'


def wav_bytes(seconds=1.0):
    n = int(16000 * seconds)
    data = b"\x00\x00" * n
    return b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" + struct.pack("<I", len(data)) + data


def worker_cmd(code):
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "w.py").write_text(code, encoding="utf-8")
    return [sys.executable, str(d / "w.py")]


def wait(t, job_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        st = t.status(job_id)
        if st["state"] in ("done", "error"):
            return st
        time.sleep(0.05)
    return t.status(job_id)


class TranscriberTests(unittest.TestCase):
    def test_job_collects_segments_and_progress(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        t = Transcriber(tmp, tmp / ".homes", command=worker_cmd(FAKE_WORKER))
        job = t.start(wav_bytes(4))
        st = wait(t, job["id"])
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["progress"], 1.0)
        self.assertEqual(st["text"], "오늘 회의 시작하겠습니다. 금요일까지 제출해 주세요.")
        self.assertFalse(list((tmp / ".homes" / "stt").glob("*.wav")))  # 원본 녹음은 변환 후 삭제

    def test_error_reported(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        t = Transcriber(tmp, tmp / ".homes", command=worker_cmd(FAIL_WORKER))
        st = wait(t, t.start(wav_bytes())["id"])
        self.assertEqual((st["state"], st["error"]), ("error", "모델 없음"))

    def test_rejects_non_wav_and_missing_install(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        with self.assertRaises(ValueError):
            Transcriber(tmp, tmp, command=["true"]).start(b"not a wav file at all" * 3)
        with self.assertRaises(RuntimeError):
            Transcriber(tmp, tmp).start(wav_bytes())  # .venv-stt 없음
        self.assertFalse(Transcriber(tmp, tmp).available()["ready"])


class TranscribeApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Off(AIProvider):
            def __init__(self):
                self.gemini_key = self.openai_key = self.anthropic_key = ""
                self.preferred = "mock"

            def generate_json(self, *a, **k):
                raise ProviderUnavailableError("off")

        rt = OfficeLangRuntime(root=pathlib.Path(tempfile.mkdtemp()), analyzer=OfficeLangAnalyzer(Off()))
        rt.transcriber.command = worker_cmd(FAKE_WORKER)
        cls.server = create_server("127.0.0.1", 0, runtime=rt)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def open(self, req):
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req)

    def test_upload_and_poll(self):
        req = urllib.request.Request(f"{self.base}/api/meetings/transcribe", data=wav_bytes(4), method="POST", headers={"Content-Type": "audio/wav"})
        with self.open(req) as r:
            job = json.loads(r.read())
        for _ in range(100):
            with self.open(f"{self.base}/api/meetings/transcribe/{job['id']}") as r:
                st = json.loads(r.read())
            if st["state"] == "done":
                break
            time.sleep(0.05)
        self.assertEqual(st["state"], "done")
        self.assertIn("금요일까지", st["text"])

    def test_bad_upload(self):
        req = urllib.request.Request(f"{self.base}/api/meetings/transcribe", data=b"hello world, not wav....." * 2, method="POST",
                                     headers={"Content-Type": "audio/wav"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.open(req)
        self.assertEqual(cm.exception.code, 400)
        cm.exception.close()

    def test_wav_type_only_allowed_on_transcribe_path(self):
        for path, ctype in (("/api/meetings/transcribe", "text/plain"), ("/api/decode", "audio/wav")):
            req = urllib.request.Request(f"{self.base}{path}", data=wav_bytes(), method="POST", headers={"Content-Type": ctype})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.open(req)
            self.assertEqual(cm.exception.code, 403, path)
            cm.exception.close()


if __name__ == "__main__":
    unittest.main()
