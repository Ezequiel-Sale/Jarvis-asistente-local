package com.jarvis.movil

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.MediaController
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import android.widget.VideoView
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/**
 * Pestaña «Cámaras» (SENTINEL, 2026-12-05): las cámaras de seguridad a través de Jarvis.
 *
 * - En vivo: GET /api/cameras/live?id=… (MJPEG de Frigate, ~10 cuadros por segundo; con fotos sueltas eran
 *   2–3). El video sale de Frigate y no de las cámaras: la del frente no acepta otra conexión.
 * - Tocar una cámara: a pantalla completa con zoom y video en alta (live?hd=1: el principal a 1080 de ancho,
 *   ~11 cuadros/s, ~1 MB/s; pedido del usuario), que se corta al cerrarla. «📷 Foto en alta» trae un cuadro
 *   del principal en resolución completa.
 * - Luz: POST /api/cameras/light {id, on, seconds}: «Luz 1 min» la prende y se apaga sola; «Apagar».
 * - Detecciones (hoy / ayer / anoche): GET /api/cameras/events con su foto (/event/snapshot) y descripción;
 *   tocar una la agranda; «▶ Ver el clip» lo reproduce en streaming (/event/clip, por partes con Range: empieza
 *   enseguida y se puede adelantar) y «⬇ Descargar» lo guarda en Películas/Jarvis (2026-12-07).
 */
class CamerasActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var state: TextView
    private lateinit var liveBox: LinearLayout
    private lateinit var eventsBox: LinearLayout
    private val tiles = mutableMapOf<String, ImageView>()
    private val periodButtons = mutableMapOf<String, TextView>()
    private var period = "today"

    @Volatile
    private var generation = 0

    @Volatile
    private var fullscreen: Pair<String, ZoomImageView>? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requested = intent.getStringExtra("camara")?.takeIf { it.isNotEmpty() }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("AURA · Cámaras"))
        root.addView(auraBar(this, "cameras"))
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "cameras").apply()
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(10), dp(16), dp(16))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "aura"))
        setContentView(root)

        state = monoLabel("● CONECTANDO…", getColor(R.color.muted), 12f).apply { gravity = Gravity.CENTER }
        list.addView(state, LinearLayout.LayoutParams(-1, -2))
        liveBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(liveBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })

        list.addView(monoLabel("DETECCIONES", getColor(R.color.muted), 12f),
            LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(18); bottomMargin = dp(8) })
        val periods = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((key, label) in listOf("today" to "Hoy", "yesterday" to "Ayer", "last_night" to "Anoche")) {
            val chip = TextView(this).apply {
                text = label
                textSize = 14f
                gravity = Gravity.CENTER
                setPadding(dp(16), dp(8), dp(16), dp(8))
                isClickable = true
                setOnClickListener {
                    period = key
                    paintPeriods()
                    loadEvents()
                }
            }
            periodButtons[key] = chip
            periods.addView(chip, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(8) })
        }
        paintPeriods()
        list.addView(periods)
        eventsBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(eventsBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
    }

    private fun paintPeriods() {
        for ((key, chip) in periodButtons) {
            val selected = key == period
            chip.background = rounded(getColor(if (selected) R.color.cyan_dark else R.color.panel),
                getColor(if (selected) R.color.cyan else R.color.border_strong))
            chip.setTextColor(getColor(if (selected) R.color.text else R.color.muted))
        }
    }

    // --- Datos ------------------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        val client = jarvisApi() ?: return finish()
        val mine = ++generation
        thread(name = "camaras") {
            try {
                val data = client.getJson("/api/cameras")
                ui.post {
                    if (mine == generation) {
                        buildLive(data)
                        val ids = synchronized(tiles) { tiles.keys.toList() }
                        for (id in ids) {
                            if (data.optBoolean("frigate")) streamLive(client, id, mine) else pollStills(client, id, mine)
                        }
                    }
                }
                loadEvents()
            } catch (e: ApiException) {
                ui.post { showState(e.message?.uppercase() ?: "SIN CÁMARAS", R.color.error) }
            } catch (e: Exception) {
                ui.post { showState("SIN CONEXIÓN CON LA PC", R.color.error) }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
        synchronized(streams) {
            for (connection in streams) connection.disconnect()  // corta el video (si no, sigue bajando)
            streams.clear()
        }
    }

    private val streams = mutableListOf<java.net.HttpURLConnection>()

    /**
     * Video en vivo de una cámara: lee el MJPEG y muestra cada cuadro; si se corta, reintenta. Con ``hd`` (pantalla
     * completa) sigue mientras ``keep`` diga que sí y sus cuadros van solo a esa vista.
     */
    private fun streamLive(client: Api, id: String, mine: Int, hd: Boolean = false, keep: () -> Boolean = { true },
                           onFrame: ((Bitmap) -> Unit)? = null) {
        thread(name = if (hd) "vivo-hd-$id" else "vivo-$id") {
            while (mine == generation && keep()) {
                try {
                    val connection = client.openStream("/api/cameras/live?id=$id&hd=${if (hd) 1 else 0}")
                    val input = java.io.BufferedInputStream(connection.inputStream, 65536)
                    synchronized(streams) { streams.add(connection) }
                    try {
                        readJpegs(input, mine, keep) { bitmap -> onFrame?.invoke(bitmap) ?: showFrame(id, bitmap, mine) }
                    } finally {
                        synchronized(streams) { streams.remove(connection) }
                        connection.disconnect()
                    }
                } catch (e: Exception) {
                    if (mine == generation) ui.post { showState("RECONECTANDO EL VIDEO…", R.color.accent_light) }
                }
                if (mine == generation && keep()) Thread.sleep(2000)
            }
        }
    }

    /** Sin Frigate: una foto de la cámara cada pocos segundos. */
    private fun pollStills(client: Api, id: String, mine: Int) {
        thread(name = "fotos-$id") {
            while (mine == generation) {
                try {
                    val bytes = client.getBytes("/api/cameras/frame?id=$id")
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.let { showFrame(id, it, mine) }
                } catch (e: Exception) {
                    // reintenta
                }
                Thread.sleep(2500)
            }
        }
    }

    /** La cámara que se tocó en AURA → HABITACIÓN: se agranda apenas llega su primera imagen. */
    private var requested: String? = null

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        requested = intent.getStringExtra("camara")?.takeIf { it.isNotEmpty() }
        val tile = requested?.let { synchronized(tiles) { tiles[it] } }
        if (tile?.drawable != null) { requested = null; openCamera(tile.tag as? String ?: return, tile) }
    }

    private fun showFrame(id: String, bitmap: Bitmap, mine: Int) {
        ui.post {
            if (mine != generation) return@post
            tiles[id]?.setImageBitmap(bitmap)
            if (requested == id && fullscreen == null) { requested = null; tiles[id]?.let { openCamera(id, it) } }
            // A pantalla completa manda el video en alta; el chico solo la llena hasta que llega el primero.
            fullscreen?.let { (openId, view) -> if (openId == id && !hdShowing) view.setFrameKeepZoom(bitmap) }
        }
    }

    @Volatile
    private var hdShowing = false

    /** Separa los JPEG de un flujo MJPEG (de FFD8 a FFD9) sin depender de sus cabeceras. */
    private fun readJpegs(input: java.io.InputStream, mine: Int, keep: () -> Boolean = { true },
                          onFrame: (Bitmap) -> Unit) {
        val chunk = ByteArray(32768)
        var buffer = ByteArray(262144)
        var size = 0
        var last = 0L
        while (mine == generation && keep()) {
            val read = input.read(chunk)
            if (read < 0) return
            if (size + read > buffer.size) buffer = buffer.copyOf(maxOf(buffer.size * 2, size + read))
            System.arraycopy(chunk, 0, buffer, size, read)
            size += read
            var start = indexOf(buffer, size, 0xD8, 0)
            while (start >= 0) {
                val end = indexOf(buffer, size, 0xD9, start + 2)
                if (end < 0) break
                val now = System.currentTimeMillis()
                if (now - last >= 60) {  // como mucho ~16 por segundo: decodificar cuesta
                    last = now
                    BitmapFactory.decodeByteArray(buffer, start, end + 2 - start)?.let(onFrame)
                }
                System.arraycopy(buffer, end + 2, buffer, 0, size - end - 2)
                size -= end + 2
                start = indexOf(buffer, size, 0xD8, 0)
            }
            if (start < 0 && size > 2) {  // basura antes del próximo cuadro: se descarta
                buffer[0] = buffer[size - 1]
                size = 1
            }
        }
    }

    /** Posición de la marca FF xx (``marker``) desde ``from``, o -1. */
    private fun indexOf(buffer: ByteArray, size: Int, marker: Int, from: Int): Int {
        var i = from
        while (i < size - 1) {
            if (buffer[i] == 0xFF.toByte() && buffer[i + 1] == marker.toByte()) return i
            i++
        }
        return -1
    }

    private fun showState(text: String, color: Int) {
        state.text = "●  $text"
        state.setTextColor(getColor(color))
    }

    private fun buildLive(data: JSONObject) {
        val frigate = data.optBoolean("frigate")
        showState(if (frigate) "EN VIVO · FRIGATE" else "SIN FRIGATE · FOTOS CADA POCOS SEGUNDOS",
            if (frigate) R.color.cyan else R.color.accent_light)
        liveBox.removeAllViews()
        synchronized(tiles) { tiles.clear() }
        val cameras = data.optJSONArray("cameras") ?: return
        for (i in 0 until cameras.length()) {
            val camera = cameras.getJSONObject(i)
            val id = camera.optString("id")
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(getColor(R.color.panel), getColor(R.color.border))
                setPadding(dp(12), dp(10), dp(12), dp(12))
            }
            val top = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            top.addView(TextView(this).apply {
                text = camera.optString("name")
                textSize = 16f
                typeface = headingFont()
                setTextColor(getColor(R.color.text))
            }, LinearLayout.LayoutParams(0, -2, 1f))
            top.addView(smallButton("💡 Luz 1 min") { light(id, true, 60) })
            top.addView(smallButton("Apagar") { light(id, false, null) },
                LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(8) })
            card.addView(top)
            val image = ImageView(this).apply {
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                setBackgroundColor(getColor(R.color.bg))
                contentDescription = "Cámara ${camera.optString("name")} en vivo: tocá para agrandar"
                setOnClickListener { openCamera(id, this) }
            }
            card.addView(image, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
            image.tag = id
            synchronized(tiles) { tiles[id] = image }
            liveBox.addView(card, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        }
    }

    private fun smallButton(label: String, action: () -> Unit): TextView = TextView(this).apply {
        text = label
        textSize = 13f
        setTextColor(getColor(R.color.text))
        setPadding(dp(12), dp(7), dp(12), dp(7))
        background = touchable(getColor(R.color.panel_light), getColor(R.color.border_strong), 10)
        isClickable = true
        setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            action()
        }
    }

    private fun light(id: String, on: Boolean, seconds: Int?) {
        val client = jarvisApi() ?: return
        thread {
            val text = try {
                val body = JSONObject().put("id", id).put("on", on)
                if (seconds != null) body.put("seconds", seconds)
                client.postJson("/api/cameras/light", body).optString("text")
            } catch (e: Exception) {
                e.message ?: "No pude hablar con Jarvis."
            }
            ui.post { Toast.makeText(this, text, Toast.LENGTH_SHORT).show() }
        }
    }

    /** A pantalla completa con el mismo video en vivo; «📷 Foto en alta» abre un cuadro del video principal. */
    private fun openCamera(id: String, tile: ImageView) {
        val current = (tile.drawable as? android.graphics.drawable.BitmapDrawable)?.bitmap ?: return
        val hd = smallButton("📷  Foto en alta") { highPhoto(id) }.apply {
            textSize = 15f
            setPadding(dp(18), dp(11), dp(18), dp(11))
        }
        var open = true
        hdShowing = false
        val view = showPhoto(current, hd, onClose = {
            open = false
            fullscreen = null
            hdShowing = false
        })
        fullscreen = id to view
        val client = jarvisApi() ?: return
        val mine = generation
        streamLive(client, id, mine, hd = true, keep = { open }) { bitmap ->
            ui.post {
                if (open && mine == generation) {
                    hdShowing = true
                    view.setFrameKeepZoom(bitmap)
                }
            }
        }
    }

    private fun highPhoto(id: String) {
        val client = jarvisApi() ?: return
        Toast.makeText(this, "Trayendo la foto en alta…", Toast.LENGTH_SHORT).show()
        thread {
            try {
                val bytes = client.getBytes("/api/cameras/frame?id=$id&hd=1", 30000)
                val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return@thread
                ui.post { showPhoto(bitmap) }
            } catch (e: Exception) {
                ui.post { Toast.makeText(this, e.message ?: "No pude traer la foto.", Toast.LENGTH_LONG).show() }
            }
        }
    }

    // --- Detecciones -------------------------------------------------------------------------

    private fun loadEvents() {
        val client = jarvisApi() ?: return
        val asked = period
        thread(name = "detecciones") {
            try {
                val data = client.getJson("/api/cameras/events?period=$asked")
                ui.post { if (asked == period) renderEvents(data) }
            } catch (e: Exception) {
                ui.post { renderProblem(e.message ?: "No pude leer las detecciones.") }
            }
        }
    }

    private fun renderProblem(text: String) {
        eventsBox.removeAllViews()
        eventsBox.addView(TextView(this).apply {
            this.text = text
            setTextColor(getColor(R.color.muted))
            textSize = 14f
        })
    }

    private fun renderEvents(data: JSONObject) {
        eventsBox.removeAllViews()
        val events = data.optJSONArray("events")
        if (events == null || events.length() == 0) {
            renderProblem("Sin detecciones en este período.")
            return
        }
        val hour = SimpleDateFormat("HH:mm", Locale.getDefault())
        val client = jarvisApi() ?: return
        for (i in 0 until minOf(events.length(), 40)) {
            val event = events.getJSONObject(i)
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                background = touchable(getColor(R.color.panel), getColor(R.color.border), 12)
                setPadding(dp(10), dp(10), dp(10), dp(10))
                isClickable = true
            }
            val thumb = ImageView(this).apply {
                scaleType = ImageView.ScaleType.CENTER_CROP
                setBackgroundColor(getColor(R.color.bg))
            }
            row.addView(thumb, LinearLayout.LayoutParams(dp(84), dp(84)))
            val texts = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(12), 0, 0, 0)
            }
            val time = hour.format(Date((event.optDouble("time") * 1000).toLong()))
            texts.addView(monoLabel("$time · ${event.optString("name").uppercase()} · ${event.optString("label").uppercase()}",
                getColor(R.color.cyan), 11f))
            texts.addView(TextView(this).apply {
                text = event.optString("description").ifEmpty { "Sin descripción todavía." }
                setTextColor(getColor(if (event.optString("description").isEmpty()) R.color.muted else R.color.text))
                textSize = 14f
                setPadding(0, dp(4), 0, 0)
            })
            row.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            val id = event.optString("id")
            val fileName = clipFileName(event)
            row.setOnClickListener { openEvent(id, event.optBoolean("clip"), fileName) }
            eventsBox.addView(row, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
            if (event.optBoolean("snapshot")) {
                thread {
                    try {
                        val bytes = client.getBytes("/api/cameras/event/snapshot?id=${Uri.encode(id)}")
                        val options = BitmapFactory.Options().apply { inSampleSize = 4 }
                        val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
                        if (bitmap != null) ui.post { thumb.setImageBitmap(bitmap) }
                    } catch (e: Exception) {
                        // sin miniatura
                    }
                }
            }
        }
    }

    /** «Jarvis - cámara del frente - 2026-12-07 01.42.mp4» */
    private fun clipFileName(event: JSONObject): String {
        val momento = SimpleDateFormat("yyyy-MM-dd HH.mm.ss", Locale.US)
            .format(Date((event.optDouble("time") * 1000).toLong()))
        val camara = event.optString("name").ifEmpty { event.optString("camera") }
            .replace(Regex("[\\\\/:*?\"<>|]"), "").trim()
        return "Jarvis - cámara $camara - $momento.mp4".replace("cámara cámara", "cámara")
    }

    private fun openEvent(id: String, hasClip: Boolean, fileName: String) {
        val client = jarvisApi() ?: return
        thread {
            try {
                val bytes = client.getBytes("/api/cameras/event/snapshot?id=${Uri.encode(id)}")
                val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return@thread
                ui.post {
                    val play = if (hasClip) LinearLayout(this).apply {
                        gravity = Gravity.CENTER
                        addView(smallButton("▶  Ver el clip") { playClip(id, fileName) }.apply {
                            textSize = 16f
                            setPadding(dp(20), dp(12), dp(20), dp(12))
                        })
                        addView(smallButton("⬇  Descargar") { downloadClip(id, fileName) }.apply {
                            textSize = 16f
                            setPadding(dp(20), dp(12), dp(20), dp(12))
                        }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(10) })
                    } else null
                    showPhoto(bitmap, play)
                }
            } catch (e: Exception) {
                ui.post { Toast.makeText(this, e.message ?: "No pude traer la foto.", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun clipPath(id: String) = "/api/cameras/event/clip?id=${Uri.encode(id)}"

    /**
     * Reproduce el clip en streaming: el reproductor lo pide por partes (Range) a Jarvis, así empieza enseguida
     * y se puede adelantar sin bajarlo entero. Arriba a la izquierda, «⬇ Descargar».
     */
    private fun playClip(id: String, fileName: String) {
        val client = jarvisApi() ?: return
        val dialog = android.app.Dialog(this, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
        val stage = FrameLayout(this).apply { setBackgroundColor(android.graphics.Color.BLACK) }
        val video = VideoView(this)
        stage.addView(video, FrameLayout.LayoutParams(-1, -2, Gravity.CENTER))
        val loading = TextView(this).apply {
            text = "Cargando el clip…"
            textSize = 15f
            gravity = Gravity.CENTER
            setTextColor(getColor(R.color.muted))
            setPadding(dp(24), 0, dp(24), 0)
        }
        stage.addView(loading, FrameLayout.LayoutParams(-1, -2, Gravity.CENTER))
        stage.addView(smallButton("⬇  Descargar") { downloadClip(id, fileName) },
            FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.START).apply {
                leftMargin = dp(14); topMargin = dp(12)
            })
        stage.addView(TextView(this).apply {
            text = "✕"
            textSize = 22f
            setTextColor(getColor(R.color.text))
            setPadding(dp(18), dp(14), dp(18), dp(14))
            contentDescription = "Cerrar"
            setOnClickListener { dialog.dismiss() }
        }, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END))
        dialog.setContentView(stage)
        dialog.setOnDismissListener { video.stopPlayback() }
        dialog.show()
        val controller = MediaController(this).apply { setAnchorView(video) }
        video.setMediaController(controller)
        video.setVideoURI(Uri.parse(client.url(clipPath(id))), client.authHeaders())
        video.setOnPreparedListener {
            loading.visibility = View.GONE
            video.start()
            controller.show(2500)
        }
        video.setOnErrorListener { _, _, _ ->
            loading.text = "No pude reproducir el clip."
            loading.visibility = View.VISIBLE
            // El motivo lo dice Jarvis (p. ej. «esa detección no tiene video»): se pregunta sin bajar el clip.
            thread {
                val motivo = try {
                    client.openStream(clipPath(id)).disconnect()
                    null
                } catch (e: Exception) {
                    e.message
                }
                if (motivo != null) ui.post { loading.text = motivo }
            }
            true
        }
    }

    /** Guarda el clip en «Películas/Jarvis» (se ve en la galería). */
    private fun downloadClip(id: String, fileName: String) {
        val client = jarvisApi() ?: return
        Toast.makeText(this, "Descargando el clip…", Toast.LENGTH_SHORT).show()
        thread {
            try {
                Transfers.saveVideo(this, client, clipPath(id) + "&download=1", fileName)
                ui.post { Toast.makeText(this, "Clip guardado en Películas/Jarvis.", Toast.LENGTH_LONG).show() }
            } catch (e: Exception) {
                ui.post { Toast.makeText(this, e.message ?: "No pude descargar el clip.", Toast.LENGTH_LONG).show() }
            }
        }
    }
}

/** Cambia la imagen sin perder el zoom si mide lo mismo (la cámara en alta se renueva cada pocos segundos). */
fun ZoomImageView.setFrameKeepZoom(bitmap: Bitmap) {
    if (zoom.contentWidth == bitmap.width && zoom.contentHeight == bitmap.height) {
        setImageBitmap(bitmap)
    } else {
        setFrame(bitmap)
    }
}
