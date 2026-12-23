const $ = (id) => document.getElementById(id);
const send = (msg) => chrome.runtime.sendMessage(msg);

async function refresh() {
  const s = await send({ type: "status" });
  $("dot").classList.toggle("on", s.connected);
  $("status").textContent = s.connected
    ? `conectado · IA: ${s.provider || "sin claves"}`
    : "app Jarvis no conectada";
  if (document.activeElement !== $("port")) $("port").value = s.port;
  const win = await chrome.windows.getCurrent();
  $("pinInfo").textContent = s.pinnedWindowId === win.id ? "✓ esta ventana" : s.pinnedWindowId ? "otra ventana fijada" : "automática";
  const ul = $("history");
  ul.innerHTML = "";
  for (const h of s.history) {
    const li = document.createElement("li");
    if (!h.ok) li.className = "err";
    const cmd = document.createElement("div");
    cmd.className = "cmd";
    cmd.textContent = h.command;
    const res = document.createElement("div");
    res.className = "res muted";
    res.textContent = `${h.text || "—"}  (${[h.via, ...(h.models || []).filter((m) => !m.error).map((m) => m.model)].join(", ")}, ${h.ms} ms)`;
    li.append(cmd, res);
    ul.append(li);
  }
}

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text) return;
  $("text").value = "";
  $("status").textContent = "procesando…";
  await send({ type: "command", text });
  refresh();
});

$("pin").addEventListener("click", async () => {
  const win = await chrome.windows.getCurrent();
  await send({ type: "pinWindow", windowId: win.id });
  refresh();
});

$("savePort").addEventListener("click", async () => {
  await send({ type: "setPort", port: $("port").value });
  setTimeout(refresh, 500);
});

refresh();
setInterval(refresh, 1500);
