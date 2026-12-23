// Acciones en el navegador. Regla de oro: NUNCA enfocar ventanas
// (no se usa windows.update({focused}) ni focused:true), para no sacar al juego del primer plano.
import { firstVideoIdFromHtml, twitchSlug, twitchChannel, localMatch, matchFavorite, channelUrl, channelFromUrl } from "./util.js";
import { chooseElement } from "./agent.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- Pestaña y ventana de Jarvis ----------

async function getJarvisTab() {
  const { jarvisTabId } = await chrome.storage.session.get("jarvisTabId");
  if (jarvisTabId == null) return null;
  try {
    return await chrome.tabs.get(jarvisTabId);
  } catch {
    return null;
  }
}

async function pickWindow() {
  const { pinnedWindowId } = await chrome.storage.local.get("pinnedWindowId");
  if (pinnedWindowId != null) {
    try {
      const w = await chrome.windows.get(pinnedWindowId);
      if (w.type === "normal") return w;
    } catch {}
  }
  const wins = await chrome.windows.getAll({ windowTypes: ["normal"] });
  return wins.find((w) => w.state !== "minimized" && !w.incognito) || wins[0] || null;
}

function waitForComplete(tabId, timeoutMs = 15000) {
  return new Promise((resolve) => {
    const done = () => {
      chrome.tabs.onUpdated.removeListener(listener);
      clearTimeout(timer);
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info.status === "complete") done();
    };
    const timer = setTimeout(done, timeoutMs);
    chrome.tabs.onUpdated.addListener(listener);
  });
}

// Navega la pestaña de Jarvis (la crea si no existe) y espera a que cargue.
// maxWait: los streams tardan mucho en "terminar" de cargar; si no hay que leer la página, no hace falta esperar tanto.
export async function openInJarvisTab(url, maxWait = 15000) {
  let tab = await getJarvisTab();
  let loaded;
  if (tab) {
    loaded = waitForComplete(tab.id, maxWait);
    await chrome.tabs.update(tab.id, { url, active: true }); // activa la pestaña dentro de SU ventana, no enfoca la ventana
  } else {
    const win = await pickWindow();
    if (win) {
      tab = await chrome.tabs.create({ windowId: win.id, url, active: true });
    } else {
      const w = await chrome.windows.create({ url, focused: false, state: "normal" });
      tab = w.tabs[0];
    }
    loaded = waitForComplete(tab.id, maxWait);
    await chrome.storage.session.set({ jarvisTabId: tab.id });
  }
  await loaded;
  return tab.id;
}

// Ventana donde trabaja Jarvis: la fijada en el popup, la de la pestaña de Jarvis o la mejor disponible.
async function jarvisWindowId() {
  const { pinnedWindowId } = await chrome.storage.local.get("pinnedWindowId");
  if (pinnedWindowId != null) {
    try {
      await chrome.windows.get(pinnedWindowId);
      return pinnedWindowId;
    } catch {}
  }
  const jt = await getJarvisTab();
  if (jt) return jt.windowId;
  const w = await pickWindow();
  return w?.id ?? null;
}

// Pestaña que se ve en la ventana de Jarvis (sobre la que actúan scroll, clics, atrás, etc.).
async function getPageTab() {
  const wid = await jarvisWindowId();
  if (wid == null) return null;
  const [t] = await chrome.tabs.query({ active: true, windowId: wid });
  return t || null;
}

async function requirePageTab() {
  const t = await getPageTab();
  if (!t) throw new Error("No hay ninguna ventana del navegador abierta");
  if (!/^https?:|^file:/.test(t.url || "")) throw new Error("No puedo controlar esta página (página interna del navegador)");
  return t;
}

export async function jarvisContext() {
  const tab = (await getPageTab()) || (await getJarvisTab());
  return tab ? { title: tab.title, url: tab.url } : null;
}

// Pestaña sobre la que actúan los controles: la de Jarvis, o la que esté sonando, o cualquier YouTube/Twitch.
async function getMediaTab() {
  const jt = await getJarvisTab();
  if (jt) return jt;
  const audible = await chrome.tabs.query({ audible: true });
  if (audible.length) return audible[0];
  const media = await chrome.tabs.query({ url: ["*://*.youtube.com/*", "*://*.twitch.tv/*"] });
  return media[0] || null;
}

async function inPage(tabId, func, args = []) {
  const [res] = await chrome.scripting.executeScript({ target: { tabId }, world: "MAIN", func, args });
  return res?.result;
}

// ---------- Funciones que se ejecutan DENTRO de la página ----------

