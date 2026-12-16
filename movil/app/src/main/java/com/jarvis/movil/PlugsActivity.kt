package com.jarvis.movil

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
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
 * AURA → Enchufes (2026-12-16): los tomacorrientes inteligentes desde el celular, con el mismo estilo que Luces.
 * Una tarjeta por enchufe: lugar, nombre, interruptor, el ícono que se ilumina si está prendido, lo que consume
 * ahora (W grande; V y A abajo) y «apagar en» 15′ · 30′ · 1 h · 2 h · ✕. GET /api/plugs cada 3 s mientras está a la
 * vista; cada orden es POST /api/plugs {action, plug, minutes?}, que la PC hace con la herramienta plugs_control.
 */
class PlugsActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var summary: TextView
    private lateinit var notice: TextView
    private lateinit var cards: LinearLayout

    @Volatile
    private var generation = 0
    private var renderedKey = ""
    private var last: JSONObject? = null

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
        cards = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(cards, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        list.addView(TextView(this).apply {
            text = "Apagar un enchufe corta la corriente de lo que tenga conectado: no los uses con la PC ni con el router."
            textSize = 12f
            setTextColor(getColor(R.color.muted))
            setPadding(dp(2), dp(4), 0, 0)
        })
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

    /** Pinta ya el cambio del interruptor (la respuesta de la PC lo confirma o lo corrige). */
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
        render(copy)
    }

    private fun render(answer: JSONObject) {
        last = answer
        val all = answer.optJSONArray("plugs") ?: JSONArray()
        val states = (0 until all.length()).mapNotNull { all.getJSONObject(it).optJSONObject("state") }
        val on = states.count { it.optBoolean("encendido") }
        val watts = states.filter { it.optBoolean("encendido") }.sumOf { it.optDouble("potencia", 0.0).takeIf { w -> !w.isNaN() } ?: 0.0 }
        summary.text = when {
            all.length() == 0 -> "SIN ENCHUFES"
            watts >= 1 -> "$on DE ${all.length()} · ${watts.toInt()} W"
            else -> "$on DE ${all.length()} PRENDIDO${if (all.length() != 1) "S" else ""}"
        }
        val key = answer.toString()
        if (key == renderedKey) return
        renderedKey = key
        cards.removeAllViews()
        if (all.length() == 0) {
            cards.addView(card(false).apply {
                addView(TextView(this@PlugsActivity).apply {
                    text = "Todavía no hay enchufes. Agregalos en la app Smart Life y tocá «Buscar aparatos nuevos» " +
                        "en Jarvis (AURA → Enchufes, en la PC)."
                    textSize = 14f
                    setTextColor(getColor(R.color.muted))
                })
            })
        }
        for (i in 0 until all.length()) cards.addView(plugCard(all.getJSONObject(i)))
    }

    private fun card(on: Boolean): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(getColor(R.color.panel), getColor(if (on) R.color.cyan_dark else R.color.border))
        setPadding(dp(16), dp(14), dp(16), dp(14))
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) }
    }

    private fun plugCard(plug: JSONObject): View {
        val id = plug.optString("id")
        val state = plug.optJSONObject("state")
        val error = plug.optString("error").takeIf { it.isNotEmpty() && it != "null" }
        val on: Boolean? = if (error != null || state == null) null else state.optBoolean("encendido")
        return card(on == true).apply {
            val top = LinearLayout(this@PlugsActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            top.addView(monoLabel(plug.optString("place").ifEmpty { "Sin lugar" }.uppercase(), getColor(R.color.violet), 10f),
                LinearLayout.LayoutParams(0, -2, 1f))
            top.addView(Toggle(this@PlugsActivity, on) {
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                showSwitch(id, on != true)
                send(JSONObject().put("action", if (on == true) "off" else "on").put("plug", id))
            })
            addView(top)
            val middle = LinearLayout(this@PlugsActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val texts = LinearLayout(this@PlugsActivity).apply { orientation = LinearLayout.VERTICAL }
            texts.addView(TextView(this@PlugsActivity).apply {
                text = plug.optString("name")
                textSize = 22f
                typeface = headingFont()
                setTextColor(getColor(R.color.text))
            })
            val (big, small) = consumption(state, error)
            texts.addView(TextView(this@PlugsActivity).apply {
                text = big
                textSize = 26f
                typeface = headingFont()
                setTextColor(getColor(if (on == true) R.color.cyan else R.color.muted))
                setPadding(0, dp(4), 0, 0)
            })
            if (small.isNotEmpty()) texts.addView(TextView(this@PlugsActivity).apply {
                text = small
                textSize = 13f
                setTextColor(getColor(R.color.muted))
            })
            middle.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            middle.addView(Socket(this@PlugsActivity, on == true), LinearLayout.LayoutParams(dp(56), dp(56)))
            addView(middle, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })

            addView(monoLabel("APAGAR EN", getColor(R.color.muted), 10f).apply { setPadding(0, dp(14), 0, dp(6)) })
            val chips = LinearLayout(this@PlugsActivity).apply { orientation = LinearLayout.HORIZONTAL }
            val remaining = state?.optInt("minutos_restantes") ?: 0
            for (minutes in listOf(15, 30, 60, 120, 0)) {
                val active = minutes > 0 && remaining > 0 && minutes == listOf(15, 30, 60, 120).firstOrNull { it >= remaining }
                chips.addView(TextView(this@PlugsActivity).apply {
                    text = when (minutes) { 0 -> "✕"; in 1..59 -> "$minutes′"; else -> "${minutes / 60} h" }
                    gravity = Gravity.CENTER
                    textSize = 14f
                    typeface = Typeface.DEFAULT_BOLD
                    contentDescription = if (minutes == 0) "Cancelar el apagado" else "Apagar en $text"
                    setTextColor(getColor(if (active) R.color.bg else if (minutes == 0) R.color.error else R.color.accent_light))
                    background = touchable(getColor(if (active) R.color.cyan else R.color.panel_light),
                        if (active) null else getColor(R.color.border), 22)
                    isEnabled = on != null
                    alpha = if (on != null) 1f else 0.4f
                    setOnClickListener { send(JSONObject().put("action", "timer").put("minutes", minutes).put("plug", id)) }
                }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (minutes != 0) marginEnd = dp(8) })
            }
            addView(chips)
        }
    }

    /** («45,2 W», «221 V · 0,21 A · se apaga en 30 min»). */
    private fun consumption(state: JSONObject?, error: String?): Pair<String, String> {
        if (error != null) return "Sin respuesta" to "¿Está enchufado a la pared?"
        if (state == null) return "…" to "Leyendo el enchufe"
        val on = state.optBoolean("encendido")
        val watts = state.optDouble("potencia", Double.NaN)
        val big = when {
            !on -> "Apagado"
            !watts.isNaN() -> (if (watts % 1.0 == 0.0) "${watts.toInt()} W" else "%.1f W".format(watts)).replace('.', ',')
            else -> "Prendido"
        }
        val parts = mutableListOf<String>()
        state.optDouble("tension", Double.NaN).takeIf { !it.isNaN() }?.let { parts.add("${it.toInt()} V") }
        state.optDouble("corriente", Double.NaN).takeIf { !it.isNaN() }?.let { parts.add("%.2f A".format(it).replace('.', ',')) }
        val minutes = state.optInt("minutos_restantes")
        if (minutes > 0) parts.add("se apaga en $minutes min")
        return big to parts.joinToString(" · ")
    }

    /** Interruptor redondeado; ``on == null`` = sin respuesta (gris, sin acción). */
    private class Toggle(context: PlugsActivity, private val on: Boolean?, onClick: (View) -> Unit) : View(context) {
        private val track = Paint(Paint.ANTI_ALIAS_FLAG)
        private val knob = Paint(Paint.ANTI_ALIAS_FLAG)

        init {
            layoutParams = LinearLayout.LayoutParams(context.dp(48), context.dp(28))
            contentDescription = if (on == true) "Apagar" else "Prender"
            if (on != null) setOnClickListener(onClick)
            track.color = context.getColor(if (on == true) R.color.cyan else R.color.border_strong)
            knob.color = context.getColor(if (on == null) R.color.muted else R.color.text)
        }

        override fun onDraw(canvas: Canvas) {
            val h = height.toFloat()
            canvas.drawRoundRect(RectF(0f, 0f, width.toFloat(), h), h / 2, h / 2, track)
            val r = h / 2 - h * 0.14f
            val x = if (on == true) width - h / 2 else h / 2
            canvas.drawCircle(x, h / 2, r, knob)
        }
    }

    /** Un tomacorriente redondo (dos agujeros) con halo si está prendido. */
    private class Socket(context: PlugsActivity, private val on: Boolean) : View(context) {
        private val glow = Paint(Paint.ANTI_ALIAS_FLAG)
        private val color = context.getColor(R.color.cyan)
        private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = context.dp(2).toFloat()
            this.color = context.getColor(if (on) R.color.text else R.color.border_strong)
        }
        private val hole = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            this.color = context.getColor(if (on) R.color.text else R.color.border_strong)
        }

        override fun onDraw(canvas: Canvas) {
            val cx = width / 2f
            val cy = height / 2f
            val r = minOf(width, height) / 2f
            if (on) {
                glow.shader = RadialGradient(cx, cy, r, intArrayOf(Color.argb(170, Color.red(color), Color.green(color),
                    Color.blue(color)), Color.argb(60, Color.red(color), Color.green(color), Color.blue(color)),
                    Color.TRANSPARENT), floatArrayOf(0f, 0.5f, 1f), Shader.TileMode.CLAMP)
                canvas.drawCircle(cx, cy, r, glow)
            }
            canvas.drawCircle(cx, cy, r * 0.6f, line)
            canvas.drawCircle(cx - r * 0.22f, cy, r * 0.1f, hole)
            canvas.drawCircle(cx + r * 0.22f, cy, r * 0.1f, hole)
        }
    }
}
