import { initializeApp } from "firebase/app";
import { getAuth, signInWithEmailAndPassword } from "firebase/auth";
import { doc, getFirestore, onSnapshot } from "firebase/firestore";
import { stationNfcWriter, trackNfcPresence } from "./nfc-presence.mjs";
import { connectUsbReader } from "./usb-reader.mjs";
import { watchPrinter } from "./print-worker.mjs";
import { reportPrinterHealth } from "./printer-health.mjs";
import { localStation, ownerPath, registerStation } from "./printer-station.mjs";

async function main() {
  const hosting = "https://puvilla-wish-garden.web.app";
  const origin = new URL(process.env.WAITING_ORIGIN || "https://shinsegae-wishgarden.web.app");
  if (origin.protocol !== "https:" || origin.href !== origin.origin + "/")
    throw new Error("WAITING_ORIGIN에는 고객용 HTTPS 사이트 주소를 입력하세요.");
  const response = await fetch(hosting + "/__/firebase/init.json", { signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw Object.assign(new Error("Firebase 설정 조회 실패"), { retryable: response.status >= 500 || response.status === 429 });
  const app = initializeApp(await response.json());
  const auth = getAuth(app);
  await signInWithEmailAndPassword(auth, process.env.ADMIN_EMAIL || "holiday-admin@puvilla.com",
    process.env.ADMIN_PASSWORD || "");
  const db = getFirestore(app);
  const station = localStation();
  await registerStation(db, station, process.argv.includes("--register-printer"));
  const presence = trackNfcPresence(stationNfcWriter(db, station.id));
  const health = reportPrinterHealth(db, station);
  const stopPrinter = watchPrinter(db, origin, station.id, undefined, health.setListener);
  onSnapshot(doc(db, ownerPath), { includeMetadataChanges: true }, snapshot => {
    if (snapshot.metadata.fromCache || snapshot.metadata.hasPendingWrites || snapshot.get("stationId") === station.id) return;
    presence.stop();
    health.stop();
    stopPrinter();
    console.log("다른 PC로 영수증 장비가 교체되어 LocalApps를 종료합니다.");
    process.exit(0);
  }, error => console.error("영수증 PC 등록 상태 조회 실패:", error.code));
  if (process.platform === "win32") {
    connectUsbReader(presence.update, process.env.NFC_USB_DEVICE || "VID_0483&PID_5750", Number(process.env.NFC_RELEASE_MS || 2500));
  }
  console.log("Firebase 로그인 완료 · NFC와 영수증 출력 신호 대기");
}

main().catch(error => {
  console.error("시작 실패:", error.code || error.message);
  const retryableStartup = error.retryable || error.name === "TimeoutError"
    || ["unavailable", "deadline-exceeded", "aborted", "resource-exhausted"].includes(error.code)
    || (error instanceof TypeError && error.message === "fetch failed") || error.code === "auth/network-request-failed";
  process.exit(retryableStartup ? 75 : 1);
});
