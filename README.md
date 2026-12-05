# 신세계 위시풀 홀리데이 현장 장비

관리자 PC에서 실행하는 Windows 앱입니다. 관리자페이지와 현장 앱은 Firebase로 통신합니다.

## 실행

Windows 운영 PC에서 `git clone https://github.com/JuNyangYee/ShinsegaeHoliday-LocalApps.git`으로 내려받은 뒤, 폴더 안의 배치 파일을 실행합니다.

1. **`setup.bat`** — 최초 설치. Node.js 24.12 이상과 Python 3.11 이상을 확인하고 필요한 런타임을 설치합니다. WinGet을 우선 사용하고, WinGet 설치가 불가능한 x64 PC에서는 공식 설치 파일의 SHA256을 검증한 뒤 실행합니다. 이어 Python 가상환경, Python·npm 패키지, BIXOLON 드라이버와 `.env`를 준비합니다. 드라이버 설치 창이 열리면 모델과 USB 포트를 선택합니다. 처음 입력한 Firebase 운영자 비밀번호는 현재 Windows 계정으로 암호화해 저장합니다.
2. **`run.bat`** — 수동 실행. 같은 Windows 세션에서는 앱 하나만 실행됩니다.
3. **`startup-setup.bat`** — 자동 실행이 필요한 운영 계정에서 한 번 실행합니다. 현재 사용자의 시작프로그램 폴더에 바로가기를 등록하여 다음 Windows 로그인부터 앱을 시작합니다.

수동·자동 실행 시 운영 계정의 Git으로 `origin/main`을 받아 최신 커밋으로 이동한 뒤 앱을 시작합니다. 네트워크 응답은 최대 20초 기다립니다. GitHub에 연결할 수 없거나, 작업 중인 변경이나 브랜치 분기가 있으면 현재 설치본을 실행합니다. 비공개 저장소는 운영 계정에 GitHub 읽기 권한과 Git 인증이 저장되어 있어야 합니다. 업데이트에 새 의존성이나 드라이버가 포함되면 `setup.bat`을 다시 실행합니다.

`run.bat`과 Windows 로그인 자동 실행은 Firebase 연결이나 Firestore 장비 등록이 일시적으로 실패하면 15초 후 다시 시작합니다. 공유기가 늦게 켜져도 연결이 복구될 때까지 재시도합니다. 비밀번호, 접근 권한 또는 등록 PC가 맞지 않으면 오류를 표시하고 종료합니다. PC를 교체하는 `register-printer.bat`은 한 번만 실행을 시도합니다.

비밀번호를 바꿀 때는 `setup.bat -ResetPassword`를 실행합니다. 폴더를 옮긴 뒤에는 `startup-setup.bat`으로 바로가기를 갱신합니다. 자동 실행을 해제하려면 `shell:startup` 폴더에서 `Shinsegae Holiday LocalApps` 바로가기를 삭제합니다.

LocalApps는 USB 키보드형 리더를 사용합니다. Windows Raw Input에서 `NFC_USB_DEVICE`와 일치하는 장치의 키만 처리합니다. 기본값은 현장 리더의 `VID_0483&PID_5750`입니다. 한/영 전환과 창 포커스에 관계없이 태그를 읽습니다. 리더의 키 입력은 Windows에서 포커스를 둔 앱에도 전달됩니다.

## 태그 확인

LocalApps는 시작 직후와 이후 약 30초마다 `main-interaction/status/local-apps/nfc/server/current`의 `updatedAt`을 서버 시각으로 기록합니다. 관리자 홈과 NFC 등록 화면은 마지막 보고 후 90초가 지나면 ‘NFC 서버 응답 없음’을 표시합니다. 이 상태는 로컬 서버와 Firestore 사이의 통신 상태입니다.

현재 태그는 `main-interaction/status/local-apps/nfc`의 `tagId`(대문자 16진수 또는 `null`)와 `updatedAt`(서버 시각)으로 보고합니다. 앱 시작 시 이전 실행의 잔류 태그를 비웁니다. USB 입력이 `NFC_RELEASE_MS`(기본 2500ms) 동안 끊기면 제거로 판단해 비우고, 같은 태그가 계속 들어오는 동안에는 인식 시각을 유지합니다. 2.5초 안에 떼었다 같은 태그를 다시 올리면 한 번으로 처리될 수 있습니다.