function pageMediaControl(op, value) {
  const yt = document.getElementById("movie_player");
  const hasYt = yt && typeof yt.playVideo === "function";
  const medias = [...document.querySelectorAll("video, audio")];
  const v = medias.find((m) => !m.paused) || medias[0];
  const clamp = (n) => Math.max(0, Math.min(100, Math.round(n)));

  if (op === "getVolume") { // null = no hay nada que suene o está silenciado
    if (hasYt) return yt.isMuted() ? null : yt.getVolume();
    return !v || v.muted ? null : Math.round(v.volume * 100);
  }
  if (hasYt) {
    switch (op) {
      case "play": yt.playVideo(); return "Reproduciendo";
      case "pause": yt.pauseVideo(); return "Pausado";
      case "toggle": yt.getPlayerState() === 1 ? yt.pauseVideo() : yt.playVideo(); return "Play/pausa";
      case "next": yt.nextVideo(); return "Siguiente";
      case "previous": yt.previousVideo(); return "Anterior";
      case "mute": yt.mute(); return "Silenciado";
      case "unmute": yt.unMute(); return "Sonido activado";
      case "volume": yt.unMute(); yt.setVolume(clamp(value)); return `Volumen ${clamp(value)}`;
      case "volumeDelta": { const n = clamp(yt.getVolume() + value); yt.unMute(); yt.setVolume(n); return `Volumen ${n}`; }
      case "forward": yt.seekTo(yt.getCurrentTime() + value, true); return `Adelantado ${value} s`;
      case "rewind": yt.seekTo(Math.max(0, yt.getCurrentTime() - value), true); return `Retrocedido ${value} s`;
      case "speed": yt.setPlaybackRate(value); return `Velocidad x${value}`;
    }
  }
  const click = (sels) => {
    for (const s of sels) { const b = document.querySelector(s); if (b) { b.click(); return true; } }
    return false;
  };
  if (op === "skip_ad") {
    const skipped = click([".ytp-skip-ad-button", ".ytp-ad-skip-button-modern", ".ytp-ad-skip-button", 'button[id^="skip-button"]']);
    const adVideo = document.querySelector(".ad-showing video");
    if (adVideo && isFinite(adVideo.duration)) { adVideo.currentTime = adVideo.duration; return "Anuncio saltado"; }
    return skipped ? "Anuncio saltado" : "No hay ningún anuncio que saltar";
  }
  if (op === "captions") {
    if (click([".ytp-subtitles-button"])) return "Subtítulos cambiados";
    const tracks = v ? [...v.textTracks] : [];
    if (!tracks.length) return "ERROR: este video no tiene subtítulos";
    const on = tracks.some((tr) => tr.mode === "showing");
    tracks.forEach((tr, i) => (tr.mode = on ? "hidden" : i === 0 ? "showing" : "hidden"));
    return on ? "Subtítulos desactivados" : "Subtítulos activados";
  }
  if (op === "theater") {
    if (click([".ytp-size-button", '[data-a-target="player-theatre-mode-button"]'])) return "Modo cine cambiado";
    return "ERROR: esta página no tiene modo cine";
  }
  if (op === "next" && click(['.ytp-next-button', '[data-testid="control-button-skip-forward"]', '[aria-label*="Next" i]', '[aria-label*="Siguiente" i]'])) return "Siguiente";
  if (op === "previous" && click(['[data-testid="control-button-skip-back"]', '[aria-label*="Previous" i]', '[aria-label*="Anterior" i]'])) return "Anterior";
  if (!v) return "ERROR: no hay video ni audio en la pestaña";
  switch (op) {
    case "play": v.play(); return "Reproduciendo";
    case "pause": v.pause(); return "Pausado";
    case "toggle": v.paused ? v.play() : v.pause(); return "Play/pausa";
    case "mute": v.muted = true; return "Silenciado";
    case "unmute": v.muted = false; return "Sonido activado";
    case "volume": v.muted = false; v.volume = clamp(value) / 100; return `Volumen ${clamp(value)}`;
    case "volumeDelta": { const n = clamp(v.volume * 100 + value); v.muted = false; v.volume = n / 100; return `Volumen ${n}`; }
    case "forward": v.currentTime += value; return `Adelantado ${value} s`;
    case "rewind": v.currentTime = Math.max(0, v.currentTime - value); return `Retrocedido ${value} s`;
    case "speed": v.playbackRate = value; return `Velocidad x${value}`;
  }
  return "ERROR: acción no soportada en esta página";
}

function pageScroll(dir, screens) {
  const root = document.scrollingElement || document.documentElement;
  let target = null;
  // Si la página en sí no se mueve (apps tipo Twitch/Discord), busca el contenedor desplazable más grande visible.
  if (root.scrollHeight <= innerHeight + 20) {
    let area = 0;
    for (const el of document.querySelectorAll("div, main, section, ul, article")) {
      if (el.scrollHeight <= el.clientHeight + 20) continue;
      const oy = getComputedStyle(el).overflowY;
      if (!/(auto|scroll|overlay)/.test(oy)) continue;
      const r = el.getBoundingClientRect();
      const a = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)) * Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0));
      if (a > area) { area = a; target = el; }
    }
  }
  const scroller = target || window;
  const pos = target ? target.scrollTop : scrollY;
  const max = target ? target.scrollHeight - target.clientHeight : root.scrollHeight - innerHeight;
  const h = (target ? target.clientHeight : innerHeight) * 0.85;
  let top;
  if (dir === "inicio") top = 0;
  else if (dir === "final") top = max;
  else top = pos + (dir === "arriba" ? -1 : 1) * h * (screens || 1);
  top = Math.max(0, Math.min(max, top));
  if (Math.abs(top - pos) < 2) return dir === "arriba" || dir === "inicio" ? "Ya estás arriba del todo" : "Ya estás al final";
  scroller.scrollTo({ top, behavior: "smooth" });
  return { abajo: "Bajando", arriba: "Subiendo", inicio: "Al inicio de la página", final: "Al final de la página" }[dir];
}

