import { initializeApp } from "firebase/app";
import { getAuth, signInWithEmailAndPassword } from "firebase/auth";
import { doc, getFirestore, onSnapshot, serverTimestamp, setDoc } from "firebase/firestore";
import { connectReader } from "./nfc.mjs";
import { connectUsbReader } from "./usb-reader.mjs";
import { watchPrinter } from "./print-worker.mjs";
import { reportPrinterHealth } from "./printer-health.mjs";
import { localStation, ownerPath, registerStation } from "./printer-station.mjs";

async function main() {
  const hosting = "https://puvilla-wish-garden.web.app";
  const origin = new URL(process.env.WAITING_ORIGIN || "https://shinsegae-wishgarden.web.app");
  if (origin.protocol !== "https:" || origin.href !== origin.origin + "/")
    throw new Error("WAITING_ORIGIN에는 고객용 HTTPS 사이트 주소를 입력하세요.");
  const reader = new URL(process.env.DESK_READER_WS || "ws://127.0.0.1:8767");
  if (!["ws:", "wss:"].includes(reader.protocol)) throw new Error("DESK_READER_WS 주소를 확인하세요.");
  const minRssi = process.env.DESK_MIN_RSSI ? Number(process.env.DESK_MIN_RSSI) : null;
  if (minRssi !== null && !Number.isFinite(minRssi)) throw new Error("DESK_MIN_RSSI에는 숫자를 입력하세요.");
  const response = await fetch(hosting + "/__/firebase/init.json", { signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw Object.assign(new Error("Firebase 설정 조회 실패"), { retryable: response.status >= 500 || response.status === 429 });
  const app = initializeApp(await response.json());
  const auth = getAuth(app);
  await signInWithEmailAndPassword(auth, process.env.ADMIN_EMAIL || "holiday-admin@puvilla.com",
    process.env.ADMIN_PASSWORD || "");
  const db = getFirestore(app);
  const station = localStation();
  await registerStation(db, station, process.argv.includes("--register-printer"));
  const health = reportPrinterHealth(db, station);
  const stopPrinter = watchPrinter(db, origin, station.id, undefined, health.setListener);
  onSnapshot(doc(db, ownerPath), { includeMetadataChanges: true }, snapshot => {
    if (snapshot.metadata.fromCache || snapshot.metadata.hasPendingWrites || snapshot.get("stationId") === station.id) return;
    health.stop();
    stopPrinter();
    console.log("다른 PC로 영수증 장비가 교체되어 LocalApps를 종료합니다.");
    process.exit(0);
  }, error => console.error("영수증 PC 등록 상태 조회 실패:", error.code));
  const nfc = doc(db, "main-interaction/status/local-apps/nfc");
  const onTag = tagId => {
    setDoc(nfc, { tagId, updatedAt: serverTimestamp() })
      .then(() => console.log("태그 인식 저장됨"))
      .catch(error => console.error("태그 저장 실패:", error.code));
  };
  // Existing bridge installations keep listening. Both inputs can also be selected explicitly.
  const mode = process.env.NFC_INPUT || "auto";
  if (!["auto", "usb", "bridge"].includes(mode)) throw new Error("NFC_INPUT: auto, usb, bridge");
  if (mode !== "usb") connectReader(reader.href, onTag, minRssi);
  if (mode !== "bridge" && process.platform === "win32") {
    connectUsbReader(onTag, process.env.NFC_USB_DEVICE || "VID_0483&PID_5750", Number(process.env.NFC_RELEASE_MS || 2500));
  }
  const nfcServer = doc(nfc, "server", "current");
  async function reportNfcServer() {
    try {
      await setDoc(nfcServer, { updatedAt: serverTimestamp() });
    } catch (error) {
      console.error("NFC 서버 상태 보고 실패:", error.code);
    }
    setTimeout(reportNfcServer, 30000);
  }
  void reportNfcServer();
  console.log("Firebase 로그인 완료 · NFC와 영수증 출력 신호 대기");
}

main().catch(error => {
  console.error("시작 실패:", error.code || error.message);
  const networkUnavailable = error.retryable || error.name === "TimeoutError"
    || (error instanceof TypeError && error.message === "fetch failed") || error.code === "auth/network-request-failed";
  process.exit(networkUnavailable ? 75 : 1);
});
