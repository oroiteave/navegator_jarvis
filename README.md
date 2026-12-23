# Jarvis: asistente de voz para el navegador mientras juegas

Dices **"Jarvis"** (en español, normal), suena un pitido y das tu orden, seguida o con una pausa: *"pon música para concentrarme"*, *"pon un stream de Valorant"*, *"pausa"* o *"volumen al 30"*. El navegador del segundo monitor la ejecuta **sin quitarle el foco al juego**.

```
Micrófono → Jarvis.exe (palabra clave local → voz a texto con Groq) → WebSocket local → extensión (IA Gemini/Groq) → navegador
```

## Instalación (una sola vez)

1. Revisa tus claves (bastan Groq y Gemini). Puedes ponerlas desde la ventana de Jarvis, en **IA y claves**.
2. Carga la extensión:
   - Opera: abre `opera://extensions`. En Chrome: `chrome://extensions`. En Edge: `edge://extensions`.
   - Activa el **Modo de desarrollador**.
   - Haz clic en **Cargar descomprimida** y elige la carpeta `extension`.
3. Abre el navegador en el **segundo monitor**, haz clic en el icono de Jarvis en la barra de extensiones y luego en **"Usar esta ventana"**.

## Uso

- **Abre `Jarvis.exe`** (en esta carpeta). Se abre la ventana y Jarvis queda en la bandeja del sistema, junto al reloj.
  - Cerrar la ventana no cierra Jarvis: sigue escuchando. Para salir: clic derecho en el icono → **Salir**.
  - Abrir `Jarvis.exe` otra vez, o doble clic en el icono de la bandeja, vuelve a mostrar la ventana.
  - Color del icono: verde = escuchando, morado = puedes seguir sin decir "Jarvis", azul = te escucho, amarillo = procesando, gris = en pausa, rojo = error.
- **La ventana** tiene todo lo que antes se tocaba en los archivos:
  - **Inicio**: medidor del micrófono (avisa cuando te oye decir "Jarvis"), probar una orden escribiéndola y el registro.
  - **Streams**: tus favoritos. Súbelos o bájalos para cambiar la preferencia, agrégalos (puedes pegar la dirección del canal) o edítalos como texto.
  - **Escucha**, **Respuestas**, **Música y ranked**, **IA y claves**: los ajustes. Pulsa **Guardar cambios**: casi todo se aplica al momento. El micrófono, la palabra clave y el puerto piden reiniciar (hay un botón).
  - **Sistema**: iniciar con Windows, reiniciar y abrir archivos.
- Pitidos: dos agudos = te escuché. Dos más agudos = hecho. Uno grave = error. Uno medio = no se entendió nada.
- **Si no se activa con la voz**: mira el medidor de **Inicio**. Si apenas se mueve al hablar, sube la **ganancia** o elige otro micrófono en **Escucha**.
- Si antes pusiste un acceso directo a `iniciar.bat` en `shell:startup`, bórralo y usa la opción **Iniciar con Windows** de la ventana.

### Ejemplos de órdenes
| Orden | Qué hace |
|---|---|
| "pon lofi" / "ponme la de Despacito" | Busca en YouTube y reproduce el primer resultado |
| "pon un stream de League of Legends" | Abre el canal en vivo con más espectadores de ese juego |
| "quiero ver a Ibai" | Abre twitch.tv/ibai |
| "busca recetas fáciles" | En YouTube/Twitch usa su buscador; en otras páginas busca en Google |

**Al instante, sin IA** (no gastan cuota):

| Orden | Qué hace |
|---|---|
| "pausa", "dale play", "siguiente", "anterior", "silencio" | Controlan lo que suena |
| "súbele", "bájale", "volumen al 30" | Volumen del reproductor |
| "adelanta 30 segundos", "retrocede un minuto", "retrocede" | Mueven el video (por defecto 10 s) |
| "salta el anuncio", "pon subtítulos", "modo cine", "velocidad 1.5", "velocidad normal" | Extras del reproductor |
| "baja", "baja un poco", "baja mucho", "sube", "hasta arriba", "al final" | Mueven la página (también en Twitch) |
| "atrás", "adelante", "recarga" | Navegación |
| "siguiente pestaña", "pestaña anterior", "nueva pestaña", "cierra la pestaña" | Pestañas de la ventana de Jarvis |
| "clic en filtros", "clic en suscribirse" | Clic en el botón o enlace con ese texto |
| "pantalla completa", "sal de pantalla completa" | Ventana del navegador a pantalla completa (sin probar con un juego abierto: pruébalo fuera de partida) |

Ojo: **"baja"/"sube"** solos mueven la página; **"bájale"/"súbele"** cambian el volumen.

**Con IA, sobre lo que se ve en pantalla** (~1–3 s):

