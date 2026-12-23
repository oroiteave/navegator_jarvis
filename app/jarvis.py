"""Jarvis: escucha la palabra clave, transcribe la orden y se la envía a la extensión.

Uso:
    Jarvis.exe / pythonw jarvis.py  -> abre la ventana y queda en la bandeja del sistema
    ... --bandeja                    -> arranca solo en la bandeja (al iniciar Windows)
    python jarvis.py --texto         -> modo prueba: escribes órdenes en la consola (sin micrófono)
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import queue
import re
import socket
import sys
import threading
import time
import unicodedata
import uuid
import wave
from pathlib import Path

# Al ejecutarse como programa, este archivo es "__main__". La ventana hace "import jarvis": sin esto
# cargaría una segunda copia con su propia configuración y su propio registro.
if __name__ == "__main__":
    sys.modules.setdefault("jarvis", sys.modules[__name__])

FROZEN = getattr(sys, "frozen", False)  # ¿es Jarvis.exe?
if FROZEN:  # Jarvis.exe vive en la carpeta principal, junto a CLAVES.env
    ROOT = Path(sys.executable).resolve().parent
    APP_DIR = ROOT / "app"
else:
    APP_DIR = Path(__file__).resolve().parent
    ROOT = APP_DIR.parent
APP_DIR.mkdir(exist_ok=True)
ENV_FILE = ROOT / "CLAVES.env"
STREAMS_FILE = ROOT / "STREAMS.txt"
LOG_FILE = APP_DIR / "jarvis.log"

SR = 16000          # frecuencia de muestreo que usa openWakeWord
FRAME = 1280        # 80 ms por bloque
FRAME_S = FRAME / SR

_handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    _handlers.append(logging.StreamHandler(sys.stdout))


class RecentLog(logging.Handler):
    """Guarda las últimas líneas del registro para mostrarlas en la ventana."""

    def __init__(self):
        super().__init__()
        from collections import deque
        self.lines = deque(maxlen=300)
        self.count = 0

    def emit(self, record):
        self.lines.append(self.format(record))
        self.count += 1


RECENT = RecentLog()
_handlers.append(RECENT)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=_handlers)
logging.getLogger("websockets").setLevel(logging.WARNING)
logging.getLogger("comtypes").setLevel(logging.WARNING)
log = logging.getLogger("jarvis")

# ---------------------------------------------------------------- config

DEFAULTS = {
    "GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": "",
    "LLM_PROVIDER": "gemini",
    "GEMINI_MODEL": "gemini-3.5-flash-lite",
    "GROQ_MODEL": "qwen/qwen3.8-27b",
    "OPENROUTER_MODEL": "google/gemma-4-31b-it:free",
    "STT_PROVIDER": "groq", "STT_LANGUAGE": "es",
    "WAKE_ENGINE": "vosk", "WAKE_WORD": "jarvis", "VOSK_MODEL": "",
    "WAKE_MODEL": "hey_jarvis", "WAKE_THRESHOLD": "0.5",
    "VOICE_MODE": "importante", "VOICE_NAME": "", "VOICE_RATE": "1", "VOICE_VOLUME": "90",
    "DUCK": "1", "DUCK_LEVEL": "20", "CONFIRM_SEND": "1",
    "FOLLOWUP_SECONDS": "7", "RANKED_VOLUME": "20",
    "MIC_DEVICE": "", "MIC_GAIN": "1", "SOUNDS": "1", "WS_PORT": "8765", "EXTENSION_ID": "",
}
CFG: dict[str, str] = {}


def load_config() -> None:
    cfg = dict(DEFAULTS)
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip().upper()] = v.strip().strip('"').strip("'")
    else:
        log.warning("No existe %s; se usan valores por defecto", ENV_FILE)
    CFG.clear()
    CFG.update(cfg)


def save_env(updates: dict) -> None:
    """Cambia valores de CLAVES.env conservando los comentarios y el orden."""
    clean = {k.upper(): re.sub(r"[\r\n]+", " ", str(v)).strip() for k, v in updates.items()}
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.exists() else []
    done = set()
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1).upper() in clean and m.group(1).upper() not in done:
            key = m.group(1).upper()
            lines[i] = f"{key}={clean[key]}"
            done.add(key)
    missing = [k for k in clean if k not in done]
    if missing:
        lines += ["", "# --- Ajustes guardados desde la ventana de Jarvis"] + [f"{k}={clean[k]}" for k in missing]
    tmp = ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, ENV_FILE)


def cfg_num(key: str, low: float, high: float) -> float:
    """Valor numérico de la configuración; si está mal escrito, el predeterminado."""
    try:
        v = float(CFG.get(key) or DEFAULTS[key])
    except ValueError:
        v = float(DEFAULTS[key])
    return max(low, min(high, v))


# ---------------------------------------------------------------- streams favoritos

STREAMS_HEADER = """# Tus streams favoritos, en orden de preferencia: el primero es el que más te gusta.
# Al decir "pon un stream", Jarvis abre el primero de la lista que esté en directo.
#
# Cada línea:   dirección del canal = apodos separados por comas
#   kick.com/canal = apodo, otro apodo
#   twitch.tv/canal = apodo
#   youtube.com/@canal = apodo
#
# Los cambios se aplican al guardar, sin reiniciar nada.