연결이 복구되면 현재 등록 PC인지 확인하고 최신 인식 상태를 보고합니다. 태그를 올리거나 떼는 작업은 `main-interaction/nfc/id/{tagId}`의 고객 연결을 변경하지 않습니다.

## 대기 영수증

관리자페이지의 **대기 확인**에서 대기번호나 전체 전화번호를 조회하고 원하는 번호 옆 **영수증 출력**을 누릅니다. 같은 전화번호에 여러 접수가 있으면 선택한 건만 출력합니다.

서버의 `POST /api/main/queue/receipt`는 운영자 인증 후 운영일과 세션 ID로 대기번호와 암호화된 고객 링크를 구합니다. `main-interaction/status/local-apps/print`의 출력 요청에는 `requestId`, `sessionId`, `day`, `index`, `language`, `waitingPath`, `status`, `updatedAt`이 들어갑니다. 전화번호는 프린터에 전달하지 않습니다.

제목·대기번호 숫자·QR 안내는 세션 언어에 맞는 글꼴을 앱의 `assets` 폴더에서 직접 읽습니다. 한국어(`ko`)와 영어(`en`)는 `ShinsegaeSans-Bold.otf`, 중국어 간체(`cn`)는 Noto Sans SC(`receipt-sc.ttf`), 일본어(`jp`)는 Noto Sans JP(`receipt-jp.ttf`)를 사용합니다. 모든 폰트는 앱에 포함되어 있어 Windows에 별도로 설치할 필요가 없습니다. 언어가 없는 기존 세션은 한국어로 출력합니다. Noto 파일에는 영수증에 사용하는 글리프가 들어 있으며 라이선스는 `assets/Noto-OFL.txt`에 있습니다.

로컬 앱은 로그인 후 `main-interaction/status/local-apps/print` 한 문서에 Firestore `onSnapshot` 리스너를 연결합니다. 서버가 확인한 최초 스냅샷과 이후 변경에서 `queued` 요청을 처리합니다. 빈 문서나 처리 완료 상태에서는 다음 변경이 올 때까지 대기합니다. 앱이 중단된 경우에 대비해 `printing` 요청에만 한 번의 복구 타이머를 둡니다.

장비 상태는 `main-interaction/status/local-apps/print/device/current`, 등록 PC는 `main-interaction/status/local-apps/print/owner/current` 문서를 사용합니다. 앱은 약 30초마다 Windows에서 실제 연결된 BIXOLON USB 장치를 검사하고 실행 상태, 출력 리스너 연결 상태, USB 인식 결과, 서버 시각을 기록합니다. 관리자페이지는 이 문서를 구독해 두 상태를 보여 주며 90초간 보고가 없으면 서버를 ‘응답 없음’, 프린터를 ‘확인 불가’로 표시합니다. 용지·커터 상태는 실제 출력 시 BIXOLON SDK로 확인합니다.

경로 전환 시에는 새 경로를 허용하는 서버 규칙과 관리자페이지를 먼저 배포한 뒤 기존 LocalApps를 종료하고 업데이트합니다. 새 등록 문서가 없는 첫 실행에서는 기존 `print-owner`를 확인합니다. 같은 PC는 자동으로 이전하며, 다른 PC는 명시적으로 교체해야 합니다. 최초 등록 트랜잭션에서 새 두 문서를 기록하고 기존 `print-owner`와 `print-device` 문서를 함께 제거합니다. 최근 출력이 진행 중이면 이전을 보류합니다. 이전 중에도 `print`의 대기 요청과 `requests/{requestId}` 기록은 유지됩니다.

**출력 PC 교체** — 최초 PC는 `run.bat`으로 자동 등록됩니다. 새 PC에서는 `setup.bat`을 마친 뒤 `register-printer.bat`을 한 번 실행하세요. 등록과 동시에 관리자 화면의 PC 이름과 장치 상태가 새 PC 값으로 교체됩니다. 연결 중인 이전 앱은 종료되고, 이전 PC가 나중에 부팅돼도 출력 권한을 다시 가져오지 않습니다. 대기 중인 출력 요청은 새 PC가 이어받습니다. 출력 중에는 교체를 보류하며, 기존 PC가 출력 도중 멈춘 경우에는 2분 후 용지 확인 상태로 넘길 수 있습니다. 새 PC의 자동 시작은 `startup-setup.bat`으로 등록합니다.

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
