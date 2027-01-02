# J.A.R.V.I.S. — Asistente local por voz y texto

[![Tests](https://github.com/Ezequiel-Sale/Jarvis-asistente-local/actions/workflows/tests.yml/badge.svg)](https://github.com/Ezequiel-Sale/Jarvis-asistente-local/actions/workflows/tests.yml)

Asistente de escritorio para **Windows**, en **español**, que funciona **100 % en tu equipo**: la voz se transcribe con Whisper, las respuestas las genera un modelo de [Ollama](https://ollama.com) y la voz sintetizada la produce Piper. Nada de lo que dices se envía a la nube.

Puedes hablarle (diciendo «Hey Jarvis», con F9 o con el botón del micrófono) o escribirle, y además de conversar controla el equipo: volumen, salida de audio, navegador, YouTube, juegos, monitores, rutinas automáticas y más.

## Funciones

| Área | Ejemplos |
|---|---|
| **Manejar la PC por vos** | «Hacelo vos: activá el modo oscuro»: mira la ventana, avanza paso a paso y se frena con Esc o moviendo el mouse. Si Jarvis te ofrece corregir algo en una ventana, te muestra la tarjeta para aprobarlo. También lee ventanas, escribe y aprieta atajos por voz |
| **Ajustes de Windows** | «Desactivá la luz nocturna», «activá el modo oscuro», «apagá el bluetooth», «sacá Discord del inicio»: al instante, verificado y con «deshacé» |
| **Doctor de la PC** | «¿Por qué se colgó la PC anoche?», «¿están sanos los discos?», «¿hubo errores hoy?»: lee los registros de Windows y te dice la causa probable |
| **Scripts a medida** | «Hacé un script que liste los archivos más grandes de Descargas»: te muestra el script entero y lo corre solo si lo aprobás |
| **Archivos y portapapeles** | «Mové el segundo a Documentos», «comprimí esa carpeta», «mandalo a la papelera» (con «deshacé»), «ordená Descargas», «pegá lo que copié antes» |
| **Programas** | «Instalá VLC», «¿qué programas tienen actualizaciones?», «actualizá todos los programas» (con winget, siempre preguntando) |
| **Tus documentos** | «Resumí el segundo» después de buscar, «¿qué dice el contrato sobre el aumento?», «buscá documentos que hablen de la garantía»: todo local |
| **Automatización** | «Cuando abra Spotify, poné el volumen al 20», «cuando conecte un pendrive…», «cuando me quede sin internet…»; y «desactivá el modo cine» deshace lo que cambió el modo |
| **Brave a fondo** | Con la extensión «Jarvis para Brave»: «¿qué dice esta página?», «completá el formulario…», y el piloto usa la página directamente. Nunca bancos ni contraseñas |
| **Mirá cómo lo hago** | Mostrale una tarea una vez («mirá cómo lo hago» … «listo, guardalo como pedir turno») y después decí «pedir turno» para que la repita |
| **WhatsApp** | «¿Tengo mensajes de WhatsApp?», «leé lo último que me mandó Juan en WhatsApp», «mandale a Juan que llego tarde» (te muestra el texto y lo envía solo si aprobás) |
| **Correo y calendario** | Gmail, Google Calendar y Outlook: «¿tengo correos nuevos?», «¿qué tengo hoy?», enviar y agendar con tu aprobación |
| **Vistas nuevas** | En la barra lateral: 🖥 SISTEMA (ajustes de Windows, red, salud de la PC), 📦 PROGRAMAS (actualizaciones disponibles y programas de inicio), 💬 MENSAJES (correo, agenda y WhatsApp) y 🎬 TAREAS (grabaciones y portapapeles) |
| **Conversación con memoria** | «Recuerda que prefiero Brave», «¿qué recuerdas sobre mi navegador?». Busca recuerdos por significado y **aprende solo** de las conversaciones («¿qué aprendiste de mí?», «desactiva el aprendizaje automático») |
| **Control del equipo** | «Sube el volumen al 30 %», «cambia la salida a auriculares», «abre una pestaña», «busca en YouTube…», «abre Sekiro» |
| **Consultas del sistema** (solo lectura) | «¿Qué hora es?», «¿qué día es hoy?», «¿Qué aplicaciones tengo abiertas?», «¿qué consume más memoria?», «¿cómo está el equipo?» (incluye temperaturas de la GPU y la CPU; avisa solo si algo se calienta demasiado) |
| **Limpieza** | «Libera espacio», «vacía la papelera», «borra los archivos temporales»: muestra cuánto ocupa cada cosa (temporales, papelera, caché de Brave, Docker, modelos de Ollama sin usar) y borra solo lo que marques tras confirmar |
| **Buenos días** | «Buenos días», «resumen del día», «¿cómo viene el día?»: clima, avisos y rutinas de hoy, cómo está el equipo y la batería de los auriculares. Sale solo la primera vez que usas la PC por la mañana (se apaga en **⚙ Ajustes** o con «desactiva el resumen de la mañana») |
| **Panel de inicio** | Primera página: hora, clima, salud del equipo (con el espacio de cada disco), próximos recordatorios y rutinas, lo que suena, batería de los auriculares y estado de los servicios |
| **Multimedia** | «Reanuda el vídeo del monitor 2», «pausa el vídeo del monitor 1 y reanuda el del monitor 2», «dale play al vídeo de la segunda pantalla», «pon el vídeo en pantalla completa», «sal de pantalla completa del monitor 3», «modo teatro», «sal del modo cine», «silencia la pestaña que suena», «mutea YouTube», «devuélvele el sonido al vídeo», «Pausa la música», «siguiente canción», «la anterior», «¿qué está sonando?», «pon el volumen de Spotify al 30», «silencia Discord» |
| **Temporizadores y recordatorios** | «Pon un temporizador de 10 minutos», «recuérdame en 20 minutos sacar la ropa», «recuérdame mañana a las 9 pagar la luz», «pon una alarma a las 7», «¿qué recordatorios tengo?», «cancela el temporizador» |
| **Auriculares G533** | «¿Cuánta batería tienen los auriculares?»; aviso automático cuando baja del 15 % |
| **Comandos personalizados** | Desde ⏱ RUTINAS → «Nueva rutina»: elige una frase propia («modo juego») y las acciones (abrir un programa, cambiar la salida, pausar la música, volumen por app, monitores, apagar…); luego basta con decirla |
| **Rutinas y automatizaciones** | «Programa una rutina llamada Inicio a las 09:00 de lunes a viernes y pon el volumen al 30 %», «apaga el equipo a las 2», «suspende el equipo todos los días a las 23:30», «programa una rutina llamada Noche a las 23:00, pausa la música y bloquea el equipo», «cuando conecte los auriculares, cambia la salida a auriculares automáticamente» (detecta cuando enciendes o apagas el G533, sin quitar el receptor), **modo juego**: «cuando abra un juego, cambia la salida a auriculares», «cuando cierre el juego, reanuda la música» (detecta los juegos de Steam, Epic, Xbox y C:\Games) |
| **Energía** | «Apaga el equipo», «reinicia la PC», «suspende el equipo», «suspende el equipo dentro de 10 minutos», «apaga la PC en media hora», «bloquea la pantalla», «cancela el apagado» |
| **Monitores** | «Desactiva el monitor 3», «extiende el monitor 3», «duplica los monitores 1 y 3», «pon el monitor 3 como principal», «arregla el escalado del monitor 3» (si la barra de tareas de la TV se ve mal: baja la escala al 200 % y la vuelve a subir; también lo hace solo tras cambiar monitores), «manda Brave a la TV», «pon Discord en el monitor 2», «trae todo al monitor 1». En **⚙ Ajustes** hay un esquema de los monitores: clic en uno para desactivarlo, extenderlo, hacerlo principal o arreglar su escalado |
| **Juegos** | Página 🎮 JUEGOS: los juegos que reconoce Jarvis (en «Games», «Epic Games» y «SteamLibrary» de cada disco, en la carpeta «Games» de tu usuario —p. ej. un emulador— y en Steam), con buscador, el .exe que abre y ▶ JUGAR; también «abre Elden Ring» |
| **Abrir aplicaciones** | «Abre WhatsApp», «inicia Discord», «abre la calculadora»: cualquier app del menú Inicio por su nombre, también las de la Microsoft Store; primero busca entre tus juegos (en las carpetas «Games», «Epic Games» y «SteamLibrary» de todos los discos, en la carpeta «Games» de tu usuario y en Steam) y si no es un juego, la abre como aplicación |
| **Ventanas y navegador** | «Minimiza Discord», «maximiza Spotify», «restaura el explorador», «trae WhatsApp al frente», «muestra el escritorio»; en Brave: «página anterior», «página siguiente», «recarga la página» o «F5»; **pestañas**: «siguiente pestaña», «pestaña anterior», «pestaña 3» / «tercera pestaña», «última pestaña», «andá a la pestaña de YouTube», «cerrá la pestaña» (o «la pestaña de Gmail»), «reabrí la pestaña», «¿qué pestañas tengo abiertas?». También como pasos de rutinas |
| **Clic en pantalla** | «Haz clic en el vídeo que dice Me enamoré del monitor 1», «pulsa Aceptar en el monitor 2», «escribe "hola" en el buscador del monitor 3» (siempre muestra dónde va a hacer clic y espera tu «sí»). También «Ahora hacé clic donde dice …» o «Analiza el monitor 3 y luego haz clic en …». **Aprende**: tras un clic hecho, recuerda dónde estaba en esa ventana, y la próxima vez lo propone al instante en vez de esperar 20–30 s al modelo de visión; si le dices «no», lo olvida |
| **Visión de pantalla** | «Mira el monitor 2 y dime qué error sale» (con vista previa y confirmación) |
| **Integraciones** | Búsqueda en internet con fuentes cuando le preguntas algo reciente o que no conoce ([Tavily](https://tavily.com), plan gratuito, clave `TAVILY_API_KEY` en el `.env`; DuckDuckGo de respaldo), clima (Open-Meteo, sin cuenta) y lectura de archivos de Documentos vía [MCP](https://modelcontextprotocol.io) |
| **Voz** | «Hey Jarvis… sube el volumen», «desactiva la palabra de activación», «deja de escucharme». Con los auriculares puestos, decir «Hey Jarvis» mientras habla lo interrumpe. Seis voces (España, México y Argentina) para elegir en **⚙ Ajustes** o con «cambia tu voz a la argentina» |
| **Apariencia** | Temas Cian, Mark (rojo y dorado) y Claro: «cambia al tema rojo», «pon el modo claro» o desde **⚙ Ajustes**. Cada mensaje muestra su fecha y hora (también en el celular). Las respuestas muestran negritas, listas, código, tablas y enlaces; cada acción aparece como una tarjeta con su estado, y las confirmaciones aparecen dentro del chat. Con Jarvis en la bandeja, una burbuja en la esquina muestra lo que entendió y la respuesta (y las confirmaciones con SÍ / NO) sin quitarte el foco. «Modo compacto» deja solo el orbe en una ventanita siempre visible |
| **Undervolt de la GPU (AMD)** | Comprueba cada minuto que la GPU tenga aplicado tu perfil de Adrenalin (`undervolt.xml` en Documentos) y lo reaplica si se perdió tras un reinicio o un pantallazo negro. «Aplica el undervolt», «¿está aplicado el undervolt?». Si se pierde 3 veces en una hora deja de reaplicarlo y te avisa |
| **App del celular (Android)** | Chat y órdenes a la PC desde el teléfono, por texto o voz, en casa o fuera. Va solo por [Tailscale](https://tailscale.com) (red privada y cifrada entre tus dispositivos), está desactivada por defecto y cada celular se vincula con un código que muestra Jarvis. Las confirmaciones se responden desde el teléfono y las respuestas se ven mientras Jarvis las escribe. Con 🖥 ves las pantallas de la PC en vivo (solo ver) y le das órdenes sobre lo que ves; mientras miras, la PC muestra un aviso |
| **Acciones al abrir un juego** | En 🎮 JUEGOS, «⚙ ACCIONES» de cada juego: pasos que se hacen después de abrirlo (esperar, pulsar «Jugar», acomodar la ventana…), ideal para emuladores y launchers |
| **Pulsar un botón** | En una rutina: «Pulsar botón en una ventana» (p. ej. «Jugar» en Netmarble Launcher después de abrirlo), sin mover el mouse; espera a que el botón aparezca |
| **Tele (Google TV)** | «Prende la tele», «sube el volumen de la tele», «abre Netflix en la tele», «pon la tele en HDMI 1», «pausa la tele», «¿qué está pasando en la tele?». Página 📺 TELE con un control remoto completo, y la pestaña «Tele» en la app del celular. Las apps de la tele aparecen solas en los botones y en las rutinas; para abrir las que no tienen enlace web (p. ej. las instaladas con Downloader) activa en la tele **Opciones para desarrolladores → Depuración por USB** y acepta el aviso la primera vez (Jarvis usa ADB, incluido en `vendor/adb`). Se vincula una vez en **⚙ Ajustes → Televisor** con el código que muestra la tele (protocolo de la app Google TV, solo por la red de casa) |
| **Archivos** | «Abre el PDF de la factura de la luz», «busca las fotos de ayer», «¿dónde está el Excel del presupuesto?», «abre el segundo». Busca por nombre en Escritorio, Documentos, Descargas, Imágenes, Vídeos y Música; nunca abre programas ni scripts |
| **Deshacer** | «Deshaz lo último», «déjalo como estaba»: vuelve atrás el último cambio de volumen, salida de audio, pestañas, vídeos, ventanas, tema o monitores (de la última media hora) |
| **Modo juego** | Al abrir un juego libera la tarjeta gráfica, se calla los avisos no urgentes (te los resume al terminar) y cierra los programas que elijas en **⚙ Ajustes → Modo juego**; al cerrarlo los vuelve a abrir |
| **Avisos** | Avisa antes de que algo falle: calor o memoria altos durante 2 minutos, disco casi lleno (una vez al día, y otra vez si llega al 97 %) y si se cae la voz o Ollama (intenta reiniciarlos solo) |
| **Diagnóstico** | «Diagnóstico», «historial de acciones», «¿cuál fue la última acción?» |

## Seguridad y privacidad

- **Todo local**: Whisper, Ollama y Piper corren en tu PC. Solo consultan servicios externos el plugin de clima (envía únicamente el nombre de la ciudad) y la búsqueda en internet (envía únicamente el texto buscado).
- **Respuestas rápidas sin estorbar a los juegos**: el modelo de lenguaje se carga en la GPU mientras dices «Hey Jarvis», pulsas el micrófono o escribes (cargarlo tarda ~11 s), queda cargado 2 horas y se descarga solo al abrir un juego para dejarle la memoria de la tarjeta. Lo mismo con la voz a texto en la GPU (~1,5 GB): mientras juegas usa el procesador, y al cerrar el juego los dos vuelven a cargarse solos.
- **Permisos según el riesgo**: las acciones delicadas (navegar, abrir juegos, gestionar ventanas o monitores) piden confirmación cuando las propone el asistente; los planes de varios pasos se aprueban completos antes de ejecutarse. Para responder cualquier confirmación basta con decir «sí» o «no», sin «Hey Jarvis».
- **Automatizaciones**: solo pueden ejecutarse sin preguntar si todas sus acciones son de riesgo bajo.
- **Palabra de activación**: la escucha de «Hey Jarvis» es local y se queda en memoria; solo se transcribe lo que dices después. Se desactiva con «deja de escucharme».
- **Solo mi voz**: con la opción activada, cada orden dicha por voz (escucha continua, «Hey Jarvis» y los «sí/no» de las confirmaciones) se compara con la huella de tu voz antes de transcribirla; si no se parece, se descarta. La huella (256 números, nunca el audio) queda en `huella_voz.json` junto a Jarvis. Tres niveles de exigencia; F9 no se filtra.
- **Moverse por Jarvis con la voz**: «Jarvis rutinas», «Jarvis chat», «ve a ajustes», «muéstrame la tele», «vuelve al inicio» o «Jarvis comandos» (la guía de comandos) muestran esa sección, aunque Jarvis esté en la bandeja.
- **Escribirle desde la barra de tareas**: un campo junto a la bandeja, en todas las pantallas (clic o Mayús + F9), sin abrir la ventana; la respuesta sale en el aviso flotante. Ahí y en el chat, Jarvis adivina lo que estás escribiendo: lo que falta aparece en gris y **Tab** lo completa (con lo que ya le pediste, sin IA). Se apaga en **⚙ Ajustes → Apariencia**.
- **Escucha continua**: con «escúchame siempre» (o en **⚙ Ajustes**) no hace falta «Hey Jarvis»: cada frase que dices con el micrófono abierto se transcribe en el equipo y se toma como orden. Silenciar el micrófono la pausa. Ignora el ruido que Whisper convierte en «Gracias por ver», las muletillas sueltas y, mientras Jarvis habla, todo salvo «para/cállate» o «Jarvis, …». Se apaga con «desactiva la escucha continua».
- **Rutinas que apagan, reinician o suspenden**: al llegar la hora avisan por voz con 60 s de cuenta atrás y se cancelan con un clic o diciendo «cancela».
- **Apagar, reiniciar y suspender**: siempre piden confirmación (con botones o diciendo «sí»/«no»), aunque lo digas directamente; apagar y reiniciar esperan 10 s para que puedas decir «cancela el apagado».
- **Cambios de monitores**: se validan antes de aplicarse y se revierten solos a los 15 s si no los confirmas (con el botón, ENTER o diciendo «sí»/«no»).
- **Visión**: solo captura cuando lo pides, muestra una vista previa y la imagen nunca se guarda en disco.
- **Archivos (MCP)**: solo lectura y solo dentro de la carpeta configurada.
- **Seguimiento**: cada acción tiene tiempo máximo, se puede cancelar (botón *Cancelar* o Esc), se verifica cuando es posible y queda en un historial.
- **Aprendizaje automático**: solo guarda datos duraderos que tú dijiste, nunca contraseñas, datos bancarios, documentos ni salud; te avisa en el chat de cada cosa que aprende y puedes borrarla o apagar la función.
- **Datos mínimos**: los registros no guardan lo que dices; solo se conservan los últimos 30 audios y puedes borrar el historial con «borra el historial de conversaciones».

## Arquitectura

```mermaid
flowchart LR
  U[Voz / texto] --> APP[Interfaz Tkinter]
  APP --> STT[Whisper · speaches<br/>Docker]
  APP --> R{Comandos directos}
  R --> REG[Registro de herramientas<br/>tiempo máximo · cancelación · verificación]
  APP --> AG[Agente] -- herramientas --> LLM[Ollama]
  AG --> REG
  REG --> SYS[Windows · Brave · monitores · MCP · plugins]
  APP --> TTS[Piper<br/>Docker] --> PLAY[Reproductor]
  APP --> DB[(SQLite)]
```

## Requisitos

- Windows 10/11
- Python 3.13
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (servicios de voz a texto y texto a voz)
- [Ollama](https://ollama.com) abierto, con los modelos:
  ```bash
  ollama pull bonsai-2:27b
  ```
  ```bash
  ollama pull qwen3-vl:4b-instruct
  ```
  ```bash
  ollama pull embeddinggemma
  ```
  (el segundo solo es necesario para la visión de pantalla; el tercero, para buscar recuerdos por significado)
- [Node.js](https://nodejs.org) (para el servidor MCP de archivos)
- Opcional: navegador Brave para las funciones web
- Opcional: driver [PawnIO](https://pawnio.eu) para ver la temperatura de la CPU (la GPU no lo necesita). Las temperaturas se leen con [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (MPL 2.0), incluido en `vendor/`

## Instalación

1. Clonar el repositorio y crear el entorno virtual:
   ```bash
   git clone https://github.com/Ezequiel-Sale/Jarvis-asistente-local.git
   ```
   ```bash
   cd Jarvis-asistente-local
   ```
   ```bash
   python -m venv .venv313
   ```
   ```bash
   .venv313/Scripts/python.exe -m pip install -r requirements.txt
   ```
2. Copiar `.env.example` como `.env` y elegir una contraseña para Grafana.
3. Colocar la voz de Piper `es_ES-davefx-medium` (`.onnx` y `.onnx.json`, de [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)) en `piper-voices/`. Opcionales (para elegir en Ajustes): `es_ES-sharvard-medium`, `es_MX-ald-medium`, `es_MX-claude-high` y `es_AR-daniela-high`.
4. Descargar el modelo de la palabra de activación:
   ```bash
   .venv313/Scripts/python.exe -c "from openwakeword import utils; utils.download_models(model_names=['hey_jarvis'])"
   ```
   (modelos de [openWakeWord](https://github.com/dscripka/openWakeWord), licencia CC BY-NC-SA 4.0: uso personal, no comercial).
5. El contenedor de voz a texto ([speaches](https://github.com/speaches-ai/speaches)) usa `whisper-models/` como caché de modelos de Hugging Face; Jarvis pide el modelo `Systran/faster-whisper-small`.
6. Opcional, **voz a texto en la tarjeta gráfica** (cualquier GPU con DirectML, también AMD: entiende mejor y responde en ~0,5 s en lugar de ~1,7 s). Cambiar `onnxruntime` por la versión DirectML y descargar Whisper turbo (~1,9 GB) en `whisper-onnx/`, junto a `Jarvis.exe` (o en la carpeta del repositorio si lo ejecutas desde el código):
   ```bash
   .venv313/Scripts/python.exe -m pip uninstall -y onnxruntime
   ```
   ```bash
   .venv313/Scripts/python.exe -m pip install -r requirements-gpu.txt
   ```
   ```bash
   .venv313/Scripts/python.exe -c "from huggingface_hub import hf_hub_download as d; [d('onnx-community/whisper-large-v3-turbo', f, local_dir='whisper-onnx') for f in ('onnx/encoder_model_fp16.onnx', 'onnx/decoder_model_merged.onnx', 'tokenizer.json')]"
   ```
   Sin esto, Jarvis usa el contenedor de voz a texto de siempre.
7. Opcional, **«Solo mi voz»** (que Jarvis obedezca solo a tu voz): descargar el modelo de reconocimiento de hablante (26,5 MB) en `speaker-onnx/`, junto a `Jarvis.exe`:
   ```bash
   .venv313/Scripts/python.exe -c "from huggingface_hub import hf_hub_download as d; d('Wespeaker/wespeaker-voxceleb-resnet34-LM', 'voxceleb_resnet34_LM.onnx', local_dir='speaker-onnx')"
   ```
   Modelo [WeSpeaker ResNet34-LM](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM) del proyecto [WeSpeaker](https://github.com/wenet-e2e/wespeaker), licencia CC BY 4.0 (SHA-256 `7bb2f06e…ec068`). Después, en **⚙ Ajustes → Solo mi voz**, lees 6 frases para registrar tu voz.
8. Opcional, **gestos con la mano** (cámara web): MediaPipe ya viene en `requirements.txt`; falta el modelo de la mano (7,8 MB, Google, Apache 2.0) en `gestos-modelo/`, junto a `Jarvis.exe`:
   ```bash
   mkdir -p gestos-modelo && curl -L -o gestos-modelo/hand_landmarker.task https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
   ```
   Se activan en **⚙ Ajustes → Gestos con la mano** o con «activa los gestos». Jarvis reconoce el índice, dos dedos, el pellizco, el puño y la mano abierta (barra lateral y «📷 VER CÁMARA»). **Scroll**: con el índice y el medio estirados, subir o bajar la mano desplaza la ventana que está bajo el puntero (subir la mano baja la página, como en el celular; se puede invertir en Ajustes). **Puntero**: con el índice estirado, el puntero sigue tu mano por el monitor 1 (u otro: «puntero en el monitor 3» o en Ajustes); para **pasar a otro monitor**, llevá el puntero al borde de ese lado y seguí empujando la mano un momento (~0,3 s): salta al monitor vecino; un **pellizco** corto (pulgar con índice) hace clic donde apuntabas, dos seguidos hacen doble clic y un pellizco sostenido arrastra. Para el **clic derecho**, apuntando, abrí el pulgar en **L** (para otro, volvé a recogerlo). Si el puntero se mueve demasiado con poco movimiento, bajá la barra **🎯 SENSIBILIDAD DEL PUNTERO** en Ajustes (1 a 10; por defecto 5). El puño o la mano abierta sueltan todo. **Atajos**: mano abierta quieta un segundo → play/pausa; deslizar la mano abierta rápido hacia un costado → atrás/adelante en el navegador; pulgar arriba/abajo → aprueba o cancela lo que Jarvis te pregunta (apagar el equipo no: eso se confirma con la voz o el botón) y, si no pregunta nada, sube o baja el volumen. **Gestos propios**: 🤘 cuernos, 🤙 llamame, 👌 OK y ✌ paz (en V y con la mano quieta), sostenidos 0,6 s, hacen lo que elijas en **⚙ Ajustes → Gestos propios**: una rutina, una frase (como si se la dijeras) o un atajo de teclado (ctrl+w, alt+tab, win+d…). **Enseñá tu gesto**: en esa misma tarjeta, «✋ ENSEÑAR UN GESTO» graba una forma de mano tuya (2,5 s, después de una cuenta regresiva) y le asignás qué hace; no puede ser una forma que Jarvis ya use (índice, dos dedos, pellizco, puño, mano abierta, pulgares). Se guardan solo números de la forma de la mano en `gestos_aprendidos.json`, nunca imágenes. **«Jarvis, esto»**: apuntá con el índice y decí la orden con «esto» o «acá»: «cerrá esto», «mové esto al monitor 2», «minimizá eso», «poné esto a la izquierda» (la ventana bajo el puntero, si apuntaste en los últimos 20 s; si no, la activa), «hacé clic acá», «clic derecho acá», «doble clic acá» (donde está el puntero) y «¿qué es esto?», «leé esto», «¿qué dice acá?» (Jarvis mira solo la zona alrededor del puntero, marcada con un círculo, después de mostrarte la captura). Por defecto solo se sigue la **mano derecha** (se cambia en Ajustes). Las imágenes nunca se guardan y la cámara se cierra en modo juego.

## Uso

```bash
.venv313/Scripts/python.exe jarvis_app.py
```

Jarvis inicia solo los contenedores de voz con Docker, aparece en la bandeja del sistema y solo permite una instancia abierta. La versión instalada **se inicia con Windows** (oculta en la bandeja); se desactiva en **⚙ Ajustes**, con la opción «Iniciar con Windows» del menú de la bandeja o diciendo «desactiva el inicio con Windows». Di **«Hey Jarvis»** seguido de tu orden, pulsa **F9** para hablar o escribe en el chat. Todo está en **una sola ventana**: la barra lateral tiene el orbe y las secciones **Chat**, **Rutinas** (lista y formulario de rutinas) y **Ajustes** (voz, «Hey Jarvis», inicio con Windows y modelos en uso). El botón **?  COMANDOS** de arriba a la derecha abre la lista de comandos de voz, con buscador, para qué sirve cada uno y las frases de tus rutinas; también se abre diciendo «¿qué puedes hacer?» o «¿qué puedes hacer con los monitores?».

Las integraciones se configuran en `integraciones.json`, que se crea solo al arrancar.

## App del celular (opcional)

1. Instala Tailscale en la PC y en el celular con la misma cuenta.
2. Compila la app (necesita un JDK 17 y el SDK de Android):
   ```bash
   cd movil
   ```
   ```bash
   powershell -ExecutionPolicy Bypass -File compilar.ps1
   ```
   e instala `movil/Jarvis.apk` en el teléfono. Copia `Jarvis.apk` y `Jarvis.apk.json` a una carpeta `movil` junto a Jarvis.exe: desde entonces la app se actualiza sola (te avisa al abrirla y Android pide confirmar).
3. En Jarvis: **⚙ Ajustes → App del celular**, actívala y pulsa «VINCULAR CELULAR». Escribe en la app la dirección y el código que aparecen.
4. Con la app cerrada te avisa de respuestas, recordatorios, alertas del equipo (temperatura, disco casi lleno) y confirmaciones, que puedes responder desde la notificación. Lee las respuestas con la misma voz de Piper que la PC, y puedes hablarle con el botón de los auriculares Bluetooth (un pitido: grabando; dos: enviado).
5. La app pide tu huella (o el bloqueo del teléfono) al abrirla y antes de aprobar acciones de riesgo alto, como apagar o borrar. Se puede desactivar desde el menú ⋮.
6. Abajo hay pestañas (el ⋮ de arriba abre **Ajustes**: voz, avisos, botón de los auriculares, huella, actualización y desvincular): **Atajos** (tus rutinas: ejecutarlas o pausarlas; y tus juegos: abrirlos), el ❔ del chat con la lista de comandos de voz, **Música** (lo que suena con su carátula, play/pausa, volumen general y de cada aplicación, auriculares o parlantes) y **Equipo** (temperaturas, cargas, memoria de la GPU (VRAM), RAM y discos con gráficos de los últimos 10 minutos). En Equipo, **🎮 JUEGO** pone el celular en horizontal con los FPS del juego en grande, medidos con [PresentMon](https://github.com/GameTechDev/PresentMon) de Intel, que viene incluido.
7. En la vista de pantalla, arriba: **🔍** marca una zona y pregunta «¿Qué es esto?»; **🖱** convierte el celular en touchpad (hay que activar «CONTROL DESDE EL CELULAR» en Ajustes de la PC y aprobarlo con tu huella; mientras tanto la PC muestra un aviso rojo); **🔊** trae el audio de la PC junto al vídeo. El puntero del mouse se ve sobre la imagen.
8. **Archivos y portapapeles:** «Compartir → Jarvis (PC)» desde cualquier app abre los links en la PC y guarda fotos y archivos en Descargas de la PC. Con **📁** (arriba en el chat) traes o mandas el portapapeles, envías archivos y bajas al celular lo que haya en Descargas, Documentos o los otros discos de la PC (no el del sistema) (queda en «Descargas/Jarvis»). También puedes pedir «manda este archivo al celular» o «manda lo que copié al celular».
9. Para ver las pantallas de la PC, toca 🖥 en la app: elige el monitor y la calidad (AUTO usa vídeo a 60 cuadros por segundo con Wi-Fi y AHORRO con datos móviles; también hay 30 FPS y modos de imágenes), acerca con dos dedos y escribe o dicta órdenes abajo. Mientras miras, la PC muestra un aviso arriba; un clic en él (o «VER PANTALLA: NO» en Ajustes) lo corta.

### Encender la PC desde el celular (solo en casa)

La app guarda los datos de tu PC mientras está encendida y, con la PC apagada o suspendida, le manda la señal de encendido por el Wi-Fi de casa: **⚙ Ajustes → Encender la PC**, el botón **⚡ Encender PC** de la notificación «Sin conexión» o tocando «SIN CONEXIÓN» en el chat. En Ajustes ves qué falta configurar en tu PC. Una sola vez, en la PC:

1. **Permitir que la placa de red despierte la PC.** En PowerShell como administrador (cambia el nombre por el de tu placa, que Ajustes muestra):
   ```bash
   powercfg /deviceenablewake "Realtek 8852CE WiFi 6E PCI-E NIC"
   ```
   O: Administrador de dispositivos → Adaptadores de red → tu placa → Administración de energía → «Permitir que este dispositivo reactive el equipo» y «Permitir solo un paquete mágico para reactivar el equipo».
2. **Por Wi-Fi:** solo despierta desde **suspender**, no desde apagado (el Wi-Fi se apaga del todo). Dile a Jarvis «suspende el equipo» en vez de «apágalo».
3. **Con cable de red** también enciende desde apagado: activa en la BIOS «Wake on LAN» (o «Power On by PCI-E») y desactiva el **inicio rápido** de Windows (Panel de control → Opciones de energía → Elegir el comportamiento de los botones de inicio/apagado → quitar «Activar inicio rápido»).
4. **Antes de apagar o suspender**, Jarvis revisa la red: si estás por Wi-Fi y el cable está enchufado, desconecta el Wi-Fi para que la PC quede por cable (también cuando apagás desde el menú Inicio). Si el cable no está enchufado, te avisa.

### Conectar Gmail, Google Calendar y Outlook (una sola vez)

Jarvis nunca ve tu contraseña: autorizás en el navegador y las llaves quedan en la carpeta `cuentas\` de Jarvis (no se suben a GitHub).

**Google (Gmail y Calendar):**
1. Entrá a https://console.cloud.google.com/ y creá un proyecto (por ejemplo «Jarvis»).
2. En «APIs y servicios → Biblioteca», habilitá **Gmail API** y **Google Calendar API**.
3. En «Pantalla de consentimiento de OAuth»: tipo **Externo**, completá el nombre y tu correo, y en «Usuarios de prueba» agregá tu propia cuenta de Gmail.
4. En «Credenciales → Crear credenciales → ID de cliente de OAuth», tipo **App de escritorio**. Descargá el JSON y guardalo como `cuentas\google_cliente.json` dentro de la carpeta de Jarvis.
5. Decile a Jarvis «conectá mi cuenta de Google» y aceptá en el navegador.

**Outlook (cuenta personal):**
1. Entrá a https://entra.microsoft.com/ con tu cuenta de Microsoft → «Registros de aplicaciones → Nuevo registro».
2. Nombre «Jarvis»; tipos de cuenta: **«Solo cuentas personales de Microsoft»** (o «cualquier directorio y cuentas personales»).
3. En «Autenticación», activá **«Permitir flujos de clientes públicos»**.
4. En «Permisos de API → Microsoft Graph → Permisos delegados», agregá `Mail.Read`, `Mail.Send` y `Calendars.ReadWrite`.
5. Copiá el **Id. de aplicación (cliente)** y guardalo solo, en una línea, en `cuentas\outlook_cliente.txt` dentro de la carpeta de Jarvis.
6. Decile a Jarvis «conectá mi cuenta de Outlook»: te da un código para ingresar en microsoft.com/devicelogin.

## Tests y compilación

```bash
.venv313/Scripts/python.exe -m unittest discover -s tests
```

Los tests también se ejecutan automáticamente en GitHub (Windows, Python 3.13) en cada cambio.

Para compilar, instala primero PyInstaller:

```bash
.venv313/Scripts/python.exe -m pip install -r requirements-dev.txt
```

```bash
.venv313/Scripts/pyinstaller.exe --noconfirm Jarvis.spec
```

El ejecutable queda en `dist/Jarvis/Jarvis.exe`.

## Documentación técnica

La arquitectura, los módulos, la base de datos, las convenciones y las decisiones de diseño están en [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).
