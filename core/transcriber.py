"""녹음 파일 → 글자 변환 작업 관리.

Whisper는 무거워서 서버와 다른 Python 환경(.venv-stt)에서 별도 프로세스로 돌린다.
작업은 한 번에 하나씩 순서대로 처리하고, 진행률·중간 결과를 조회할 수 있게 저장한다.
"""

from __future__ import annotations

import json
import pathlib
import secrets
import subprocess
import threading
import time
from typing import Any

MAX_WAV_BYTES = 300 * 1024 * 1024  # 16kHz 모노 기준 약 2시간 30분


class Transcriber:
    def __init__(self, root: pathlib.Path | str, homes: pathlib.Path | str, command: list[str] | None = None) -> None:
        self.root = pathlib.Path(root)
        self.homes = pathlib.Path(homes)
        self.work_dir = self.homes / "stt"
        self.model_dir = self.homes / "whisper-models"
        self.python = self.root / ".venv-stt" / "bin" / "python"
        self.worker = self.root / "tools" / "stt_worker.py"
        self.command = command  # 테스트에서 가짜 작업기로 바꿔 끼울 수 있게
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.run_lock = threading.Lock()  # 동시에 하나만 변환 (메모리·GPU 보호)

    def available(self) -> dict[str, Any]:
        if self.command:
            return {"ready": True, "reason": ""}
        if not self.python.exists() or not self.worker.exists():
            return {"ready": False, "reason": "음성 인식(Whisper)이 설치돼 있지 않아요. README의 '녹음 파일 글자 변환' 설치 방법을 따라 주세요."}
        return {"ready": True, "reason": "", "modelCached": any(self.model_dir.glob("**/model.bin"))}

    def start(self, wav: bytes) -> dict[str, Any]:
        state = self.available()
        if not state["ready"]:
            raise RuntimeError(state["reason"])
        if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise ValueError("WAV 형식의 녹음만 받을 수 있어요.")
        if len(wav) > MAX_WAV_BYTES:
            raise ValueError("녹음이 너무 길어요. 2시간 30분 이하로 나눠서 올려 주세요.")
        job_id = secrets.token_urlsafe(9)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        path = self.work_dir / f"{job_id}.wav"
        path.write_bytes(wav)
        seconds = max(0.0, (len(wav) - 44) / 32000)  # 16kHz·16bit·모노 = 초당 32,000바이트
        job = {"id": job_id, "state": "queued", "progress": 0.0, "duration": round(seconds, 1), "segments": [],
               "text": "", "error": "", "createdAt": time.time()}
        with self.lock:
            self.jobs[job_id] = job
            # 오래된 작업 기록 정리
            for old in [k for k, v in self.jobs.items() if time.time() - v["createdAt"] > 3600 and v["state"] in ("done", "error")]:
                self.jobs.pop(old, None)
        threading.Thread(target=self._run, args=(job_id, path), daemon=True).start()
        return self.status(job_id)

    def _run(self, job_id: str, path: pathlib.Path) -> None:
        with self.run_lock:
            job = self.jobs[job_id]
            job["state"] = "running"
            cmd = (self.command or [str(self.python), str(self.worker)]) + [str(path), str(self.model_dir)]
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=str(self.root))
                for line in proc.stdout:  # type: ignore[union-attr]
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    with self.lock:
                        if msg.get("type") == "info":
                            job["duration"] = msg.get("duration") or job["duration"]
                        elif msg.get("type") == "segment":
                            job["segments"].append({"start": msg["start"], "end": msg["end"], "text": msg["text"]})
                            job["text"] = " ".join(s["text"] for s in job["segments"])
                            if job["duration"]:
                                job["progress"] = min(0.99, msg["end"] / job["duration"])
                        elif msg.get("type") == "done":
                            job["state"], job["progress"] = "done", 1.0
                        elif msg.get("type") == "error":
                            job["state"], job["error"] = "error", msg.get("message", "변환 실패")
                proc.wait(timeout=30)
                if job["state"] == "running":
                    job["state"], job["error"] = "error", "변환이 중간에 멈췄어요."
            except Exception as exc:  # noqa: BLE001
                job["state"], job["error"] = "error", str(exc)[:200]
            finally:
                try:
                    path.unlink()  # 녹음 원본은 변환 후 바로 지운다
                except OSError:
                    pass

    def status(self, job_id: str) -> dict[str, Any]:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            return {k: job[k] for k in ("id", "state", "progress", "duration", "text", "error")} | {"segmentCount": len(job["segments"])}
