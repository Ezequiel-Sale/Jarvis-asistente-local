"""Guía de comandos de voz (ventana «? COMANDOS» de la cabecera).

Lógica sin Tk: el catálogo de órdenes que Jarvis entiende directamente, las frases de
las rutinas del usuario y el filtro del buscador. La ventana la dibuja
``JarvisUIMixin._show_commands_help``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class Comando:
    frase: str        # lo que se dice, p. ej. «Sube el volumen al 30 %»
    para_que: str     # qué hace, en palabras de cualquiera


@dataclass(frozen=True, slots=True)
class Seccion:
    icono: str
    titulo: str
    comandos: tuple[Comando, ...]


def _s(icono: str, titulo: str, *pares: tuple[str, str]) -> Seccion:
    return Seccion(icono, titulo, tuple(Comando(f, p) for f, p in pares))


CATALOGO: tuple[Seccion, ...] = (
    _s("🧭", "Manejar la PC por vos",
       ("Hacelo vos: activá el modo oscuro de Windows", "Jarvis mira la ventana y avanza paso a paso. Primero "
        "te pide aprobación; Esc o mover el mouse lo frenan."),
       ("Escribí acá hola / Tipeá hola", "Escribe ese texto donde está el cursor."),
       ("Apretá control shift t / Presioná enter", "Aprieta esa tecla o atajo en la ventana activa."),
       ("¿Qué botones hay en esta ventana? / Leé el texto de esta ventana", "Te cuenta qué hay, sin tocar nada.")),
    _s("⚙", "Ajustes de Windows",
       ("Activá / desactivá la luz nocturna", "Al instante; «deshacé» lo vuelve atrás."),
       ("Activá el modo oscuro / Poné el modo claro", "El tema de Windows (no el de Jarvis)."),
       ("Apagá el wifi / Prendé el bluetooth", "Enciende o apaga la radio."),
       ("¿Qué programas arrancan con Windows? / Sacá Discord del inicio",
        "Los lista y los activa o desactiva al iniciar."),
       ("Abrí la configuración de notificaciones", "Abre esa página de Configuración.")),
    _s("🩺", "Doctor de la PC",
       ("¿Por qué se colgó la PC anoche? / ¿Por qué se reinició?",
        "Lee los registros de Windows: caídas, pantallas azules y qué pasó justo antes."),
       ("¿Están sanos los discos?", "Salud, temperatura, desgaste y errores de cada disco."),
       ("¿Qué ocupa espacio en el disco D? / Ve a discos", "Las carpetas más pesadas de cada disco, una por una."),
       ("¿Qué puedo borrar?", "Lo grande que quizás no necesitás. Lo elegís y lo confirmás en Discos."),
       ("¿Hubo errores hoy? / ¿Hubo errores esta semana?", "Lo importante (hardware, disco, video) y qué programas fallaron.")),
    _s("📜", "Scripts a medida",
       ("Hacé un script que liste los 10 archivos más grandes de Descargas",
        "Jarvis escribe un script de PowerShell, te lo muestra entero y lo corre solo si lo aprobás."),
       ("Con un comando, decime cuánto ocupa la carpeta Videos",
        "Nunca descarga cosas, borra carpetas enteras, toca discos, cuentas ni el firewall.")),
    _s("📁", "Archivos y portapapeles",
       ("Buscá el informe… y después: mové el segundo a Documentos",
        "Mueve, renombra, copia, comprime o manda a la papelera; «deshacé» lo vuelve atrás."),
       ("Ordená Descargas → sí, ordenala", "Primero te dice qué haría; después lo clasifica en subcarpetas."),
       ("Mandá los duplicados a la papelera", "Después de «ordená Descargas»: duplicados o instaladores viejos."),
       ("¿Qué copié antes? / Pegá lo que copié antes / Pegá el tercero del portapapeles",
        "Recuerda lo que copiaste mientras Jarvis está abierto (no lo de bancos ni contraseñas).")),
    _s("📦", "Programas",
       ("Instalá VLC / Desinstalá VLC", "Con winget; te pregunta antes y te avisa que aceptás la licencia."),
       ("¿Qué programas tienen actualizaciones?", "Te dice cuáles y a qué versión."),
       ("Actualizá Discord / Actualizá todos los programas", "Los actualiza en silencio (cerralos antes).")),
    _s("📄", "Tus documentos",
       ("Buscá el contrato… y después: resumí el segundo", "Lee el PDF, Word o texto y te lo resume, sin internet."),
       ("¿Qué dice el informe de ventas sobre marzo?", "Responde usando solo lo que dice el documento."),
       ("Buscá documentos que hablen de la garantía", "Busca por lo que dicen por dentro, no por el nombre.")),
    _s("💬", "WhatsApp",
       ("¿Tengo mensajes de WhatsApp? / ¿Quién me escribió?", "Qué chats tienen mensajes sin leer y cuántos."),
       ("Leé lo último que me mandó Juan en WhatsApp", "Los últimos mensajes de ese chat (lo marca como leído)."),
       ("Mandale a Juan que llego tarde / Decile a Mamá: ya salí",
        "Te muestra el chat y el texto exacto y lo envía solo si lo aprobás.")),
    _s("✉", "Correo y calendario",
       ("Conectá mi cuenta de Google / Conectá mi cuenta de Outlook", "Una sola vez: autorizás en el navegador."),
       ("¿Tengo correos nuevos? → Leé el primero", "Quién te escribió y el asunto; después el correo entero."),
       ("¿Qué tengo hoy? / ¿Qué tengo mañana? / ¿Qué tengo esta semana?", "Tus eventos de Google Calendar y Outlook."),
       ("Mandale un correo a ana@ejemplo.com diciendo que… / Agendá el dentista el viernes a las 10",
        "Te muestra el destinatario, el texto o la fecha y lo hace solo si lo aprobás.")),
    _s("🎬", "Mirá cómo lo hago",
       ("Mirá cómo lo hago", "Jarvis anota qué botones, campos y atajos usás mientras hacés una tarea."),
       ("Listo, guardalo como pedir turno", "Lo guarda como un comando con ese nombre (o «cancelá la grabación»)."),
       ("Pedir turno (el nombre que le pusiste)", "Repite la tarea; si algo cambió, el piloto termina lo que falta.")),
    _s("🦁", "Brave a fondo (con la extensión)",
       ("¿Qué dice esta página? / Resumí esta página", "Lee la pestaña activa de Brave, aunque sea larga."),
       ("Completá el formulario con mi nombre Ana", "Lee los campos y te pide aprobación antes de escribir o pulsar."),
       ("Hacelo vos: en esta página pedí un turno para el lunes",
        "El piloto usa la página directamente (más preciso que por pantalla). Nunca bancos ni contraseñas.")),
    _s("🎙", "Hablar con Jarvis",
       ("Hey Jarvis… (y tu orden)", "Despierta a Jarvis sin tocar nada; también interrumpe lo que esté diciendo."),
       ("¿Qué puedes hacer? / ¿Qué puedes hacer con los monitores?",
        "Te dice los temas o ejemplos de uno, y abre esta lista."),
       ("Cerrá la ventana de comandos", "Cierra esta lista."),
       ("F9 o el botón 🎙 MIC", "Graba lo que dices sin usar «Hey Jarvis»."),
       ("Mayús + F9 o el campo de la barra de tareas", "Escribirle a Jarvis sin abrir su ventana, en cualquier pantalla. "
        "Al escribir, lo que falta aparece en gris: Tab lo completa."),
       ("Sí / No", "Responde cualquier confirmación, sin decir «Hey Jarvis»."),
       ("Cancela / Callate / Basta", "Detiene lo que esté haciendo o diciendo (también con Esc). Con la escucha continua "
        "te oye aunque esté ocupado; si pedís otra cosa mientras tanto, la hace al terminar."),
       ("Apagá la luz, la tele y la pc / Abrí Spotify y poné el volumen al 20", "Varias órdenes en una sola frase."),
       ("Prendé la luz del cuarto en azul y bajala al 30", "«la», «lo» es lo que nombraste recién (dos minutos)."),
       ("Reiniciá Jarvis", "Se cierra y se vuelve a abrir solo."),
       ("Deshaz lo último / Déjalo como estaba", "Vuelve atrás el último cambio: volumen, salida de audio, "
        "pestañas, vídeos, ventanas, tema o monitores (de la última media hora)."),
       ("Deja de escucharme / Activa la palabra de activación", "Apaga o enciende la escucha de «Hey Jarvis»."),
       ("Escúchame siempre / Desactiva la escucha continua",
        "Sin «Hey Jarvis»: con el micrófono abierto, todo lo que digas es una orden."),
       ("Jarvis rutinas / Jarvis chat / Ve a ajustes / Muéstrame la tele",
        "Abre esa sección de Jarvis (Inicio, Chat, Rutinas, Juegos, Tele, Ajustes), aunque esté en la "
        "bandeja. «Jarvis comandos» abre esta guía."),
       ("Cambia tu voz a la argentina", "Elige otra voz (España, México o Argentina)."),
       ("Silencia el sonido de Jarvis / Activa el sonido", "Jarvis responde solo por escrito o vuelve a hablar.")),
    _s("🔊", "Volumen y sonido",
       ("Sube el volumen al 30 / Subí el volumen / Bajá un poco el volumen", "El volumen del equipo: en ese nivel o de a "
        "10 (5 si decís «un poco»). También «al máximo» y «a la mitad»."),
       ("Silenciá la pc / Quitá el silencio", "Calla todo el equipo sin cambiar el nivel."),
       ("¿A cuánto está el volumen?", "Te lo dice, y por dónde está sonando."),
       ("Pon el volumen de Spotify al 30", "Cambia el volumen de un solo programa."),
       ("Silencia Discord / Subí el volumen de Discord", "Quita el sonido de un programa, o lo sube y lo baja."),
       ("Cambia la salida a auriculares", "Saca el sonido por los auriculares o por los parlantes."),
       ("¿Cuánta batería tienen los auriculares?", "Dice la batería de los auriculares G533.")),
    _s("⏯", "Vídeos y música",
       ("Pausa el vídeo del monitor 1", "Pausa lo que se reproduce en esa pantalla."),
       ("Reanuda el vídeo del monitor 2", "Vuelve a reproducir lo que estaba pausado."),
       ("Pausa el del monitor 1 y reanuda el del monitor 2", "Varias órdenes de vídeo en una sola frase."),
       ("Siguiente canción / La anterior", "Pasa de canción o de vídeo."),
       ("Adelantá 30 segundos / Atrasá el video", "Mueve lo que se está reproduciendo (10 segundos si no decís cuántos)."),
       ("Poné una canción de La Renga / Poné algo de cuarteto", "Lo busca en YouTube y reproduce el primero."),
       ("Pon el vídeo en pantalla completa", "Agranda el vídeo a toda la pantalla (YouTube, Twitch y otras webs)."),
       ("Sal de pantalla completa del monitor 3", "Vuelve el vídeo a su tamaño normal."),
       ("Modo teatro / Sal del modo cine", "Pone o quita el modo teatro del reproductor."),
       ("Silencia la pestaña que suena / Mutea el monitor 3", "Quita el sonido de una pestaña del navegador."),
       ("Devuélvele el sonido al vídeo", "Le devuelve el sonido a la pestaña silenciada."),
       ("¿Qué está sonando?", "Dice qué canción o vídeo se está reproduciendo."),
       ("Busca en YouTube música de los 80", "Busca en YouTube y puede reproducir un resultado."),
       ("Pon el segundo resultado", "Reproduce otro resultado de la última búsqueda.")),
    _s("📺", "Tele",
       ("Prende la tele / Apaga la tele", "Enciende o apaga el televisor (Google TV) por la red."),
       ("Sube el volumen de la tele / Bájale el volumen a la tele 10", "Cambia el volumen de la tele (5 pasos si no dices cuántos)."),
       ("Pon el volumen de la tele al 20", "Deja la tele en ese volumen."),
       ("Silencia la tele", "Le quita o le devuelve el sonido."),
       ("Abre Netflix en la tele / Pon YouTube en la tele", "Abre la app en la tele (también Disney+, Prime Video, Max, Spotify…)."),
       ("Pausa la tele / Dale play en la tele", "Pausa o reanuda lo que se ve en la tele."),
       ("Pon la tele en HDMI 1", "Cambia la entrada de la tele."),
       ("Inicio en la tele / Atrás en la tele", "Vuelve a la pantalla de inicio o atrás."),
       ("¿Qué está pasando en la tele?", "Te dice si está encendida, qué app tiene y el volumen.")),
    _s("◉", "Cámaras de seguridad",
       ("Mostrame las cámaras / Mostrame la cámara 91", "Abre la sección Cámaras en vivo; con un número, esa "
        "cámara ampliada en HD con el control para moverla."),
       ("Prendé la luz de la cámara 77 / Apagá la luz de las cámaras", "Prende o apaga la luz blanca (al "
        "apagar vuelve al modo que tenía)."),
       ("Mostrame las detecciones de la cámara del frente", "Te dice qué detectó hoy esa cámara (o ayer, "
        "si lo pedís)."),
       ("Sacale una foto a la cámara 91", "Guarda una foto del momento en Imágenes\\Jarvis\\Cámaras."),
       ("Activá la sirena de la cámara 77", "Hace sonar la sirena 10 segundos (te pide confirmación).")),
    _s("♫", "Ecualizador (Equalizer APO)",
       ("Subí los graves de los auriculares / Bajá los agudos 2 dB", "Sube o baja esa zona (3 dB si no decís "
        "cuánto). Sin decir el dispositivo, el que suena ahora."),
       ("Subí la ganancia del micrófono a 10 / Bajale la ganancia a los parlantes 5 dB",
        "La ganancia (Preamp): «a 10» la deja en 10 dB; «5 dB» suma o resta."),
       ("Poné el ecualizador de los auriculares en voz clara / Poné el ecualizador en modo rock / Reseteá el ecualizador",
        "Ajustes listos: plano, más o menos graves y agudos, loudness, noche, voz clara, rock, pop, electrónica, "
        "hip-hop, latina (cumbia), jazz, clásica, acústica, juegos, películas, parlantes chicos y, para el micrófono, "
        "sin zumbido y voz de radio."),
       ("¿Cómo está el ecualizador del micrófono?", "La ganancia y cuánto están los graves, medios y agudos."),
       ("Evitá la saturación de los auriculares / Que no sature",
        "Baja la ganancia lo justo para que no se recorte el sonido (ese ruido «roto»); subí el volumen de Windows."),
       ("Abrí el ecualizador", "La sección Sonido, con las 15 bandas para mover a mano.")),
    _s("🖥", "Monitores",
       ("Desactiva el monitor 3", "Apaga esa pantalla para Windows."),
       ("Extiende el monitor 3", "Vuelve a usar esa pantalla como escritorio extendido."),
       ("Duplica los monitores 1 y 3", "Muestra lo mismo en las dos pantallas."),
       ("Pon el monitor 3 como principal", "Mueve la barra de tareas y los iconos a esa pantalla."),
       ("Arregla el escalado del monitor 3", "Corrige la barra de tareas mal dibujada en la TV. Se arregla sola a los pocos "
        "segundos; esto es por si querés hacerlo ya."),
       ("Manda Brave a la TV / Pon Discord en el monitor 2", "Mueve la ventana de un programa a otra pantalla."),
       ("Trae todo al monitor 1", "Junta todas las ventanas en una pantalla."),
       ("En el monitor 2 pon Jarvis a la izquierda y Claude a la derecha",
        "Acomoda varias ventanas en una pantalla, cada una en su mitad."),
       ("Pon Brave a la derecha / Pon Discord arriba a la izquierda del monitor 1",
        "Mitad izquierda o derecha, arriba, abajo, una esquina, el centro o pantalla completa."),
       ("Divide el monitor 2 entre Jarvis y Claude", "Una ventana en cada mitad."),
       ("Pasá Discord a la otra pantalla / Mové el mouse al monitor 2", "Sin decir cuál, a la siguiente."),
       ("¿Cuántos monitores tengo?", "Cuáles están prendidos, su resolución, su escala y el principal."),
       ("Mueve Jarvis al monitor 2 y posiciónalo a la izquierda",
        "Lo lleva a esa pantalla y lo acomoda (también «mueve Jarvis al monitor 2 a la izquierda»).")),
    _s("🗔", "Programas, juegos y ventanas",
       ("Abre WhatsApp / Abre la calculadora", "Abre cualquier aplicación por su nombre."),
       ("Abrí Discord en el monitor 2 / Abrí la carpeta Descargas / Abrí Gmail",
        "También en un monitor, una carpeta tuya, una página de Configuración o un sitio conocido."),
       ("Cerrá WhatsApp / Cerrá Discord y Spotify", "Cierra esos programas (como la X; si siguen, a la fuerza)."),
       ("Abre Elden Ring", "Abre un juego de tu biblioteca. Al jugar, Jarvis libera la tarjeta gráfica, se "
        "calla los avisos no urgentes y cierra los programas que elijas en Ajustes → Modo juego."),
       ("Minimiza Discord / Maximiza Spotify", "Achica o agranda la ventana de un programa."),
       ("Agrandá Jarvis / Poné Spotify en grande", "Otra forma de decir «maximiza» (si te entiende «minimiza»)."),
       ("Trae WhatsApp al frente", "Pone esa ventana delante de las demás."),
       ("Muestra el escritorio", "Minimiza todas las ventanas."),
       ("Cerrá los botones de IDM", "Aprieta la X de los botoncitos «▶ X» de Internet Download Manager "
        "que quedan en la pantalla.")),
    _s("🖥", "Capturas, servicios y procesos",
       ("¿Se cortó internet? / ¿Se cayó el segundo router?", "Cuántas veces en la semana, cuánto duró y dónde falló; la "
        "caída del segundo router, además, te la avisa sola."),
       ("Sacá una captura (del monitor 2)", "Guarda la imagen en Imágenes\\Jarvis."),
       ("Grabá la pantalla del monitor 1 por 30 segundos", "Graba sin sonido en Videos\\Jarvis."),
       ("Dejá de grabar", "Corta la grabación en curso."),
       ("¿Cómo está el servicio de Windows Update?", "Dice si un servicio de Windows está en marcha."),
       ("¿Qué servicios puedo desactivar?", "Los que no hacen falta, cuánta memoria usan y para qué sirven."),
       ("Desactivá el servicio TeamViewer", "Ya no arranca con Windows (siempre pregunta). «Reactivá el servicio "
        "TeamViewer» lo deja como estaba."),
       ("Arreglá el escalado de Jarvis", "Si al cambiar de monitor las letras o los componentes de Jarvis "
        "quedaron chicos o gigantes, los vuelve a ajustar al monitor donde está."),
       ("Reiniciá Claude / Claude se colgó", "Usa «Reiniciar Claude» del menú del ícono de Claude en la bandeja "
        "(la app de escritorio); si no está abierta, la abre."),
       ("Claude, agregá un botón a la vista Tele", "Se lo pasa a Claude Code, que trabaja en el código de Jarvis. "
        "La respuesta completa queda en la sección «Claude» y Jarvis te lee un resumen."),
       ("No me escuches 30 segundos", "Jarvis no escucha el micrófono ese tiempo y vuelve solo. «Volvé a "
        "escuchar» (por texto o con F9) lo corta. Mientras WhatsApp graba un audio se pausa solo."),
       ("Reiniciá el servicio de impresión", "Inicia, detiene o reinicia un servicio (siempre pregunta)."),
       ("¿Qué programas no responden?", "Lista las ventanas colgadas."),
       ("Cerrá los programas que no responden", "Los cierra a la fuerza (pregunta antes)."),
       ("Poné Discord en prioridad alta", "Cambia la prioridad de un programa.")),
    _s("🌐", "Navegador",
       ("Abre una pestaña", "Abre una pestaña nueva en Brave."),
       ("Abrí una ventana nueva / de incógnito", "Abre una ventana nueva de Brave (o de incógnito)."),
       ("Abre youtube.com", "Va a esa página web."),
       ("Mueve la pestaña número 3 al monitor 2", "Saca esa pestaña a su propia ventana en ese monitor."),
       ("Página anterior / Página siguiente", "Navega hacia atrás o adelante."),
       ("Recarga la página / F5", "Vuelve a cargar la página.")),
    _s("📄", "Archivos",
       ("Abre el PDF de la factura de la luz", "Busca el archivo por su nombre y, si está claro cuál es, lo abre."),
       ("Busca las fotos de ayer / Busca los archivos de hoy", "Lista lo que encuentra en tus carpetas."),
       ("¿Dónde está el Excel del presupuesto?", "Te dice dónde está guardado."),
       ("Abre el segundo", "Después de una búsqueda, abre ese resultado de la lista.")),
    _s("🖱", "Pantalla",
       ("Haz clic en Aceptar en el monitor 2", "Jarvis busca el botón, te muestra dónde y hace clic si dices «sí»."),
       ("Escribe \"hola\" en el buscador del monitor 3", "Hace clic en el buscador y escribe el texto."),
       ("Mira el monitor 2 y dime qué error sale", "Mira la pantalla y te explica lo que ve.")),
    _s("⏰", "Recordatorios y temporizadores",
       ("Pon un temporizador de 10 minutos", "Avisa cuando pasa ese tiempo."),
       ("Recuérdame en 20 minutos sacar la ropa", "Te avisa a esa hora con el texto que digas."),
       ("Recuérdame mañana a las 9 pagar la luz", "Recordatorio para otro día."),
       ("Pon una alarma a las 7", "Alarma a esa hora."),
       ("Recordame el viernes pagar la luz", "Sin hora, a las 9."),
       ("¿Qué recordatorios tengo?", "Lista los avisos pendientes."),
       ("Cancela el temporizador", "Borra un temporizador o recordatorio.")),
    _s("⏱", "Rutinas",
       ("Pensá y decime cómo armo una rutina que abra YouTube a las 18:30",
        "«Pensá y …» al principio: la IA razona antes de responder (tarda más) y te dice la frase exacta."),
       ("Cerrá Discord en 10 minutos / A las 22 apagá la luz / Todos los días a las 8 prendé la luz",
        "Cualquier orden, para más tarde o todos los días."),
       ("Ejecutá la rutina Inicio", "La hace ahora."),
       ("Programa una rutina llamada Inicio a las 09:00 y pon el volumen al 30 %",
        "Crea una rutina que se ejecuta sola a esa hora."),
       ("Cuando conecte los auriculares, cambia la salida a auriculares", "Rutina que se activa al conectar los auriculares."),
       ("Cuando abra un juego, cambia la salida a auriculares", "Rutina que se activa al abrir o cerrar un juego."),
       ("Cuando abra Spotify, poné el volumen al 20 / Cuando cierre Discord, …",
        "Rutina que se activa al abrir o cerrar ese programa."),
       ("¿Qué rutinas me sugerís?", "Lo que hacés casi siempre y Jarvis podría hacer solo."),
       ("Creá la rutina sugerida / Ahora no a la sugerencia / No me la sugieras más",
        "Contesta la sugerencia: también con los botones de Rutinas."),
       ("Cuando prenda la PC, poné el volumen al 30", "Rutina que se activa al iniciar Windows."),
       ("Cuando conecte un pendrive, … / Cuando me quede sin internet, …",
        "También al sacar el USB o cuando vuelve internet."),
       ("Desactivá el modo cine (el nombre de tu comando)",
        "Vuelve atrás lo que cambió: volumen, salida de audio, ajustes de Windows, ventanas y monitores.")),
    _s("⏻", "Energía",
       ("Apaga el equipo / Reinicia la PC", "Apaga o reinicia (siempre pregunta antes)."),
       ("Suspende el equipo", "Pone la PC en suspensión."),
       ("Suspende el equipo dentro de 10 minutos / Apaga la PC a las 2",
        "Lo programa para más tarde; al llegar la hora avisa 60 s antes y se puede cancelar."),
       ("Bloquea la pantalla", "Bloquea la sesión de Windows."),
       ("Cancela el apagado", "Frena un apagado o reinicio en curso.")),
    _s("📊", "Consultas",
       ("Buenos días / Resumen del día", "Clima, avisos y rutinas de hoy, cómo está el equipo y la batería de los "
        "auriculares. También sale solo la primera vez que usas la PC por la mañana."),
       ("Desactiva el resumen de la mañana", "Deja de darlo solo cada mañana (se puede seguir pidiendo)."),
       ("¿Qué hora es? / ¿Qué día es hoy?", "Dice la hora o la fecha."),
       ("¿Cómo está el equipo?", "Uso de CPU, memoria, discos y temperaturas."),
       ("¿Qué aplicaciones tengo abiertas?", "Lista los programas abiertos."),
       ("¿Cuánto gasté esta semana? / ¿Cuánto gastó la tele este mes?", "Los kWh y los pesos de hoy, ayer, la semana o el mes, "
        "de todo o de un aparato (también con la PC apagada)."),
       ("¿Qué gasta más?", "El aparato que más electricidad gastó en la semana."),
       ("Desactivá el resumen semanal de energía", "Deja de contarte los lunes cuánto gastaste."),
       ("¿Qué consume más memoria?", "Muestra los programas que más gastan."),
       ("¿Qué tiempo hace? / Clima en Córdoba", "Dice el clima de tu ciudad o de otra."),
       ("Mi ciudad es Córdoba", "Guarda tu ciudad para el clima."),
       ("Diagnóstico", "Estado de Jarvis, sus servicios y sus últimas acciones.")),
    _s("🧹", "Limpieza",
       ("Libera espacio", "Muestra cuánto se puede liberar y borra lo que marques."),
       ("Vacía la papelera / Borra los archivos temporales", "Limpia solo esa parte.")),
    _s("🧠", "Memoria y conversación",
       ("Recuerda que prefiero Brave", "Guarda un dato sobre ti."),
       ("¿Qué recuerdas sobre mi navegador?", "Busca entre lo que recuerda."),
       ("¿Qué aprendiste de mí?", "Lista lo que aprendió solo en las conversaciones."),
       ("Desactiva el aprendizaje automático", "Deja de aprender solo."),
       ("Borra el historial de conversaciones", "Elimina los chats guardados (pregunta antes).")),
    _s("🎨", "Apariencia y sistema",
       ("Cambia al tema rojo / Pon el modo claro", "Cambia los colores de Jarvis."),
       ("Modo compacto", "Deja solo el orbe en una ventanita siempre visible."),
       ("Mostrá el widget de juegos / Ocultá el widget de juegos",
        "Tus juegos en el escritorio, al fondo: ▶ para jugar y ⚙ para sus acciones al abrir."),
       ("Desactiva el inicio con Windows", "Jarvis deja de abrirse al encender la PC."),
       ("Aplica el undervolt / ¿Está aplicado el undervolt?", "Reaplica o revisa el perfil de la GPU."),
       ("Aplicá la curva de ventiladores", "Solo los ventiladores de ese perfil, con el voltaje, la VRAM y la energía de la placa de "
        "video de fábrica (sin undervolt). Si la placa la pierde, la vuelve a poner.")),
)

AYUDA_IA = ("Si dices algo que no está en la lista, Jarvis lo interpreta con la IA y te propone "
            "un plan antes de hacerlo. Puedes pedir varias cosas en una sola frase.")


def tus_comandos(rutinas: Iterable, describir=None) -> Seccion | None:
    """Sección «Tus comandos» con las frases de las rutinas activas por frase.

    ``rutinas`` son ``RoutineInfo`` (o algo con ``name``, ``phrases``, ``steps``,
    ``active`` y ``trigger``); ``describir(herramienta, argumentos)`` pasa cada paso a
    lenguaje llano (por defecto, ``jarvis_cards.describir_paso``).
    """
    from jarvis_routines import DISPARADOR_FRASE

    if describir is None:
        from jarvis_cards import describir_paso as describir
    comandos = []
    for rutina in rutinas:
        if not getattr(rutina, "active", True) or rutina.trigger != DISPARADOR_FRASE or not rutina.phrases:
            continue
        pasos = []
        for paso in rutina.steps:
            texto = describir(paso.tool, dict(paso.arguments)) or paso.tool
            pasos.append(texto)
        if any(paso.tool == "configure_display" for paso in rutina.steps):
            pasos.append(f"Para deshacerlo: «Desactiva {rutina.phrases[0]}»")
        detalle = f"Rutina «{rutina.name}»: " + ("; ".join(pasos) if pasos else "sin pasos")
        comandos.append(Comando(" / ".join(rutina.phrases), detalle))
    if not comandos:
        return None
    return Seccion("⭐", "Tus comandos (rutinas)", tuple(comandos))


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sin_tildes if not unicodedata.combining(c))


# --- «¿Qué puedes hacer?» por voz -------------------------------------------------

# Palabras que se dicen → título de la sección.
_TEMAS = {
    "volumen": "Volumen y sonido", "sonido": "Volumen y sonido", "audio": "Volumen y sonido",
    "auriculares": "Volumen y sonido",
    "musica": "Vídeos y música", "video": "Vídeos y música", "videos": "Vídeos y música",
    "youtube": "Vídeos y música", "canciones": "Vídeos y música", "multimedia": "Vídeos y música",
    "monitor": "Monitores", "monitores": "Monitores", "pantallas": "Monitores",
    "tele": "Tele", "tv": "Tele", "televisor": "Tele", "television": "Tele",
    "programas": "Programas, juegos y ventanas", "aplicaciones": "Programas, juegos y ventanas",
    "apps": "Programas, juegos y ventanas", "juegos": "Programas, juegos y ventanas",
    "ventanas": "Programas, juegos y ventanas",
    "navegador": "Navegador", "brave": "Navegador", "internet": "Navegador", "paginas": "Navegador",
    "archivos": "Archivos", "documentos": "Archivos", "fotos": "Archivos", "pdf": "Archivos",
    "clic": "Pantalla", "pantalla": "Pantalla", "vision": "Pantalla",
    "recordatorios": "Recordatorios y temporizadores", "alarmas": "Recordatorios y temporizadores",
    "temporizadores": "Recordatorios y temporizadores", "avisos": "Recordatorios y temporizadores",
    "rutinas": "Rutinas", "energia": "Energía", "apagar": "Energía", "apagado": "Energía",
    "consultas": "Consultas", "clima": "Consultas", "equipo": "Consultas",
    "limpieza": "Limpieza", "disco": "Limpieza", "espacio": "Limpieza",
    "memoria": "Memoria y conversación", "recuerdos": "Memoria y conversación",
    "apariencia": "Apariencia y sistema", "temas": "Apariencia y sistema", "colores": "Apariencia y sistema",
}
_PIDE_AYUDA = re.compile(
    r"^(?:(?:hey|oye)\s+)?(?:jarvis\s+)?(?:y\s+)?"
    r"(?:que\s+(?:mas\s+)?(?:puedes|sabes)\s+hacer|que\s+cosas\s+(?:puedes|sabes)\s+hacer|"
    r"que\s+(?:te\s+)?puedo\s+(?:decir|pedir)(?:te)?|"
    r"(?:que|cuales)\s+(?:son\s+)?(?:los\s+|tus\s+)?comandos(?:\s+(?:hay|tienes|conoces|de\s+voz))?|"
    r"(?:muestrame|ensename|abre|dime|mostrame|ensename)\s+(?:los\s+|tus\s+|la\s+lista\s+de\s+)?comandos(?:\s+de\s+voz)?|"
    r"(?:lista\s+de\s+)?comandos(?:\s+de\s+voz)?|ayuda|necesito\s+ayuda|como\s+te\s+uso)"
    r"(?:\s+(?:con|para|sobre|de)\s+(?:el\s+|la\s+|los\s+|las\s+)?(?P<tema>[a-z ]+?))?"
    r"(?:\s+jarvis)?$"
)


# «Cierra la ventana de comandos de voz de Jarvis» (2026-12-07, fue a la IA: buscó «cmd» y tardó 70 s).
_CIERRA_AYUDA = re.compile(
    r"^(?:(?:hey|oye)\s+)?(?:jarvis\s+)?(?:cierra|cierrame|cerra|cerrame|quita|saca|oculta|esconde)\s+"
    r"(?:la\s+|los\s+)?(?:ventana\s+de\s+(?:los\s+)?|lista\s+de\s+|guia\s+de\s+)?comandos(?:\s+de\s+voz)?"
    r"(?:\s+de\s+jarvis)?(?:\s+jarvis)?$"
)


def detectar_ayuda(texto: str) -> tuple[str, dict[str, object]] | None:
    """«¿Qué puedes hacer?» → ("show_commands_help", {}); «… con los monitores» → con topic;
    «cerrá la ventana de comandos» → con close."""
    consulta = " ".join(re.sub(r"[^\w\s]", " ", _normalizar(texto)).split())
    if _CIERRA_AYUDA.fullmatch(consulta):
        return "show_commands_help", {"close": True}
    coincidencia = _PIDE_AYUDA.fullmatch(consulta)
    if coincidencia is None:
        return None
    tema = (coincidencia.group("tema") or "").strip()
    if tema and seccion_de_tema(tema) is None:
        return None  # «¿qué puedes hacer con este error?»: que lo responda la IA
    return "show_commands_help", ({"topic": tema} if tema else {})


def seccion_de_tema(tema: str) -> Seccion | None:
    """La sección del catálogo que corresponde a lo dicho («los monitores», «la música»)."""
    palabras = _normalizar(tema).split()
    for palabra in palabras:
        titulo = _TEMAS.get(palabra) or _TEMAS.get(palabra.rstrip("s"))
        if titulo:
            return next(s for s in CATALOGO if s.titulo == titulo)
    encontradas = filtrar(CATALOGO, tema)
    return encontradas[0] if len(encontradas) == 1 else None


def respuesta_ayuda(tema: str = "", propias: Seccion | None = None) -> str:
    """Texto corto para decir en voz alta (la lista completa está en la ventana)."""
    if tema:
        seccion = seccion_de_tema(tema)
        if seccion is None:
            return (f"No tengo una sección de comandos sobre «{tema}», pero puedes pedírmelo igual: "
                    "lo que no está en la lista lo resuelvo con la IA. En «? COMANDOS» tienes la lista completa.")
        frases = "; ".join(f"«{c.frase.split(' / ')[0]}»" for c in seccion.comandos[:5])
        return f"Para {seccion.titulo.lower()} puedes decir, por ejemplo: {frases}."
    temas = [s.titulo.lower() for s in CATALOGO[1:]]
    texto = "Puedo ayudarte con " + ", ".join(temas[:-1]) + " y " + temas[-1] + "."
    if propias is not None and propias.comandos:
        texto += " Además tienes tus comandos: " + ", ".join(
            f"«{c.frase.split(' / ')[0]}»" for c in propias.comandos[:4]) + "."
    return (texto + " Pregúntame por un tema, por ejemplo «¿qué puedes hacer con los monitores?», "
            "o mira la lista completa en el botón «? COMANDOS».")


def filtrar(secciones: Iterable[Seccion], busqueda: str) -> list[Seccion]:
    """Secciones con solo los comandos que contienen todas las palabras buscadas
    (sin distinguir tildes ni mayúsculas). Si el título coincide, la sección entera."""
    palabras = _normalizar(busqueda).split()
    if not palabras:
        return list(secciones)
    resultado = []
    for seccion in secciones:
        if all(p in _normalizar(seccion.titulo) for p in palabras):
            resultado.append(seccion)
            continue
        quedan = tuple(c for c in seccion.comandos
                       if all(p in _normalizar(f"{c.frase} {c.para_que}") for p in palabras))
        if quedan:
            resultado.append(Seccion(seccion.icono, seccion.titulo, quedan))
    return resultado
