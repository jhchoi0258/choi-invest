# 📱 PC가 꺼져 있어도 하루 4회 자동 업데이트되는 스마트폰 웹앱 만들기 (초보자 5분 완벽 가이드)

집 PC 전원을 완전히 꺼 두어도 **GitHub 무료 클라우드 서버**가 매일 4번(`07:30 · 12:15 · 16:10 · 22:00`) 대신 시세·수급·뉴스·Gemini AI 브리핑을 수집해 스마트폰 전용 웹앱을 갱신하고 텔레그램 알림까지 보내주는 설정 방법입니다.

어려운 명령어는 제가 이미 모두 세팅해 두었으니, 아래 순서대로 클릭만 따라 하시면 됩니다!

---

## 1단계. GitHub 무료 회원가입 및 빈 저장소 만들기 (1분)

1. 웹 브라우저에서 **[https://github.com/](https://github.com/)** 에 접속해 무료 회원가입 및 로그인을 합니다(이미 계정이 있으면 바로 로그인).
2. 로그인 후 오른쪽 위 **`+` 버튼 → `New repository`** 를 누릅니다(또는 바로 **[https://github.com/new](https://github.com/new)** 접속).
3. 딱 두 가지만 확인하고 만듭니다:
   - **Repository name (저장소 이름):** 영문으로 짧게 입력 (예: `my-invest`)
   - **공개 여부:** **`Public`** 선택 *(GitHub 무료 요금제에서 스마트폰 웹사이트 호스팅인 GitHub Pages를 무료로 쓰려면 Public이어야 합니다. 개인 API 키와 계좌 파일은 업로드에서 원천 차단되어 안전합니다.)*
   - 나머지 체크박스(`Add a README file` 등)는 **아무것도 체크하지 말고** 맨 아래 초록색 **`[Create repository]`** 버튼을 클릭합니다.
4. 다음 화면 상단 박스(`Quick setup`)에 적힌 주소 **`https://github.com/내아이디/my-invest.git`** 옆의 **복사 아이콘(📋)**을 눌러 주소를 복사합니다.

---

## 2단계. 원클릭 업로드 마법사 실행하기 (30초)

1. 프로그램 폴더(`outputs\investment_direction_program`) 안에 만들어 둔 **`cloud_github_upload.bat`** 파일을 **더블클릭**합니다.
2. 파란 안내 창이 뜨면 방금 복사한 주소(`https://github.com/내아이디/my-invest.git`)를 **마우스 우클릭(붙여넣기)** 하고 **`Enter`** 키를 누릅니다.
3. 처음 한 번 **GitHub 로그인 팝업창**이 뜨면 파란색 **`[Sign in with your browser]`** 버튼을 누르고 브라우저에서 **`[Authorize]`(승인)** 만 눌러주면 2초 만에 업로드가 끝납니다!
4. 업로드가 끝나면 마법사가 자동으로 다음 3단계·4단계 설정 페이지를 웹 브라우저에 띄워줍니다.

---

## 3단계. 클라우드 비밀 금고(Secrets)에 API 키 넣어주기 (2분)

업로드 마법사가 자동으로 열어준 **`Settings → Secrets and variables → Actions`** 페이지에서 진행합니다.
*(직접 들어가실 때는 저장소 상단 메뉴 `Settings` → 왼쪽 메뉴 아래쪽 `Secrets and variables` → `Actions` 클릭)*

1. 오른쪽 초록색 **`[New repository secret]`** 버튼을 누릅니다.
2. **`Name` 칸에는 아래 영문 이름을 정확히 복사해 넣고, `Secret` 칸에는 보유하신 키를 붙여넣은 뒤 `[Add secret]`**을 누릅니다.
   *(전부 다 넣지 않으셔도 됩니다! 아래 핵심 키만 넣어도 아주 잘 돌아갑니다.)*

| Name 칸에 복사해 넣을 이름 | Secret 칸에 넣을 값 | 중요도 |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Google AI Studio에서 받은 Gemini 무료 키 | ⭐ 강력 추천 |
| `FRED_API_KEY` | 미국 연준(FRED) 32자리 키 | ⭐ 필수 권장 |
| `OPENDART_API_KEY` | 한국 전자공시(OpenDART) 키 | ⭐ 필수 권장 |
| `ECOS_API_KEY` | 한국은행(ECOS) 키 | 권장 |
| `NAVER_CLIENT_ID` | 네이버 뉴스 검색 Client ID | 권장 |
| `NAVER_CLIENT_SECRET` | 네이버 뉴스 검색 Client Secret | 권장 |
| `KIS_APP_KEY` | 한국투자증권 App Key (외인·기관 실시간 수급용) | 선택 |
| `KIS_APP_SECRET` | 한국투자증권 App Secret | 선택 |
| `FINNHUB_API_KEY` | Finnhub 미국 시세·기업뉴스 키 | 선택 |
| `TELEGRAM_BOT_TOKEN` | 텔레그램 봇 토큰 (PC 꺼져 있을 때도 알림 수신) | 선택 |
| `TELEGRAM_CHAT_ID` | 텔레그램 숫자 채팅 ID | 선택 |

---

## 4단계. 스마트폰 웹사이트 스위치 켜고 첫 실행하기 (1분)

1. 마법사가 함께 열어준 **`Settings → Pages`** 페이지로 이동합니다. *(왼쪽 메뉴의 `Pages` 클릭)*
2. 가운데 **`Build and deployment`** 아래의 **`Source`** 드롭다운(`Deploy from a branch`라고 되어 있음)을 클릭해 **`GitHub Actions`** 로 바꿉니다. *(별도 저장 버튼 없이 바꾸는 즉시 적용됩니다!)*
3. 이제 저장소 맨 위 상단 메뉴에서 **`▶️ Actions`** 탭을 클릭합니다.
4. 왼쪽 목록에서 **`Daily Mobile Investment Dashboard Publish`** 를 클릭하고, 오른쪽의 **`[Run workflow]` → 초록색 `[Run workflow]`** 버튼을 한 번 눌러줍니다.
5. 약 **1~2분** 기다리면 노란색 회전 아이콘이 **초록색 체크(✅)** 로 바뀌면서 스마트폰 웹앱 발행이 완료됩니다!

---

## 5단계. 내 스마트폰 바탕화면에 ‘전용 앱’으로 설치하기 (30초)

이제 스마트폰에서 아래 주소를 엽니다:
> **`https://내GitHub아이디.github.io/저장소이름/`** *(예: `https://choij123.github.io/my-invest/`)*

- **아이폰 (Safari 브라우저로 접속):** 화면 하단 가운데 **`공유 버튼(네모 위 화살표 ⬆️)`** → 아래로 조금 내려 **`[홈 화면에 추가]`** → **`[추가]`** 터치!
- **갤럭시/안드로이드 (Chrome 브라우저로 접속):** 오른쪽 위 **`점 3개(⋮) 메뉴`** → **`[홈 화면에 추가]` (또는 `앱 설치`)** → **`[설치]`** 터치!

이제 스마트폰 바탕화면에 전용 아이콘이 생기며, **집 PC가 완전히 꺼져 있어도 하루 4번(`07:30 · 12:15 · 16:10 · 22:00`) 자동으로 최신 전망·수급·뉴스가 업데이트**됩니다!