// Lista los elementos con los que se puede interactuar que están VISIBLES en pantalla y los marca con un id.
function pageCollect() {
  document.querySelectorAll("[data-jarvis-id]").forEach((e) => e.removeAttribute("data-jarvis-id"));
  const sel = [
    "a[href]", "button", "input:not([type=hidden])", "textarea", "select", "summary", "[contenteditable='true']",
    "[contenteditable='']", "[role=button]", "[role=link]", "[role=tab]", "[role=menuitem]", "[role=option]",
    "[role=checkbox]", "[role=switch]", "[role=textbox]", "[role=searchbox]", "[role=combobox]",
  ].join(",");
  const vw = innerWidth, vh = innerHeight;
  const out = [];
  const seen = new Set();
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    const st = getComputedStyle(el);
    if (st.visibility === "hidden" || st.display === "none" || Number(st.opacity) < 0.05) continue;
    // ¿Lo tapa otra cosa (un menú, un modal)?
    const cx = Math.min(vw - 1, Math.max(0, r.left + r.width / 2));
    const cy = Math.min(vh - 1, Math.max(0, r.top + r.height / 2));
    const hit = document.elementFromPoint(cx, cy);
    if (hit && hit !== el && !el.contains(hit) && !hit.contains(el)) continue;

    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute("role") || "";
    const field = tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable || /textbox|searchbox|combobox/.test(role);
    let text = clean(el.getAttribute("aria-label")) || clean(el.innerText) || clean(el.getAttribute("title"));
    if (!text) text = clean(el.querySelector("img[alt]")?.alt) || clean(el.querySelector("[title]")?.getAttribute("title"));
    if (field) {
      const hint = clean(el.getAttribute("placeholder")) || clean(el.getAttribute("aria-label")) || clean(el.getAttribute("name"));
      const val = tag === "select" ? clean(el.selectedOptions?.[0]?.text) : clean(el.value ?? el.innerText);
      text = [hint, val && `valor: "${val.slice(0, 40)}"`].filter(Boolean).join(" ") || "campo de texto";
    }
    if (!text) continue;
    text = text.slice(0, 110);
    const key = `${text}|${el.getAttribute("href") || ""}`;
    if (seen.has(key)) continue;
    seen.add(key);

    let kind = "botón";
    if (field) kind = tag === "select" ? "lista" : el.type === "checkbox" ? "casilla" : "campo";
    else if (tag === "a" || role === "link") kind = "enlace";
    else if (role === "tab") kind = "pestaña";
    const id = out.length;
    el.setAttribute("data-jarvis-id", String(id));
    out.push({ id, kind, text, x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) });
    if (out.length >= 180) break;
  }
  out.sort((a, b) => Math.round(a.y / 24) - Math.round(b.y / 24) || a.x - b.x);
  return { title: document.title, url: location.href, vw, vh, elements: out };
}

