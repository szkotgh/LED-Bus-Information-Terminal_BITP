# LED Bus Information Terminal

BITP는 단말기에 지정된 화면 프리셋과 버스, 날씨, 에버라인, 도착 안내 음성을 BITMS에서 가져옵니다. 공공데이터 인증키와 Google Cloud 키는 BITMS 서버에만 설정합니다.

3.0.0부터 기존 2.x 단말기를 전환할 때도 `BITMS_URL`과 `BITMS_TOKEN`을 설정해야 합니다. 현재 버전은 [VERSION](VERSION)에 기록합니다. 변경을 커밋해 푸시할 때는 [버전 관리 규칙](AGENTS.md)에 따라 버전을 올립니다.

## Windows에서 실행

Python과 Tk를 설치한 환경에서 프로젝트 폴더를 엽니다. 최초 설치 시에만 아래 명령을 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

1. BITMS에서 단말기를 등록합니다. **화면 관리**에서 프리셋을 만들고 **화면 배포**에서 단말기를 선택해 연결합니다. 프리셋 하나를 여러 단말기에서 함께 쓸 수 있습니다.
2. 로컬 `.env`의 `BITMS_URL`에 서버 주소를, `BITMS_TOKEN`에 해당 단말기의 인증 토큰을 입력합니다. 외부 서버에는 HTTPS 주소를 사용합니다.
3. BITMS와 에버라인 서버를 실행한 다음 `.\.venv\Scripts\python.exe main.py`를 실행합니다.

Windows에서는 224×64 LED 화면을 기본 4배 크기의 창으로 표시합니다. `BITP_SCALE`로 배율을 바꿀 수 있으며 Esc로 종료합니다. `BITP_DISPLAY=headless`는 창 없이 검증할 때 사용합니다.

BITP 3.2.0과 배포 기능이 있는 BITMS를 함께 사용하면 **수정만 진행**으로 저장한 화면은 다음 부팅이나 배포 때 적용됩니다. **즉시 배포**를 선택하면 현재 화면과 안내 음성을 중단하고 갱신 문구를 5초 표시합니다. 이어 기존 15초 준비 화면에서 프리셋과 관련 데이터를 다시 받아 처음부터 재생합니다. 실행 중 버스, 날씨, 에버라인 정보는 계속 갱신됩니다.

BITMS의 버스 정류소 도착 정보 화면에서 **정류소 부가설명**(값2)에 `무수막 방면`을 입력하면 `고진역입구 [29454] (무수막 방면)`처럼 표시하고 같은 문구를 음성에도 넣습니다. 괄호는 자동으로 붙습니다.

버스 도착정보는 현재 재생 중인 화면과 관계없이 활성 프리셋의 정류소 ID별로 백그라운드에서 갱신합니다. BITP 3.4.1부터 조회 성공 또는 실패 후 60초 뒤에 다음 조회를 시작합니다. 같은 정류소를 여러 화면에서 사용해도 조회 결과를 공유합니다.

버스 정류소 도착 정보 화면이 5초 이상 이어지고 ‘곧 도착’ 목록에 버스가 있으면 안내를 시작합니다. 같은 화면을 연속으로 반복하면 표시 시간이 이어집니다. 3정류장 이내 노선을 도착 예정 순으로 최대 4개씩 묶어 30초마다 읽습니다. 화면을 벗어나면 음성을 즉시 중단합니다. 다시 진입한 경우에도 화면이 표시된 지 5초, 마지막 안내 시작부터 30초가 모두 지나야 재생됩니다. `BITP_TTS=0`으로 안내를 끌 수 있습니다. 음성이 없어도 화면은 계속 재생합니다.

운행 시간이 아닐 때도 `.\.venv\Scripts\python.exe -m modules.audio_manager 66 66-4`로 첫 활성 버스 화면의 안내를 현재 스피커에서 한 번 시험할 수 있습니다. 서버에 저장된 음성이 없으면 Google TTS 합성 요청이 발생합니다. 수동 시험에 `--minutes 5`를 붙이면 5분 후 도착 안내를 시험합니다.

3.5.1부터 버스 화면을 반복하거나 다른 화면을 표시하고 돌아오면 하단 ‘곧도착’ 목록이 마지막 위치부터 움직입니다. 표시할 문구가 바뀌거나 프리셋을 새로 배포하면 처음부터 표시합니다.

## 단말기 상태와 화면 열람

