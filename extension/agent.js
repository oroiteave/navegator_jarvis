// Agente de IA: convierte una orden en texto en llamadas a herramientas.
// Proveedores: gemini | groq | openrouter (todos con plan gratuito).

export const TOOLS = [
  {
    name: "reproducir_youtube",
    description:
      "Busca en YouTube y reproduce el primer resultado. Úsalo para música, canciones, artistas, videos, podcasts o 'algo para escuchar'. " +
      "Si el usuario pide un género o ambiente (ej. 'música para concentrarme'), crea una búsqueda buena (ej. 'lofi hip hop mix').",
    parameters: {
      type: "object",
      properties: {
        consulta: { type: "string", description: "Texto a buscar en YouTube" },
      },
      required: ["consulta"],
    },
  },
  {
    name: "abrir_twitch",
    description:
      "Abre un stream de Twitch. Usa 'canal' si nombra a un streamer; usa 'juego' si pide un stream de un juego o categoría (se abre el canal en vivo con más espectadores).",
    parameters: {
      type: "object",
      properties: {
        canal: { type: "string", description: "Nombre del canal de Twitch, sin espacios" },
        juego: { type: "string", description: "Nombre oficial del juego o categoría en inglés, ej. 'League of Legends', 'Just Chatting'" },
      },
    },
  },
  {
    name: "abrir_favorito",
    description:
      "Streams favoritos del usuario. Con 'nombre' abre ese favorito (por nombre o apodo). Sin 'nombre' abre el primero de la lista " +
      "que esté en directo: úsalo si pide 'un stream' sin decir cuál. Con otro=true cambia a otro favorito en directo.",
    parameters: {
      type: "object",
      properties: {
        nombre: { type: "string", description: "Nombre o apodo, solo si está en la lista de favoritos" },
        otro: { type: "boolean", description: "true para cambiar a un favorito distinto del que se está viendo" },
      },
    },
  },
  {
    name: "guardar_favorito",
    description:
      "Guarda un canal en favoritos o le añade apodos ('agrega este canal a favoritos como bana', 'cuando diga bana abre bananirou de Kick'). " +
      "Sin 'canal' guarda el canal de la página actual.",
    parameters: {
      type: "object",
      properties: {
        apodos: { type: "array", items: { type: "string" }, description: "Cómo quiere llamarlo el usuario" },
        canal: { type: "string", description: "Nombre del canal, sin espacios, si lo dice" },
        plataforma: { type: "string", enum: ["kick", "twitch", "youtube"] },
      },
    },
  },
  {
    name: "quitar_favorito",
    description: "Quita un canal de los favoritos.",
    parameters: { type: "object", properties: { nombre: { type: "string" } }, required: ["nombre"] },
  },
  {
    name: "modo_ranked",
    description: "Activa o desactiva el modo ranked (el usuario juega una partida competitiva: el volumen baja y al salir se restaura).",
    parameters: { type: "object", properties: { activar: { type: "boolean" } }, required: ["activar"] },
  },
  {
    name: "control_media",
    description:
      "Controla el video o la música que está sonando: play/pausa, siguiente/anterior, silencio, adelantar/retroceder (segundos), " +
      "saltar anuncio, subtítulos, modo cine, pantalla completa, velocidad.",
    parameters: {
      type: "object",
      properties: {
        accion: {
          type: "string",
          enum: ["play", "pause", "toggle", "next", "previous", "mute", "unmute", "forward", "rewind", "skip_ad",
            "captions", "theater", "fullscreen", "exit_fullscreen", "speed"],
        },
        segundos: { type: "integer", description: "Para forward/rewind" },
        velocidad: { type: "number", description: "Para speed, ej. 1.5" },
      },
      required: ["accion"],
    },
  },
  {
    name: "desplazar",
    description: "Mueve (scroll) la página que se está viendo.",
    parameters: {
      type: "object",
      properties: {
        direccion: { type: "string", enum: ["abajo", "arriba", "inicio", "final"] },
        pantallas: { type: "number", description: "Cuánto mover, en pantallas (0.5 = un poco, 1 = normal, 3 = mucho)" },
      },
      required: ["direccion"],
    },
  },
  {
    name: "navegar",
    description: "Atrás, adelante o recargar la página actual.",
    parameters: {
      type: "object",
      properties: { accion: { type: "string", enum: ["atras", "adelante", "recargar"] } },
      required: ["accion"],
    },
  },
  {
    name: "pestana",
    description: "Cambia a la pestaña siguiente/anterior, cierra la pestaña actual o abre una nueva.",
    parameters: {
      type: "object",
      properties: { accion: { type: "string", enum: ["siguiente", "anterior", "cerrar", "nueva"] } },
      required: ["accion"],
    },
  },
  {
    name: "interactuar_pagina",
    description:
      "Hace clic o escribe en algo que se VE en la página actual: abrir un video, canal o enlace de la lista, pulsar un botón " +
      "(suscribirse, me gusta, seguir, aceptar…), escribir en un buscador o chat.",
    parameters: {
      type: "object",
      properties: {
        accion: { type: "string", enum: ["click", "escribir"] },
        objetivo: {
          type: "string",
          description:
            "Descripción del elemento tal como lo diría el usuario, incluyendo posición u orden si la menciona. " +
            "Ej: 'tercer video de la lista', 'botón suscribirse', 'video de minecraft', 'barra de búsqueda', 'chat'",
        },
        texto: { type: "string", description: "Solo para escribir: el texto a escribir" },
        enviar: { type: "boolean", description: "Solo para escribir: pulsar Enter después (buscar/enviar)" },
      },
      required: ["accion", "objetivo"],
    },
  },
  {
    name: "volumen",
    description: "Cambia el volumen del video/música. Usa 'nivel' (0-100) para un valor exacto o 'cambio' (ej. 15 o -15) para subir/bajar.",
    parameters: {
      type: "object",
      properties: {
        nivel: { type: "integer", description: "Volumen exacto 0-100" },
        cambio: { type: "integer", description: "Cuánto subir (positivo) o bajar (negativo)" },
      },
    },
  },
  {
    name: "abrir_url",
    description: "Abre una página web concreta en la pestaña de Jarvis.",
    parameters: {
      type: "object",
      properties: { url: { type: "string", description: "URL completa con https://" } },
      required: ["url"],
    },
  },
  {
    name: "buscar_web",
    description: "Busca algo en Google en la pestaña de Jarvis.",
    parameters: {
      type: "object",
      properties: { consulta: { type: "string" } },
      required: ["consulta"],
    },
  },
  {
    name: "responder",
    description: "Úsalo solo si la orden no corresponde a ninguna otra herramienta o no se entiende.",
    parameters: {
      type: "object",
      properties: { mensaje: { type: "string" } },
      required: ["mensaje"],
    },
  },
];

