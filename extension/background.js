// Service worker: se conecta a la app Jarvis (ws://127.0.0.1) y ejecuta las órdenes.
import { runAgent } from "./agent.js";
import { runTool, jarvisContext, sendConfirmed, duck } from "./actions.js";
import { quickCommand } from "./util.js";

const DEFAULT_PORT = 8765;
let ws = null;
let connecting = false;
let duckChain = Promise.resolve();
const CONFIRM_MS = 90000;

async function getPort() {
  const { port } = await chrome.storage.local.get("port");
  return Number(port) || DEFAULT_PORT;
}

async function connect() {
  if (connecting || (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING))) return;
  connecting = true;
  try {
    const port = await getPort();
    const sock = new WebSocket(`ws://127.0.0.1:${port}`);
    ws = sock;
    sock.onopen = () => {
      sock.send(JSON.stringify({ type: "hello", version: chrome.runtime.getManifest().version }));
      setBadge(true);
    };
    sock.onmessage = (ev) => onMessage(sock, ev.data);
    sock.onclose = () => {
      if (ws === sock) ws = null;
      setBadge(false);
    };
    sock.onerror = () => {}; // el cierre se maneja en onclose; la alarma reintenta
  } finally {
    connecting = false;
  }
}

function setBadge(on) {
  chrome.action.setBadgeText({ text: on ? "" : "off" });
  chrome.action.setBadgeBackgroundColor({ color: "#c0392b" });
}

async function onMessage(sock, raw) {
  let msg;
  try {
    msg = JSON.parse(raw);
  } catch {
    return;
  }
  if (msg.type === "ping") return sock.send(JSON.stringify({ type: "pong" }));
  if (msg.type === "config") {
    // Las claves quedan solo en memoria (storage.session), no en disco.
    await chrome.storage.session.set({ config: { provider: msg.provider, keys: msg.keys, models: msg.models } });
    return saveRoutines(msg);
  }
  if (msg.type === "duck") {
    duckChain = duckChain.then(() => duck(!!msg.on, msg.factor)).catch(() => {});
    return;
  }
  if (msg.type === "command" || msg.type === "confirm") {
    await saveRoutines(msg);
    await duckChain; // primero vuelve el volumen normal; si no, "bájale" partiría del volumen reducido
    const result =
      msg.type === "command" ? await handleCommand(msg.text, { confirm: !!msg.confirm, followup: !!msg.followup }) : await resolveConfirm(msg.pendingId, msg.yes === true);
    if (sock.readyState === WebSocket.OPEN) sock.send(JSON.stringify({ type: "result", id: msg.id, ...result }));
  }
}

// Favoritos y volumen del modo ranked: la app los lee de sus archivos y los manda en cada orden.
async function saveRoutines({ favorites, rankedVolume }) {
  if (Array.isArray(favorites)) await chrome.storage.session.set({ favorites, rankedVolume: Number(rankedVolume ?? 20) });
}

function sendToApp(msg) {
  if (!ws || ws.readyState !== WebSocket.OPEN) throw new Error("La app Jarvis no está conectada");
  ws.send(JSON.stringify(msg));
}

async function addHistory(entry) {
  const { history = [] } = await chrome.storage.session.get("history");
  history.unshift({ ...entry, at: Date.now() });
  await chrome.storage.session.set({ history: history.slice(0, 15) });
}

// Ejecuta las acciones en orden. Si una necesita confirmación, se detiene y guarda el resto.
async function runCalls(calls, opts) {
  const out = [];
  let kind = "ok";
  for (let i = 0; i < calls.length; i++) {
    const call = calls[i];
    try {
      const r = await runTool(call, { ...opts, sendToApp });
      if (r?.needConfirm) {
        const pendingId = crypto.randomUUID();
        await chrome.storage.session.set({
          pending: { pendingId, send: r.needConfirm, rest: calls.slice(i + 1), expires: Date.now() + CONFIRM_MS },
        });
        return { kind: "confirm", out, pendingId, message: r.needConfirm.texto };
      }
      out.push(r?.text ?? r);
      if ((call.name === "responder" || r?.info) && kind === "ok") kind = "info";
    } catch (e) {
      kind = "error";
      out.push(`Error en ${call.name}: ${e.message}`);
    }
  }
  return { kind, out };
}