// Hace clic o escribe en el elemento marcado.
async function pageAct(id, action, text, submit) {
  const el = document.querySelector(`[data-jarvis-id="${id}"]`);
  if (!el) return { error: "El elemento ya no está en la página" };
  el.scrollIntoView({ block: "center", inline: "nearest" });
  const label = (el.getAttribute("aria-label") || el.innerText || el.getAttribute("placeholder") || "").replace(/\s+/g, " ").trim().slice(0, 60);

  if (action === "click") {
    const a = el.closest("a[href]");
    // Los enlaces que abren pestaña nueva se bloquean como "popup": mejor abrirlos en la misma pestaña.
    if (a && a.target === "_blank") return { href: a.href, label };
    el.focus?.();
    el.click();
    return { ok: true, label };
  }

  // escribir
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  el.focus();
  const tag = el.tagName.toLowerCase();
  const isInput = tag === "input" || tag === "textarea";
  const visible = () => (isInput ? el.value : el.textContent) || "";

  // Slate (chat de Twitch) guarda el mensaje en su propia memoria. Cambiar solo el HTML lo deja
  // desincronizado: el texto se ve, pero no se puede enviar. Hay que hablarle al editor.
  const findSlate = () => {
    if (!el.hasAttribute("data-slate-editor")) return null;
    let n = el[Object.keys(el).find((k) => k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$"))];
    for (let i = 0; n && i < 60; i++, n = n.return) {
      const ed = n.memoizedProps?.editor;
      if (ed && typeof ed.apply === "function" && typeof ed.insertText === "function" && Array.isArray(ed.children)) return ed;
    }
    return null;
  };
  const slate = findSlate();
  const slateText = (n) => (typeof n.text === "string" ? n.text : (n.children || []).map(slateText).join(""));
  const content = () => (slate ? slateText(slate) : visible());

  if (isInput) {
    const proto = tag === "input" ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  } else if (slate) {
    const edge = (last) => {
      const path = [];
      let n = slate;
      while (n.children) {
        const i = last ? n.children.length - 1 : 0;
        path.push(i);
        n = n.children[i];
      }
      return { path, offset: last ? (n.text || "").length : 0 };
    };
    const hadText = content().length > 0;
    slate.apply({ type: "set_selection", properties: slate.selection, newProperties: { anchor: edge(false), focus: edge(true) } });
    if (hadText) slate.deleteFragment();
    slate.insertText(text);
  } else {
    // Otros editores enriquecidos: primero como si se tecleara; si no lo toma, como si se pegara.
    document.execCommand("selectAll", false);
    document.execCommand("insertText", false, text);
    await sleep(120);
    if (!visible().includes(text)) {
      const dt = new DataTransfer();
      dt.setData("text/plain", text);
      el.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: dt }));
    }
  }
  await sleep(200); // que la página procese el texto antes de enviarlo
  if (!isInput && !content().includes(text)) return { error: "Este campo no aceptó el texto" };
  if (!submit) return { ok: true, label };

  const sendButton = document.querySelector('[data-a-target="chat-send-button"]');
  if (el.matches('[data-a-target="chat-input"]') && sendButton) {
    sendButton.click();
  } else {
    const opts = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true };
    const notCanceled = el.dispatchEvent(new KeyboardEvent("keydown", opts));
    el.dispatchEvent(new KeyboardEvent("keypress", opts));
    el.dispatchEvent(new KeyboardEvent("keyup", opts));
    if (notCanceled && el.form) {
      el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit();
    }
  }
  // En un chat, enviar vacía el campo: si el texto sigue ahí, no se envió.
  if (!isInput) {
    for (let i = 0; i < 10 && content().includes(text); i++) await sleep(150);
    if (content().includes(text)) return { ok: true, label, notSent: true };
  }
  return { ok: true, label };
}

async function pageEnsurePlaying() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 30; i++) {
    const yt = document.getElementById("movie_player");
    if (yt && typeof yt.getPlayerState === "function") {
      await sleep(1500);
      // Durante un anuncio o al cargar, el estado no es 1 aunque ya esté sonando: se mira también el <video>.
      const playing = () => yt.getPlayerState() === 1 || [...document.querySelectorAll("video")].some((v) => !v.paused);
      if (!playing()) yt.playVideo();
      await sleep(1000);
      return playing() ? "playing" : "blocked";
    }
    await sleep(300);
  }
  return "noplayer";
}

async function pageFindYoutubeResult() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const walk = (o) => {
    if (!o || typeof o !== "object") return null;
    if (o.videoRenderer?.videoId) return o.videoRenderer.videoId;
    for (const k in o) { const r = walk(o[k]); if (r) return r; }
    return null;
  };
  for (let i = 0; i < 30; i++) {
    const id = walk(window.ytInitialData);
    if (id) return id;
    const a = document.querySelector('ytd-search a[href^="/watch?v="]');
    if (a) return new URL(a.href).searchParams.get("v");
    await sleep(300);
  }
  return null;
}

async function pageFindTwitchStream() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 30; i++) {
    const a = document.querySelector('a[data-a-target="preview-card-image-link"]');
    if (a) return a.href;
    await sleep(300);
  }
  return null;
}

// ---------- Herramientas ----------

async function reproducirYoutube({ consulta }) {
  if (!consulta) throw new Error("Falta qué buscar");
  const searchUrl = `https://www.youtube.com/results?search_query=${encodeURIComponent(consulta)}`;
  let videoId = null;
  try {
    // Rápido: leer los resultados sin abrir la página de búsqueda.
    const html = await (await fetch(searchUrl, { credentials: "omit" })).text();
    videoId = firstVideoIdFromHtml(html);
  } catch {}
  if (!videoId) {
    const tabId = await openInJarvisTab(searchUrl);
    videoId = await inPage(tabId, pageFindYoutubeResult);
  }
  if (!videoId) throw new Error(`No encontré resultados para "${consulta}"`);
  const tabId = await openInJarvisTab(`https://www.youtube.com/watch?v=${videoId}`);
  const state = await inPage(tabId, pageEnsurePlaying);
  if (state === "blocked")
    return `Abrí "${consulta}" pero el navegador bloqueó la reproducción automática (ver LEEME).`;
  return `Reproduciendo "${consulta}" en YouTube`;
}

