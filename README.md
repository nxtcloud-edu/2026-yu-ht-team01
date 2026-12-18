# 카에루 (Kaeru)

> 카에루(カエル)는 일본어로 '개구리'이자 '집에 돌아가다'라는 뜻입니다. 신입이 고민 없이 일을 끝내고 제때 퇴근하길 바라는 마음을 담았습니다.
>
> **신입사원의 메일·메시지·회의·일정을 말 한마디로 챙기는 AI 업무 비서**
> NXT CLOUD Kiro 해커톤 — 「첫 직장」 트랙 출품작

상사·거래처의 애매한 메시지(*"오늘 중으로 한번 봐주세요~"*, *"아 네, 확인했습니다."*)의 속뜻과 실제 긴급도를 풀어 주고, 답장 속 실수 표현(*"수고하세요"*, *"넵"*, *"바빠서 내일 드릴게요"*)과 메일의 받는 사람·참조·숨은참조 배치 실수를 보내기 전에 잡아 줍니다. 화면의 중심은 AI 비서 **키로**이고, "내일 오후 3시 회의 잡아줘", "받은 메일에 답장 초안 써줘"처럼 말로 시키면 알맞은 기능을 골라 실행합니다.

- 프로젝트 보고서: [docs/카에루_프로젝트_보고서.pdf](docs/카에루_프로젝트_보고서.pdf)
- 기획 배경 설명서: [docs/카에루_기획배경_설명서.pdf](docs/카에루_기획배경_설명서.pdf)

---

## 실행하기

### 1) 데스크톱 앱 (권장)
Node.js 18 이상과 Python 3.10 이상이 필요합니다.

```bash
cd electron && npm install && npm start
```

- 앱이 `python3 server.py --no-browser --port 0`을 빈 포트에 띄우고, 종료할 때 함께 정리합니다.
- VS Code 터미널에서 실행하면 `ELECTRON_RUN_AS_NODE` 설정이 물려 들어와 앱이 바로 꺼질 수 있습니다. 이때는 `env -u ELECTRON_RUN_AS_NODE npm start`로 실행하세요.
- 서버(Python) 코드를 고친 뒤에는 앱을 완전히 종료(⌘Q)하고 다시 켜야 반영됩니다. 화면(HTML·CSS·JS)만 고쳤다면 ⌘R로 충분합니다.

### 2) 브라우저로만 (추가 패키지 없음)

```bash
python3 server.py
```

- 앱: `http://127.0.0.1:8787`
- 소개 페이지: `http://127.0.0.1:8787/landing`
- 특정 화면 바로 열기: `/?view=calendar` (`today`, `coach`, `meeting`, `compose`, `glossary`, `mail`, `slack`, `drive`). `&solo=1`을 붙이면 그 화면만 따로 연 창이 됩니다.

### 3) 연동 준비 상태 점검

```bash
python3 check_setup.py
```

Google·Slack 로그인 설정이 되어 있는지 보여 줍니다. 처음 설정하는 방법은 [docs/연동-설정-가이드.md](docs/연동-설정-가이드.md)를 보세요.

---

## 연결할 수 있는 것

| 대상 | 방법 | 비고 |
|---|---|---|
| AI 엔진 (Claude·Kiro·Codex) | 오른쪽 위 상태 버튼 → 연결 | API 키 없이 구독 계정 사용(ACP). 마지막으로 연결한 엔진은 앱을 다시 켤 때 자동 재연결 |
| Gmail·Google 드라이브·Google 캘린더 | 연동 → Google로 로그인 | 배포자가 `google_client.json`을 한 번 준비. 캘린더는 Google Calendar API 사용 설정 필요 |
| Slack | 연동 → Slack으로 로그인 (또는 Bot Token·웹훅) | 배포자가 `slack_client.json`을 한 번 준비 |
| Discord | 웹훅 주소 입력 | 전송만 |

토큰과 설정은 이 컴퓨터의 `.homes/`에만 저장되고 Git에 올라가지 않습니다. 연결하지 않아도 체험 데이터로 모든 화면을 써 볼 수 있습니다.

### 녹음 파일 글자 변환 (선택)
회의 녹음을 글자로 바꾸는 기능은 컴퓨터 안에서 Whisper를 실행합니다(외부 전송 없음).

```bash
python3 -m venv .venv-stt
.venv-stt/bin/pip install faster-whisper
```

처음 변환할 때 한국어 모델(large-v3-turbo, 약 1.6GB)을 `.homes/whisper-models/`에 내려받습니다. 설치하지 않으면 실시간 받아쓰기(Chrome·Edge·Safari)와 직접 입력만 쓸 수 있습니다.