function toResult(r, via, t0, models) {
  const text = r.kind === "confirm" ? [...r.out, `¿Envío "${r.message}"?`] : r.out;
  return {
    ok: r.kind !== "error", kind: r.kind, text: text.filter(Boolean).join(" · "), via, ms: Date.now() - t0, models,
    ...(r.kind === "confirm" ? { pendingId: r.pendingId, message: r.message } : {}),
  };
}

// Respuesta a "¿lo envío?". Cada confirmación sirve una sola vez y caduca.
async function resolveConfirm(pendingId, yes) {
  const t0 = Date.now();
  const trace = [];
  const { pending } = await chrome.storage.session.get("pending");
  let r;
  if (!pending || pending.pendingId !== pendingId || Date.now() > pending.expires) {
    r = { kind: "error", out: ["Esa confirmación ya caducó, no envié nada"] };
  } else {
    await chrome.storage.session.remove("pending");
    if (!yes) {
      r = { kind: "info", out: ["Cancelado, no envié nada"] };
    } else {
      try {
        const sent = await sendConfirmed(pending.send);
        r = await runCalls(pending.rest, { confirm: true, trace });
        r.out.unshift(sent);
      } catch (e) {
        r = { kind: "error", out: [e.message] };
      }
    }
  }
  const result = toResult(r, "voz", t0, trace);
  await addHistory({ command: yes ? "(confirmado)" : "(cancelado)", ...result });
  return result;
}

export async function handleCommand(text, opts = {}) {
  const t0 = Date.now();
  const trace = []; // modelos de IA usados en esta orden
  await chrome.storage.session.remove("pending"); // una orden nueva anula la confirmación anterior
  const { history = [], favorites = [] } = await chrome.storage.session.get(["history", "favorites"]);
  let calls = quickCommand(text, { favorites, last: history[0]?.calls });
  let via = "rápido";
  let r;
  try {
    if (!calls) {
      via = "IA";
      const { config } = await chrome.storage.session.get("config");
      if (!config) throw new Error("Sin configuración: abre la app Jarvis para que envíe las claves.");
      calls = await runAgent(text, config, await jarvisContext(), trace, { history, favorites, followup: opts.followup });
      // Frase captada sin decir "Jarvis" que no era para él: no se hace nada ni se recuerda.
      if (calls.some((c) => c.name === "ignorar")) return toResult({ kind: "ignored", out: ["No era para mí"] }, via, t0, trace);
    }
    r = await runCalls(calls, { ...opts, trace });
  } catch (e) {
    r = { kind: "error", out: [e.message] };
  }
  const result = toResult(r, via, t0, trace);
  await addHistory({ command: text, ...result, calls });
  return result;
}

// Para depurar desde la consola del service worker: await jarvisCommand("baja")
self.jarvisCommand = handleCommand;
self.jarvisConfirm = resolveConfirm;
self.jarvisDuck = duck;

// Mensajes del popup
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    if (msg.type === "status") {
      const { config, history = [] } = await chrome.storage.session.get(["config", "history"]);
      const { pinnedWindowId } = await chrome.storage.local.get("pinnedWindowId");
      sendResponse({
        connected: !!(ws && ws.readyState === WebSocket.OPEN),
        provider: config?.provider || null,
        port: await getPort(),
        pinnedWindowId: pinnedWindowId ?? null,
        history,
      });
    } else if (msg.type === "command") {
      sendResponse(await handleCommand(msg.text));
    } else if (msg.type === "pinWindow") {
      await chrome.storage.local.set({ pinnedWindowId: msg.windowId });
      sendResponse({ ok: true });
    } else if (msg.type === "setPort") {
      await chrome.storage.local.set({ port: Number(msg.port) || DEFAULT_PORT });
      if (ws) ws.close();
      await connect();
      sendResponse({ ok: true });
    } else if (msg.type === "reconnect") {
      await connect();
      sendResponse({ ok: true });
    }
  })();
  return true;
});

// Reintento periódico: despierta al service worker cada 30 s si la app no estaba abierta.
chrome.alarms.create("jarvis-reconnect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name === "jarvis-reconnect") connect();
});
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