async function abrirTwitch({ canal, juego }) {
  if (canal) {
    const c = twitchChannel(canal);
    await openInJarvisTab(`https://www.twitch.tv/${c}`);
    return `Abriendo el canal ${c} en Twitch`;
  }
  if (juego) {
    const tabId = await openInJarvisTab(`https://www.twitch.tv/directory/category/${twitchSlug(juego)}?sort=VIEWER_COUNT`);
    const href = await inPage(tabId, pageFindTwitchStream);
    if (href) {
      await openInJarvisTab(href);
      return `Abriendo un stream de ${juego}`;
    }
    await openInJarvisTab(`https://www.twitch.tv/search?term=${encodeURIComponent(juego)}`);
    return `No encontré la categoría exacta; busqué "${juego}" en Twitch`;
  }
  await openInJarvisTab("https://www.twitch.tv/directory");
  return "Abriendo Twitch";
}

async function controlMedia({ accion, segundos, velocidad }, value) {
  if (accion === "fullscreen" || accion === "exit_fullscreen") return pantallaCompleta(accion === "fullscreen");
  const tab = await getMediaTab();
  if (!tab) throw new Error("No hay ningún video o música abierto");
  if (accion === "forward" || accion === "rewind") value = Number(segundos ?? value ?? 10);
  if (accion === "speed") value = Math.max(0.25, Math.min(3, Number(velocidad ?? value ?? 1)));
  const r = await inPage(tab.id, pageMediaControl, [accion, value ?? null]);
  if (typeof r === "string" && r.startsWith("ERROR")) throw new Error(r.slice(7));
  return r;
}

// Pantalla completa = ventana del navegador a pantalla completa (+ modo cine en YouTube).
// No se usa 'focused', pero Windows podría traer la ventana al frente: probar fuera de partida.
async function pantallaCompleta(on) {
  const wid = await jarvisWindowId();
  if (wid == null) throw new Error("No hay ventana del navegador");
  const win = await chrome.windows.get(wid);
  if (on) {
    if (win.state !== "fullscreen") await chrome.storage.session.set({ prevWindowState: win.state });
    await chrome.windows.update(wid, { state: "fullscreen" });
    return "Pantalla completa";
  }
  const { prevWindowState } = await chrome.storage.session.get("prevWindowState");
  await chrome.windows.update(wid, { state: prevWindowState && prevWindowState !== "minimized" ? prevWindowState : "maximized" });
  return "Salí de pantalla completa";
}

async function desplazar({ direccion = "abajo", pantallas = 1 }) {
  const tab = await requirePageTab();
  return inPage(tab.id, pageScroll, [direccion, Number(pantallas) || 1]);
}

// Atrás/adelante desde la propia página: chrome.tabs.goBack se salta las entradas creadas sin un clic
// físico (y los clics de Jarvis son simulados), así que history.back() es más fiable.
function pageHistory(dir) {
  const nav = window.navigation;
  const can = dir < 0 ? (nav ? nav.canGoBack : history.length > 1) : nav ? nav.canGoForward : true;
  if (!can) return false;
  dir < 0 ? history.back() : history.forward();
  return true;
}

async function navegar({ accion }) {
  const tab = await requirePageTab();
  if (accion === "atras" || accion === "adelante") {
    const dir = accion === "atras" ? -1 : 1;
    // 1) Historial del mismo sitio (cubre YouTube/Twitch, que cambian de página sin recargar).
    let moved = await inPage(tab.id, pageHistory, [dir]).catch(() => false);
    // 2) Historial del navegador (páginas de otros sitios).
    if (!moved) {
      try {
        dir < 0 ? await chrome.tabs.goBack(tab.id) : await chrome.tabs.goForward(tab.id);
        moved = true;
      } catch {}
    }
    // 3) Último recurso: forzar history.back() si hay historial.
    if (!moved) {
      moved = await inPage(tab.id, (d) => {
        if (history.length < 2) return false;
        d < 0 ? history.back() : history.forward();
        return true;
      }, [dir]).catch(() => false);
    }
    if (!moved) throw new Error(dir < 0 ? "No hay página anterior" : "No hay página siguiente");
    return dir < 0 ? "Página anterior" : "Página siguiente";
  }
  await chrome.tabs.reload(tab.id);
  return "Página recargada";
}

async function pestana({ accion }) {
  const wid = await jarvisWindowId();
  if (wid == null) throw new Error("No hay ventana del navegador");
  const tabs = await chrome.tabs.query({ windowId: wid });
  const cur = tabs.find((t) => t.active);
  if (accion === "nueva") {
    await chrome.tabs.create({ windowId: wid, active: true });
    return "Pestaña nueva";
  }
  if (accion === "cerrar") {
    if (!cur) throw new Error("No hay pestaña activa");
    const jt = await getJarvisTab();
    await chrome.tabs.remove(cur.id).catch((e) => {
      throw new Error(/NTP/i.test(e.message) ? "El navegador no deja cerrar la pestaña nueva vacía desde una extensión" : e.message);
    });
    if (jt && jt.id === cur.id) await chrome.storage.session.remove("jarvisTabId");
    return "Pestaña cerrada";
  }
  if (tabs.length < 2) return "Solo hay una pestaña";
  const i = tabs.indexOf(cur);
  const next = tabs[(i + (accion === "anterior" ? -1 : 1) + tabs.length) % tabs.length];
  await chrome.tabs.update(next.id, { active: true }); // solo cambia la pestaña visible; no enfoca la ventana
  return `Pestaña: ${next.title?.slice(0, 50) || "siguiente"}`;
}

