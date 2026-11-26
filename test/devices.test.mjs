import test from "node:test";
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";
import { initializeApp, deleteApp } from "firebase/app";
import { connectFirestoreEmulator, doc, getDocFromServer, getFirestore, onSnapshot, serverTimestamp, setDoc, updateDoc } from "firebase/firestore";
import { tagReader } from "../nfc.mjs";
import { usbScans } from "../usb-reader.mjs";
import { watchPrinter } from "../print-worker.mjs";
import { registerStation } from "../printer-station.mjs";
import { reportPrinterHealth } from "../printer-health.mjs";

test("WishKiosk tag_on and status represent one tap until removal", () => {
  const seen = [];
  const read = tagReader(id => seen.push(id), -35);
  read({ type: "tag_on", epc: "aa-bb-cc-dd", rssi: -40 });
  read({ type: "tag_on", epc: "aa-bb-cc-dd", rssi: -30 });
  read({ type: "status", tag: { epc: "aabbccdd", present: true } });
  read({ type: "temp", c: 20 });
  read({ type: "tag_off" });
  read({ type: "tag_on", epc: "aabbccdd" });
  read({ type: "tag_on", epc: "abc" });
  assert.deepEqual(seen, ["AABBCCDD", "AABBCCDD"]);
});

test("USB repeats refresh the presence window and a new tag is accepted immediately", () => {
  let now = 0;
  const seen = [];
  const input = usbScans(id => seen.push(id), 2500, () => now);
  const a = "E2801170000002110B3C95F0", b = "0123ABCD";
  for (now = 0; now < 8000; now += 400) input(a);
  now = 10099; input(a);
  now += 2500; input(a);
  input("invalid"); input(b); input(a);
  assert.deepEqual(seen, [a, a, b, a]);
});

function operatorDb(t) {
  const host = process.env.FIRESTORE_EMULATOR_HOST;
  assert.match(host, /^127\.0\.0\.1:\d+$/);
  const projectId = "demo-holiday-admin";
  const app = initializeApp({ projectId, apiKey: "demo", appId: "demo" }, t.name);
  t.after(() => deleteApp(app));
  const db = getFirestore(app);
  connectFirestoreEmulator(db, "127.0.0.1", Number(host.split(":")[1]), {
    mockUserToken: { sub: "GUrnNF7IOogrmwokrBoZlyRoNDU2" }
  });
  return { db, projectId, host };
}

test("operator can save the last NFC tag", { skip: !process.env.FIRESTORE_EMULATOR_HOST }, async t => {
  const { db } = operatorDb(t);
  const tag = doc(db, "main-interaction/status/local-apps/nfc");
  await setDoc(tag, { tagId: "AABBCCDD", updatedAt: serverTimestamp() });
  assert.equal((await getDocFromServer(tag)).get("tagId"), "AABBCCDD");
  await assert.rejects(setDoc(tag, { tagId: "oops", updatedAt: serverTimestamp() }), { code: "permission-denied" });
});

test("initial registration with no previous owner or printer", { skip: !process.env.FIRESTORE_EMULATOR_HOST }, async t => {
  const { db, host, projectId } = operatorDb(t);
  const base = "main-interaction/status/local-apps/print";
  const station = { id: "33333333-3333-4333-8333-333333333333", name: "new-pc" };
  const documents = [base + "/owner/current", base + "/device/current"];
  t.after(async () => {
    for (const path of documents) {
      const response = await fetch(`http://${host}/v1/projects/${projectId}/databases/(default)/documents/${path}`,
        { method: "DELETE", headers: { Authorization: "Bearer owner" } });
      assert.equal(response.status, 200);
    }
  });
  await registerStation(db, station);
  for (const path of documents) {
    assert.equal((await getDocFromServer(doc(db, path))).get("stationId"), station.id);
  }
});

