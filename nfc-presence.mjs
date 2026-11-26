import { doc, runTransaction, serverTimestamp } from "firebase/firestore";
import { ownerPath } from "./printer-station.mjs";

export function stationNfcWriter(db, stationId) {
  const owner = doc(db, ownerPath);
  const scan = doc(db, "main-interaction/status/local-apps/nfc");
  const heartbeat = doc(scan, "server", "current");
  return (tagId, changed, stillCurrent) => runTransaction(db, async tx => {
    const [station, previous] = await Promise.all([tx.get(owner), tx.get(scan)]);
    if (station.get("stationId") !== stationId || !stillCurrent()) return;
    // A server-side offline cleanup may have cleared the scan while this PC was disconnected.
    if (changed || previous.get("tagId") !== tagId)
      tx.set(scan, { tagId, updatedAt: serverTimestamp() });
    tx.set(heartbeat, { updatedAt: serverTimestamp() });
  });
}

// Sources hold independent observations. The most recently presented tag wins until
// that source clears, at which point a tag still present on the other reader resumes.
export function trackNfcPresence(write) {
  const sources = new Map();
  let tagId = null, revision = 0, confirmed = -1;
  let running = false, stopped = false, timer;
  async function publish() {
    if (running || stopped) return;
    clearTimeout(timer);
    running = true;
    const version = revision;
    let delay = 30000;
    try {
      await write(tagId, version !== confirmed, () => !stopped && version === revision);
      confirmed = version;
    } catch (error) {
      console.error("NFC 상태 보고 실패:", error.code || error.name);
      delay = 3000;
    } finally {
      running = false;
      if (!stopped) timer = setTimeout(publish, version === revision ? delay : 0);
    }
  }
  void publish(); // Clear the previous run's scan before advertising availability.
  return {
    update(source, id) {
      if ((sources.get(source) ?? null) === id) return;
      sources.delete(source);
      if (id !== null) sources.set(source, id);
      const next = [...sources.values()].at(-1) ?? null;
      if (next !== tagId) {
        tagId = next;
        revision++;
        void publish();
      }
    },
    stop() { stopped = true; clearTimeout(timer); }
  };
}