const IGNORE_TOOL = {
  name: "ignorar",
  description: "La frase no es una orden para el navegador.",
  parameters: { type: "object", properties: { motivo: { type: "string" } } },
};

const FOLLOWUP_PROMPT = `

IMPORTANTE: esta frase se captó justo después de otra orden, SIN que el usuario dijera "Jarvis". Puede ser una orden o puede que
esté hablando con amigos, con el juego o consigo mismo. Actúa solo si claramente es una orden para el navegador; ante la duda,
llama únicamente a ignorar. No uses responder para decir que no entendiste.`;

const SYSTEM_PROMPT = `Eres Jarvis, un asistente que controla el navegador mientras el usuario juega en otro monitor.
Recibes órdenes habladas ya transcritas (pueden tener errores de transcripción: interpreta la intención).
Responde SIEMPRE llamando una o más herramientas; nunca respondas solo con texto.
Reglas:
- "pon/reproduce/quiero escuchar <algo>" -> reproducir_youtube, salvo que mencione Twitch o "stream"/"directo" -> abrir_twitch.
- "pausa", "dale play", "siguiente", "anterior", "silencio", "adelanta", "salta el anuncio", "subtítulos" -> control_media.
- "súbele/bájale", "sube/baja el volumen", "volumen al 30" -> volumen.
- "baja", "sube", "más abajo", "baja la página", "hasta arriba" -> desplazar (mover la página, NO el volumen).
- "atrás", "recarga" -> navegar. "cambia de pestaña", "cierra la pestaña" -> pestana.
- Si se refiere a algo que se ve en la página actual ("abre el segundo video", "entra al de minecraft", "dale a suscribirse",
  "abre ese canal", "escribe hola en el chat") -> interactuar_pagina. Pon en 'objetivo' lo que describe, con la posición si la dice.
- "busca <algo>" estando en YouTube o Twitch -> interactuar_pagina escribir en la barra de búsqueda con enviar=true.
  "busca <algo>" en otras páginas -> buscar_web.
- Si pide varias cosas, llama varias herramientas en orden.
- Corrige nombres de artistas, canciones y streamers mal transcritos si es obvio.
- Si nombra a un favorito (o algo que suena muy parecido) -> abrir_favorito. "pon un stream" sin decir de qué ni de quién -> abrir_favorito sin nombre.
- "cuando diga/te diga X abre el canal Y (de Kick/Twitch)" -> solo guardar_favorito con apodos=[X], canal=Y: define un apodo, no pide abrirlo ahora.
- Kick ("Kik") no es Twitch: "abre el canal de X en Kick" -> abrir_url https://kick.com/x
- Las órdenes anteriores sirven para entender referencias: "otra de ese artista", "ahora en Twitch", "no, la otra", "me refería a…",
  "más de lo mismo". Ejecuta solo la orden actual; nunca repitas las anteriores por tu cuenta.`;

