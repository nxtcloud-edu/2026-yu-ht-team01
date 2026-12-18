# 오피스랭 · OfficeLang

첫 직장에서 마주치는 애매한 메시지, 어려운 답장, 놓치기 쉬운 일정을 챙겨 주는 데스크톱 AI 비서입니다. 키로에게 회사 메시지의 속뜻을 묻거나, “내일 오후 3시 회의 잡아줘”처럼 평소 말투로 일을 맡길 수 있어요.

**연성대학교 Team 01 · NXT CLOUD Kiro 해커톤 · 첫 직장 트랙**

[빠른 시작](#빠른-시작) · [주요 기능](#주요-기능) · [연동 설정](#연동-설정) · [프로젝트 보고서](docs/오피스랭_프로젝트_보고서.pdf)

![오피스랭 홈 화면. 호숫가의 3D 키로, 오늘 브리핑, 채팅 입력창과 업무 도구 모음](docs/images/officelang-home.webp)

## 키로와 함께 쓰는 업무 화면

홈에서 오늘 브리핑과 업무 도구를 확인하고, 키로에게 바로 말을 걸 수 있어요. 대화 중 **← 홈으로**를 눌러 호숫가로 돌아간 뒤 **대화 이어가기**로 같은 대화를 다시 열 수 있습니다.

서울의 일출과 일몰 시각에 맞춰 3D 태양이 이동하고 키로의 그림자 방향과 길이가 바뀝니다. 업무에 집중할 때는 **Esc** 또는 **펫으로 접기**를 눌러 바탕화면에 작은 키로만 남겨 둘 수 있어요.

<details>
<summary>밤 화면 보기</summary>

![밤이 되면 달빛으로 바뀌는 오피스랭 홈](docs/images/officelang-night.webp)

</details>

## 주요 기능

| 도구 | 할 수 있는 일 |
| --- | --- |
| 키로와 대화 | 문장으로 요청하면 답장 초안, 일정, 브리핑, 회의 요약 등 맞는 도구를 엽니다. |
| 답장 코치 | “오늘 중으로 한번 봐주세요”의 속뜻과 긴급도를 해석하고 상황에 맞는 답장을 제안합니다. |
| 메일 작성과 검수 | 받는 사람·참조·숨은참조 배치, 제목, 첨부 누락, 표현을 보내기 전에 점검합니다. |
| 캘린더 | 앱에서 추가한 일정을 Google 캘린더와 동기화합니다. 연결된 캘린더에서 수정 권한이 있는 일정은 오피스랭에서도 수정하거나 삭제할 수 있습니다. Google 쪽 변경은 앱이 백그라운드에서 확인합니다. |
| 오늘 브리핑 | 받은 메일, Slack 메시지와 오늘 일정을 모아 보여 줍니다. |
| 회의 녹음·요약 | 회의를 받아 적고 요약, 결정 사항, 할 일과 후속 일정으로 정리합니다. |
| 자료 정리 | Drive 쪽 문서를 찾아 초안에 참고하고, 링크 본문을 요약해 카테고리와 태그로 정리합니다. |

## 빠른 시작

데스크톱 앱을 실행하려면 **Python 3.10 이상**과 **Node.js 18 이상**이 필요합니다.

```bash
git clone https://github.com/nxtcloud-edu/2026-yu-ht-team01.git
cd 2026-yu-ht-team01/electron
npm ci
npm start
```

Electron이 빈 로컬 포트에 Python 서버를 띄우고, 앱을 종료할 때 서버도 함께 종료합니다. VS Code 터미널에서 창 대신 Electron 도움말이 보이거나 앱이 바로 종료되면 `env -u ELECTRON_RUN_AS_NODE npm start`로 실행하세요.

<details>
<summary>브라우저에서 실행하기</summary>

저장소 루트에서 Python 서버를 실행하세요.

```bash
python3 server.py
```

- [앱 열기](http://127.0.0.1:8787/)
- [서비스 소개 페이지](http://127.0.0.1:8787/landing)
- [캘린더만 열기](http://127.0.0.1:8787/?view=calendar&solo=1)

</details>

연동 전에도 기본 모드와 데모 데이터로 화면을 둘러볼 수 있습니다. 입력창에 “오늘 일정 알려줘”를 넣어 보세요.

## 연동 설정

| 연결 대상 | 설정 방법 |
| --- | --- |
| Claude · Kiro · Codex | 오른쪽 위 AI 상태 버튼에서 설치한 CLI 계정을 연결합니다. 마지막으로 선택한 엔진은 앱이 다시 시작될 때 재연결을 시도합니다. |
| Gmail · Drive · Google 캘린더 | Google Cloud에서 OAuth 클라이언트를 준비한 뒤 **연동 → Google**에서 로그인합니다. 일정 연동에는 Google Calendar API를 사용합니다. |
| Slack · Discord | Slack OAuth, 봇 토큰 또는 웹훅을 설정합니다. Discord는 웹훅으로 메시지를 보냅니다. |

```bash
python3 check_setup.py
```

로컬 연동 상태를 확인하는 명령입니다. OAuth 파일, 로그인 토큰과 작업 데이터는 각 환경에서 관리합니다. [연동 설정 가이드](docs/연동-설정-가이드.md)

<details>
<summary>선택 설치 · 녹음 파일 받아쓰기</summary>

```bash
python3 -m venv .venv-stt
.venv-stt/bin/pip install faster-whisper
```

Whisper 모델은 첫 변환 때 내려받으며, 녹음 파일 변환은 이 컴퓨터에서 처리합니다.

</details>

## 개발과 테스트

| 경로 | 역할 |
| --- | --- |
| [`server.py`](server.py) · [`core/`](core/) | 로컬 API, 업무 도구와 Google·Slack 연동 |
| [`engines/`](engines/) | Claude·Kiro·Codex를 ACP로 연결 |
| [`electron/`](electron/) | 데스크톱 창, 트레이, 단축키, 바탕화면 펫 |
| [`static/`](static/) | 앱 화면과 키로의 3D 모델, 조명, 애니메이션 |
| [`tests/`](tests/) | 단위·API·통합 테스트 |

```bash
python3 -m unittest discover -s tests
```

프로젝트 문서에서 기획과 구현 세부 내용을 볼 수 있습니다. [프로젝트 보고서](docs/오피스랭_프로젝트_보고서.pdf) · [기획 배경](docs/오피스랭_기획배경_설명서.pdf) · [설계서](docs/설계서.md)
