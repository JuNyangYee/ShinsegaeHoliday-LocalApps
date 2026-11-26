# 신세계 위시풀 홀리데이 현장 장비

관리자 PC에서 실행하는 Windows 앱입니다. 관리자페이지와 현장 앱은 Firebase로 통신합니다.

## 실행

1. Windows에 Node.js 22.9 이상과 Python 3.11 이상을 설치합니다. 프린터 드라이버 설치 파일과 한국어 설명서는 `installers`에 있습니다.
2. `run.bat`을 실행합니다. 처음 실행할 때 `setup.bat`이 Python 가상 환경과 Node 패키지를 설치하고 `.env`를 만듭니다. 이후에는 같은 배치 파일로 시작합니다.
3. 수동 실행 시 Firebase 운영자 비밀번호를 콘솔에 입력합니다. Windows 로그인 때마다 자동 실행하려면 앱을 계속 둘 폴더에서 `startup-setup.bat`을 한 번 실행합니다. 의존성을 설치하고, 입력한 비밀번호를 현재 Windows 사용자 계정으로 암호화해 보관하고, 시작프로그램에 바로가기를 등록합니다. 같은 세션에서 `run.bat`을 다시 열어도 앱은 하나만 실행됩니다.
4. WishKiosk에서 사용하는 별도 리더 브리지 `puuvilla-hand-bridge`를 리더가 연결된 PC에서 실행합니다. 기본 주소는 `ws://127.0.0.1:8767`입니다. 다른 PC에 있다면 `.env`의 `DESK_READER_WS`를 변경합니다. 브리지가 늦게 시작되면 앱이 다시 연결합니다.

다른 PC로 옮길 때는 배포 ZIP 전체를 풀고 그 PC의 운영용 Windows 계정에서 `startup-setup.bat`을 실행합니다. 비밀번호 변경 또는 앱 폴더 이동 시에도 같은 파일로 등록을 갱신합니다. 자동 실행을 해제하려면 `shell:startup` 폴더에서 `Shinsegae Holiday LocalApps` 바로가기를 삭제합니다.

## 태그 확인

WishKiosk와 같은 `tag_on`, `tag_off`, `boot`, `status.tag` 메시지를 처리합니다. 태그를 올리면 `main-interaction/status/local-apps/nfc`에 물리 태그 번호 `tagId`와 서버 시각 `updatedAt`을 저장합니다. 태그가 올라가 있는 동안 반복되는 상태 메시지는 한 번만 기록합니다. 태그를 떼었다가 다시 올리면 시각을 갱신합니다. 필요하면 `DESK_MIN_RSSI`로 약한 신호를 제외할 수 있습니다.

## 대기 영수증

관리자페이지의 **대기 확인**에서 대기번호나 전체 전화번호를 조회하고 원하는 번호 옆 **영수증 출력**을 누릅니다. 같은 전화번호에 여러 접수가 있으면 선택한 건만 출력합니다.

서버의 `POST /api/main/queue/receipt`는 운영자 인증 후 운영일과 세션 ID로 대기번호와 암호화된 고객 링크를 구합니다. `main-interaction/status/local-apps/print`의 출력 요청에는 `requestId`, `sessionId`, `day`, `index`, `language`, `waitingPath`, `status`, `updatedAt`이 들어갑니다. 전화번호는 프린터에 전달하지 않습니다.

제목·대기번호 숫자·QR 안내는 세션 언어에 맞는 글꼴을 앱의 `assets` 폴더에서 직접 읽습니다. 한국어(`ko`)와 영어(`en`)는 `ShinsegaeSans-Bold.otf`, 중국어 간체(`cn`)는 Noto Sans SC(`receipt-sc.ttf`), 일본어(`jp`)는 Noto Sans JP(`receipt-jp.ttf`)를 사용합니다. 모든 폰트는 앱에 포함되어 있어 Windows에 별도로 설치할 필요가 없습니다. 언어가 없는 기존 세션은 한국어로 출력합니다. Noto 파일에는 영수증에 사용하는 글리프가 들어 있으며 라이선스는 `assets/Noto-OFL.txt`에 있습니다.

| 상태 | 현장 동작 |
|---|---|
| `queued` | 앱 연결을 기다립니다. 앞선 요청이 처리될 때까지 다음 요청은 대기 확인 화면에서 다시 시도할 수 있습니다. |
| `printing` | 앱 하나가 트랜잭션으로 요청을 확보해 한 장을 출력합니다. |
| `succeeded` | USB 전송을 마쳤고 직후 장치 상태 검사에서 오류가 없었습니다. |
| `failed` | 운영일 변경, 장비 연결 실패 등으로 출력 전 중단됐습니다. |
| `check-paper` | 전송 도중 중단됐거나 결과를 확정할 수 없습니다. 용지를 확인한 뒤 필요한 경우 직원이 재출력합니다. 출력 도중 앱이 종료됐다면 재실행 후 약 2분 이내에 이 상태로 복구합니다. |

포토부스의 BIXOLON SDK와 감열지용 로고를 사용하고, PickPod 영수증의 Python QR 생성 방식으로 출력합니다. 기본 인쇄 폭은 포토부스와 같은 512도트입니다. BK3-21 57mm 장비는 `.env`에서 `PRINT_WIDTH=432`로 설정합니다. 고객용 주소는 `WAITING_ORIGIN`으로 설정합니다.

## 현장 확인

- 인쇄 미리보기 생성은 `.venv\Scripts\python.exe receipt.py --preview`입니다. 결과는 `receipt-preview.png`입니다.
- 테스트 영수증 한 장은 `.venv\Scripts\python.exe receipt.py --test-print`로 출력합니다. 예를 들어 일본어 미리보기는 `.venv\Scripts\python.exe receipt.py --preview --language jp`입니다. 샘플도 운영 영수증과 같은 문구를 사용합니다. 샘플 번호는 37번이며 QR은 위시가든 공개 안내 페이지로 연결됩니다.
- 관리자페이지 저장소의 Hosting, `mainApi`, Firestore 규칙에 대응하는 변경을 배포한 뒤 운영 PC에서 사용합니다. 서버 연동 테스트는 데모 에뮬레이터에서 수행합니다.
