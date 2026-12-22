package com.jarvis.movil

import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * AURA → Enchufes (2026-12-16): los tomacorrientes inteligentes desde el celular. Diseño «A · Consola» (2026-12-21, el
 * mismo de la PC), en una columna: arriba una fila por enchufe (un medidor con lo que consume, nombre, vatios e
 * interruptor; tocarla lo elige); debajo el elegido (el medidor grande, prender o apagar, la última hora, tensión y
 * corriente, y «apagar en»); al final cuánto gastan entre todos. GET /api/plugs cada 3 s mientras está a la vista;
 * cada orden es POST /api/plugs {action, plug, minutes?}, que la PC hace con la herramienta plugs_control.
 *
 * El temporizador de estos enchufes invierte el estado: con uno apagado, «apagar en 30» lo prendería, así que los
 * tiempos solo se pueden tocar si está prendido.
 */
class PlugsActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var summary: TextView
    private lateinit var notice: TextView
    private lateinit var rows: LinearLayout
    private lateinit var gauge: SegmentRing
    private lateinit var place: TextView
    private lateinit var plugName: TextView
    private lateinit var plugDetail: TextView
    private lateinit var power: android.widget.Button
    private lateinit var scale: TextView
    private lateinit var chart: ChartView
    private lateinit var chartNote: TextView
    private lateinit var voltage: TextView
    private lateinit var current: TextView
    private lateinit var total: TextView
    private lateinit var shares: LinearLayout
    private val timerChips = mutableMapOf<Int, TextView>()

    @Volatile
    private var generation = 0
    private var renderedKey = ""
    private var last: JSONObject? = null
    private var selected: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "plugs").apply()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("AURA"))
        root.addView(auraBar(this, "plugs"))
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(20))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "aura"))
        setContentView(root)

        val title = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        title.addView(TextView(this).apply {
            text = "Tus enchufes"
            textSize = 22f
            typeface = headingFont()
            setTextColor(getColor(R.color.text))
        }, LinearLayout.LayoutParams(0, -2, 1f))
        summary = statusPill("…")
        title.addView(summary)
        list.addView(title)
        notice = TextView(this).apply {
            textSize = 13f
            setTextColor(getColor(R.color.muted))
            setPadding(0, dp(6), 0, 0)
            visibility = View.GONE
        }
        list.addView(notice)
        rows = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(rows, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })

        // El enchufe elegido.
        val panel = card()
        list.addView(panel)
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        gauge = SegmentRing(this, 60, 0.25f)
        top.addView(gauge, LinearLayout.LayoutParams(dp(112), dp(112)))
        val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        place = monoLabel("", getColor(R.color.violet), 10f)
        texts.addView(place)
        plugName = TextView(this).apply {
            textSize = 22f
            typeface = headingFont()
            setTextColor(getColor(R.color.text))
        }
        texts.addView(plugName)
        plugDetail = TextView(this).apply {
            textSize = 13f
            setTextColor(getColor(R.color.muted))
        }
        texts.addView(plugDetail)
        top.addView(texts, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(16) })
        panel.addView(top)
        power = android.widget.Button(this).apply {
            setOnClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                val plug = selectedPlug() ?: return@setOnClickListener
                val on = isOn(plug) ?: return@setOnClickListener
                showSwitch(plug.optString("id"), !on)
                send(JSONObject().put("action", if (on) "off" else "on").put("plug", plug.optString("id")))
            }
        }
        panel.addView(power, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })

        val chartTitle = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(16), 0, dp(6))
        }
        chartTitle.addView(TextView(this).apply {
            text = "Última hora"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        }, LinearLayout.LayoutParams(0, -2, 1f))
        scale = TextView(this).apply {
            textSize = 12f
            setTextColor(getColor(R.color.muted))
        }
        chartTitle.addView(scale)
        panel.addView(chartTitle)
        val chartBox = android.widget.FrameLayout(this).apply {
            background = rounded(getColor(R.color.bg), getColor(R.color.border))
            setPadding(dp(2), dp(6), dp(2), dp(2))
        }
        chart = ChartView(this)
        chartBox.addView(chart, android.widget.FrameLayout.LayoutParams(-1, -1))
        chartNote = TextView(this).apply {
            textSize = 13f
            gravity = Gravity.CENTER
            setTextColor(getColor(R.color.muted))
            setPadding(dp(16), 0, dp(16), 0)
        }
        chartBox.addView(chartNote, android.widget.FrameLayout.LayoutParams(-1, -1))
        panel.addView(chartBox, LinearLayout.LayoutParams(-1, dp(130)))
        val axis = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((text, gravity) in listOf("hace 1 h" to Gravity.START, "30 min" to Gravity.CENTER, "ahora" to Gravity.END)) {
            axis.addView(monoLabel(text, getColor(R.color.muted), 10f).apply { this.gravity = gravity },
                LinearLayout.LayoutParams(0, -2, 1f))
        }
        panel.addView(axis, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })

        val measures = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        voltage = measure(measures, "Tensión", true)
        current = measure(measures, "Corriente", false)
        panel.addView(measures, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })

        panel.addView(monoLabel("APAGAR EN", getColor(R.color.muted), 10f).apply { setPadding(0, dp(16), 0, dp(6)) })
        val chips = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (minutes in listOf(15, 30, 60, 120, 0)) {
            val chip = TextView(this).apply {
                text = when (minutes) { 0 -> "✕"; in 1..59 -> "$minutes′"; else -> "${minutes / 60} h" }
                gravity = Gravity.CENTER
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                contentDescription = if (minutes == 0) "Cancelar el apagado" else "Apagar en $text"
                setOnClickListener {
                    val id = selected ?: return@setOnClickListener
                    send(JSONObject().put("action", "timer").put("minutes", minutes).put("plug", id))
                }
            }
            timerChips[minutes] = chip
            chips.addView(chip, LinearLayout.LayoutParams(0, dp(42), 1f).apply { if (minutes != 0) marginEnd = dp(8) })
        }
        panel.addView(chips)

        // Entre todos.
        val all = card()
        list.addView(all)
        all.addView(TextView(this).apply {
            text = "Entre todos"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        })
        total = TextView(this).apply {
            textSize = 26f
            typeface = headingFont()
            setTextColor(getColor(R.color.text))
        }
        all.addView(total)
        shares = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        all.addView(shares)
        all.addView(TextView(this).apply {
            text = "Apagar un enchufe corta la corriente de lo que tenga conectado: no los uses con la PC ni con el router."
            textSize = 12f
            setTextColor(getColor(R.color.muted))
            setPadding(0, dp(12), 0, 0)
        })
    }

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(getColor(R.color.panel), getColor(R.color.border))
        setPadding(dp(16), dp(14), dp(16), dp(14))
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4); bottomMargin = dp(12) }
    }

    private fun measure(parent: LinearLayout, label: String, first: Boolean): TextView {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(getColor(R.color.panel_light))
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        box.addView(TextView(this).apply {
            text = label
            textSize = 12f
            setTextColor(getColor(R.color.muted))
        })
        val value = TextView(this).apply {
            textSize = 17f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        }
        box.addView(value)
        parent.addView(box, LinearLayout.LayoutParams(0, -2, 1f).apply { if (first) marginEnd = dp(8) })
        return value
    }

    // --- Datos -----------------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        val client = jarvisApi() ?: return finish()
        val mine = ++generation
        thread(name = "enchufes") {
            while (mine == generation) {
                try {
                    val answer = client.getJson("/api/plugs", 20000)
                    ui.post { if (mine == generation) render(answer) }
                } catch (e: ApiException) {
                    ui.post { showNotice(e.message ?: "Los enchufes no están disponibles.", true) }
                } catch (e: Exception) {
                    ui.post { showNotice("Sin conexión con la PC; reintentando…", true) }
                }
                Thread.sleep(3000)
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
    }

    private fun send(body: JSONObject) {
        val client = jarvisApi() ?: return
        if (body.optString("action") == "timer") showNotice("Hablando con el enchufe…", false)
        thread {
            try {
                val answer = client.postJson("/api/plugs", body, 60000)
                ui.post {
                    if (body.optString("action") == "timer") showNotice(answer.optString("text"), false)
                    else showNotice("", false)
                    answer.optJSONObject("plugs")?.let { renderedKey = ""; render(it) }
                }
            } catch (e: Exception) {
                ui.post { showNotice(e.message ?: "No pude hablar con Jarvis.", true) }
            }
        }
    }

    private fun showNotice(text: String, error: Boolean) {
        notice.text = text
        notice.setTextColor(getColor(if (error) R.color.error else R.color.accent_light))
        notice.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
    }

    // --- Vista -----------------------------------------------------------------------------

    private fun plugs(): JSONArray = last?.optJSONArray("plugs") ?: JSONArray()

    private fun selectedPlug(): JSONObject? = (0 until plugs().length()).map { plugs().getJSONObject(it) }
        .firstOrNull { it.optString("id") == selected }

    /** null: no contesta o todavía no se leyó. */
    private fun isOn(plug: JSONObject): Boolean? {
        val error = plug.optString("error").takeIf { it.isNotEmpty() && it != "null" }
        val state = plug.optJSONObject("state")
        return if (error != null || state == null) null else state.optBoolean("encendido")
    }

    /** Los vatios de ahora; null si no se sabe. */
    private fun watts(plug: JSONObject): Double? {
        val on = isOn(plug) ?: return null
        if (!on) return 0.0
        return plug.optJSONObject("state")?.optDouble("potencia", Double.NaN)?.takeIf { !it.isNaN() }
    }

    private fun hour(plug: JSONObject): List<Float?> {
        val list = plug.optJSONArray("hour") ?: JSONArray()
        return (0 until list.length()).map { if (list.isNull(it)) null else list.optDouble(it).toFloat() } + watts(plug)?.toFloat()
    }

    private fun scaleFor(values: List<Float?>): Int {
        val maximum = values.filterNotNull().maxOrNull() ?: 0f
        return listOf(10, 20, 50, 100, 200, 500, 1000, 2000, 3500).firstOrNull { maximum <= it } ?: 3500
    }

    private fun format(w: Double): String = (if (w % 1.0 == 0.0) "${w.toInt()} W" else "%.1f W".format(w)).replace('.', ',')

    /** Pinta ya el cambio (la respuesta de la PC lo confirma o lo corrige). */
    private fun showSwitch(id: String, on: Boolean) {
        val copy = JSONObject(last?.toString() ?: return)
        val all = copy.optJSONArray("plugs") ?: return
        for (i in 0 until all.length()) {
            val plug = all.getJSONObject(i)
            if (plug.optString("id") != id) continue
            val state = plug.optJSONObject("state") ?: continue
            state.put("encendido", on)
            if (!on) state.put("potencia", 0).put("corriente", 0).put("minutos_restantes", 0)
        }
        renderedKey = ""
        render(copy)
    }

    private fun render(answer: JSONObject) {
        last = answer
        val all = plugs()
        val list = (0 until all.length()).map { all.getJSONObject(it) }
        if (list.none { it.optString("id") == selected }) {
            selected = (list.firstOrNull { isOn(it) == true } ?: list.firstOrNull())?.optString("id")
        }
        val on = list.count { isOn(it) == true }
        val sum = list.sumOf { watts(it) ?: 0.0 }
        summary.text = when {
            list.isEmpty() -> "SIN ENCHUFES"
            sum >= 1 -> "$on DE ${list.size} · ${sum.toInt()} W"
            else -> "$on DE ${list.size} PRENDIDO${if (list.size != 1) "S" else ""}"
        }
        val key = answer.toString() + selected
        if (key == renderedKey) return
        renderedKey = key
        rows.removeAllViews()
        if (list.isEmpty()) {
            rows.addView(TextView(this).apply {
                text = "Todavía no hay enchufes. Agregalos en la app Smart Life y tocá «Buscar aparatos nuevos» en Jarvis."
                textSize = 14f
                setTextColor(getColor(R.color.muted))
                setPadding(0, 0, 0, dp(8))
            })
        }
        for (plug in list) {
            val id = plug.optString("id")
            val plugOn = isOn(plug)
            val w = watts(plug)
            val small = SegmentRing(this, 24, 0.25f)
            small.set(fill((w ?: 0.0) / scaleFor(hour(plug)), 24))
            val detail = when {
                plugOn == null -> if (plug.optJSONObject("state") == null && plug.isNull("error")) "Leyendo…" else "Sin respuesta"
                !plugOn -> "Apagado"
                w == null -> "Prendido"
                else -> format(w)
            }
            val measureOnly = plug.optBoolean("measureOnly")
            rows.addView(consolaRow(small, plug.optString("name"), if (measureOnly) "Solo medir · $detail" else detail, id == selected,
                SwitchView(this, if (measureOnly) null else plugOn) {
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                showSwitch(id, plugOn != true)
                send(JSONObject().put("action", if (plugOn == true) "off" else "on").put("plug", id))
            }) { selected = id; renderedKey = ""; render(answer) })
        }
        renderPanel()
        renderTotal(list, sum)
    }

    /** ``segments`` colores: los llenos en el color de acento y el resto apagados. */
    private fun fill(fraction: Double, segments: Int): IntArray {
        val lit = (fraction.coerceIn(0.0, 1.0) * segments).let { if (it > 0 && it < 1) 1 else it.toInt() }
        return IntArray(segments) { getColor(if (it < lit) R.color.cyan else R.color.border) }
    }

    private fun renderPanel() {
        val plug = selectedPlug()
        val on = plug?.let { isOn(it) }
        val state = plug?.optJSONObject("state")
        val error = plug?.optString("error")?.takeIf { it.isNotEmpty() && it != "null" }
        val w = plug?.let { watts(it) }
        val values = plug?.let { hour(it) } ?: emptyList()
        val top = scaleFor(values)
        gauge.set(fill((w ?: 0.0) / top, 60), if (w == null) "—" else format(w).removeSuffix(" W"), if (w == null) "" else "vatios")
        place.text = plug?.optString("place")?.ifEmpty { "Sin lugar" }?.uppercase() ?: ""
        plugName.text = plug?.optString("name") ?: "Sin enchufes todavía"
        val minutes = state?.optInt("minutos_restantes") ?: 0
        val measure = plug?.optBoolean("measureOnly") == true  // solo para medir (la tele): Jarvis no lo apaga
        plugDetail.text = when {
            plug == null -> "Sumá uno en Smart Life y tocá «Buscar aparatos nuevos» en la PC."
            measure && error == null -> "Solo para medir: Jarvis no lo apaga." +
                if (state?.optString("al_volver_la_luz") == "off") " ⚠ Si se corta la luz, queda apagado." else ""
            error != null -> error
            on == null -> "Leyendo el enchufe…"
            on && minutes > 0 -> "Se apaga en $minutes min"
            on -> "Prendido"
            minutes > 0 -> "Se prende en $minutes min"
            else -> "Apagado"
        }
        power.text = if (on == true) (if (measure) "Solo para medir" else "Apagar") else "Prender"
        power.neon(primary = on != true, color = R.color.cyan)
        power.isEnabled = on != null && !(measure && on == true)
        power.alpha = if (power.isEnabled) 1f else 0.5f
        val withData = values.count { it != null }
        scale.text = if (withData > 1) "hasta $top W" else ""
        chart.setData(if (withData > 1) values else emptyList(), top.toFloat())
        chartNote.text = when {
            plug == null -> ""
            on == true && state?.optDouble("potencia", Double.NaN)?.isNaN() == true -> "Este enchufe no mide el consumo."
            withData <= 1 -> "Jarvis anota el consumo una vez por minuto: el gráfico se va llenando."
            else -> ""
        }
        chartNote.visibility = if (chartNote.text.isEmpty()) View.GONE else View.VISIBLE
        voltage.text = state?.optDouble("tension", Double.NaN)?.takeIf { !it.isNaN() && on != null }?.let { "${it.toInt()} V" } ?: "—"
        current.text = state?.optDouble("corriente", Double.NaN)?.takeIf { !it.isNaN() && on != null }
            ?.let { "%.2f A".format(it).replace('.', ',') } ?: "—"
        val remaining = if (on == true) minutes else 0
        for ((m, chip) in timerChips) {
            // Apagado no hay qué programar: el temporizador lo prendería.
            val usable = if (m == 0) on != null && minutes > 0 else on == true && !measure
            val active = m > 0 && remaining > 0 && m == listOf(15, 30, 60, 120).firstOrNull { it >= remaining }
            chip.isEnabled = usable
            chip.alpha = if (usable) 1f else 0.35f
            chip.setTextColor(getColor(if (active) R.color.bg else if (m == 0) R.color.error else R.color.accent_light))
            chip.background = touchable(getColor(if (active) R.color.cyan else R.color.panel_light),
                if (active) null else getColor(R.color.border), 21)
        }
    }

    private fun renderTotal(list: List<JSONObject>, sum: Double) {
        total.text = format(sum)
        shares.removeAllViews()
        for (plug in list) {
            val w = watts(plug)
            val line = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, dp(8), 0, dp(3))
            }
            line.addView(TextView(this).apply {
                text = plug.optString("name")
                textSize = 13f
                setTextColor(getColor(R.color.muted))
            }, LinearLayout.LayoutParams(0, -2, 1f))
            line.addView(TextView(this).apply {
                text = w?.let { format(it) } ?: "—"
                textSize = 13f
                setTextColor(getColor(R.color.muted))
            })
            shares.addView(line)
            val part = if (sum > 0) ((w ?: 0.0) / sum).toFloat() else 0f
            val bar = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                background = rounded(getColor(R.color.border))
            }
            if (part > 0f) bar.addView(View(this).apply { background = rounded(getColor(R.color.cyan)) },
                LinearLayout.LayoutParams(0, -1, part))
            if (part < 1f) bar.addView(View(this), LinearLayout.LayoutParams(0, -1, 1f - part))
            shares.addView(bar, LinearLayout.LayoutParams(-1, dp(6)))
        }
    }
}
