package com.jarvis.movil

import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Pestaña «Equipo», como el diseño «Jarvis móvil futurista»: estado de la PC en el encabezado,
 * tarjeta del juego abierto (abre la pantalla de juego), anillos de carga de CPU, GPU y RAM con
 * las temperaturas debajo, gráfico de carga de CPU y GPU de ~10 minutos, memoria de la GPU y discos.
 */
class StatusActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var online: TextView
    private lateinit var gameTitle: TextView
    private lateinit var gameName: TextView
    private lateinit var gameCard: LinearLayout
    private lateinit var chart: DualChart
    private lateinit var vramValue: TextView
    private lateinit var vramBar: ProgressBar
    private lateinit var disks: LinearLayout
    private lateinit var note: TextView
    private val rings = mutableMapOf<String, RingGauge>()
    private val ringNotes = mutableMapOf<String, TextView>()

    @Volatile
    private var generation = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        online = statusPill("●  CONECTANDO…", R.color.muted)
        root.addView(header("Equipo", online))
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(16))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "status"))
        setContentView(root)

        // Juego abierto: tarjeta violeta que abre la pantalla de juego (FPS en grande).
        gameCard = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(14))
            isClickable = true
            contentDescription = "Pantalla de juego"
            setOnClickListener { startActivity(Intent(this@StatusActivity, GameActivity::class.java)) }
        }
        gameCard.addView(icon(R.drawable.ic_game, getColor(R.color.violet_light), 26))
        val gameTexts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), 0, dp(8), 0) }
        gameTitle = monoLabel("PANTALLA DE JUEGO", getColor(R.color.violet_light), 11f)
        gameName = TextView(this).apply {
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        gameTexts.addView(gameTitle)
        gameTexts.addView(gameName)
        gameCard.addView(gameTexts, LinearLayout.LayoutParams(0, -2, 1f))
        gameCard.addView(monoLabel("FPS  ›", getColor(R.color.violet_light), 18f).apply { letterSpacing = 0.04f })
        paintGame(emptyList())
        list.addView(gameCard, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(14) })

        // Anillos: carga de CPU y GPU y RAM usada; debajo, temperatura o GB usados.
        val ringRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((key, name) in listOf("cpuLoad" to "CPU", "gpuLoad" to "GPU", "ram" to "RAM")) {
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                background = rounded(getColor(R.color.panel), getColor(R.color.border))
                setPadding(dp(6), dp(14), dp(6), dp(12))
            }
            val ring = RingGauge(this)
            box.addView(ring, LinearLayout.LayoutParams(dp(78), dp(78)))
            box.addView(monoLabel(name, getColor(R.color.muted), 12f).apply {
                gravity = Gravity.CENTER
                setPadding(0, dp(8), 0, 0)
            }, LinearLayout.LayoutParams(-1, -2))
            val extra = TextView(this).apply {
                textSize = 12f
                gravity = Gravity.CENTER
                setTextColor(getColor(R.color.muted))
                setPadding(0, dp(2), 0, 0)
            }
            box.addView(extra, LinearLayout.LayoutParams(-1, -2))
            rings[key] = ring
            ringNotes[key] = extra
            ringRow.addView(box, LinearLayout.LayoutParams(0, -2, 1f).apply { if (key != "ram") marginEnd = dp(10) })
        }
        list.addView(ringRow, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(14) })

        // Gráfico de los últimos 10 minutos: carga de CPU (línea) y de GPU (punteada).
        val chartBox = card()
        val chartTop = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        chartTop.addView(monoLabel("ÚLTIMOS 10 MINUTOS", getColor(R.color.muted)), LinearLayout.LayoutParams(0, -2, 1f))
        chartTop.addView(legend("CPU", R.color.cyan))
        chartTop.addView(legend("GPU", R.color.violet).apply { setPadding(dp(12), 0, 0, 0) })
        chartBox.addView(chartTop)
        chart = DualChart(this)
        chartBox.addView(chart, LinearLayout.LayoutParams(-1, dp(120)).apply { topMargin = dp(12) })
        val axis = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(6), 0, 0) }
        axis.addView(small("−10 min"), LinearLayout.LayoutParams(0, -2, 1f))
        axis.addView(small("ahora"))
        chartBox.addView(axis)
        list.addView(chartBox, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(14) })

        // Memoria de la GPU, como un disco más.
        val vram = card()
        val vramTop = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        vramTop.addView(TextView(this).apply {
            text = "Memoria GPU (VRAM)"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        }, LinearLayout.LayoutParams(0, -2, 1f))
        vramValue = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.muted)) }
        vramTop.addView(vramValue)
        vram.addView(vramTop)
        vramBar = bar()
        vram.addView(vramBar, LinearLayout.LayoutParams(-1, dp(8)).apply { topMargin = dp(10) })
        list.addView(vram, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(6) })

        list.addView(monoLabel("DISCOS", getColor(R.color.muted)).apply { setPadding(dp(2), dp(14), 0, dp(10)) })
        disks = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(disks)
        note = TextView(this).apply { setTextColor(getColor(R.color.muted)); textSize = 12f; setPadding(0, dp(8), 0, 0) }
        list.addView(note)

        // NEXUS (2026-12-06): historial guardado en la PC (un promedio por minuto, 30 días).
        val historyBox = card()
        val historyTop = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        historyTop.addView(monoLabel("HISTORIAL", getColor(R.color.muted)), LinearLayout.LayoutParams(0, -2, 1f))
        for ((key, label) in listOf("1h" to "1 h", "6h" to "6 h", "24h" to "24 h", "7d" to "7 días")) {
            val chip = TextView(this).apply {
                text = label
                textSize = 12f
                setPadding(dp(10), dp(5), dp(10), dp(5))
                isClickable = true
                setOnClickListener {
                    historyRange = key
                    paintHistoryChips()
                    loadHistory()
                }
            }
            historyChips[key] = chip
            historyTop.addView(chip, LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(4) })
        }
        historyBox.addView(historyTop)
        val loadTop = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(12), 0, 0) }
        loadTop.addView(small("Carga (%)"), LinearLayout.LayoutParams(0, -2, 1f))
        loadTop.addView(legend("CPU", R.color.cyan))
        loadTop.addView(legend("GPU", R.color.violet).apply { setPadding(dp(12), 0, 0, 0) })
        historyBox.addView(loadTop)
        historyLoad = DualChart(this)
        historyBox.addView(historyLoad, LinearLayout.LayoutParams(-1, dp(110)).apply { topMargin = dp(8) })
        val tempTop = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(12), 0, 0) }
        tempTop.addView(small("Temperatura (°C, máx. 100)"), LinearLayout.LayoutParams(0, -2, 1f))
        tempTop.addView(legend("CPU", R.color.cyan))
        tempTop.addView(legend("GPU", R.color.violet).apply { setPadding(dp(12), 0, 0, 0) })
        historyBox.addView(tempTop)
        historyTemp = DualChart(this)
        historyBox.addView(historyTemp, LinearLayout.LayoutParams(-1, dp(110)).apply { topMargin = dp(8) })
        historyNote = small("")
        historyBox.addView(historyNote.apply { setPadding(0, dp(6), 0, 0) })
        paintHistoryChips()
        list.addView(historyBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })

        // HOME LAB (2026-12-06): internet, la velocidad (a pedido) y los aparatos de la red.
        list.addView(monoLabel("RED", getColor(R.color.muted)).apply { setPadding(dp(2), dp(18), 0, dp(10)) })
        val netCard = card()
        netInternet = TextView(this).apply { textSize = 15f; typeface = Typeface.DEFAULT_BOLD }
        netCard.addView(netInternet)
        netOutages = small("")
        netCard.addView(netOutages.apply { setPadding(0, dp(4), 0, 0) })
        val speedRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(10), 0, 0) }
        netSpeed = small("Velocidad: todavía no se midió.")
        speedRow.addView(netSpeed, LinearLayout.LayoutParams(0, -2, 1f))
        speedRow.addView(TextView(this).apply {
            text = "Medir"
            textSize = 13f
            setTextColor(getColor(R.color.text))
            setPadding(dp(12), dp(7), dp(12), dp(7))
            background = touchable(getColor(R.color.panel_light), getColor(R.color.border_strong), 10)
            isClickable = true
            setOnClickListener { measureSpeed() }
        })
        netCard.addView(speedRow)
        netDevices = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(10), 0, 0) }
        netCard.addView(netDevices)
        list.addView(netCard)

        // NEXUS (2026-12-06): los servicios de Jarvis en Docker (voz, Frigate…) con iniciar / reiniciar / detener.
        list.addView(monoLabel("SERVICIOS DE DOCKER", getColor(R.color.muted)).apply { setPadding(dp(2), dp(18), 0, dp(10)) })
        containers = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(containers)
    }

    private lateinit var netInternet: TextView
    private lateinit var netOutages: TextView
    private lateinit var netSpeed: TextView
    private lateinit var netDevices: LinearLayout

    private fun renderNetwork(data: JSONObject) {
        val online = data.optBoolean("internet", true)
        netInternet.text = if (online) "●  Internet conectado" else "●  Sin internet"
        netInternet.setTextColor(getColor(if (online) R.color.accent_light else R.color.error))
        netOutages.text = data.optString("outages")
        val speed = data.optString("speed")
        netSpeed.text = if (speed.isEmpty()) "Velocidad: todavía no se midió." else "Velocidad: $speed"
        netDevices.removeAllViews()
        val devices = data.optJSONArray("devices") ?: JSONArray()
        var online2 = 0
        for (i in 0 until devices.length()) {
            val d = devices.getJSONObject(i)
            if (!d.optBoolean("online") && !d.optBoolean("new")) continue
            online2++
            netDevices.addView(TextView(this).apply {
                text = (if (d.optBoolean("new")) "🆕  " else "•  ") + d.optString("name") + " · " + d.optString("ip")
                textSize = 13f
                setTextColor(getColor(if (d.optBoolean("new")) R.color.violet_light else R.color.text))
                setPadding(0, dp(3), 0, dp(3))
            })
        }
        if (online2 == 0) netDevices.addView(small("Sin aparatos conectados ahora."))
    }

    private fun loadNetwork() {
        val client = jarvisApi() ?: return
        thread(name = "red") {
            try {
                val data = client.getJson("/api/network")
                ui.post { renderNetwork(data) }
            } catch (e: Exception) {
                // sin HOME LAB: queda como estaba
            }
        }
    }

    private fun measureSpeed() {
        val client = jarvisApi() ?: return
        netSpeed.text = "Velocidad: midiendo… (unos 20 s)"
        thread(name = "velocidad") {
            try {
                val answer = client.postJson("/api/network/speed", timeoutMs = 90000)
                ui.post { answer.optJSONObject("network")?.let { renderNetwork(it) } }
            } catch (e: Exception) {
                ui.post { netSpeed.text = "Velocidad: ${e.message ?: "no se pudo medir."}" }
            }
        }
    }

    private lateinit var historyLoad: DualChart
    private lateinit var historyTemp: DualChart
    private lateinit var historyNote: TextView
    private val historyChips = mutableMapOf<String, TextView>()
    private var historyRange = "24h"

    private fun paintHistoryChips() {
        for ((key, chip) in historyChips) {
            val selected = key == historyRange
            chip.background = rounded(getColor(if (selected) R.color.cyan_dark else R.color.panel_light),
                getColor(if (selected) R.color.cyan else R.color.border))
            chip.setTextColor(getColor(if (selected) R.color.text else R.color.muted))
        }
    }

    private fun loadHistory() {
        val client = jarvisApi() ?: return
        val asked = historyRange
        thread(name = "historial") {
            try {
                val data = client.getJson("/api/history?range=$asked")
                ui.post { if (asked == historyRange) renderHistory(data) }
            } catch (e: Exception) {
                ui.post { historyNote.text = e.message ?: "No pude leer el historial." }
            }
        }
    }

    private fun renderHistory(data: JSONObject) {
        val points = data.optJSONArray("points") ?: JSONArray()
        fun series(key: String): List<Float?> = (0 until points.length()).map { i ->
            val p = points.getJSONObject(i)
            if (p.isNull(key)) null else p.optDouble(key).toFloat()
        }
        historyLoad.setData(series("cpuLoad"), series("gpuLoad"))
        historyTemp.setData(series("cpu"), series("gpu"))
        historyNote.text = if (points.length() == 0) "Todavía no hay datos de este rango: la PC guarda uno por minuto."
        else "${points.length()} tramos."
    }

    private lateinit var containers: LinearLayout
    private var containersKey = ""

    /** Las filas de Docker: nombre claro, estado y un botón (Reiniciar si anda, Iniciar si no). */
    private fun renderContainers(data: JSONObject) {
        val items = data.optJSONArray("containers") ?: JSONArray()
        val key = items.toString()
        if (key == containersKey) return
        containersKey = key
        containers.removeAllViews()
        if (items.length() == 0) {
            containers.addView(small("No hay contenedores."))
            return
        }
        for (i in 0 until items.length()) {
            val c = items.getJSONObject(i)
            val running = c.optString("state") == "running"
            val unhealthy = c.optString("health") == "unhealthy"
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = rounded(getColor(R.color.panel), getColor(R.color.border))
                setPadding(dp(14), dp(10), dp(10), dp(10))
            }
            val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            texts.addView(TextView(this).apply {
                text = c.optString("title")
                textSize = 15f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
            })
            texts.addView(TextView(this).apply {
                text = "●  " + c.optString("stateText")
                textSize = 12f
                setTextColor(getColor(when {
                    unhealthy -> R.color.error
                    running -> R.color.accent_light
                    else -> R.color.muted
                }))
            })
            row.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            val name = c.optString("name")
            row.addView(dockerButton(if (running) "Reiniciar" else "Iniciar", name, if (running) "restart" else "start"))
            if (running) {
                row.addView(dockerButton("Detener", name, "stop"),
                    LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(6) })
            }
            containers.addView(row, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
        }
    }

    private fun dockerButton(label: String, name: String, action: String): TextView = TextView(this).apply {
        text = label
        textSize = 13f
        setTextColor(getColor(if (action == "stop") R.color.error else R.color.text))
        setPadding(dp(12), dp(7), dp(12), dp(7))
        background = touchable(getColor(R.color.panel_light), getColor(R.color.border_strong), 10)
        isClickable = true
        setOnClickListener {
            it.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            val client = jarvisApi() ?: return@setOnClickListener
            android.widget.Toast.makeText(this@StatusActivity, "$label…", android.widget.Toast.LENGTH_SHORT).show()
            thread {
                val answer = try {
                    val result = client.postJson("/api/docker", JSONObject().put("name", name).put("action", action))
                    ui.post { renderContainers(result) }
                    result.optString("text")
                } catch (e: Exception) {
                    e.message ?: "No pude hablar con Jarvis."
                }
                ui.post { android.widget.Toast.makeText(this@StatusActivity, answer, android.widget.Toast.LENGTH_LONG).show() }
            }
        }
    }

    // --- Piezas de la vista ------------------------------------------------------------------

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(getColor(R.color.panel), getColor(R.color.border))
        setPadding(dp(16), dp(14), dp(16), dp(14))
    }

    private fun small(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 11f
        setTextColor(getColor(R.color.muted))
    }

    private fun legend(text: String, color: Int): LinearLayout = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        addView(View(this@StatusActivity).apply { setBackgroundColor(getColor(color)) },
            LinearLayout.LayoutParams(dp(12), dp(2)).apply { marginEnd = dp(5) })
        addView(small(text))
    }

    private fun bar(): ProgressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
        max = 100
        progressBackgroundTintList = getColorStateList(R.color.border)
    }

    private fun paintGame(games: List<String>) {
        val open = games.isNotEmpty()
        gameTitle.text = if (open) "JUEGO ABIERTO" else "PANTALLA DE JUEGO"
        gameName.text = if (open) games.joinToString(" · ") else "Sin juego abierto"
        gameName.setTextColor(getColor(if (open) R.color.text else R.color.muted))
        gameCard.background = touchable(getColor(if (open) R.color.violet_dark else R.color.panel),
            getColor(if (open) R.color.violet else R.color.border))
        gameCard.elevation = if (open) dp(6).toFloat() else 0f
    }

    // --- Datos --------------------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        val client = jarvisApi() ?: return finish()
        val mine = ++generation
        loadHistory()
        loadNetwork()
        thread(name = "docker") {
            while (mine == generation) {
                try {
                    val data = client.getJson("/api/docker", 30000)
                    ui.post { if (mine == generation) renderContainers(data) }
                } catch (e: Exception) {
                    // sin Docker: la sección queda como estaba
                }
                Thread.sleep(10000)
            }
        }
        thread(name = "equipo") {
            while (mine == generation) {
                try {
                    val data = client.getJson("/api/status")
                    ui.post { if (mine == generation) render(data) }
                } catch (e: Exception) {
                    ui.post {
                        online.text = "●  SIN CONEXIÓN"
                        online.setTextColor(getColor(R.color.error))
                        note.text = "Sin conexión con la PC; reintentando…"
                    }
                }
                Thread.sleep(3000)
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
    }

    private fun number(obj: JSONObject, key: String): Float? =
        if (obj.isNull(key) || !obj.has(key)) null else obj.optDouble(key).toFloat()

    private fun render(data: JSONObject) {
        online.text = "●  PC EN LÍNEA"
        online.setTextColor(getColor(R.color.accent_light))
        val limits = data.optJSONObject("limits") ?: JSONObject()
        val history = data.optJSONArray("history") ?: JSONArray()

        val games = data.optJSONArray("games") ?: JSONArray()
        paintGame((0 until games.length()).map { games.optString(it) })

        // Anillos y lo que va debajo de cada uno.
        val ram = data.optJSONObject("ram")
        val values = mapOf(
            "cpuLoad" to number(data, "cpuLoad"),
            "gpuLoad" to number(data, "gpuLoad"),
            "ram" to ram?.optDouble("pct")?.toFloat(),
        )
        for ((key, value) in values) {
            rings[key]?.setValue(value, getColor(when {
                (value ?: 0f) >= 90f -> R.color.error
                key == "gpuLoad" -> R.color.violet
                key == "ram" -> R.color.accent_light
                else -> R.color.cyan
            }))
        }
        fun temperature(key: String, label: TextView?) {
            val t = number(data, key)
            val limit = number(limits, key)
            label?.text = if (t == null) "sin dato" else "%.0f °C".format(t)
            label?.setTextColor(getColor(if (t != null && limit != null && t >= limit) R.color.error else R.color.muted))
        }
        temperature("cpu", ringNotes["cpuLoad"])
        temperature("gpu", ringNotes["gpuLoad"])
        ringNotes["ram"]?.text = if (ram == null) "sin dato"
        else "%.1f / %.0f GB".format(ram.optLong("used") / GB, ram.optLong("total") / GB)

        chart.setData(
            (0 until history.length()).map { number(history.getJSONObject(it), "cpuLoad") },
            (0 until history.length()).map { number(history.getJSONObject(it), "gpuLoad") },
        )

        val vram = data.optJSONObject("gpuMem")
        if (vram == null) {
            vramValue.text = "sin dato"
            vramBar.progress = 0
        } else {
            val pct = vram.optDouble("pct").toFloat()
            vramValue.text = "%.1f / %.0f GB".format(vram.optLong("used") / GB, vram.optLong("total") / GB)
            vramBar.progress = pct.toInt()
            vramBar.progressTintList = getColorStateList(if (pct >= 95) R.color.error else R.color.violet)
        }

        disks.removeAllViews()
        val list = data.optJSONArray("disks") ?: JSONArray()
        for (i in 0 until list.length()) {
            val disk = list.getJSONObject(i)
            val pct = disk.optDouble("pct").toFloat()
            val box = card()
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(TextView(this).apply {
                text = "Disco " + disk.optString("unit")
                textSize = 15f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
            }, LinearLayout.LayoutParams(0, -2, 1f))
            row.addView(TextView(this).apply {
                text = "%.0f GB libres".format(disk.optLong("free") / GB)
                textSize = 13f
                setTextColor(getColor(if (pct >= 90) R.color.error else R.color.muted))
            })
            box.addView(row)
            box.addView(bar().apply {
                progress = pct.toInt()
                progressTintList = getColorStateList(if (pct >= 85) R.color.error else R.color.cyan)
            }, LinearLayout.LayoutParams(-1, dp(8)).apply { topMargin = dp(10) })
            disks.addView(box, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
        }
        val gpu = data.optString("gpuName")
        note.text = buildString {
            if (gpu.isNotEmpty()) append("GPU: $gpu. ")
            if (number(data, "cpu") == null) append("La temperatura de la CPU necesita el driver PawnIO en la PC.")
        }
    }

    companion object {
        const val GB = 1024.0 * 1024.0 * 1024.0
    }
}

/** Gráfico de dos líneas (0–100 %): CPU continua en azul y GPU punteada en violeta, con 3 guías. */
class DualChart(context: Context) : View(context) {
    private var first: List<Float?> = emptyList()
    private var second: List<Float?> = emptyList()
    private val grid = Paint().apply { color = context.getColor(R.color.border); strokeWidth = context.dp(1).toFloat() }
    private val lineA = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(2).toFloat()
        strokeJoin = Paint.Join.ROUND
        color = context.getColor(R.color.cyan)
    }
    private val lineB = Paint(lineA).apply {
        color = context.getColor(R.color.violet)
        pathEffect = DashPathEffect(floatArrayOf(context.dp(5).toFloat(), context.dp(3).toFloat()), 0f)
    }

    fun setData(first: List<Float?>, second: List<Float?>) {
        this.first = first
        this.second = second
        invalidate()
    }

    private fun path(values: List<Float?>): Path {
        val path = Path()
        if (values.size < 2) return path
        val step = width.toFloat() / (values.size - 1)
        var open = false
        for ((i, v) in values.withIndex()) {
            if (v == null) { open = false; continue }
            val x = i * step
            val y = height - height * (v / 100f).coerceIn(0f, 1f)
            if (open) path.lineTo(x, y) else path.moveTo(x, y)
            open = true
        }
        return path
    }

    override fun onDraw(canvas: Canvas) {
        for (k in 1..3) {
            val y = height * k / 4f
            canvas.drawLine(0f, y, width.toFloat(), y, grid)
        }
        canvas.drawPath(path(second), lineB)
        canvas.drawPath(path(first), lineA)
    }
}