const PICK_TOOLS = [
  {
    name: "elegir_elemento",
    description: "Elige el elemento de la lista que corresponde a lo que pidió el usuario.",
    parameters: {
      type: "object",
      properties: { id: { type: "integer", description: "id del elemento de la lista" } },
      required: ["id"],
    },
  },
  {
    name: "ninguno",
    description: "Ningún elemento de la lista corresponde a lo pedido.",
    parameters: { type: "object", properties: { motivo: { type: "string" } } },
  },
];

const PICK_PROMPT = `Recibes la lista de elementos visibles en la pantalla de una página web y lo que el usuario quiere tocar.
Cada línea: id | tipo | texto | posición x,y (px desde arriba a la izquierda) | tamaño.
Elige el elemento correcto con elegir_elemento:
- "primero/segundo/tercero…" cuenta en orden de lectura (de arriba a abajo, de izquierda a derecha) solo entre los elementos del tipo pedido
  (por ejemplo, para "el segundo video" cuenta solo los enlaces que son títulos de videos, ignora menús, canales y botones).
- Para abrir un video o stream, prefiere el enlace con el título.
- Para escribir, elige un campo.
- Si nada encaja, usa ninguno.`;

function contextLine(ctx) {
  if (!ctx || !ctx.url) return "No hay ninguna página abierta.";
  return `Página que se ve ahora: "${ctx.title || ""}" (${ctx.url}).`;
}

const MEMORY_ITEMS = 6;
const MEMORY_MS = 15 * 60 * 1000;

// Memoria corta: las últimas órdenes recientes, de la más antigua a la más nueva.
export function memoryText(history = [], now = Date.now()) {
  const recent = history.filter((h) => now - h.at < MEMORY_MS).slice(0, MEMORY_ITEMS).reverse();
  if (!recent.length) return "";
  const lines = recent.map((h) => {
    const calls = (h.calls || []).map((c) => `${c.name}(${JSON.stringify(c.args || {}).slice(0, 160)})`).join(", ");
    return `- hace ${Math.round((now - h.at) / 1000)} s: "${h.command}"${calls ? ` -> ${calls}` : ""} -> ${String(h.text || "").slice(0, 140)}`;
  });
  return `Órdenes anteriores:\n${lines.join("\n")}\n`;
}

function favoritesText(favorites = []) {
  if (!favorites.length) return "";
  return `Streams favoritos, por orden de preferencia: ${favorites
    .map((f) => `${f.id} (${f.platform}${f.names?.length ? `; apodos: ${f.names.join(", ")}` : ""})`).join("; ")}\n`;
}

export async function runAgent(text, config, ctx, trace, { history, favorites, followup } = {}) {
  const user = `${contextLine(ctx)}\n${favoritesText(favorites)}${memoryText(history)}Orden: ${text}`;
  return callWithFallback(config, SYSTEM_PROMPT + (followup ? FOLLOWUP_PROMPT : ""), user,
    followup ? [...TOOLS, IGNORE_TOOL] : TOOLS, trace, "orden");
}

// Nivel 2: la IA elige qué elemento de la página tocar. Devuelve el id o null.
export async function chooseElement({ objetivo, accion, texto, page }, config, trace) {
  const lines = page.elements.map((e) => `${e.id} | ${e.kind} | ${e.text} | ${e.x},${e.y} | ${e.w}x${e.h}`);
  const user =
    `Página: "${page.title}" (${page.url}), pantalla ${page.vw}x${page.vh}\n` +
    `El usuario quiere ${accion === "escribir" ? `escribir "${texto}" en` : "hacer clic en"}: ${objetivo}\n\nElementos:\n${lines.join("\n")}`;
  const calls = await callWithFallback(config, PICK_PROMPT, user, PICK_TOOLS, trace, "elemento");
  const pick = calls.find((c) => c.name === "elegir_elemento");
  const id = pick ? Number(pick.args.id) : NaN;
  return page.elements.some((e) => e.id === id) ? id : null;
}