3.5.0부터 상태 정보는 별도 서비스인 BITP Daemon이 전송합니다. 데몬의 `SERVER_URL`과 `AUTH_TOKEN`은 각각 BITP의 `BITMS_URL`과 `BITMS_TOKEN`과 같게 설정합니다.

BITMS에서 단말기를 선택해 화면을 열람하면 BITP가 현재 화면 한 장을 보내고, 이후에는 바뀐 화면만 초당 최대 30장 전송합니다. 마지막 열람자가 탭을 숨기거나 닫으면 전송을 멈춥니다. 화면 열람을 지원하는 BITMS를 먼저 업데이트하세요.

3.6.0부터 화면 열람 중 BITMS가 요청하면 BITP가 기존 화면 연결로 서버 왕복 시간(T2S Ping)을 측정합니다. 정지 화면에서도 동작하며 별도 설정은 필요하지 않습니다. 상태 확인 화면의 T2S Ping은 별도 데몬 연결에서 측정됩니다.

### 화면 열람 소리

3.7.0부터 화면 열람의 스피커 버튼으로 단말기 소리를 들을 수 있습니다. 열람자가 소리를 켰을 때만 출력을 읽고 모노 Opus(목표 24 kbps)로 한 번 인코딩해 각 브라우저로 전송합니다. 마지막 청취자가 나가거나 음소거하면 캡처와 인코딩을 중단합니다. 마이크는 사용하지 않습니다.

- `BITP_LIVE_AUDIO=auto`가 기본값입니다. Windows에서는 WASAPI 루프백을 사용합니다. 라즈베리파이에서는 BITP 실행 계정이 접근할 수 있는 PulseAudio 또는 PipeWire-Pulse 기본 출력의 모니터를 사용합니다. 다른 프로그램의 소리도 들으려면 같은 출력으로 재생해야 합니다.
- 출력 서버에 접근할 수 없는 ALSA 환경에서는 재생 중인 BITP 안내 음성만 현재 위치부터 전송합니다. 이 동작을 강제하려면 `BITP_LIVE_AUDIO=bitp`를 지정합니다. `BITP_LIVE_AUDIO=0`은 화면만 전송합니다.
- 기존 라즈베리파이에서는 64비트 OS와 Python 3.10 이상을 권장합니다. `sudo apt install pulseaudio-utils`로 출력 모니터 도구를 설치하고 BITP를 실행하는 Python 환경에서 `python3 -m pip install -r requirements.txt`를 실행한 뒤 서비스를 재시작합니다. `aiortc`가 없는 기존 환경에서도 화면 열람은 유지됩니다.
- 다른 네트워크에서 열람할 때는 BITMS의 `AUDIO_ICE_SERVERS` 설정을 확인합니다.

## 텍스트 출력 색상

BITP 3.3.0부터 **텍스트 출력** 문구에 `c0;`부터 `c9;`까지 사용할 수 있습니다. 코드는 다음 코드나 줄 끝까지 적용됩니다. 다음 줄은 흰색으로 시작합니다. 색상 코드는 화면에 표시되지 않으며 스크롤 길이에도 포함되지 않습니다.

```text
c0;66번 c4;66-4번 c9;곧 도착
고진역입구
```

| 코드 | 색상 | 코드 | 색상 |
| --- | --- | --- | --- |
| `c0;` | 빨강 | `c5;` | 자홍 |
| `c1;` | 초록 | `c6;` | 주황 |
| `c2;` | 파랑 | `c7;` | 보라 |
| `c3;` | 노랑 | `c8;` | 분홍 |
| `c4;` | 청록 | `c9;` | 흰색 |

## 라즈베리파이

단말기 설정은 위와 같습니다. Raspberry Pi에서는 RGB 매트릭스와 ALSA의 `aplay`를 사용합니다. 아래 설치 스크립트는 시스템 설정을 바꾸고 재부팅합니다.

BITP 3.4.0부터 기본값 `BITP_CONTROL_PANEL=0`에서는 부팅 때 제어판 연결을 회색으로 ‘건너뜀’ 표시합니다. Arduino 직렬 포트를 열지 않으며 전원·음성 스위치, LED와 릴레이를 제어하지 않습니다. 안내 음성 재생은 `BITP_TTS`로 별도 설정합니다. 제어판을 다시 사용하려면 전원 스위치와 직렬 포트 권한을 확인한 다음 `.env`에서 `BITP_CONTROL_PANEL=1`로 설정하고 서비스를 재시작합니다.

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