---

## 주요 기능

| 묶음 | 기능 | 하는 일 |
|---|---|---|
| **AI 비서** | 키로 | 말을 15가지 도구(일정 추가·조회, 브리핑, 속뜻 해독, 답장 검수, 메일 답장 초안, 회의 요약, 드라이브 정리, 링크 저장·검색, 사전, 화면 열기, 낮·밤 테마 등) 중 하나로 연결해 실행 |
| **하루 관리** | 오늘 브리핑 | 매일 08:30(변경 가능)에 어제부터 온 메일·슬랙과 오늘 일정을 모아 알림 |
| | 할 일 | 회의 요약의 "해야 할 일", 키로에게 시킨 일("○○ 할 일에 추가해줘"), 직접 적은 일을 한곳에. 마감 지남·오늘까지 표시, 아침 브리핑·주간 보고에 반영 |
| | 주간 보고 초안 | 이번 주 일정·회의·보낸 메일 제목·모은 자료로 "금주 실적 / 진행 중·이슈 / 차주 계획" 개조식 초안, 메일로 바로 보내기 |
| | 관심 뉴스 | 직접 등록한 관심사와 링크 자료함에서 저절로 뽑은 관심사로 최신 뉴스를 모으고, 관심사마다 한 줄 흐름 요약. 제목을 누르면 기사 원문으로 이동, "자료함에 저장" (Google 뉴스 RSS) |
| | 캘린더 | 대화·메일 속 날짜·시간을 찾아 일정 후보로 제안. Google 캘린더 일정을 함께 보고(읽기 전용), 앱에서 만든 일정은 Google 캘린더에도 추가 |
| | 회의 녹음·요약 | 실시간 받아쓰기 또는 녹음 파일 변환 → 요약·결정사항·할 일·일정·확인 메시지 |
| **메일·메시지** | 답장 코치 | 속뜻·긴급도 해독과 톤별 답장 3종, 지뢰 표현 25종 밑줄·안전 점수(예: 8점 → 99점)·Diff 교정 |
| | 받은 메일 | 메일을 읽고 드라이브 문서·이전 메일·캘린더를 찾아 근거 있는 초안 작성. 광고·자동 메일 자동 숨김 |
| | 주소록 | 내 Gmail 헤더(보낸·받은 사람)만 분석해 자주 주고받는 사람을 자동 등록, AI가 관계·직함 추정. 직접 추가·수정, 눌러서 받는 사람 칸에 넣기, 받는 사람 칸 자동완성. 받은 메일의 관계 판단에도 사용 |
| | 새 메일 쓰기 | 받는 사람·참조·숨은참조 배치, 상급자 순서, 제목 말머리(AI 제목 제안), 첨부 누락, 서명 점검. 파일 첨부 발송 |
| | 슬랙 | 채널 읽기, 답장 검수 후 보내기 |
| **자료** | 드라이브 | 문서 검색·미리보기, AI 폴더 정리(확인 후 적용, 삭제 없음, 되돌리기) |
| | 링크 자료함 | 링크를 붙여넣으면 내용을 읽고 요약·카테고리·태그를 붙여 정리. 여러 개 한 번에, AI로 전체 다시 분류(되돌리기 가능). 내부망 주소는 읽지 않음 |
| | 회사어 사전 | "오늘 중으로", "방향성" 등 24개 표현의 속뜻과 대응법 |
| | 실수 노트 | 자주 밟은 지뢰 표현 모아 보기 |
| **설정** | 시연 모드 | 위쪽 막대 버튼 하나로 실제 계정·개인 데이터를 가리고 체험 데이터로 전환(로그인 정보는 그대로), 다시 누르면 원래대로 |
| | 지난 대화 | 키로와 나눈 대화를 저장해 다시 열고 이어 가기 (`.homes/chats.json`) |
| | 낮·밤 테마 | 위쪽 막대 버튼이나 "다크 모드로 바꿔줘"로 낮(라이트)·밤(다크) 테마 전환 |

데스크톱 앱에서는 전역 단축키(`⌘⇧O` 호출, `⌘⇧D`/`⌘⇧M` 클립보드 해독·검수), 바탕화면 캐릭터, 항상 위 고정, 새 창으로 열기, 로그인 시 자동 실행을 쓸 수 있습니다.

---

## 폴더 구조