const NOT_SENT =
  "Escribí el mensaje pero el chat no lo envió (¿sesión iniciada, reglas del canal, modo solo seguidores o modo lento?)";

function pageIsSearchField(id) {
  const el = document.querySelector(`[data-jarvis-id="${id}"]`);
  if (!el) return false;
  if (el.type === "search" || el.getAttribute("role") === "searchbox" || el.closest('[role="search"]')) return true;
  if (/^(q|query|search|search_query)$/i.test(el.getAttribute("name") || "")) return true;
  return /^(busca|search)/i.test((el.getAttribute("placeholder") || el.getAttribute("aria-label") || "").trim());
}

// Envía un mensaje que el usuario acaba de confirmar.
export async function sendConfirmed({ tabId, url, id, texto }) {
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (!tab || tab.url !== url) throw new Error("La página cambió, así que no envié el mensaje");
  const r = await inPage(tabId, pageAct, [id, "escribir", texto, true]);
  if (!r || r.error) throw new Error(r?.error || "No pude escribir el mensaje");
  if (r.notSent) throw new Error(NOT_SENT);
  return "Mensaje enviado";
}

// ---------- Bajar lo que suena mientras Jarvis escucha o habla ----------

// Cambia el volumen del elemento <video>/<audio>, no el del reproductor, para no tocar la preferencia guardada.
function pageDuck(on, factor) {
  const restore = () => {
    for (const d of window.__jarvisDuck || []) {
      if (Math.abs(d.el.volume - d.low) < 0.02) d.el.volume = d.vol; // si alguien lo cambió entretanto, se respeta
    }
    window.__jarvisDuck = null;
    clearTimeout(window.__jarvisDuckTimer);
  };
  if (!on) return restore();
  if (!window.__jarvisDuck) {
    window.__jarvisDuck = [...document.querySelectorAll("video, audio")]
      .filter((el) => !el.paused && !el.muted && el.volume > 0)
      .map((el) => ({ el, vol: el.volume, low: el.volume * factor }));
    for (const d of window.__jarvisDuck) d.el.volume = d.low;
  }
  // Seguro: si la app se cierra a mitad, el volumen vuelve solo.
  clearTimeout(window.__jarvisDuckTimer);
  window.__jarvisDuckTimer = setTimeout(restore, 30000);
}

export async function duck(on, factor = 0.2) {
  const { duckedTabs = [] } = await chrome.storage.session.get("duckedTabs");
  let ids = duckedTabs;
  if (on) {
    // "audible" tarda un poco en marcarse: se incluye también la pestaña de Jarvis y la visible.
    const audible = await chrome.tabs.query({ audible: true });
    const own = [await getJarvisTab(), await getPageTab()].filter((t) => t && /^https?:/.test(t.url || ""));
    ids = [...new Set([...duckedTabs, ...[...audible, ...own].map((t) => t.id)])];
  }
  await chrome.storage.session.set({ duckedTabs: on ? ids : [] });
  const work = ids.map((tabId) =>
    chrome.scripting
      .executeScript({ target: { tabId, allFrames: true }, world: "MAIN", injectImmediately: true, func: pageDuck, args: [on, factor] })
      .catch(() => {})
  );
  await Promise.race([Promise.all(work), sleep(1500)]); // una página colgada no debe frenar las órdenes
}

// Nivel 2: hacer clic o escribir en algo que se ve en la página.
async function interactuarPagina({ accion = "click", objetivo, texto, enviar }, opts = {}) {
  if (!objetivo) throw new Error("No dijiste sobre qué elemento actuar");
  if (accion === "escribir" && !texto) throw new Error("No dijiste qué escribir");
  const tab = await requirePageTab();
  const page = await inPage(tab.id, pageCollect);
  let elements = page?.elements || [];
  if (accion === "escribir") {
    const fields = elements.filter((e) => e.kind === "campo");
    if (fields.length) elements = fields;
  }
  if (!elements.length) throw new Error("No veo elementos con los que interactuar en la pantalla");

  let id = localMatch(objetivo, elements);
  let via = "texto";
  if (id == null) {
    const { config } = await chrome.storage.session.get("config");
    if (!config) throw new Error("Sin configuración de IA: abre la app Jarvis");
    id = await chooseElement({ objetivo, accion, texto, page: { ...page, elements } }, config, opts.trace);
    via = "IA";
  }
  if (id == null || id < 0) throw new Error(`No encontré "${objetivo}" en la pantalla`);

  // Publicar un mensaje no se puede deshacer: por voz se pide un "sí" antes. Los buscadores no lo necesitan.
  if (accion === "escribir" && enviar && opts.confirm && !(await inPage(tab.id, pageIsSearchField, [id])))
    return { needConfirm: { tabId: tab.id, url: tab.url, id, texto } };

  const r = await inPage(tab.id, pageAct, [id, accion, texto || "", !!enviar]);
  if (r?.error) throw new Error(r.error);
  if (r?.href) {
    await chrome.tabs.update(tab.id, { url: r.href });
    return `Abriendo "${r.label || objetivo}"`;
  }
  if (r?.notSent) throw new Error(NOT_SENT);
  const el = elements.find((e) => e.id === id);
  const name = r?.label || el?.text || objetivo;
  console.debug(`[jarvis] ${accion} via ${via}:`, el);
  return accion === "escribir" ? `Escrito en "${name}"${enviar ? " y enviado" : ""}` : `Clic en "${name}"`;
}

