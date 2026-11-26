import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { doc, serverTimestamp, setDoc } from "firebase/firestore";
import { healthPath } from "./printer-station.mjs";

const exec = promisify(execFile);
const probe = fileURLToPath(new URL("./printer-status.ps1", import.meta.url));

export async function readUsbPrinter() {
  try {
    const { stdout } = await exec("powershell.exe", ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
      "-File", probe], { windowsHide: true, timeout: 15000 });
    const result = stdout.trim();
    return ["connected", "disconnected", "error"].includes(result) ? result : "unknown";
  } catch { return "unknown"; }
}

export function reportPrinterHealth(db, station, inspect = readUsbPrinter) {
  const ref = doc(db, healthPath);
  let listener = "connecting", stopped = false, running = false, timer;
  async function publish() {
    if (stopped || running) return;
    clearTimeout(timer);
    running = true;
    let reported;
    try {
      const printer = await inspect();
      if (stopped) return;
      reported = listener;
      await setDoc(ref, { stationId: station.id, stationName: station.name, status: "online",
        listener: reported, printer, updatedAt: serverTimestamp() });
    } catch (error) {
      console.error("영수증 장비 상태 보고 실패:", error.code || error.name);
    } finally {
      running = false;
      if (!stopped) timer = setTimeout(publish, reported !== undefined && reported !== listener ? 0 : 30000);
    }
  }
  void publish();
  return {
    setListener(state) {
      if (state === listener) return;
      listener = state;
      void publish();
    },
    stop() { stopped = true; clearTimeout(timer); }
  };
}
