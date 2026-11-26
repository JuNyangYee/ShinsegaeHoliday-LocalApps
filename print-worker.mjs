import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { doc, onSnapshot, runTransaction, serverTimestamp } from "firebase/firestore";

const python = fileURLToPath(new URL("./.venv/Scripts/python.exe", import.meta.url));
const script = fileURLToPath(new URL("./receipt.py", import.meta.url));

export function sendToPrinter(data) {
  return new Promise(resolve => {
    const child = execFile(python, [script], { windowsHide: true, timeout: 45000 }, error => {
      // Python exits 2 only before sending bytes. Timeout, interrupted USB or unknown exit needs inspection.
      resolve(!error ? "succeeded" : [2, "ENOENT"].includes(error.code) ? "failed" : "check-paper");
    });
    child.stdin.on("error", () => {}); // The child may exit before reading the payload.
    child.stdin.end(JSON.stringify(data));
  });
}

export function watchPrinter(db, origin, send = sendToPrinter) {
  const slot = doc(db, "main-interaction/status/local-apps/print");
  const waiting = doc(db, "main-interaction/waiting");
  let latest, completion, running = false, stopped = false, timer;
  function schedule(delay = 0) {
    clearTimeout(timer);
    if (!stopped) timer = setTimeout(tick, delay);
  }
  async function tick() {
    if (running || stopped) return;
    running = true;
    try {
      if (completion) {
        const { id, status } = completion;
        await runTransaction(db, async tx => {
          const row = (await tx.get(slot)).data();
          if (row?.requestId === id && row.status === "printing")
            tx.update(slot, { status, updatedAt: serverTimestamp() });
        });
        console.log("영수증 출력 결과:", status);
        completion = null;
      } else if (latest?.status === "queued") {
        const job = await runTransaction(db, async tx => {
          const row = (await tx.get(slot)).data();
          if (row?.status !== "queued") return;
          const day = (await tx.get(waiting)).get("today");
          const valid = day === row.day && Number.isSafeInteger(row.index) && row.index > 0
            && /^\/waiting\/v1\.[A-Za-z0-9_-]{74,79}$/.test(row.waitingPath);
          tx.update(slot, { status: valid ? "printing" : "failed", updatedAt: serverTimestamp() });
          if (valid) return row;
        });
        if (job) {
          const status = await send({ index: job.index, url: new URL(job.waitingPath, origin).href,
            language: job.language ?? "ko" });
          completion = { id: job.requestId, status };
        }
      } else if (latest?.status === "printing" && Date.now() - latest.updatedAt.toMillis() >= 120000) {
        // A previous process may have sent paper and exited before acknowledging. Never replay it.
        await runTransaction(db, async tx => {
          const row = (await tx.get(slot)).data();
          if (row?.requestId === latest.requestId && row.status === "printing"
              && Date.now() - row.updatedAt.toMillis() >= 120000)
            tx.update(slot, { status: "check-paper", updatedAt: serverTimestamp() });
        });
      }
    } catch (error) {
      console.error("출력 상태 동기화 재시도:", error.code || error.name);
    } finally {
      running = false;
      if (completion || latest?.status === "queued") schedule(750);
      else if (latest?.status === "printing") schedule(5000);
    }
  }
  const unsubscribe = onSnapshot(slot, { includeMetadataChanges: true }, snap => {
    if (snap.metadata.fromCache || snap.metadata.hasPendingWrites) return;
    latest = snap.data();
    schedule();
  }, error => {
    console.error("출력 구독 종료:", error.code, "권한 및 설정 확인 후 재실행하세요.");
  });
  return () => { stopped = true; clearTimeout(timer); unsubscribe(); };
}
