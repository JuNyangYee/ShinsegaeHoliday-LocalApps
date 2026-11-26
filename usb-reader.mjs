import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

export function usbScans(onTag, releaseGap, now = Date.now) {
  let previous = null, lastSeen, timer;
  function release() {
    if (previous !== null) {
      previous = null;
      onTag(null);
    }
  }
  return id => {
    if (!/^[0-9A-F]{8,64}$/.test(id)) return;
    const time = now();
    clearTimeout(timer);
    // A delayed timer may still be pending after Windows resumes from sleep.
    if (time - lastSeen >= releaseGap) release();
    lastSeen = time;
    if (id !== previous) {
      previous = id;
      onTag(id);
    }
    timer = setTimeout(release, releaseGap);
  };
}

export function connectUsbReader(onTag, deviceId, releaseGap) {
  if (!/^VID_[A-F0-9]{4}&PID_[A-F0-9]{4}$/i.test(deviceId)) throw new Error("Invalid NFC_USB_DEVICE");
  if (!Number.isSafeInteger(releaseGap) || releaseGap <= 0) throw new Error("Invalid NFC_RELEASE_MS");
  const read = usbScans(onTag, releaseGap, () => performance.now());
  const script = fileURLToPath(new URL("usb-reader.ps1", import.meta.url));
  let child, retry;
  function start() {
    child = spawn("powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, deviceId, String(process.pid)], {
      windowsHide: true, stdio: ["pipe", "pipe", "inherit"]
    });
    createInterface({ input: child.stdout }).on("line", read);
    child.on("error", err => console.error("NFC USB 입력 오류", err.code));
    child.once("close", () => { retry = setTimeout(start, 3000); });
  }
  function stop() { clearTimeout(retry); child?.kill(); }
  process.once("exit", stop);
  start();
}
