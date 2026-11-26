// WishKiosk lib/desk.ts: tag_on and status snapshots describe the same physical presentation.
export function tagReader(onTag, minRssi = null) {
  let current = null;
  return event => {
    if (!event || typeof event !== "object") return;
    let tag;
    if (event.type === "status") tag = event.connected === false || event.board_alive === false ? null : event.tag;
    else if (event.type === "tag_on") tag = event;
    else if (["tag_off", "boot"].includes(event.type) || (event.type === "link" && !event.connected)) tag = null;
    else return;
    const epc = String(tag?.epc ?? "").toUpperCase().replace(/[^0-9A-F]/g, "");
    const weak = minRssi !== null && typeof tag?.rssi === "number" && tag.rssi < minRssi;
    const next = tag?.present !== false && /^[0-9A-F]{8,64}$/.test(epc) && !weak ? epc : null;
    if (next !== current) {
      current = next;
      onTag(next);
    }
  };
}

export function connectReader(url, onTag, minRssi) {
  const read = tagReader(onTag, minRssi);
  function connect() {
    const socket = new WebSocket(url);
    socket.onopen = () => console.log("NFC 리더 브리지 연결됨");
    socket.onmessage = event => {
      let data;
      try { data = JSON.parse(event.data); } catch { return; }
      read(data);
    };
    socket.onerror = () => socket.close();
    socket.onclose = () => {
      read({ type: "boot" });
      console.log("NFC 브리지 연결 대기 중");
      setTimeout(connect, 3000);
    };
  }
  connect();
}
