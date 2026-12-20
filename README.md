# LED Bus Information Terminal

BITP는 단말기별 프리셋과 버스, 날씨, 에버라인, 도착 안내 음성을 BITMS에서 가져옵니다. 공공데이터 인증키와 Google Cloud 키는 BITMS 서버에만 설정합니다.

3.0.0부터 기존 2.x 단말기를 전환할 때도 `BITMS_URL`과 `BITMS_TOKEN`을 설정해야 합니다. 현재 버전은 [VERSION](VERSION)에 기록합니다. 변경을 커밋해 푸시할 때는 [버전 관리 규칙](AGENTS.md)에 따라 버전을 올립니다.

## Windows에서 실행

Python과 Tk를 설치한 환경에서 프로젝트 폴더를 엽니다. 최초 설치 시에만 아래 명령을 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

1. BITMS에서 단말기를 등록하고 재생할 화면과 순서를 설정합니다.
2. 로컬 `.env`의 `BITMS_URL`에 서버 주소를, `BITMS_TOKEN`에 해당 단말기의 인증 토큰을 입력합니다. 외부 서버에는 HTTPS 주소를 사용합니다.
3. BITMS와 에버라인 서버를 실행한 다음 `.\.venv\Scripts\python.exe main.py`를 실행합니다.

Windows에서는 224×64 LED 화면을 기본 4배 크기의 창으로 표시합니다. `BITP_SCALE`로 배율을 바꿀 수 있으며 Esc로 종료합니다. `BITP_DISPLAY=headless`는 창 없이 검증할 때 사용합니다.

BITMS의 버스 도착 화면에서 값2에 `무수막 방면`을 입력하면 `고진역입구 [29454] (무수막 방면)`처럼 표시하고 같은 문구를 음성에도 넣습니다. 괄호는 자동으로 붙습니다.

도착 화면을 표시할 때 ‘곧 도착’ 목록에 새로 들어온 차량만 안내합니다. 기준은 3정류장 이내이며, 첫 표시에서는 목록 전체를 새 도착으로 봅니다. 같은 차량이 계속 표시되면 반복하지 않습니다. 새 차량이 동시에 여러 대면 도착 순서대로 노선을 묶어 읽습니다. `BITP_TTS=0`으로 안내를 끌 수 있습니다. 음성이 없어도 화면은 계속 재생합니다.

운행 시간이 아닐 때도 `.\.venv\Scripts\python.exe -m modules.audio_manager 66 66-4`로 첫 활성 버스 화면의 안내를 현재 스피커에서 한 번 시험할 수 있습니다. 서버에 저장된 음성이 없으면 Google TTS 합성 요청이 발생합니다. 수동 시험에 `--minutes 5`를 붙이면 5분 후 도착 안내를 시험합니다.

## 라즈베리파이

단말기 설정은 위와 같습니다. Raspberry Pi에서는 RGB 매트릭스와 ALSA의 `aplay`를 사용합니다. 아래 설치 스크립트는 시스템 설정을 바꾸고 재부팅합니다.

```bash
sudo git clone https://github.com/suzukaotto/LED-Bus-Information-Terminal_BITP.git /usr/local/LED-Bus-Information-Terminal_BITP
sudo bash /usr/local/LED-Bus-Information-Terminal_BITP/installer.sh
```

## Requirements
* LED Matrix Pannel 64x32 p4 * 7
* SMPS 300W
* Raspberry Pi 4B
* Adafruit LED Matrix Hat
* BITMS 서버 주소와 단말기 인증 토큰
