package com.jarvis.movil

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import kotlin.concurrent.thread

/**
 * AURA → Energía (2026-12-22): cuánto consume la casa, aparato por aparato. Diseño «A · Consola», el mismo de la PC, en una
 * columna: arriba el aro de toda la casa repartido por aparato con los vatios de ahora, hoy, el mes y «en plata» (cuando se
 * cargue la boleta); después las barras apiladas de hoy hora por hora, de 7 o de 30 días; al final una fila por aparato
 * (su aro, si es medido o estimado, los vatios de ahora y los kWh de hoy; tocarla la elige y muestra su mes).
 * GET /api/energy cada 30 s mientras está a la vista (la PC anota una lectura por minuto). Solo lectura.
 */
class EnergyActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var summary: TextView
    private lateinit var notice: TextView
    private lateinit var ring: SegmentRing
    private lateinit var today: TextView
    private lateinit var month: TextView
    private lateinit var moneyTitle: TextView
    private lateinit var moneyValue: TextView
    private lateinit var chartTitle: TextView
    private lateinit var bars: StackedBars
    private lateinit var chartNote: TextView
    private lateinit var legend: LinearLayout
    private lateinit var chosenText: TextView
    private lateinit var chosenValue: TextView
    private lateinit var rows: LinearLayout
    private lateinit var analysis: LinearLayout
    private val axis = mutableListOf<TextView>()
    private val rangeChips = mutableMapOf<String, TextView>()

    @Volatile
    private var generation = 0
    private var last: JSONObject? = null
    private var selected: String? = null
    private var range = "hoy"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "energy").apply()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("AURA"))
        root.addView(auraBar(this, "energy"))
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
            text = "Consumo de la casa"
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

        // Toda la casa.
        val panel = card()
        list.addView(panel, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12); bottomMargin = dp(12) })
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        ring = SegmentRing(this, 60, 0.12f)
        top.addView(ring, LinearLayout.LayoutParams(dp(118), dp(118)))
        val boxes = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val pair = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        today = box(pair, "Hoy", true)
        month = box(pair, "Este mes", false)
        boxes.addView(pair)
        val money = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(getColor(R.color.panel_light))
            setPadding(dp(12), dp(9), dp(12), dp(9))
        }
        moneyTitle = TextView(this).apply {
            text = "En plata"
            textSize = 12f
            setTextColor(getColor(R.color.muted))
        }
        money.addView(moneyTitle, LinearLayout.LayoutParams(0, -2, 1f))
        moneyValue = TextView(this).apply {
            text = "Falta la boleta"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.violet))
        }
        money.addView(moneyValue)
        boxes.addView(money, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        top.addView(boxes, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(14) })
        panel.addView(top)

        // Las barras.
        val chartHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(18), 0, dp(8))
        }
        chartTitle = TextView(this).apply {
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        }
        chartHead.addView(chartTitle, LinearLayout.LayoutParams(0, -2, 1f))
        for ((key, label) in listOf("hoy" to "Hoy", "7d" to "7 d", "30d" to "30 d")) {
            val chip = TextView(this).apply {
                text = label
                gravity = Gravity.CENTER
                textSize = 12f
                typeface = Typeface.MONOSPACE
                contentDescription = "Ver $label"
                setOnClickListener { range = key; render() }
            }
            rangeChips[key] = chip
            chartHead.addView(chip, LinearLayout.LayoutParams(dp(52), dp(36)).apply { marginStart = dp(6) })
        }
        panel.addView(chartHead)
        val chartBox = android.widget.FrameLayout(this).apply {
            background = rounded(getColor(R.color.bg), getColor(R.color.border))
            setPadding(dp(6), dp(8), dp(6), dp(6))
        }
        bars = StackedBars(this)
        chartBox.addView(bars, android.widget.FrameLayout.LayoutParams(-1, -1))
        chartNote = TextView(this).apply {
            textSize = 13f
            gravity = Gravity.CENTER
            setTextColor(getColor(R.color.muted))
            setPadding(dp(16), 0, dp(16), 0)
        }
        chartBox.addView(chartNote, android.widget.FrameLayout.LayoutParams(-1, -1))
        panel.addView(chartBox, LinearLayout.LayoutParams(-1, dp(150)))
        val marks = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (gravity in listOf(Gravity.START, Gravity.CENTER, Gravity.END)) {
            val mark = monoLabel("", getColor(R.color.muted), 10f).apply { this.gravity = gravity }
            axis.add(mark)
            marks.addView(mark, LinearLayout.LayoutParams(0, -2, 1f))
        }
        panel.addView(marks, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        legend = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        panel.addView(legend, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        val chosen = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(12), 0, 0)
        }
        chosenText = TextView(this).apply {
            textSize = 13f
            setTextColor(getColor(R.color.muted))
        }
        chosen.addView(chosenText, LinearLayout.LayoutParams(0, -2, 1f))
        chosenValue = TextView(this).apply {
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        }
        chosen.addView(chosenValue)
        panel.addView(View(this).apply { setBackgroundColor(getColor(R.color.border)) },
            LinearLayout.LayoutParams(-1, dp(1)).apply { topMargin = dp(12) })
        panel.addView(chosen)

        // El análisis (lo arma la PC): la semana, sin la PC, el ritmo del mes y lo gastado con la PC apagada.
        analysis = card()
        list.addView(analysis, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })

        // Los aparatos.
        rows = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(rows)
        list.addView(TextView(this).apply {
            text = "Medido: enchufes, CPU y GPU. Estimado: focos (por el brillo), tele, monitores y el resto de la PC. " +
                "Las potencias estimadas se cambian en la PC (AURA → Energía → ⚙)."
            textSize = 12f
            setTextColor(getColor(R.color.muted))
            setPadding(0, dp(4), 0, 0)
        })
    }

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(getColor(R.color.panel), getColor(R.color.border))
        setPadding(dp(16), dp(14), dp(16), dp(14))
    }

    private fun box(parent: LinearLayout, label: String, first: Boolean): TextView {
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
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            maxLines = 1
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
        thread(name = "energia") {
            while (mine == generation) {
                try {
                    val answer = client.getJson("/api/energy", 20000)
                    ui.post {
                        if (mine == generation) {
                            last = answer
                            showNotice("", false)
                            render()
                        }
                    }
                } catch (e: ApiException) {
                    ui.post { showNotice(e.message ?: "El consumo no está disponible.", true) }
                } catch (e: Exception) {
                    ui.post { showNotice("Sin conexión con la PC; reintentando…", true) }
                }
                Thread.sleep(30000)
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
    }

    private fun showNotice(text: String, error: Boolean) {
        notice.text = text
        notice.setTextColor(getColor(if (error) R.color.error else R.color.accent_light))
        notice.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
    }

    // --- Vista -----------------------------------------------------------------------------

    private fun palette(count: Int): List<Int> {
        val all = listOf(getColor(R.color.cyan), getColor(R.color.violet)) +
            listOf("#FFB547", "#FF7A90", "#6E8BFF", "#7FD46B", "#F0E060", "#FF9F5A", "#E070C8", "#9AA8C7").map { Color.parseColor(it) }
        return List(count) { all[it % all.size] }
    }

    private fun kwh(value: Double): String =
        (if (value < 10) "%.2f kWh" else if (value < 100) "%.1f kWh" else "%.0f kWh").format(value).replace('.', ',')

    private fun money(value: Double): String = "$ " + "%,d".format(Math.round(value)).replace(',', '.')

    private fun watts(value: Double?): String = when {
        value == null -> "—"
        value >= 10 -> "${value.toInt()} W"
        else -> "%.1f W".format(value).replace(".0 W", " W").replace('.', ',')
    }

    private fun series(device: JSONObject): List<Float> {
        val array = device.optJSONArray(when (range) { "7d" -> "days7"; "30d" -> "days30"; else -> "hours" }) ?: JSONArray()
        return (0 until array.length()).map { array.optDouble(it, 0.0).toFloat() }
    }

    private fun nowOf(device: JSONObject): Double? = if (device.isNull("now")) null else device.optDouble("now")

    private fun render() {
        val answer = last ?: return
        val array = answer.optJSONArray("devices") ?: JSONArray()
        val list = (0 until array.length()).map { array.getJSONObject(it) }
        val colors = palette(list.size)
        if (list.none { it.optString("id") == selected }) selected = list.firstOrNull()?.optString("id")
        val total = answer.optDouble("now", 0.0)
        val using = list.count { (nowOf(it) ?: 0.0) > 1 }
        summary.text = if (list.isEmpty()) "SIN LECTURAS" else "$using DE ${list.size} · ${total.toInt()} W"

        // El aro: 60 tramos repartidos según lo que consume cada uno ahora.
        val segments = IntArray(60) { getColor(R.color.border) }
        if (total > 0) {
            var start = 0.0
            list.forEachIndexed { i, device ->
                val share = (nowOf(device) ?: 0.0) / total * 60
                for (s in start.toInt() until minOf(60, (start + share).toInt())) segments[s] = colors[i]
                start += share
            }
        }
        ring.set(segments, if (list.isEmpty()) "—" else total.toInt().toString(), "vatios ahora")
        today.text = kwh(answer.optDouble("today", 0.0))
        month.text = kwh(answer.optDouble("month", 0.0))
        val price = answer.optDouble("pricePerKwh", 0.0)
        if (price > 0) {  // con la boleta: lo que suma lo de este mes, a lo que cuesta cada kWh de más
            moneyTitle.text = "Este mes · ${price.toInt()} $/kWh"
            moneyValue.text = money(answer.optDouble("month", 0.0) * price)
            moneyValue.setTextColor(getColor(R.color.text))
        } else {
            moneyTitle.text = "En plata"
            moneyValue.text = "Falta la boleta"
            moneyValue.setTextColor(getColor(R.color.violet))
        }

        chartTitle.text = when (range) { "7d" -> "Últimos 7 días"; "30d" -> "Últimos 30 días"; else -> "Hoy, hora por hora" }
        for ((key, chip) in rangeChips) {
            val active = key == range
            chip.background = rounded(getColor(if (active) R.color.cyan else R.color.panel_light))
            chip.setTextColor(getColor(if (active) R.color.bg else R.color.text))
        }
        val count = when (range) { "7d" -> 7; "30d" -> 30; else -> 24 }
        val stacks = List(count) { i -> list.mapIndexed { d, device -> (series(device).getOrElse(i) { 0f }) to colors[d] } }
        val withData = stacks.any { stack -> stack.any { it.first > 0f } }
        bars.set(if (withData) stacks else emptyList())
        chartNote.text = if (withData) "" else "Jarvis anota el consumo una vez por minuto: el gráfico se va llenando."
        val days = answer.optJSONArray("days")?.let { a -> (0 until a.length()).map { a.optString(it) } } ?: emptyList()
        val marks = when (range) {
            "hoy" -> listOf("00 h", "12 h", "23 h")
            else -> {
                val span = if (range == "7d") days.takeLast(7) else days
                val names = listOf("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
                fun label(day: String): String = runCatching {
                    val date = LocalDate.parse(day)
                    if (range == "7d") names[date.dayOfWeek.value - 1] else "%02d/%02d".format(date.dayOfMonth, date.monthValue)
                }.getOrDefault("")
                listOf(span.firstOrNull()?.let(::label) ?: "", span.getOrNull(span.size / 2)?.let(::label) ?: "", "hoy")
            }
        }
        axis.forEachIndexed { i, mark -> mark.text = marks[i] }
        renderLegend(list, colors)
        val chosen = list.firstOrNull { it.optString("id") == selected }
        chosenText.text = chosen?.let { "${it.optString("name")} · este mes" } ?: ""
        chosenValue.text = chosen?.let {
            kwh(it.optDouble("month", 0.0)) + if (price > 0) " · " + money(it.optDouble("month", 0.0) * price) else ""
        } ?: ""

        renderAnalysis(answer.optJSONArray("analysis") ?: JSONArray())
        rows.removeAllViews()
        val top = maxOf(1.0, list.maxOfOrNull { nowOf(it) ?: 0.0 } ?: 1.0)
        list.forEachIndexed { i, device ->
            val id = device.optString("id")
            val small = SegmentRing(this, 24, 0.25f)
            val lit = ((nowOf(device) ?: 0.0) / top * 24).toInt().let { if ((nowOf(device) ?: 0.0) > 0 && it == 0) 1 else it }
            small.set(IntArray(24) { if (it < lit) colors[i] else getColor(R.color.border) })
            val kind = device.optString("kind")
            val values = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.END
            }
            values.addView(TextView(this).apply {
                text = watts(nowOf(device))
                textSize = 15f
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.END
                setTextColor(getColor(R.color.text))
            })
            values.addView(TextView(this).apply {
                text = "${kwh(device.optDouble("today", 0.0))} hoy"
                textSize = 12f
                gravity = Gravity.END
                setTextColor(getColor(R.color.muted))
            })
            rows.addView(consolaRow(small, device.optString("name"), if (kind == "medido + estimado") "medido + est." else kind,
                id == selected, values) { selected = id; render() })
        }
    }

    private fun renderAnalysis(lines: JSONArray) {
        analysis.removeAllViews()
        analysis.visibility = if (lines.length() == 0) View.GONE else View.VISIBLE
        analysis.addView(TextView(this).apply {
            text = "Análisis"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
        })
        for (i in 0 until lines.length()) {
            val line = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(8), 0, 0)
            }
            line.addView(TextView(this).apply {
                text = lines.getJSONObject(i).optString("title")
                textSize = 13f
                setTextColor(getColor(R.color.muted))
            }, LinearLayout.LayoutParams(0, -2, 1f))
            line.addView(TextView(this).apply {
                text = lines.getJSONObject(i).optString("text")
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
            })
            analysis.addView(line)
        }
    }

    private fun renderLegend(list: List<JSONObject>, colors: List<Int>) {
        legend.removeAllViews()
        list.chunked(3).forEachIndexed { r, chunk ->
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            chunk.forEachIndexed { c, device ->
                val item = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                item.addView(View(this).apply { setBackgroundColor(colors[r * 3 + c]) }, LinearLayout.LayoutParams(dp(10), dp(10)))
                item.addView(TextView(this).apply {
                    text = device.optString("name")
                    textSize = 12f
                    maxLines = 1
                    ellipsize = android.text.TextUtils.TruncateAt.END
                    setTextColor(getColor(R.color.muted))
                    setPadding(dp(6), 0, dp(6), 0)
                })
                line.addView(item, LinearLayout.LayoutParams(0, -2, 1f))
            }
            repeat(3 - chunk.size) { line.addView(View(this), LinearLayout.LayoutParams(0, 0, 1f)) }
            legend.addView(line, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        }
    }
}

/** Barras apiladas: una por hora o por día, con un trozo (valor, color) por aparato. */
class StackedBars(context: Context) : View(context) {
    private var stacks: List<List<Pair<Float, Int>>> = emptyList()
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)

    fun set(stacks: List<List<Pair<Float, Int>>>) {
        this.stacks = stacks
        contentDescription = "Consumo por " + if (stacks.size == 24) "hora" else "día"
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val top = stacks.maxOfOrNull { stack -> stack.sumOf { it.first.toDouble() } }?.toFloat() ?: 0f
        if (top <= 0f || stacks.isEmpty()) return
        val step = width.toFloat() / stacks.size
        val gap = maxOf(1f, step * 0.18f)
        stacks.forEachIndexed { i, stack ->
            var bottom = height.toFloat()
            for ((value, color) in stack) {
                val h = value / top * height
                if (h > 0.5f) {
                    paint.color = color
                    canvas.drawRect(i * step, bottom - h, i * step + step - gap, bottom, paint)
                }
                bottom -= h
            }
        }
    }
}