test("operator permissions, two print listeners, lost acknowledgement and restart", {
  skip: !process.env.FIRESTORE_EMULATOR_HOST, timeout: 30000
}, async t => {
  const { db, host, projectId } = operatorDb(t);
  const base = "main-interaction/status/local-apps/";
  const slot = doc(db, base + "print");
  const day = "2030-01-02";
  const path = "/waiting/v1." + "a".repeat(79);
  async function seed(name, fields) {
    const res = await fetch("http://" + host + "/v1/projects/" + projectId + "/databases/(default)/documents/" + name,
      { method: "PATCH", headers: { Authorization: "Bearer owner", "Content-Type": "application/json" },
        body: JSON.stringify({ fields }) });
    assert.equal(res.status, 200);
  }
  await seed("main-interaction/waiting", { today: { stringValue: day } });
  function seedPrint(status, requestId, date = day) {
    return seed(base + "print", {
      status: { stringValue: status }, requestId: { stringValue: requestId }, day: { stringValue: date },
      index: { integerValue: "42" }, waitingPath: { stringValue: path },
      language: { stringValue: "jp" },
      updatedAt: { timestampValue: "2001-01-01T00:00:00Z" }
    });
  }
  await seedPrint("queued", "test1");
  await assert.rejects(updateDoc(slot, { index: 10, updatedAt: serverTimestamp() }), { code: "permission-denied" });
  let sent = 0;
  const station = { id: "11111111-1111-4111-8111-111111111111", name: "first" };
  const nextStation = { id: "22222222-2222-4222-8222-222222222222", name: "replacement" };
  await seed(base + "print-owner", {stationId:{stringValue:station.id}, stationName:{stringValue:station.name},
    registeredAt:{timestampValue:"2026-11-26T00:00:00Z"}});
  await seed(base + "print-device", {stationId:{stringValue:station.id}, printer:{stringValue:"connected"}});
  await assert.rejects(registerStation(db, nextStation), /register-printer/);
  await registerStation(db, station);
  assert.equal((await getDocFromServer(doc(db, base + "print-owner"))).exists(), false);
  assert.equal((await getDocFromServer(doc(db, base + "print-device"))).exists(), false);
  assert.equal((await getDocFromServer(doc(db, base + "print/owner/current"))).get("stationId"), station.id);
  await registerStation(db, station);
  const device = doc(db, base + "print/device/current");
  const health = reportPrinterHealth(db, station, async () => "connected");
  t.after(() => health.stop());
  health.setListener("ready");
  await new Promise((resolve, reject) => {
    const off = onSnapshot(device, { includeMetadataChanges: true }, snapshot => {
      if (snapshot.metadata.fromCache || snapshot.metadata.hasPendingWrites || snapshot.get("listener") !== "ready") return;
      off();
      resolve();
    }, reject);
    t.after(off);
  });
  health.stop();
  assert.equal((await getDocFromServer(slot)).get("requestId"), "test1");
  const sink = async job => {
    assert.deepEqual(job, { index: 42, url: "https://example.com" + path, language: "jp" });
    sent++;
    return "succeeded";
  };
  const start = () => watchPrinter(db, "https://example.com", station.id, sink);
  const first = start(), second = start();
  t.after(() => { first(); second(); });
  async function waitStatus(status) {
    for (let i = 0; i < 80; i++) {
      if ((await getDocFromServer(slot)).get("status") === status) return;
      await sleep(100);
    }
    assert.fail("Missing printer status " + status);
  }
  await waitStatus("succeeded");
  assert.equal(sent, 1);
  await seedPrint("printing", "interrupted");
  await waitStatus("check-paper");
  await seedPrint("queued", "expired", "2000-01-01");
  await waitStatus("failed");
  assert.equal(sent, 1);
  await seedPrint("queued", "next");
  await waitStatus("succeeded");
  assert.equal(sent, 2);
  await seed(base + "print", { status: {stringValue:"printing"}, requestId: {stringValue:"busy"},
    updatedAt: {timestampValue:new Date().toISOString()} });
  await assert.rejects(registerStation(db, nextStation, true), /출력 중/);
  await seedPrint("succeeded", "busy");
  await registerStation(db, nextStation, true);
  await assert.rejects(registerStation(db, station), /register-printer/);
  assert.equal((await getDocFromServer(device)).get("stationName"), "replacement");
  await assert.rejects(setDoc(device, {stationId:station.id,stationName:station.name,status:"online",
    listener:"ready",printer:"connected",updatedAt:serverTimestamp()}), {code:"permission-denied"});
  const replacement = watchPrinter(db, "https://example.com", nextStation.id, async () => "succeeded");
  t.after(replacement);
  await seedPrint("queued", "only-new-pc");
  await waitStatus("succeeded");
  assert.equal((await getDocFromServer(slot)).get("stationId"), nextStation.id);
  assert.equal(sent, 2);
});