async function volumen({ nivel, cambio }) {
  const r = await (nivel != null
    ? controlMedia({ accion: "volume" }, Number(nivel))
    : controlMedia({ accion: "volumeDelta" }, Number(cambio ?? 15)));
  // Si cambia el volumen a mano durante el modo ranked, ese pasa a ser el nivel del modo.
  const { ranked } = await chrome.storage.session.get("ranked");
  const level = Number(/^Volumen (\d+)/.exec(r)?.[1] ?? NaN);
  if (ranked && !Number.isNaN(level)) await chrome.storage.session.set({ ranked: { ...ranked, level } });
  return r;
}

// ---------- Modo ranked ----------

async function currentVolume() {
  const tab = await getMediaTab();
  return tab ? inPage(tab.id, pageMediaControl, ["getVolume", null]).catch(() => null) : null;
}

async function modoRanked({ activar = true }) {
  const { ranked, rankedVolume = 20 } = await chrome.storage.session.get(["ranked", "rankedVolume"]);
  if (!activar) {
    await chrome.storage.session.remove("ranked");
    if (!ranked) return "El modo ranked no estaba activado";
    if (ranked.prev != null && (await currentVolume()) != null) {
      await controlMedia({ accion: "volume" }, ranked.prev);
      return `Modo ranked desactivado, volumen ${ranked.prev}`;
    }
    return "Modo ranked desactivado";
  }
  const now = await currentVolume();
  await chrome.storage.session.set({ ranked: { level: rankedVolume, prev: ranked ? ranked.prev ?? now : now } });
  if (now == null) return `Modo ranked activado: lo que pongas sonará al ${rankedVolume}`;
  if (now <= rankedVolume) return `Modo ranked activado, el volumen ya estaba en ${now}`; // solo baja, nunca sube
  await controlMedia({ accion: "volume" }, rankedVolume);
  return `Modo ranked activado, volumen ${rankedVolume}`;
}

// Lo que se abre durante el modo ranked también empieza bajo. Se comprueba dos veces porque algunos
// reproductores ponen su propio volumen un momento después de cargar.
async function keepRankedVolume() {
  const { ranked } = await chrome.storage.session.get("ranked");
  if (!ranked) return;
  let seen = 0;
  for (let i = 0; i < 12 && seen < 2; i++) {
    const v = await currentVolume();
    if (v != null) {
      seen++;
      if (ranked.prev == null) {
        ranked.prev = v;
        await chrome.storage.session.set({ ranked });
      }
      if (v > ranked.level) await controlMedia({ accion: "volume" }, ranked.level).catch(() => {});
    }
    await sleep(v != null ? 1200 : 500);
  }
}

// ---------- Streams favoritos ----------

async function getFavorites() {
  const { favorites = [] } = await chrome.storage.session.get("favorites");
  return favorites;
}

