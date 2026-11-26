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

export function watchPrinter(db, origin, stationId, send = sendToPrinter, onConnection = () => {}) {
  const slot = doc(db, "main-interaction/status/local-apps/print");
  const waiting = doc(db, "main-interaction/waiting");
  const owner = doc(db, "main-interaction/status/local-apps/print-owner");
  const inFlight = new Set();
  const obsolete = new Error("Request already advanced");
  const transient = new Set(["aborted", "cancelled", "deadline-exceeded", "unavailable", "resource-exhausted"]);
  let stopped = false, deadline;

  // Only the listener discovers jobs. Retrying a failed transition never sends to USB again.
  async function transition(id, from, next) {
    for (let delay = 1000; ; delay = Math.min(delay * 2, 30000)) {
      try {
        return await runTransaction(db, async tx => {
          const row = (await tx.get(slot)).data();
          if (row?.requestId !== id || row.status !== from) throw obsolete;
          if ((await tx.get(owner)).get("stationId") !== stationId) throw obsolete;
          const status = typeof next === "function" ? await next(row, tx) : next;
          tx.update(slot, { stationId, status, updatedAt: serverTimestamp() });
          return status === "printing" ? row : null;
        });
      } catch (error) {
        if (error === obsolete) return null;
        if (stopped || !transient.has(error.code)) throw error;
        console.warn("출력 상태 저장 재시도:", error.code);
        await new Promise(resolve => setTimeout(resolve, delay));
        if (stopped) return null;
      }
    }
  }

  async function print(id) {
    if (inFlight.has(id)) return;
    inFlight.add(id);
    try {
      const job = await transition(id, "queued", async (row, tx) => {
        const day = (await tx.get(waiting)).get("today");
        return row.day === day && Number.isSafeInteger(row.index) && row.index > 0
          && /^\/waiting\/v1\.[A-Za-z0-9_-]{74,79}$/.test(row.waitingPath) ? "printing" : "failed";
      });
      if (!job) return;
      let status = "failed";
      if (!stopped) {
        try {
          status = await send({ index: job.index, url: new URL(job.waitingPath, origin).href,
            language: job.language ?? "ko" });
        } catch { status = "check-paper"; }
      }
      await transition(id, "printing", status);
      console.log("영수증 출력 결과:", status);
    } finally {
      inFlight.delete(id);
    }
  }

  const report = error => console.error("영수증 처리 실패:", error.code || error.name);
  const unsubscribe = onSnapshot(slot, { includeMetadataChanges: true }, snapshot => {
    if (stopped) return;
    onConnection(snapshot.metadata.fromCache ? "connecting" : "ready");
    if (snapshot.metadata.fromCache || snapshot.metadata.hasPendingWrites) return;
    clearTimeout(deadline);
    const row = snapshot.data();
    if (!row?.requestId) return;
    if (row.status === "queued") {
      void print(row.requestId).catch(report);
    } else if (row.status === "printing" && row.updatedAt?.toMillis) {
      // One deadline per printing request. A crashed worker may already have produced paper.
      const remaining = Math.max(0, row.updatedAt.toMillis() + 120000 - Date.now());
      deadline = setTimeout(() => {
        void transition(row.requestId, "printing", "check-paper").catch(report);
      }, remaining);
    }
  }, error => {
    onConnection("error");
    console.error("출력 구독 종료:", error.code, "권한 및 설정 확인 후 재실행하세요.");
  });
  return () => { stopped = true; clearTimeout(deadline); unsubscribe(); };
}