| Orden | Qué hace |
|---|---|
| "abre el segundo video", "entra al tercero" | Cuenta los videos visibles en orden de lectura |
| "entra al canal del primer video", "abre el video de los hot dogs" | Elige por descripción |
| "abre el segundo stream" (en Twitch) | Igual con streams |
| "escribe hola en el chat", "busca X en la barra de búsqueda" | Escribe en un campo (y lo envía si se pide) |

La IA solo ve lo que está en pantalla: si lo que buscas está más abajo, di "baja" primero.

### Voz, música y confirmaciones
- **Respuestas por voz:** Jarvis dice en voz alta los errores y avisos. Con `VOICE_MODE=todo` también confirma cada acción. Usa la voz en español de Windows, sin internet ni cuota.
- **La música baja** al 20 % mientras te escucha o habla, y luego vuelve a su volumen (`DUCK` y `DUCK_LEVEL`). Solo afecta al navegador, no al juego ni a Discord.
- **Confirmación de mensajes:** al pedirle que envíe algo a un chat, lo lee y espera. Responde **"sí"**, "dale" o "envíalo", sin decir "Jarvis". Con "no", "cancela" o silencio, no se envía. Los buscadores no piden confirmación.
- Mientras Jarvis habla no te escucha, para no oírse a sí mismo: espera al pitido para responder.

### Seguir hablando sin decir "Jarvis"
Después de cada orden, Jarvis sigue escuchando 7 segundos (icono morado). Di la siguiente orden directamente: *"Jarvis, pon lofi"* … *"bájale"* … *"pantalla completa"*. Cada orden abre otros 7 segundos.
- Se cierra sola si no dices nada, o al decir "nada más".
- Si hablas con otra persona en ese momento, la IA decide si era una orden. Puede equivocarse: las frases cortas como "para", "dale" o "siguiente" se ejecutan siempre.
- `FOLLOWUP_SECONDS` cambia la duración; con `0` se desactiva. Cada frase que capta gasta una transcripción de tu cupo.

### Streams favoritos
La lista está en `STREAMS.txt`, en orden de preferencia (Kick, Twitch y YouTube). También se abre desde el icono de la bandeja. Los cambios se aplican al guardar.

| Orden | Qué hace |
|---|---|
| "abre el stream del bana", "pon al bana" | Abre ese canal, aunque la transcripción oiga "Vana" o "Banna" |
| "pon un stream" | Abre el primero de la lista que esté en directo |
| "pon otro stream" | Pasa al siguiente favorito en directo |
| "agrega este canal a favoritos como grefg" | Guarda al final de la lista el canal que estás viendo |
| "cuando diga el jefe abre auronplay de Twitch" | Añade un apodo (o un canal nuevo) |
| "quita al grefg de favoritos" | Lo borra de la lista |

### Modo ranked
**"Modo ranked"** baja el volumen del navegador al 20 %, también en lo que abras después. **"Modo normal"** o "sal del modo ranked" devuelve el que tenías. El nivel se cambia con `RANKED_VOLUME`.

### Memoria corta
Jarvis recuerda las últimas 6 órdenes durante 15 minutos: *"pon otra de esa banda"*, *"no, mejor una de Queen"*, *"otra vez"*. Se borra al cerrar el navegador.

## Notas
- **Para crear `Jarvis.exe` de nuevo** (si cambias el código): instala el entorno con `app\instalar.bat` y ejecuta `app\.venv\Scripts\python.exe app\build_exe.py`. Los `.bat` de `app` solo hacen falta para eso.
- `Jarvis.exe` necesita la carpeta `_internal` a su lado. Si mueves Jarvis, mueve la carpeta entera.
- **Palabra clave**: el detector es Vosk, con un modelo local en español de ~40 MB que usa ~2 % de CPU. Entiende "Jarvis" pronunciado en español.
  - Puedes cambiar la palabra en `WAKE_WORD`, siempre que sea una palabra que exista en español.
  - Palabras muy parecidas, como "Harvey", pueden activarlo. Si después no das ninguna orden, no pasa nada.
  - El detector anterior sigue disponible con `WAKE_ENGINE=openwakeword`, pero solo entiende "Hey Jarvis" con pronunciación inglesa.
- **Las órdenes simples no gastan cuota**: pausa, siguiente y volumen se resuelven sin IA.
- **Si un proveedor falla** (límite alcanzado o saturación), la extensión prueba automáticamente con los otros que tengan clave.
- **Si un video se abre pero no suena**: es la política de reproducción automática del navegador. Haz clic una vez en YouTube dentro de esa ventana y desde entonces funciona.
- **Seguridad**: la app solo escucha en `127.0.0.1` y rechaza conexiones que no vengan de una extensión. Para aceptar solo la tuya, pon su ID (visible en `chrome://extensions`) en `EXTENSION_ID`. Las claves se envían a la extensión en memoria y no se guardan en el navegador.
- **Modelos recomendados**, probados el 18-12-2026: `gemini-3.5-flash-lite` (~0,7 s) y `qwen/qwen3.8-27b` en Groq (~0,5 s). El plan gratuito de OpenRouter estaba saturado (error 429).
