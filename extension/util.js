// Funciones puras (sin APIs de Chrome) para poder probarlas aparte.

export function normalize(text) {
  return (text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/(\d)[.,](\d)/g, "$1§$2") // conservar decimales ("1.5")
    .replace(/[¡!¿?.,;:"']/g, " ")
    .replace(/§/g, ".")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(oye |hey |ey )?jarvis\s*/, "")
    .replace(/\s*(por favor|porfa|porfavor)$/, "")
    .trim();
}

const NUM_WORDS = {
  un: 1, uno: 1, una: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5, seis: 6, siete: 7, ocho: 8, nueve: 9,
  diez: 10, quince: 15, veinte: 20, treinta: 30, cuarenta: 40, cincuenta: 50, sesenta: 60, noventa: 90,
  cien: 100, medio: 0.5,
};

export function parseNum(s) {
  if (s == null) return null;
  s = String(s).trim();
  if (/^\d+([.,]\d+)?$/.test(s)) return Number(s.replace(",", "."));
  return NUM_WORDS[s] ?? null;
}

// Órdenes simples que no necesitan IA (instantáneas y no gastan cuota).
// Devuelve una lista de llamadas a herramientas o null.
// Ojo: "baja"/"sube" solos = mover la página; "bájale"/"súbele" = volumen.
// favorites: streams favoritos del usuario. last: acciones de la orden anterior (para "otra vez").
export function quickCommand(text, { favorites = [], last = null } = {}) {
  const t = normalize(text);
  if (!t) return null;
  if (last?.length && /^(otra vez|de nuevo|repite(lo)?|repite eso|hazlo (otra vez|de nuevo))$/.test(t)) return last;
  const own = rankedCommand(t) || favoriteCommand(t, favorites);
  if (own) return own;
  const media = (accion, extra = {}) => [{ name: "control_media", args: { accion, ...extra } }];
  const scroll = (direccion, pantallas = 1) => [{ name: "desplazar", args: { direccion, pantallas } }];
  const nav = (accion) => [{ name: "navegar", args: { accion } }];
  const tab = (accion) => [{ name: "pestana", args: { accion } }];
  let m;

  // --- volumen
  m = t.match(/^(?:pon |sube |baja |deja )?(?:el )?volumen (?:al |a |en )?(\d{1,3})(?: ?%| por ?ciento)?$/);
  if (m) return [{ name: "volumen", args: { nivel: Math.min(100, Number(m[1])) } }];
  if (/^(sube(lo|le)?|mas)( el)? (volumen|fuerte)$|^sube(le|lo)$|^mas fuerte$/.test(t))
    return [{ name: "volumen", args: { cambio: 15 } }];
  if (/^(baja(lo|le)?|menos)( el)? (volumen|fuerte)$|^baja(le|lo)$|^mas (bajo|despacio)$/.test(t))
    return [{ name: "volumen", args: { cambio: -15 } }];

  // --- mover la página
  if (/^(hasta abajo|al final|abajo del todo|baja hasta (abajo|el final)|(al )?final de la pagina)$/.test(t)) return scroll("final");
  if (/^(hasta arriba|al (principio|inicio)|arriba del todo|vuelve arriba|sube hasta arriba|(al )?inicio de la pagina)$/.test(t)) return scroll("inicio");
  m = t.match(/^(?:baja|bajar|abajo|mas abajo|sigue bajando|scroll(?: hacia)?(?: abajo)?|desliza(?: hacia)? abajo)(?: la pagina)?(?: (un poco|un poquito|mucho|un monton|mas))?(?: mas)?$/);
  if (m) return scroll("abajo", /poc|poquit/.test(m[1] || "") ? 0.5 : /mucho|monton/.test(m[1] || "") ? 2.5 : 1);
  m = t.match(/^(?:sube|subir|arriba|mas arriba|sigue subiendo|scroll(?: hacia)? arriba|desliza(?: hacia)? arriba)(?: la pagina)?(?: (un poco|un poquito|mucho|un monton|mas))?(?: mas)?$/);
  if (m) return scroll("arriba", /poc|poquit/.test(m[1] || "") ? 0.5 : /mucho|monton/.test(m[1] || "") ? 2.5 : 1);

  // --- adelantar / retroceder el video ("adelanta 30 segundos", "retrocede un minuto")
  m = t.match(/^(?:adelanta(?:lo|le)?|avanza(?:lo|le)?)(?: (\S+))?(?: (segundos?|minutos?|seg|min))?$/);
  if (m && (m[1] == null || parseNum(m[1]) != null)) {
    const n = (parseNum(m[1]) ?? 10) * (/^min/.test(m[2] || "") ? 60 : 1);
    return media("forward", { segundos: n });
  }
  m = t.match(/^(?:retrocede(?:lo|le)?|atrasa(?:lo|le)?|rebobina|regresa|devuelve(?:lo|le)?)(?: (\S+))(?: (segundos?|minutos?|seg|min))?$/);
  if (m && parseNum(m[1]) != null) {
    const n = parseNum(m[1]) * (/^min/.test(m[2] || "") ? 60 : 1);
    return media("rewind", { segundos: n });
  }
  if (/^(retrocede(lo|le)?|rebobina)$/.test(t)) return media("rewind", { segundos: 10 });

  // --- extras del reproductor
  if (/^(salta(r)?|quita(r)?|omite|omitir|skip(ea)?)( el| los| la)? (anuncios?|ad|ads|publicidad)$/.test(t)) return media("skip_ad");
  if (/^((pon|activa|quita|desactiva|muestra) )?(los )?subtitulos$/.test(t)) return media("captions");
  if (/^(sal(ir)?|quita(r)?) (de )?(la )?pantalla completa$/.test(t)) return media("exit_fullscreen");
  if (/^((pon(lo|le)?|ponlo en) )?(en )?pantalla completa$/.test(t)) return media("fullscreen");
  if (/^(modo (cine|teatro)|pantalla (grande|ancha))$/.test(t)) return media("theater");
  m = t.match(/^velocidad (?:x ?)?(normal|\S+)$/);
  if (m && (m[1] === "normal" || parseNum(m[1]) != null)) return media("speed", { velocidad: m[1] === "normal" ? 1 : parseNum(m[1]) });

  // --- navegación y pestañas
  if (/^(atras|ve atras|vuelve( atras)?|regresa|pagina anterior|vuelve a la pagina anterior)$/.test(t)) return nav("atras");
  if (/^(adelante|ve adelante|pagina siguiente)$/.test(t)) return nav("adelante");
  if (/^(recarga|actualiza|refresca)(la)?( la pagina)?$|^f5$/.test(t)) return nav("recargar");
  if (/^(siguiente pestana|pestana siguiente|cambia de pestana|otra pestana)$/.test(t)) return tab("siguiente");
  if (/^(pestana anterior|anterior pestana)$/.test(t)) return tab("anterior");
  if (/^(cierra (la |esta )?pestana|cierra esto|cierra eso)$/.test(t)) return tab("cerrar");
  if (/^(abre una |nueva )pestana( nueva)?$/.test(t)) return tab("nueva");

  // --- clic directo por texto ("clic en suscribirse", "dale clic a configuración")
  m = t.match(/^(?:haz |dale |da )?(?:clic|click|clik)(?: (?:en|a|al|sobre))? (.+)$/);
  if (m) return [{ name: "interactuar_pagina", args: { accion: "click", objetivo: m[1] } }];

  // --- media básica
  if (/^(quita(le)? el (silencio|mute)|desilencia|unmute|activa el sonido)$/.test(t)) return media("unmute");
  if (/^(silencio|silencia(lo)?|mute|mutea(lo)?|calla(te)?)$/.test(t)) return media("mute");
  if (/^(pausa|pausalo|pausa(r)? (el )?(video|musica|cancion|stream)|para|detente|stop|deten(lo)?)$/.test(t)) return media("pause");
  if (/^(play|dale( play)?|reanuda(lo)?|continua|sigue|reproduce|quita la pausa)$/.test(t)) return media("play");
  if (/^((la |el )?siguiente( cancion| video)?|next|salta(la|lo)?|skip|otra( cancion)?)$/.test(t)) return media("next");
  if (/^((la |el )?anterior( cancion| video)?|previous|vuelve a la anterior)$/.test(t)) return media("previous");
  return null;
}

// ---------- Elegir un elemento de la página por texto, sin IA ----------

const ORDINAL = /\b(primer[oa]?|segund[oa]|tercer[oa]?|cuart[oa]|quint[oa]|sext[oa]|ultim[oa]|penultim[oa]|\d+(º|°|ro|do|to|vo)?|de (arriba|abajo)|izquierda|derecha|grande|pequen[oa])\b/;
const FILLER = /\b(el|la|los|las|un|una|boton|enlace|link|de|del|en|al|que dice|opcion|pestana)\b/g;

function plain(s) {
  return (s || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9 ]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

// Devuelve el id del elemento si hay una coincidencia clara y única; si no, null (decide la IA).
export function localMatch(objetivo, elements) {
  const raw = plain(objetivo);
  if (!raw || ORDINAL.test(raw)) return null;
  const goal = raw.replace(FILLER, " ").replace(/\s+/g, " ").trim();
  if (goal.length < 3) return null;
  const scored = [];
  for (const el of elements) {
    const txt = plain(el.text);
    if (!txt) continue;
    let s = 0;
    if (txt === goal) s = 100;
    else if (txt.startsWith(goal + " ") || txt.endsWith(" " + goal)) s = 85;
    else if (goal.length >= 4 && txt.includes(goal)) s = 75;
    if (s) scored.push({ id: el.id, s, len: txt.length });
  }
  if (!scored.length) return null;
  scored.sort((a, b) => b.s - a.s || a.len - b.len);
  const [best, second] = scored;
  if (best.s < 75) return null;
  if (second && second.s === best.s) return null; // ambiguo: que decida la IA
  return best.id;
}

export function twitchSlug(name) {
  return (name || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function twitchChannel(name) {
  return (name || "").toLowerCase().replace(/[^a-z0-9_]/g, "");
}

// Extrae el primer videoId (no anuncio) del HTML de resultados de YouTube.
export function firstVideoIdFromHtml(html) {
  const m = html.match(/"videoRenderer":\{"videoId":"([\w-]{11})"/);
  if (m) return m[1];
  const m2 = html.match(/"lockupViewModel":\{"contentImage":.*?"contentId":"([\w-]{11})"/);
  if (m2) return m2[1];
  const m3 = html.match(/\/watch\?v=([\w-]{11})/);
  return m3 ? m3[1] : null;
}

// ---------- Modo ranked ----------

const RANKED = "r[ae]n(?:ck|k|qu|c)[a-z]{0,4}"; // ranked, ranket, ranqued, rankeds…
const RANKED_ON = new RegExp(`^(?:(?:pon|ponme|ponte|activa|inicia|empieza|entra)(?: en| al| el| a)? )?(?:el )?modo (?:de )?(?:${RANKED}|competitivo)$`);
const RANKED_OFF = new RegExp(
  `^(?:(?:sal|salir|salte|quita|desactiva|termina|apaga|fin|acabo|termino|se acabo)(?: del| de)?(?: el| la)? (?:modo )?(?:de )?(?:${RANKED}|competitivo)|(?:(?:pon|activa|vuelve al?)(?: el)? )?modo normal)$`
);

function rankedCommand(t) {
  if (RANKED_OFF.test(t)) return [{ name: "modo_ranked", args: { activar: false } }];
  if (RANKED_ON.test(t)) return [{ name: "modo_ranked", args: { activar: true } }];
  return null;
}

// ---------- Streams favoritos ----------

const RESERVED = new Set(["directory", "browse", "search", "settings", "following", "category", "categories", "videos", "downloads",
  "jobs", "p", "u", "user", "login", "signup", "events", "clips", "subscriptions", "wallet", "inventory", "drops", "turbo", "store", "dashboard"]);

export function channelUrl({ platform, id }) {
  if (platform === "kick") return `https://kick.com/${id}`;
  if (platform === "youtube") return `https://www.youtube.com/@${id}`;
  return `https://www.twitch.tv/${id}`;
}

// Canal al que pertenece una página, o null si no es la de un canal.
export function channelFromUrl(url) {
  let u;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  const host = u.hostname.replace(/^(www|m)\./, "");
  const first = decodeURIComponent(u.pathname.split("/")[1] || "");
  if (host === "youtube.com") return /^@[\w.-]+$/.test(first) ? { platform: "youtube", id: first.slice(1).toLowerCase() } : null;
  const platform = { "kick.com": "kick", "twitch.tv": "twitch" }[host];
  if (!platform || !/^[\w-]+$/.test(first) || RESERVED.has(first.toLowerCase())) return null;
  return { platform, id: first.toLowerCase() };
}

// Clave fonética: "vana", "banna" y "bana" quedan iguales, porque la transcripción varía.
function phonetic(s) {
  return plain(s)
    .replace(/\b(el|la|los|las|un|una|de|del|al)\b/g, " ")
    .replace(/ck|qu|q/g, "k")
    .replace(/c([ei])/g, "s$1")
    .replace(/c/g, "k")
    .replace(/v/g, "b")
    .replace(/z/g, "s")
    .replace(/h/g, "")
    .replace(/y/g, "i")
    .replace(/w/g, "u")
    .replace(/\s+/g, "")
    .replace(/(.)\1+/g, "$1");
}

function distance(a, b) {
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[b.length];
}

// Favorito cuyo nombre o apodo coincide. Con fuzzy admite una o dos letras mal oídas, si no hay duda.
export function matchFavorite(name, favorites, fuzzy = true) {
  const goal = phonetic(name);
  if (!goal) return null;
  const scored = favorites.map((f) => {
    const keys = [f.id, ...(f.names || [])].map(phonetic).filter(Boolean);
    return { f, d: Math.min(...keys.map((k) => (k === goal ? 0 : k.length < 4 ? 99 : distance(k, goal) <= (k.length >= 8 ? 2 : 1) ? distance(k, goal) : 99))) };
  });
  const exact = scored.find((s) => s.d === 0);
  if (exact) return exact.f;
  if (!fuzzy) return null;
  scored.sort((a, b) => a.d - b.d);
  const [best, second] = scored;
  return best && best.d < 99 && (!second || second.d > best.d) ? best.f : null;
}

const VERB = "(?:abre|abreme|abri|pon|ponme|pone|entra|metete|quiero ver|ver|muestrame)";
const STREAM = "(?:stream|streams|streaming|streamer|directo|directos|live)";

function favoriteCommand(t, favorites) {
  let m = t.match(/^(?:agrega|agregalo|agregala|anade|anadelo|guarda|guardalo|mete|metelo|pon|ponlo)(?: (?:a )?(?:este|esta|el|la|al))?(?: (?:stream|canal|directo|streamer))?(?: (?:a|en))?(?: (?:mis|los|la lista de))? favoritos(?: como (.+))?$/);
  if (m) return [{ name: "guardar_favorito", args: { apodos: m[1] ? m[1].split(/ o | y /) : [] } }];
  m = t.match(/^(?:quita|elimina|borra|saca)(?: (?:a|al))? (.+?) de(?: mis| los)? favoritos$/);
  if (m) return [{ name: "quitar_favorito", args: { nombre: m[1] } }];
  if (!favorites.length) return null;

  if (new RegExp(`^(?:(?:${VERB}|cambia (?:a|de)) )?(?:(?:a )?otro|siguiente) ${STREAM}$|^cambia de ${STREAM}$`).test(t))
    return [{ name: "abrir_favorito", args: { otro: true } }];
  if (new RegExp(`^${VERB} (?:(?:a )?(?:un|algun|cualquier|mi|uno de mis) )?${STREAM}(?: (?:favorito|favoritos|preferido|de (?:mis|los) (?:favoritos|mios)|de mi lista))?$`).test(t))
    return [{ name: "abrir_favorito", args: {} }];

  m = t.match(new RegExp(`^${VERB} (?:(?:a|al|en) )?(?:(?:el|la) )?(?:(${STREAM}|canal) )?(?:(?:de|del|al|a) )?(.+?)(?: en (kick|kik|quick|twitch|youtube))?$`));
  if (!m) return null;
  const fav = matchFavorite(m[2], favorites, !!m[1]); // sin decir "stream" o "canal" tiene que coincidir exacto
  const platform = m[3] && (/^t/.test(m[3]) ? "twitch" : /^y/.test(m[3]) ? "youtube" : "kick");
  if (!fav || (platform && platform !== fav.platform)) return null;
  return [{ name: "abrir_favorito", args: { nombre: fav.id } }];
}