```text
officelang/
├── server.py              로컬 서버: API 라우팅, 보안 검사, 실행 진입점
├── check_setup.py         연동 준비 상태 점검
├── core/                  핵심 모듈
│   ├── assistant.py       AI 비서 (말 → 도구 선택·검증·실행)
│   ├── analyzer.py        속뜻 해독·답장 검수 (룰 + AI 하이브리드, 무장애 대체 답변)
│   ├── minefield_rules.py 지뢰 표현 룰 25종
│   ├── mailcoach.py       새 메일 쓰기 코치 (To/CC/BCC·호칭 순서·말머리·첨부·서명)
│   ├── mailfilter.py      광고·자동 발송 메일 분류, 차단/허용 규칙
│   ├── mailresearch.py    답장 근거 자료 검색 (드라이브·이전 메일·캘린더 충돌)
│   ├── calendar_service.py 일정 추출·저장, Google 캘린더 합치기
│   ├── briefing.py        아침 브리핑 생성·스케줄러·미리보기
│   ├── meeting.py         회의 요약
│   ├── transcriber.py     녹음 파일 변환 작업 관리 (Whisper 별도 프로세스)
│   ├── drive_organizer.py 드라이브 정리 계획·적용·되돌리기
│   ├── link_library.py    링크 자료함 (본문 읽기·요약·카테고리·태그)
│   ├── google_service.py  Google OAuth(PKCE)·Gmail·드라이브·캘린더
│   ├── slack_service.py   Slack OAuth·Bot Token·웹훅, Discord 웹훅
│   ├── glossary.py        회사어 사전
│   ├── acp_manager.py     구독 AI 엔진 연결·로그인
│   └── ai_provider.py, prompts.py, schemas.py, presets.py
├── engines/               Claude·Kiro·Codex 엔진 (ACP, JSON-RPC 2.0)
├── tools/stt_worker.py    녹음 → 글자 (.venv-stt의 Python으로 실행)
├── electron/              데스크톱 앱 (창·트레이·단축키·알림·바탕화면 캐릭터)
├── static/                앱 화면(index.html), 소개 페이지, CSS, JS, 캐릭터 애니메이션
├── docs/                  기획서, 설계서, 연동·디자인 가이드, 보고서 PDF
└── tests/                 자동 테스트 (170개)
```

---

## API 요약

로컬 서버는 `127.0.0.1`에서만 열리고, 허용된 호스트·출처의 `application/json` POST만 받습니다(녹음 변환만 `audio/wav`).

| 분류 | 경로 |
|---|---|
| 상태 | `GET /api/health`, `GET /api/features`, `GET /api/presets`, `GET /api/stt/status` |
| 할 일·주소록·관심 뉴스 | `GET·POST /api/todos`, `POST /api/todos/update`, `DELETE /api/todos/{id}`, `GET·POST /api/contacts`, `POST /api/contacts/analyze`, `DELETE /api/contacts/{email}`, `GET /api/news`, `POST /api/news/refresh`, `POST·DELETE /api/news/interests` |
| AI 비서 | `POST /api/assistant`, `GET·DELETE /api/chats`, `GET·DELETE /api/chats/{id}` |
| 해독·검수 | `POST /api/decode`, `POST /api/check-draft`, `POST /api/scan`, `POST /api/convert-channel`, `GET /api/glossary` |
| 메일 | `GET /api/mail/list`, `POST /api/mail/draft`, `POST /api/mail/rules`, `POST /api/mail/send`, `POST /api/mail/read`, `POST /api/mail-coach` |
| 캘린더 | `GET·POST /api/calendar/events`, `POST /api/calendar/events/update`, `DELETE /api/calendar/events/{id}`, `POST /api/calendar/extract` |
| 브리핑 | `GET /api/briefing/latest`, `GET /api/briefing/preview`, `POST /api/briefing/generate`, `POST /api/briefing/settings`, `POST /api/briefing/ack` |
| 회의 | `GET /api/meetings`, `POST /api/meetings/summarize`, `POST /api/meetings/transcribe`(WAV 원본), `GET /api/meetings/transcribe/{id}`, `DELETE /api/meetings/{id}` |
| 링크 자료함 | `GET·POST /api/links`, `POST /api/links/update`, `POST /api/links/regroup`, `POST /api/links/regroup/undo`, `DELETE /api/links/{id}` |
| 드라이브 | `GET /api/drive/files`, `GET /api/drive/read/{id}`, `POST /api/drive/organize/apply`, `POST /api/drive/organize/undo`, `GET /api/drive/organize/status` |
| 연동 | `/api/google/*`, `/api/slack/*`, `/api/engines/*` |

---

## 테스트

```bash
python3 -m unittest discover -s tests
```

단위·API·통합 테스트 170개입니다. 기획서의 메일 쓰기 예시 3건, AI 출력 검증, 광고 분류, 자료 검색 관련성, 캘린더 합치기, 브리핑 스케줄, 녹음 변환 작업 흐름을 포함합니다.
