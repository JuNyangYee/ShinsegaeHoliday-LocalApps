import { hostname } from "node:os";
import { randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { doc, runTransaction, serverTimestamp } from "firebase/firestore";

export const devicePath = "main-interaction/status/local-apps";

export function localStation() {
  const dir = join(process.env.LOCALAPPDATA, "ShinsegaeHoliday", "LocalApps");
  mkdirSync(dir, { recursive: true });
  const file = join(dir, "printer-id");
  try { writeFileSync(file, randomUUID(), { flag: "wx" }); }
  catch (error) { if (error.code !== "EEXIST") throw error; }
  const id = readFileSync(file, "utf8").trim();
  if (!/^[0-9a-f-]{36}$/.test(id)) throw new Error("등록용 PC 식별 파일을 확인하세요: " + file);
  return { id, name: hostname() };
}

export async function registerStation(db, station, replace = false) {
  const owner = doc(db, devicePath + "/print-owner");
  const slot = doc(db, devicePath + "/print");
  return runTransaction(db, async tx => {
    const existing = (await tx.get(owner)).data();
    if (existing?.stationId === station.id) return;
    if (existing && !replace)
      throw new Error("현재 영수증 PC: " + existing.stationName + ". 교체하려면 register-printer.bat을 실행하세요.");
    const job = (await tx.get(slot)).data();
    if (job?.status === "printing") {
      if (!job.updatedAt?.toMillis || Date.now() < job.updatedAt.toMillis() + 120000)
        throw new Error("영수증이 출력 중입니다. 출력 결과를 확인한 뒤 PC를 등록하세요.");
      tx.update(slot, { status: "check-paper", stationId: station.id, updatedAt: serverTimestamp() });
    }
    const identity = { stationId: station.id, stationName: station.name };
    tx.set(owner, { ...identity, registeredAt: serverTimestamp() });
    tx.set(doc(db, devicePath + "/print-device"), { ...identity, status: "online", listener: "connecting",
      printer: "unknown", updatedAt: serverTimestamp() });
  });
}