// ¿Está en directo? Lee la página pública del canal, sin abrirla. Devuelve true, false o null (no se sabe).
async function liveStatus(fav) {
  const get = async (url) => {
    const res = await fetch(url, { credentials: "omit", signal: AbortSignal.timeout(6000) });
    return res.ok ? res.text() : "";
  };
  try {
    if (fav.platform === "youtube") {
      const html = await get(`${channelUrl(fav)}/live`);
      return html ? /"isLiveNow":\s*true/.test(html) : null;
    }
    for (let i = 0; i < 2; i++) {
      const html = await get(channelUrl(fav));
      if (/isLiveBroadcast\\?"?:\s*true/.test(html)) return true;
      // Sin los datos del canal (página genérica de Twitch o bloqueo de Kick) no se puede saber.
      const known = fav.platform === "kick" ? /ProfilePage/.test(html) : /<title>(?!Twitch<)[^<]+/.test(html);
      if (known) return false;
      if (fav.platform === "kick") return null;
    }
  } catch {}
  return null;
}

// Lo mismo, mirando el canal ya abierto.
async function pageIsLive() {
  const live = () =>
    !!document.querySelector('.live-time, [data-testid="viewer-count"], [data-a-target="animated-channel-viewers-count"]') ||
    [...document.querySelectorAll('script[type="application/ld+json"]')].some((s) => /"isLiveBroadcast":\s*true/.test(s.textContent));
  for (let i = 0; i < 12; i++) {
    if (live()) return true;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

const liveUrl = (fav) => channelUrl(fav) + (fav.platform === "youtube" ? "/live" : "");
const favName = (fav) => fav.names?.[0] || fav.id;

async function abrirFavorito({ nombre, otro }) {
  const favorites = await getFavorites();
  if (!favorites.length) throw new Error("No tienes streams favoritos. Abre un canal y di: agrega este canal a favoritos");

  if (nombre) {
    const fav = matchFavorite(nombre, favorites);
    if (!fav) throw new Error(`No tengo a "${nombre}" en favoritos`);
    const status = await liveStatus(fav);
    const tabId = await openInJarvisTab(status === false ? channelUrl(fav) : liveUrl(fav), 4000);
    const live = status ?? (fav.platform === "youtube" ? null : await inPage(tabId, pageIsLive).catch(() => null));
    if (live === false) return { info: true, text: `${favName(fav)} no está en directo. Te abrí su canal` };
    return `Abriendo a ${favName(fav)} en ${fav.platform}`;
  }

  let list = favorites;
  if (otro) {
    const cur = channelFromUrl((await getPageTab())?.url || "");
    const i = cur ? favorites.findIndex((f) => f.platform === cur.platform && f.id === cur.id) : -1;
    if (i >= 0) list = [...favorites.slice(i + 1), ...favorites.slice(0, i)]; // sigue desde el actual, sin repetirlo
  }
  const statuses = list.map(liveStatus); // todos a la vez, pero se eligen por orden de preferencia
  for (let i = 0; i < list.length; i++) {
    const status = await statuses[i];
    if (status === false || (status === null && list[i].platform === "youtube")) continue;
    const tabId = await openInJarvisTab(liveUrl(list[i]), 4000);
    if (status || (await inPage(tabId, pageIsLive).catch(() => false))) return `Abriendo a ${favName(list[i])} en ${list[i].platform}`;
  }
  return { info: true, text: otro ? "No hay otro favorito en directo ahora" : "Ninguno de tus favoritos está en directo ahora" };
}

async function guardarFavorito({ apodos = [], canal, plataforma }, opts) {
  const page = channelFromUrl((await getPageTab())?.url || "");
  const fav = canal
    ? { platform: plataforma || page?.platform || "twitch", id: canal.toLowerCase().replace(/^@/, "").replace(/[^\w.-]/g, "") }
    : page;
  if (!fav?.id) throw new Error("Abre primero el canal que quieres guardar");
  const names = apodos.map((a) => String(a).trim()).filter(Boolean);
  opts.sendToApp({ type: "favorite_add", ...fav, names });
  return `Guardé a ${fav.id} de ${fav.platform} en favoritos${names.length ? ` como ${names.join(", ")}` : ""}`;
}

async function quitarFavorito({ nombre }, opts) {
  const fav = matchFavorite(nombre, await getFavorites());
  if (!fav) throw new Error(`No tengo a "${nombre}" en favoritos`);
  opts.sendToApp({ type: "favorite_remove", platform: fav.platform, id: fav.id });
  return `Quité a ${favName(fav)} de favoritos`;
}

async function abrirUrl({ url }) {
  if (!/^https?:\/\//i.test(url || "")) url = `https://${url}`;
  await openInJarvisTab(url);
  return `Abriendo ${url}`;
}

async function buscarWeb({ consulta }) {
  await openInJarvisTab(`https://www.google.com/search?q=${encodeURIComponent(consulta || "")}`);
  return `Buscando "${consulta}"`;
}

async function cerrarPestana() {
  const tab = await getJarvisTab();
  if (!tab) return "No había pestaña de Jarvis abierta";
  await chrome.tabs.remove(tab.id);
  await chrome.storage.session.remove("jarvisTabId");
  return "Pestaña cerrada";
}

const HANDLERS = {
  reproducir_youtube: reproducirYoutube,
  abrir_twitch: abrirTwitch,
  control_media: (a) => controlMedia(a),
  volumen: (a) => volumen(a),
  abrir_url: abrirUrl,
  buscar_web: buscarWeb,
  cerrar_pestana: cerrarPestana,
  desplazar,
  navegar,
  pestana,
  interactuar_pagina: interactuarPagina,
  abrir_favorito: abrirFavorito,
  guardar_favorito: guardarFavorito,
  quitar_favorito: quitarFavorito,
  modo_ranked: modoRanked,
  responder: async ({ mensaje }) => mensaje || "",
};

export async function runTool(call, opts = {}) {
  const fn = HANDLERS[call.name];
  if (!fn) throw new Error(`Herramienta desconocida: ${call.name}`);
  const r = await fn(call.args || {}, opts);
  if (["reproducir_youtube", "abrir_twitch", "abrir_favorito", "abrir_url"].includes(call.name)) keepRankedVolume().catch(() => {});
  return r;
}