"""
_HOSTS = {"kick": "kick.com/", "twitch": "twitch.tv/", "youtube": "youtube.com/@"}
_streams_lock = threading.Lock()
_streams_warned: set[str] = set()


def parse_channel(addr: str) -> tuple[str, str] | None:
    m = re.match(r"^\s*(?:https?://)?(?:www\.|m\.)?(kick\.com/|twitch\.tv/|youtube\.com/@)([\w.-]+)/?\s*$", addr, re.I)
    if not m:
        return None
    return next(p for p, h in _HOSTS.items() if h == m.group(1).lower()), m.group(2).lower()


def load_streams() -> list[dict]:
    """Lee STREAMS.txt. Se llama en cada orden, así que los cambios se notan al momento."""
    try:
        lines = STREAMS_FILE.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as e:
        log.warning("No pude leer STREAMS.txt: %s", e)
        return []
    out = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        addr, _, names = line.partition("=")
        ch = parse_channel(addr)
        if not ch:
            if line not in _streams_warned:
                _streams_warned.add(line)
                log.warning("STREAMS.txt: no entiendo la línea %r", line)
            continue
        out.append({"platform": ch[0], "id": ch[1], "names": [n.strip() for n in names.split(",") if n.strip()]})
    return out


def save_streams(items: list[dict]) -> None:
    """Reescribe la lista en el orden dado, conservando los comentarios del principio del archivo."""
    head = []
    if STREAMS_FILE.exists():
        for line in STREAMS_FILE.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                break
            head.append(line)
    if not any(l.strip() for l in head):
        head = STREAMS_HEADER.rstrip("\n").splitlines() + [""]
    body = []
    for it in items:
        ch = parse_channel(_HOSTS.get(it.get("platform"), "?") + str(it.get("id", "")))
        if not ch:
            raise ValueError(f"Canal no válido: {it.get('platform')} {it.get('id')}")
        names = [re.sub(r"[=,#\r\n]+", " ", n).strip() for n in it.get("names", [])]
        body.append(f"{_HOSTS[ch[0]]}{ch[1]} = {', '.join(n for n in names if n)}".rstrip(" ="))
    with _streams_lock:
        tmp = STREAMS_FILE.with_suffix(".tmp")
        tmp.write_text("\n".join(head + body) + "\n", encoding="utf-8")
        os.replace(tmp, STREAMS_FILE)


def edit_stream(platform: str, channel: str, names=(), remove: bool = False) -> None:
    """Añade un favorito al final (o apodos a uno que ya está), o lo quita. Conserva el resto del archivo."""
    ch = parse_channel(_HOSTS.get(platform, "?") + str(channel))
    if not ch:
        raise ValueError(f"canal no válido: {platform} {channel}")
    names = [n for n in (re.sub(r"[=,#\r\n]+", " ", str(n)).strip()[:40] for n in names) if n][:8]
    with _streams_lock:
        text = STREAMS_FILE.read_text(encoding="utf-8-sig") if STREAMS_FILE.exists() else STREAMS_HEADER
        out, found = [], False
        for line in text.splitlines():
            addr, _, old = line.partition("=")
            if line.lstrip().startswith("#") or parse_channel(addr) != ch:
                out.append(line)
                continue
            if remove:
                continue
            if found:
                out.append(line)
                continue
            found = True
            merged = [n.strip() for n in old.split(",") if n.strip()]
            merged += [n for n in names if _plain(n) not in map(_plain, merged)]
            out.append(f"{addr.strip()} = {', '.join(merged)}")
        if not remove and not found:
            out.append(f"{_HOSTS[ch[0]]}{ch[1]} = {', '.join(names)}")
        tmp = STREAMS_FILE.with_suffix(".tmp")
        tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
        os.replace(tmp, STREAMS_FILE)
    log.info("Favoritos: %s %s de %s %s", "quitado" if remove else "guardado", ch[1], ch[0], names or "")


# ---------------------------------------------------------------- sonidos

_BEEPS = {
    "wake": [(880, 80), (1320, 90)],
    "ok": [(1320, 70), (1760, 70)],
    "info": [(990, 120)],
    "error": [(330, 220)],
    "nothing": [(520, 120)],
    "ask": [(1100, 90)],
}


def beep(kind: str) -> None:
    if CFG.get("SOUNDS", "1") != "1" or sys.platform != "win32":
        return

    def run():
        import winsound
        for freq, ms in _BEEPS.get(kind, []):
            winsound.Beep(freq, ms)

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- WebSocket hub

class Hub:
    """Servidor WebSocket local. La extensión se conecta como cliente."""

    def __init__(self, on_result=None):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: list = []
        self.on_result = on_result
        self.ready = threading.Event()
        self.error: Exception | None = None

    def config_msg(self) -> dict:
        return {
            "type": "config",
            "provider": CFG["LLM_PROVIDER"].lower(),
            "keys": {"gemini": CFG["GEMINI_API_KEY"], "groq": CFG["GROQ_API_KEY"], "openrouter": CFG["OPENROUTER_API_KEY"]},
            "models": {"gemini": CFG["GEMINI_MODEL"], "groq": CFG["GROQ_MODEL"], "openrouter": CFG["OPENROUTER_MODEL"]},
            **self.routines(),
        }

    @staticmethod
    def routines() -> dict:
        return {"favorites": load_streams(), "rankedVolume": round(cfg_num("RANKED_VOLUME", 0, 100))}

    def _origin_ok(self, origin: str) -> bool:
        # Solo extensiones del navegador; una página web no puede falsificar este Origin.
        if not origin.startswith("chrome-extension://"):
            return False
        ext_id = CFG.get("EXTENSION_ID", "").strip()
        return not ext_id or origin == f"chrome-extension://{ext_id}"

    async def _handler(self, ws):
        origin = ws.request.headers.get("Origin", "") if ws.request else ""
        if not self._origin_ok(origin):
            log.warning("Conexión rechazada (origin=%r)", origin)
            await ws.close(1008, "origin no permitido")
            return
        self.clients.append(ws)
        log.info("Extensión conectada: %s", origin)
        try:
            await ws.send(json.dumps(self.config_msg()))
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("type") == "result" and self.on_result:
                    self.on_result(msg)
                elif msg.get("type") in ("favorite_add", "favorite_remove"):
                    try:
                        edit_stream(msg.get("platform", ""), msg.get("id", ""), msg.get("names") or [],
                                    remove=msg["type"] == "favorite_remove")
                        await ws.send(json.dumps(self.config_msg()))
                    except Exception as e:
                        log.error("No pude cambiar STREAMS.txt: %s", e)
                        beep("error")
        except Exception as e:  # conexión cerrada
            log.debug("ws: %s", e)
        finally:
            if ws in self.clients:
                self.clients.remove(ws)
            log.info("Extensión desconectada")

    async def _send(self, ws, msg: dict):
        try:
            await ws.send(json.dumps(msg))
        except Exception:
            pass

    async def _pinger(self):
        # Mensajes periódicos: mantienen vivo el service worker de la extensión.
        while True:
            await asyncio.sleep(20)
            for c in list(self.clients):
                await self._send(c, {"type": "ping"})

    async def _main(self, port: int):
        from websockets.asyncio.server import serve
        self.loop = asyncio.get_running_loop()
        async with serve(self._handler, "127.0.0.1", port, max_size=2**20) as server:
            self.ready.set()
            pinger = asyncio.create_task(self._pinger())
            try:
                await server.serve_forever()
            finally:
                pinger.cancel()

    def start(self):
        port = int(CFG["WS_PORT"])

        def run():
            try:
                asyncio.run(self._main(port))
            except Exception as e:
                self.error = e
                log.exception("El servidor WebSocket falló")
                self.ready.set()

        threading.Thread(target=run, daemon=True, name="ws").start()
        self.ready.wait(10)

    def connected(self) -> bool:
        return bool(self.clients)

    def send(self, msg: dict) -> bool:
        if not self.clients or not self.loop:
            return False
        # Solo al navegador conectado más recientemente, para no ejecutar dos veces.
        asyncio.run_coroutine_threadsafe(self._send(self.clients[-1], msg), self.loop)
        return True

    def send_command(self, text: str, followup: bool = False) -> bool:
        """followup: se oyó sin decir "Jarvis", así que la IA puede decidir que no era una orden."""
        return self.send({"type": "command", "id": uuid.uuid4().hex[:8], "text": text, "followup": followup,
                          "confirm": CFG.get("CONFIRM_SEND", "1") != "0", **self.routines()})

    def send_confirm(self, pending_id: str, yes: bool) -> bool:
        return self.send({"type": "confirm", "id": uuid.uuid4().hex[:8], "pendingId": pending_id, "yes": yes})

    def duck(self, on: bool) -> None:
        """Baja (o devuelve) el volumen de lo que suena en el navegador."""
        if CFG.get("DUCK", "1") == "0":
            return
        try:
            factor = max(0.0, min(1.0, float(CFG.get("DUCK_LEVEL") or 20) / 100))
        except ValueError:
            factor = 0.2
        self.send({"type": "duck", "on": on, "factor": factor})

    def push_config(self):
        if self.loop:
            for c in list(self.clients):
                asyncio.run_coroutine_threadsafe(self._send(c, self.config_msg()), self.loop)


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


# ---------------------------------------------------------------- respuestas por voz

def speakable(text: str) -> str:
    """Convierte un mensaje técnico en algo corto que suene bien."""
    t = re.sub(r"Error en \w+: ", "", text or "")
    if "límite gratuito" in t:
        return "Se alcanzó el límite gratuito de la inteligencia artificial. Prueba en un rato."
    if "clave inválida" in t or "Falta GEMINI" in t or "Falta la API key" in t:
        return "Hay un problema con las claves. Revisa el archivo de claves."
    if re.search(r"\b(Gemini|Groq|OpenRouter): error \d+|Failed to fetch", t):
        return "La inteligencia artificial no respondió. Inténtalo otra vez."
    t = re.sub(r"https?://\S+", "un enlace", t)
    t = re.sub(r"[^\w\s.,:;¿?¡!()%'\"-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= 220 else t[:220].rsplit(" ", 1)[0]


class Speaker(threading.Thread):
    """Voz local de Windows (SAPI). Mientras habla, la app ignora el micrófono para no oírse a sí misma."""

    def __init__(self, hub: Hub):
        super().__init__(daemon=True, name="speaker")
        self.hub = hub
        self.jobs: queue.Queue = queue.Queue()
        self.busy = threading.Event()
        self.recording = lambda: False  # lo conecta el Listener
        self.voices: list[str] = []      # voces instaladas, para la ventana
        self.voice_name = None           # VOICE_NAME con el que se eligió la voz actual

    def say(self, text: str, after=None, keep_ducked: bool = False, opts: dict | None = None) -> None:
        """after() se ejecuta al terminar, antes de volver a oír el micrófono (también si la voz falla).
        opts: VOICE_NAME/VOICE_RATE/VOICE_VOLUME para probar una voz sin guardarla."""
        self.busy.set()
        self.jobs.put((text, after, keep_ducked, opts or {}))

    def _make_voice(self, name: str):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        v = comtypes.client.CreateObject("SAPI.SpVoice")
        voices = v.GetVoices()
        self.voices = [voices.Item(i).GetDescription() for i in range(voices.Count)]
        self.voice_name = name
        wanted = name.lower()
        chosen = None
        for i in range(voices.Count):
            tok = voices.Item(i)
            lang = int((tok.GetAttribute("Language") or "0").split(";")[0], 16)
            if wanted and wanted in tok.GetDescription().lower():
                chosen = tok
                break
            if chosen is None and lang & 0x3FF == 0x0A:  # español, de cualquier país
                chosen = tok
        if chosen is not None:
            v.Voice = chosen
        else:
            log.warning("No hay voz en español instalada; se usa la predeterminada de Windows")
        log.info("Voz: %s", v.Voice.GetDescription())
        return v

    def run(self):
        voice = None
        try:
            voice = self._make_voice(CFG.get("VOICE_NAME") or "")
        except Exception:
            log.exception("No se pudo iniciar la voz")
        while True:
            text, after, keep_ducked, opts = self.jobs.get()
            get = lambda k, d: opts.get(k, CFG.get(k)) or d
            if voice is not None and get("VOICE_NAME", "") != self.voice_name:
                try:
                    voice = self._make_voice(get("VOICE_NAME", ""))
                except Exception:
                    log.exception("No se pudo cambiar la voz")
            waited = 0.0
            while self.recording() and waited < 15:  # no hablar encima del usuario
                time.sleep(0.1)
                waited += 0.1
            try:
                if voice is not None and text:
                    self.hub.duck(True)
                    voice.Rate = max(-10, min(10, int(float(get("VOICE_RATE", 0)))))
                    voice.Volume = max(0, min(100, int(float(get("VOICE_VOLUME", 90)))))
                    voice.Speak(text, 16)  # 16 = texto plano, nunca interpretarlo como XML
                    time.sleep(0.25)  # que se apague el eco
            except Exception:
                log.exception("Error al hablar")
            finally:
                if not keep_ducked:
                    self.hub.duck(False)
                if after:
                    try:
                        after()
                    except Exception:
                        log.exception("Error después de hablar")
                if self.jobs.empty():
                    self.busy.clear()


YES = {"si", "sip", "dale", "envia", "envialo", "enviar", "manda", "mandalo", "confirmo", "confirma", "confirmar",
       "ok", "okay", "okey", "claro", "correcto", "listo", "acepto", "hazlo", "yes"}
NO = {"no", "nop", "cancela", "cancelar", "cancelalo", "cancelado", "nada", "olvidalo", "borra", "borralo", "espera",
      "para", "detente", "stop", "pero", "mejor", "cambia", "corrige"}


def parse_yes_no(text: str) -> bool | None:
    """True = sí, False = no, None = no está claro. Ante la duda nunca es sí."""
    words = re.findall(r"[a-z]+", _plain(text))
    if any(w in NO for w in words):
        return False
    if words and len(words) <= 5 and words[0] in YES:
        return True
    return None


def log_result(msg: dict) -> None:
    """Anota el resultado de una orden y qué modelo de IA intervino."""
    models = msg.get("models")
    for m in models or []:
        use = {"orden": "entender la orden", "elemento": "elegir en la página"}.get(m.get("use"), "IA")
        name = f"{m.get('provider')} {m.get('model')}".strip()
        if m.get("error"):
            log.warning("IA para %s [%s, %s ms]: FALLÓ: %s", use, name, m.get("ms"), " ".join(str(m["error"]).split()))
        else:
            log.info("IA para %s [%s, %s ms]", use, name, m.get("ms"))
    via = msg.get("via")
    if via == "rápido":
        via = "comando rápido"
    if models is None:
        via = f"{via}, modelo desconocido: recarga la extensión"
    elif not models:
        via = f"{via}, sin IA"
    log.info("Resultado [%s, %s, %s ms en total]: %s", msg.get("kind"), via, msg.get("ms"), msg.get("text") or "")


class Assistant:
    """Decide qué decir con cada resultado y gestiona la confirmación de mensajes."""

    def __init__(self, hub: Hub, speaker: Speaker):
        self.hub = hub
        self.speaker = speaker
        self.listener: Listener | None = None

    def on_result(self, msg: dict):
        kind = msg.get("kind") or ("ok" if msg.get("ok") else "error")
        text = msg.get("text") or ""
        log_result({**msg, "kind": kind})
        if kind == "confirm":
            self.ask(msg.get("pendingId", ""), f"Voy a enviar: {msg.get('message', '')}. ¿Lo mando?")
            return
        if kind == "ignored":  # se oyó algo sin "Jarvis" que no era una orden: silencio y fin de la escucha
            return
        beep(kind if kind in _BEEPS else "ok")
        mode = CFG.get("VOICE_MODE", "importante").lower()
        if mode == "todo" or (mode != "no" and kind in ("error", "info")):
            self.speaker.say(speakable(text), after=self.keep_listening)
        else:
            self.keep_listening()

    def keep_listening(self):
        if self.listener:
            self.listener.open_followup()

    def problem(self, text: str):
        beep("error")
        if CFG.get("VOICE_MODE", "importante").lower() != "no":
            self.speaker.say(text)

    def ask(self, pending_id: str, question: str, retry: bool = False):
        # La pregunta se lee siempre, aunque VOICE_MODE=no: sin oírla no se puede confirmar.
        def listen():
            if self.listener is None or not self.listener.listen_reply(pending_id, retry):
                self.hub.duck(False)
                self.hub.send_confirm(pending_id, False)
        # Sin recortar: hay que oír el mensaje entero tal como se va a publicar.
        self.speaker.say(question, after=listen, keep_ducked=True)

    def on_reply(self, pending_id: str, text: str, retry: bool):
        answer = parse_yes_no(text)
        log.info("Confirmación: %r -> %s", text, {True: "sí", False: "no", None: "no está claro"}[answer])
        if answer is None and not retry:
            self.ask(pending_id, "No te entendí. Di sí, o cancela.", retry=True)
            return
        self.hub.send_confirm(pending_id, answer is True)


# ---------------------------------------------------------------- voz a texto

HALLUCINATIONS = [
    "gracias por ver", "subtitulos realizados por", "subtitulos por la comunidad", "amara.org",
    "suscribete", "gracias por su atencion", "thank you for watching",
]
HALLUCINATIONS_EXACT = {"musica", "gracias", "adios", "you", "chau"}


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


WAKE_RE = re.compile(r"^\s*(?:o?ye|hey|ey|hei)?[\s,]*[jyhg]h?[aeo]r?v[iy]s[\s,.:!¡]*", re.I)
# Respuestas a "¿algo más?" que solo cierran la escucha.
FOLLOWUP_END = {"no", "nada", "nada mas", "no nada", "ya", "ya esta", "eso es todo", "listo", "ok", "vale", "gracias", "muchas gracias"}


def stt_hint(followup: bool = False) -> str:
    """Vocabulario para que la transcripción acierte nombres. Sin frases de orden cuando puede haber solo ruido,
    porque Whisper a veces devuelve la propia pista."""
    names = ", ".join(dict.fromkeys(n for f in load_streams() for n in [f["id"], *f["names"]]))[:300]
    base = "Jarvis, YouTube, Twitch, Kick" if followup else \
        "Jarvis, pon música, YouTube, Twitch, Kick, stream, pausa, siguiente, volumen, modo ranked"
    return f"{base}, {names}." if names else f"{base}."


def is_hint_echo(text: str, hint: str) -> bool:
    words = lambda s: " ".join(re.findall(r"\w+", _plain(s)))
    return f" {words(text)} " in f" {words(hint)} "


def clean_transcript(text: str) -> str:
    t = (text or "").strip()
    t = WAKE_RE.sub("", t)
    t = t.strip(" .,!¡¿?")
    p = _plain(t)
    if not p or p.strip(" .") in HALLUCINATIONS_EXACT:
        return ""
    if any(h in p for h in HALLUCINATIONS) and len(p) < 60:
        return ""
    return t


def to_wav(audio) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(audio.tobytes())
    return buf.getvalue()


class QuotaError(RuntimeError):
    """Se acabó el cupo gratuito (HTTP 429) de un servicio de voz a texto."""


# Cada servicio de voz a texto, en el orden en que se prueban. En Groq el límite diario es por modelo,
# así que cada Whisper tiene su propio cupo.
STT_BACKENDS = [
    ("groq", "whisper-large-v3-turbo"),
    ("groq", "whisper-large-v3"),
    ("gemini", ""),
]
_stt_skip: dict[tuple, float] = {}  # servicio agotado -> hasta cuándo no insistir


def _stt_http_error(name: str, r) -> RuntimeError:
    if r.status_code == 429:
        m = re.search(r"try again in ([\w.]+)", r.text)
        return QuotaError(f"{name}: límite gratuito alcanzado" + (f" (se renueva en {m.group(1)})" if m else ""))
    return RuntimeError(f"{name} STT {r.status_code}: {r.text[:300]}")


def _stt_groq(wav: bytes, model: str, lang: str, hint: str) -> str:
    import requests
    key = CFG["GROQ_API_KEY"]
    r = requests.post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {key}"},
        files={"file": ("orden.wav", wav, "audio/wav")},
        data={"model": model, "language": lang, "temperature": "0", "response_format": "json", "prompt": hint},
        timeout=20,
    )
    if r.status_code != 200:
        raise _stt_http_error(f"Groq {model}", r)
    return r.json().get("text", "")


def _stt_gemini(wav: bytes, lang: str) -> str:
    import requests
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{CFG['GEMINI_MODEL']}:generateContent",
        headers={"x-goog-api-key": CFG["GEMINI_API_KEY"], "Content-Type": "application/json"},
        json={"contents": [{"parts": [
            {"text": "Transcribe literalmente este audio (idioma: %s). Responde solo con la transcripción, sin comillas. Si no hay voz, responde vacío." % lang},
            {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}},
        ]}], "generationConfig": {"temperature": 0}},
        timeout=25,
    )
    if r.status_code != 200:
        raise _stt_http_error("Gemini", r)
    parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
    return " ".join(p.get("text", "") for p in parts).strip()


def transcribe(audio, hint: str | None = None) -> str:
    """Prueba los servicios de voz a texto en orden; si uno falla o se agota, pasa al siguiente."""
    wav = to_wav(audio)
    hint = stt_hint() if hint is None else hint
    lang = CFG["STT_LANGUAGE"] or "es"
    order = list(STT_BACKENDS)
    if CFG["STT_PROVIDER"].lower() == "gemini":  # el elegido primero
        order = [b for b in order if b[0] == "gemini"] + [b for b in order if b[0] != "gemini"]
    usable = [b for b in order if CFG["GROQ_API_KEY" if b[0] == "groq" else "GEMINI_API_KEY"]]
    if not usable:
        raise RuntimeError("Faltan las claves de voz a texto (GROQ_API_KEY o GEMINI_API_KEY) en CLAVES.env")
    now = time.monotonic()
    # Los servicios agotados se saltan un rato; si todos lo están, se reintenta con todos.
    fresh = [b for b in usable if _stt_skip.get(b, 0) <= now] or usable
    errors: list[Exception] = []
    for b in fresh:
        name = f"{b[0]} {b[1] or CFG['GEMINI_MODEL']}"
        t0 = time.monotonic()
        try:
            text = _stt_groq(wav, b[1], lang, hint) if b[0] == "groq" else _stt_gemini(wav, lang)
            log.info("Transcripción [%s, %d ms]: %r", name, (time.monotonic() - t0) * 1000, text)
            return text
        except QuotaError as e:
            _stt_skip[b] = time.monotonic() + 1800
            log.warning("Transcripción [%s]: FALLÓ: %s", name, e)
            errors.append(e)
        except Exception as e:
            log.warning("Transcripción [%s]: FALLÓ: %s", name, e)
            errors.append(e)
    if all(isinstance(e, QuotaError) for e in errors):
        raise QuotaError(" | ".join(str(e) for e in errors))
    raise RuntimeError(" | ".join(str(e) for e in errors))


# ---------------------------------------------------------------- escucha

def mic_gain() -> float:
    try:
        return max(0.1, min(20.0, float(CFG.get("MIC_GAIN", "") or 1)))
    except ValueError:
        return 1.0


def list_mics() -> list[str]:
    """Nombres de los micrófonos (API MME de Windows, la que usa Jarvis)."""
    import sounddevice as sd
    apis = sd.query_hostapis()
    names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and apis[d["hostapi"]]["name"] == "MME"]
    return [n for n in dict.fromkeys(names) if "asignador" not in n.lower() and "mapper" not in n.lower()]


def resolve_mic(value: str):
    """MIC_DEVICE puede ser un número o un nombre; con nombre se busca en MME para que no sea ambiguo."""
    value = (value or "").strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    import sounddevice as sd
    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and apis[d["hostapi"]]["name"] == "MME" and d["name"] == value:
            return i
    log.warning("No encontré el micrófono %r; uso el predeterminado de Windows", value)
    return None


def make_callback(q, gain, np):
    def cb(indata, frames, t, status):
        f = indata[:, 0]
        gain = mic_gain()  # se lee cada vez: cambiarla en la ventana se aplica al instante
        if gain != 1.0:
            f = np.clip(f.astype(np.float32) * gain, -32768, 32767).astype(np.int16)
        q.put(f.copy())
    return cb


VOSK_URL = "https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip"
VOSK_DEFAULT = "models/vosk-model-small-es-0.42"
# Palabras parecidas a "jarvis": le dan al reconocedor otra opción y reducen activaciones falsas.
VOSK_DECOYS = [
    "javier", "jardín", "jarra", "jarabe", "marvin", "travis", "harina", "jabón", "garbo", "sardinas",
    "barbie", "ya", "vista", "bis", "harvey", "hervir", "javi", "servicio", "yarda", "carlos", "jaime",
    "partida", "arriba", "alvis", "elvis", "harley",
]


def vosk_model_path() -> Path:
    p = Path(CFG.get("VOSK_MODEL") or VOSK_DEFAULT)
    return p if p.is_absolute() else APP_DIR / p


def ensure_vosk_model() -> Path:
    """Descarga el modelo pequeño de español (~40 MB) la primera vez."""
    path = vosk_model_path()
    if (path / "am").exists():
        return path
    import zipfile
    import requests
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / "vosk-es.zip"
    log.info("Descargando modelo de voz en español (~40 MB)…")
    with requests.get(VOSK_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(path.parent)
    tmp.unlink()
    if not (path / "am").exists():
        raise RuntimeError(f"El modelo no quedó en {path}")
    log.info("Modelo de voz listo: %s", path)
    return path


class VoskWake:
    """Detecta la palabra en español con Vosk, limitado a una gramática pequeña (muy poca CPU)."""
    name = "vosk"

    def __init__(self):
        import vosk
        vosk.SetLogLevel(-1)
        self.word = (CFG.get("WAKE_WORD") or "jarvis").strip().lower()
        self.model = vosk.Model(str(ensure_vosk_model()))
        words = [self.word] + [w for w in VOSK_DECOYS if w != self.word] + ["[unk]"]
        self.grammar = json.dumps(words, ensure_ascii=False)
        self.rec = vosk.KaldiRecognizer(self.model, SR, self.grammar)
        self.heard = ""

    def score(self, frame) -> float:
        if self.rec.AcceptWaveform(frame.tobytes()):
            txt = json.loads(self.rec.Result()).get("text", "")
        else:
            txt = json.loads(self.rec.PartialResult()).get("partial", "")
        if txt:
            self.heard = txt
        return 1.0 if self.word in txt.split() else 0.0

    def reset(self):
        self.rec.Reset()


class OwwWake:
    """Detector 'hey jarvis' de openWakeWord (entrenado con voces en inglés)."""
    name = "openwakeword"

    def __init__(self):
        from openwakeword.model import Model
        name = CFG["WAKE_MODEL"] or "hey_jarvis"
        if not Path(name).exists():
            from openwakeword.utils import download_models
            download_models(model_names=[name])
        self.model = Model(wakeword_models=[name], inference_framework="onnx")
        self.heard = ""

    def score(self, frame) -> float:
        s = self.model.predict(frame)
        return max(s.values()) if s else 0.0

    def reset(self):
        self.model.reset()


def make_wake():
    engine = (CFG.get("WAKE_ENGINE") or "vosk").strip().lower()
    return OwwWake() if engine in ("openwakeword", "oww") else VoskWake()


def run_diagnostic(device_arg=None):
    """Muestra en vivo el nivel del micrófono y si detecta la palabra clave."""
    import numpy as np
    import sounddevice as sd

    print("\nMicrófonos disponibles (MME):")
    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and apis[d["hostapi"]]["name"] == "MME":
            print(f"  [{i}] {d['name']}")
    dev = device_arg if device_arg is not None else (CFG.get("MIC_DEVICE", "").strip() or None)
    if isinstance(dev, str) and dev.isdigit():
        dev = int(dev)
    gain = mic_gain()
    name = sd.query_devices(dev, "input")["name"]
    print("\nCargando detector…")
    model = make_wake()
    print(f"\nProbando: {name}   ganancia x{gain}   detector {model.name}")
    print("Habla normal y di 'Jarvis' varias veces. Ctrl+C para salir.\n")
    q: queue.Queue = queue.Queue()
    best = 0.0
    hits = 0
    thr = float(CFG["WAKE_THRESHOLD"] or 0.5)
    with sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME, device=dev,
                        callback=make_callback(q, gain, np)):
        try:
            i = 0
            peak_rms, peak_score = 0.0, 0.0
            while True:
                f = q.get()
                rms = float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
                s = model.score(f)
                if s >= thr:
                    hits += 1
                    model.reset()
                peak_rms, peak_score = max(peak_rms, rms), max(peak_score, s)
                best = max(best, s)
                i += 1
                if i % 4 == 0:  # ~3 veces por segundo
                    bar = "#" * min(40, int(peak_rms / 100))
                    mark = f"  <<< ACTIVADO ({hits})" if peak_score >= thr else ""
                    heard = f"  oído: {model.heard}" if model.heard else ""
                    print(f"nivel {peak_rms:6.0f} |{bar:<30}| puntuación {peak_score:.2f}{mark}{heard}", flush=True)
                    peak_rms, peak_score = 0.0, 0.0
                    model.heard = ""
        except KeyboardInterrupt:
            pass
    print(f"\nActivaciones: {hits}   puntuación máxima: {best:.2f}")
    if model.name == "vosk":
        print("-> Funciona con este micrófono." if hits else
              "-> No detectó 'jarvis'. Prueba otro micrófono o sube MIC_GAIN.")
    elif best < 0.1:
        print("-> No reconoce la palabra. Revisa que sea el micrófono correcto o sube MIC_GAIN.")
    elif best < thr:
        print(f"-> Casi. Baja WAKE_THRESHOLD a {max(0.1, round(best * 0.8, 2))} o sube MIC_GAIN.")
    else:
        print("-> Funciona con este micrófono.")


class Listener(threading.Thread):
    def __init__(self, hub: Hub, on_state, speaker: Speaker | None = None, assistant: Assistant | None = None):
        super().__init__(daemon=True, name="listener")
        self.hub = hub
        self.speaker = speaker
        self.assistant = assistant
        self.reply_to: tuple[str, bool] | None = None  # (pendingId, es_reintento)
        self.recording = False
        if speaker:
            speaker.recording = lambda: self.recording
        if assistant:
            assistant.listener = self
        self.on_state = on_state
        self.paused = False
        self.stop_flag = False
        self.noise = 200.0
        self.level = 0.0     # volumen del último bloque, para el medidor de la ventana
        self.wake_t = 0.0    # cuándo se detectó "Jarvis" por última vez
        self.mic_name = ""
        # Ventana para seguir dando órdenes sin decir "Jarvis" (instantes; 0 = cerrada).
        self.followup_from = self.followup_until = 0.0

    def open_followup(self, delay: float = 0.4):
        """Tras una orden, sigue escuchando unos segundos sin palabra clave."""
        secs = cfg_num("FOLLOWUP_SECONDS", 0, 30)
        if not secs or self.paused or self.recording or self.reply_to or not self.is_alive():
            return
        self.followup_from = time.time() + delay  # que termine el pitido
        self.followup_until = self.followup_from + secs
        self.set_state("idle")

    def set_state(self, s: str):
        if s == "idle" and self.followup_until > time.time():
            s = "followup"
        try:
            self.on_state("paused" if self.paused and s in ("idle", "followup") else s)
        except Exception:
            pass

    def listen_reply(self, pending_id: str, retry: bool) -> bool:
        """Escucha un sí/no sin palabra clave. Devuelve False si ahora no se puede escuchar."""
        if self.paused or not self.is_alive():
            return False
        self.reply_to = (pending_id, retry)
        return True

    def run(self):
        try:
            self._run()
        except Exception:
            log.exception("El micrófono o el detector de palabra clave fallaron")
            self.set_state("error")

    def _device(self):
        return resolve_mic(CFG.get("MIC_DEVICE", ""))

    def _run(self):
        import numpy as np
        import sounddevice as sd

        self.set_state("loading")
        model = make_wake()
        q: queue.Queue = queue.Queue()

        gain = mic_gain()
        cb = make_callback(q, gain, np)
        threshold = float(CFG["WAKE_THRESHOLD"] or 0.5)
        dev = self._device()
        self.mic_name = sd.query_devices(dev, "input")["name"]
        log.info("Micrófono: %s (ganancia x%s, detector %s)", self.mic_name, gain, model.name)
        with sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME, device=dev, callback=cb):
            word = "hey Jarvis" if model.name == "openwakeword" else (CFG.get("WAKE_WORD") or "jarvis")
            log.info("Escuchando. Di '%s' y luego tu orden.", word)
            self.set_state("idle")
            last_wake = 0.0
            near, near_t = 0.0, 0.0
            level_sum, level_n, level_t = 0.0, 0, time.time()
            from collections import deque
            recent = deque(maxlen=15)  # ~1.2 s de audio previo
            hot = deque(maxlen=5)      # ¿había voz en los últimos bloques?
            deaf = False
            while not self.stop_flag:
                frame = q.get()
                self.level = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
                if self.speaker and self.speaker.busy.is_set():
                    deaf = True  # es la voz de Jarvis: no escucharla
                    continue
                if deaf:
                    deaf = False
                    recent.clear()
                    model.reset()
                if self.reply_to:
                    self.followup_until = 0.0
                    (pending_id, retry), self.reply_to = self.reply_to, None
                    self.set_state("listening")
                    beep("ask")
                    audio = self._record(q, np, wait=6.0)
                    self.hub.duck(False)
                    recent.clear()
                    model.reset()
                    last_wake = time.time()
                    threading.Thread(target=self._process_reply, args=(audio, pending_id, retry), daemon=True).start()
                    continue
                if self.paused:
                    self.followup_until = 0.0
                    continue
                recent.append(frame)
                rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
                if rms < self.noise * 3:
                    self.noise = 0.97 * self.noise + 0.03 * max(rms, 30.0)
                level_sum, level_n = level_sum + rms, level_n + 1
                if time.time() - level_t > 60:  # nivel medio al registro, para diagnosticar
                    log.info("Nivel medio del micrófono último minuto: %.0f", level_sum / level_n)
                    level_sum, level_n, level_t = 0.0, 0, time.time()
                score = model.score(frame)
                if 0.1 <= score < threshold:
                    near, near_t = max(near, score), time.time()
                elif near and time.time() - near_t > 1.0:
                    log.info("Casi se activa (puntuación %.2f, umbral %.2f)", near, threshold)
                    near = 0.0
                if self.followup_until and score < threshold:
                    now = time.time()
                    if now < self.followup_from:
                        hot.clear()
                    elif now >= self.followup_until:
                        self.followup_until = 0.0
                        self.set_state("idle")
                    else:
                        hot.append(rms > max(self.noise * 2.5, 150.0))
                        if sum(hot) >= 3:
                            hot.clear()
                            self.followup_until = 0.0
                            self.hub.duck(True)
                            self.set_state("listening")
                            audio = self._record(q, np, preroll=recent, speaking=True, limit=8.0)
                            self.hub.duck(False)
                            recent.clear()
                            model.reset()
                            last_wake = time.time()
                            self.followup_until = 0.0  # por si llegó otro resultado mientras grababa
                            if audio is None:
                                log.info("Escucha continua: demasiado largo para ser una orden, lo ignoro")
                                self.set_state("idle")
                                continue
                            threading.Thread(target=self._process, args=(audio, True), daemon=True).start()
                            continue
                if score >= threshold and time.time() - last_wake > 1.5:
                    near = 0.0
                    self.followup_until = 0.0
                    log.info("Palabra clave detectada (%.2f)", score)
                    self.wake_t = time.time()
                    beep("wake")
                    self.hub.duck(True)
                    self.set_state("listening")
                    audio = self._record(q, np, preroll=recent)
                    self.hub.duck(False)
                    recent.clear()
                    model.reset()
                    last_wake = time.time()
                    self.followup_until = 0.0
                    if audio is None:
                        log.info("No se escuchó ninguna orden")
                        beep("nothing")
                        self.set_state("idle")
                        continue
                    threading.Thread(target=self._process, args=(audio,), daemon=True).start()

    def _record(self, q, np, preroll=(), wait=4.0, speaking=False, limit=None):
        self.recording = True
        try:
            return self._record_audio(q, np, preroll, wait, speaking, limit)
        finally:
            self.recording = False

    def _record_audio(self, q, np, preroll, wait, speaking, limit):
        """Graba la orden hasta 0.9 s de silencio (máx. 12 s).

        preroll: audio justo anterior a la detección. Se antepone para no cortar
        el inicio de la orden cuando se dice todo seguido ("jarvis pon música").
        speaking: ya se sabe que está hablando. limit: si pasa de estos segundos, devuelve
        None (en la escucha continua eso es una conversación o música, no una orden).
        """
        speak_thr = max(self.noise * 2.5, 150.0)
        pre = list(preroll)
        rms_of = lambda f: float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
        # ¿Seguía hablando cuando se detectó la palabra? Entonces la orden ya empezó.
        started = any(rms_of(f) > speak_thr for f in pre[-3:])
        started, new_speech = started or speaking, speaking
        chunks, silence, dur = pre, 0.0, 0.0
        while True:
            f = q.get()
            chunks.append(f)
            dur += FRAME_S
            if rms_of(f) > speak_thr:
                started, new_speech, silence = True, True, 0.0
            elif started:
                silence += FRAME_S
            # Si tras "jarvis" hizo una pausa, se le da más margen antes de cortar.
            if started and silence >= (0.9 if new_speech else 2.0):
                break
            if not started and dur > wait:
                return None
            if limit and dur > limit:
                return None
            if dur > 12.0:
                break
        return np.concatenate(chunks)

    def _process(self, audio, followup: bool = False):
        self.set_state("thinking")
        try:
            hint = stt_hint(followup)
            raw = transcribe(audio, hint)
            text = clean_transcript(raw)
            if followup and WAKE_RE.match(raw):
                if not text:  # solo dijo "Jarvis": que siga con la orden
                    beep("wake")
                    self.open_followup()
                    return
                followup = False  # lo llamó por su nombre: es una orden segura
            if followup and (not text or _plain(text) in FOLLOWUP_END or is_hint_echo(text, hint)):
                log.info("Escucha continua: nada más que hacer")
                return
            log.info("Orden%s: %r", " (sin decir Jarvis)" if followup else "", text)
            if not text:
                beep("nothing")
                return
            if not self.hub.send_command(text, followup):
                log.warning("La extensión no está conectada; orden descartada: %s", text)
                self._problem("El navegador no está conectado.")
        except Exception as e:
            log.error("Error al transcribir: %s", e)
            self._problem("Se acabó el límite gratuito de voz por hoy." if isinstance(e, QuotaError)
                          else "No pude entender el audio. Revisa el internet o las claves.")
        finally:
            self.set_state("idle")

    def _problem(self, text: str):
        if self.assistant:
            self.assistant.problem(text)
        else:
            beep("error")

    def _process_reply(self, audio, pending_id: str, retry: bool):
        self.set_state("thinking")
        text = ""
        try:
            if audio is not None:
                # Sin pistas de vocabulario, para no inclinar la respuesta hacia un "sí".
                text = clean_transcript(transcribe(audio, hint=""))
        except Exception as e:
            log.error("Error al transcribir la confirmación: %s", e)
            retry = True  # sin transcripción no hay confirmación: se cancela
        try:
            # Silencio = no enviar.
            self.assistant.on_reply(pending_id, text, retry or audio is None)
        finally:
            self.set_state("idle")


# ---------------------------------------------------------------- bandeja

STATE_COLORS = {
    "loading": (150, 150, 150), "idle": (46, 204, 113), "paused": (110, 110, 110),
    "followup": (155, 89, 182), "listening": (52, 152, 219), "thinking": (241, 196, 15), "error": (231, 76, 60),
}
STATE_TEXT = {
    "loading": "cargando…", "idle": "escuchando", "paused": "en pausa",
    "followup": "¿algo más?", "listening": "te escucho…", "thinking": "procesando…", "error": "error (ver registro)",
}


def make_icon(color):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=color + (255,))
    try:
        d.text((21, 12), "J", fill=(255, 255, 255, 255), font_size=34)
    except TypeError:  # Pillow antiguo sin font_size
        d.text((28, 24), "J", fill=(255, 255, 255, 255))
    return img


# ---------------------------------------------------------------- una sola instancia

_SHOW_EVENT = "Local\\JarvisMostrarVentana"
_kernel32 = None


def _k32():
    global _kernel32
    if _kernel32 is None:
        import ctypes
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return _kernel32


def claim_instance(wait: float = 0.0):
    """Devuelve un evento de Windows si esta es la única instancia, o None si ya hay otra abierta
    (en ese caso le pide que muestre su ventana). wait: segundos a esperar a que la anterior se cierre."""
    if sys.platform != "win32":
        return 1
    import ctypes
    k = _k32()
    k.CreateEventW.restype = ctypes.c_void_p
    end = time.time() + wait
    while True:
        h = k.CreateEventW(None, False, False, _SHOW_EVENT)
        if ctypes.get_last_error() != 183:  # 183 = ya existe
            return h
        if time.time() >= end:
            k.SetEvent(ctypes.c_void_p(h))
            k.CloseHandle(ctypes.c_void_p(h))
            return None
        k.CloseHandle(ctypes.c_void_p(h))
        time.sleep(0.3)


def wait_show_requests(handle, callback):
    """Llama a callback cada vez que alguien abre Jarvis.exe otra vez."""
    import ctypes

    def run():
        k = _k32()
        while True:
            if k.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF) == 0:
                callback()

    threading.Thread(target=run, daemon=True, name="instancia").start()


def message_box(text: str, title: str = "Jarvis") -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)


# ---------------------------------------------------------------- iniciar con Windows

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command() -> str:
    if FROZEN:
        return f'"{sys.executable}" --bandeja'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pyw}" "{Path(__file__).resolve()}" --bandeja'


def autostart_enabled() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            return winreg.QueryValueEx(k, "Jarvis")[0] == autostart_command()
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "Jarvis", 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, "Jarvis")
            except FileNotFoundError:
                pass


def restart_args() -> list[str]:
    base = [sys.executable] if FROZEN else [str(Path(sys.executable).with_name("pythonw.exe")), str(Path(__file__).resolve())]
    return base + ["--reinicio"]


# ---------------------------------------------------------------- bandeja y ventana

def run_app(hub: Hub, instance, show_window: bool):
    """La ventana (tkinter) va en el hilo principal; el icono de la bandeja, en otro hilo."""
    import pystray
    import tkinter as tk
    import gui

    root = tk.Tk()
    root.withdraw()
    speaker = Speaker(hub)
    assistant = Assistant(hub, speaker)
    state = {"s": "loading"}
    icon = pystray.Icon("jarvis", make_icon(STATE_COLORS["loading"]), "Jarvis: cargando…")

    def on_state(s):
        state["s"] = s
        icon.icon = make_icon(STATE_COLORS.get(s, (150, 150, 150)))
        conn = "" if hub.connected() else " · extensión no conectada"
        icon.title = f"Jarvis: {STATE_TEXT.get(s, s)}{conn}"

    listener = Listener(hub, on_state, speaker, assistant)
    app = gui.App(root, hub=hub, listener=listener, speaker=speaker, state=state)
    results = app.on_result

    def on_result(msg):
        assistant.on_result(msg)
        results(msg)

    hub.on_result = on_result

    def toggle(*_):
        listener.paused = not listener.paused
        on_state("paused" if listener.paused else "idle")

    def quit_app(*_):
        listener.stop_flag = True
        icon.stop()
        app.post(root.destroy)

    app.on_quit = quit_app
    app.on_toggle = toggle
    icon.menu = pystray.Menu(
        pystray.MenuItem("Abrir Jarvis", lambda *_: app.post(app.show), default=True),
        pystray.MenuItem(lambda _i: "Reanudar escucha" if listener.paused else "Pausar escucha", toggle),
        pystray.MenuItem("Ver registro", lambda *_: os.startfile(LOG_FILE)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Salir", quit_app),
    )

    def setup(ic):
        ic.visible = True
        speaker.start()
        listener.start()

    threading.Thread(target=lambda: icon.run(setup=setup), daemon=True, name="bandeja").start()
    if instance and instance != 1:
        wait_show_requests(instance, lambda: app.post(app.show))
    if show_window or not (CFG.get("GROQ_API_KEY") and CFG.get("GEMINI_API_KEY")):
        app.show()
    root.mainloop()
    listener.stop_flag = True


def run_text_mode(hub: Hub):
    print("Modo texto. Escribe una orden y presiona Enter (vacío para salir).")
    pending = {"id": None}

    def show(m):
        log_result(m)
        pending["id"] = m.get("pendingId") if m.get("kind") == "confirm" else None
        print(f"  <- {m.get('text')}" + ("  (escribe sí o no)" if pending["id"] else ""))

    hub.on_result = show
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            break
        if pending["id"]:
            pid, pending["id"] = pending["id"], None
            hub.send_confirm(pid, parse_yes_no(text) is True)
            time.sleep(0.2)
            continue
        if not hub.send_command(text):
            print("La extensión no está conectada todavía (espera unos segundos o abre el navegador).")
        time.sleep(0.2)


def main():
    load_config()
    if "--descargar-modelos" in sys.argv:
        ensure_vosk_model()
        print("Modelos listos.")
        return 0
    if "--diagnostico" in sys.argv:
        idx = sys.argv.index("--diagnostico")
        arg = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else None
        run_diagnostic(arg)
        return 0
    text_mode = "--texto" in sys.argv
    instance = None
    if not text_mode:
        instance = claim_instance(wait=15 if "--reinicio" in sys.argv else 0)
        if instance is None:
            return 0  # ya estaba abierto: se le pidió que muestre su ventana
    port = int(CFG["WS_PORT"])
    for _ in range(20 if "--reinicio" in sys.argv else 1):
        if not port_in_use(port):
            break
        time.sleep(0.5)
    else:
        log.error("El puerto %s ya está en uso: ¿Jarvis ya está abierto?", port)
        message_box(f"El puerto {port} ya está en uso. ¿Hay otro Jarvis abierto (por ejemplo, iniciado con un .bat)?\n\n"
                    "Ciérralo desde la bandeja del sistema o cambia WS_PORT.")
        return 1
    if not STREAMS_FILE.exists():
        STREAMS_FILE.write_text(STREAMS_HEADER, encoding="utf-8")
    hub = Hub()
    hub.start()
    if hub.error:
        return 1
    log.info("Servidor local en ws://127.0.0.1:%s", port)
    if text_mode:
        run_text_mode(hub)
    else:
        run_app(hub, instance, show_window="--bandeja" not in sys.argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
