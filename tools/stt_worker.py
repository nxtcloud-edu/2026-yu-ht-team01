"""녹음 파일(16kHz 모노 WAV)을 글자로 바꾼다. .venv-stt의 Python으로 실행된다.

사용: .venv-stt/bin/python tools/stt_worker.py <wav 경로> <모델 폴더>
출력: 한 줄에 JSON 하나 (info → segment… → done 또는 error). 서버가 읽어 진행률을 보여 준다.
"""

import json
import re
import sys
import wave

# 회의에서 자주 틀리는 호칭 바로잡기: '김태리님' → '김대리님' (성 + 태리님 꼴은 거의 항상 '대리님')
_FIXES = ((re.compile(r"(?<=[가-힣])태리(?=\s*님)"), "대리"),)


def tidy(text: str) -> str:
    for pat, repl in _FIXES:
        text = pat.sub(repl, text)
    return text


def emit(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def main() -> None:
    wav_path, model_dir = sys.argv[1], sys.argv[2]
    try:
        import numpy as np
        from faster_whisper import WhisperModel

        with wave.open(wav_path) as w:
            if w.getsampwidth() != 2 or w.getnchannels() != 1:
                raise ValueError("16bit 모노 WAV만 지원합니다.")
            rate = w.getframerate()
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        if rate != 16000:
            # 간단한 선형 보간 리샘플 (브라우저가 보통 16kHz로 보내므로 드묾)
            n = int(len(audio) * 16000 / rate)
            audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)

        model = None
        for device, compute in (("mps", "float16"), ("cpu", "int8")):
            try:
                model = WhisperModel("large-v3-turbo", device=device, compute_type=compute, download_root=model_dir)
                break
            except Exception:  # noqa: BLE001  (Apple 칩 GPU가 안 되면 CPU로)
                continue
        if model is None:
            raise RuntimeError("음성 인식 모델을 불러오지 못했습니다.")

        # 직장 회의에서 자주 나오는 호칭·용어를 미리 알려 주면 '대리님'을 '태리님'으로 잘못 듣는 일이 줄어든다
        hint = "회의록입니다. 팀장님, 대리님, 과장님, 차장님, 부장님, 선임님, 사수님, 매니저님, 거래처, 견적서, 시안, 기획서, 보고서, 마감, 일정."
        segments, info = model.transcribe(audio, language="ko", vad_filter=True, beam_size=5, initial_prompt=hint)
        emit(type="info", duration=round(info.duration, 2))
        for seg in segments:
            text = tidy(seg.text.strip())
            if text:
                emit(type="segment", start=round(seg.start, 2), end=round(seg.end, 2), text=text)
        emit(type="done")
    except Exception as exc:  # noqa: BLE001
        emit(type="error", message=f"{type(exc).__name__}: {exc}"[:300])


if __name__ == "__main__":
    main()
