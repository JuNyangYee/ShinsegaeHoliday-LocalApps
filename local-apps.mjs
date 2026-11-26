import { initializeApp } from "firebase/app";
import { getAuth, signInWithEmailAndPassword } from "firebase/auth";
import { doc, getFirestore, serverTimestamp, setDoc } from "firebase/firestore";
import { connectReader } from "./nfc.mjs";
import { watchPrinter } from "./print-worker.mjs";
import { reportPrinterHealth } from "./printer-health.mjs";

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
  const health = reportPrinterHealth(db);
  watchPrinter(db, origin, undefined, health.setListener);
  const nfc = doc(db, "main-interaction/status/local-apps/nfc");
  connectReader(reader.href, tagId => {
    setDoc(nfc, { tagId, updatedAt: serverTimestamp() })
      .then(() => console.log("태그 인식 저장됨"))
      .catch(error => console.error("태그 저장 실패:", error.code));
  }, minRssi);
  console.log("Firebase 로그인 완료 · NFC와 영수증 출력 신호 대기");
}

main().catch(error => {
  console.error("시작 실패:", error.code || error.message);
  const networkUnavailable = error.retryable || error.name === "TimeoutError"
    || (error instanceof TypeError && error.message === "fetch failed") || error.code === "auth/network-request-failed";
  process.exit(networkUnavailable ? 75 : 1);
});