// Prueba el proveedor elegido y, si falla (límite, saturación, red), los demás que tengan clave.
// Cada intento se anota en trace para que el registro de la app muestre qué modelo se usó.
async function callWithFallback(config, system, user, tools, trace = [], use = "") {
  const first = (config.provider || "gemini").toLowerCase();
  const order = [first, ...["gemini", "groq", "openrouter"].filter((p) => p !== first && config.keys?.[p])];
  const errors = [];
  for (const provider of order) {
    const t0 = Date.now();
    const note = (error) =>
      trace.push({ use, provider, model: config.models?.[provider] || "", ms: Date.now() - t0, error });
    try {
      const calls = await callProvider(provider, config, system, user, tools);
      note(null);
      return calls;
    } catch (e) {
      note(String(e.message).slice(0, 200));
      errors.push(e.message);
    }
  }
  throw new Error(errors.join(" | "));
}

async function callProvider(provider, config, system, user, tools) {
  if (provider === "gemini") return callGemini(config, system, user, tools);
  if (provider === "groq")
    return callOpenAICompat("https://api.groq.com/openai/v1/chat/completions", config.keys.groq, config.models.groq,
      system, user, tools, "required");
  if (provider === "openrouter")
    return callOpenAICompat("https://openrouter.ai/api/v1/chat/completions", config.keys.openrouter, config.models.openrouter,
      system, user, tools, "auto");
  throw new Error(`Proveedor desconocido: ${provider}`);
}

async function httpError(res, provider) {
  let detail = "";
  try {
    detail = (await res.text()).slice(0, 300);
  } catch {}
  if (res.status === 429) return new Error(`${provider}: límite gratuito alcanzado (429). Espera o cambia de proveedor.`);
  if (res.status === 401 || res.status === 403) return new Error(`${provider}: clave inválida o sin permiso (${res.status}).`);
  return new Error(`${provider}: error ${res.status} ${detail}`);
}

async function callGemini(config, system, userMsg, tools) {
  const key = config.keys.gemini;
  if (!key) throw new Error("Falta GEMINI_API_KEY en CLAVES.env");
  const model = config.models.gemini || "gemini-3.5-flash-lite";
  const res = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-goog-api-key": key },
      body: JSON.stringify({
        systemInstruction: { parts: [{ text: system }] },
        contents: [{ role: "user", parts: [{ text: userMsg }] }],
        tools: [{ functionDeclarations: tools }],
        toolConfig: { functionCallingConfig: { mode: "ANY" } },
        generationConfig: { temperature: 0.2 },
      }),
    }
  );
  if (!res.ok) throw await httpError(res, "Gemini");
  const data = await res.json();
  const parts = data?.candidates?.[0]?.content?.parts || [];
  const calls = parts.filter((p) => p.functionCall).map((p) => ({ name: p.functionCall.name, args: p.functionCall.args || {} }));
  if (!calls.length) {
    const txt = parts.map((p) => p.text).filter(Boolean).join(" ");
    return [{ name: "responder", args: { mensaje: txt || "No entendí la orden." } }];
  }
  return calls;
}

async function callOpenAICompat(url, key, model, system, userMsg, tools, toolChoice) {
  if (!key) throw new Error("Falta la API key del proveedor en CLAVES.env");
  if (!model) throw new Error("Falta el modelo del proveedor en CLAVES.env");
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
    body: JSON.stringify({
      model,
      temperature: 0.2,
      messages: [
        { role: "system", content: system },
        { role: "user", content: userMsg },
      ],
      tools: tools.map((t) => ({ type: "function", function: t })),
      tool_choice: toolChoice,
    }),
  });
  if (!res.ok) throw await httpError(res, url.includes("groq") ? "Groq" : "OpenRouter");
  const data = await res.json();
  const msg = data?.choices?.[0]?.message || {};
  const calls = (msg.tool_calls || []).map((tc) => {
    let args = {};
    try {
      args = JSON.parse(tc.function.arguments || "{}");
    } catch {}
    return { name: tc.function.name, args };
  });
  if (!calls.length) return [{ name: "responder", args: { mensaje: msg.content || "No entendí la orden." } }];
  return calls;
}
