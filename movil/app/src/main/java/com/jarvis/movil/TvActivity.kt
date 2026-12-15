package com.jarvis.movil

import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Pestaña «Tele»: control remoto del televisor (Google TV) a través de Jarvis. Cada botón
 * es POST /api/tv {action}; la PC lo ejecuta con las herramientas tv_control / tv_open_app.
 * El estado (encendida, app, volumen) se pide cada 3 s mientras la pestaña está a la vista.
 *
 * Vista del diseño «Jarvis móvil futurista»: encendido en el encabezado, estado en una línea,
 * cruz circular, Atrás/Inicio/Pausa, volumen y silencio, más (retroceder, panel, adelantar),
 * entradas HDMI y aplicaciones.
 */
class TvActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var state: TextView
    private lateinit var detail: TextView
    private lateinit var power: TextView
    private lateinit var apps: LinearLayout

    @Volatile
    private var generation = 0
    private var appsKey = ""

    /** Último estado conocido: el botón de encendido apaga si está prendida y prende si no. */
    private var isOn: Boolean? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        power = TextView(this).apply {
            contentDescription = "Encender o apagar la tele"
            isClickable = true
            setOnClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                send(if (isOn == true) "power_off" else "power_on")
            }
        }
        paintPower()
        root.addView(header("AURA · Tele", power))
        root.addView(auraBar(this, "tv"))
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "tv").apply()
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(16))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "aura"))
        setContentView(root)

        // Estado: «● TELE ENCENDIDA» y debajo el nombre, la app y el volumen.
        state = monoLabel("● CONECTANDO…", getColor(R.color.muted), 12f).apply { gravity = Gravity.CENTER }
        list.addView(state, LinearLayout.LayoutParams(-1, -2))
        detail = TextView(this).apply {
            setTextColor(getColor(R.color.muted))
            textSize = 13f
            gravity = Gravity.CENTER
            setPadding(0, dp(4), 0, 0)
        }
        list.addView(detail, LinearLayout.LayoutParams(-1, -2))

        list.addView(dpad(), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(18); bottomMargin = dp(20) })

        row(list, tile(R.drawable.ic_back, "Atrás", "back"), tile(R.drawable.ic_home, "Inicio", "home"),
            tile(R.drawable.ic_play, "Pausa", "play_pause"))

        // Volumen en una píldora [−  VOL  +] y Silencio al lado.
        val volumeRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val volume = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(getColor(R.color.panel), getColor(R.color.border_strong))
        }
        volume.addView(key("−", "volume_down", size = 22f, plain = true).apply { contentDescription = "Bajar volumen" },
            LinearLayout.LayoutParams(0, dp(54), 1f))
        volume.addView(monoLabel("VOL", getColor(R.color.muted), 11f))
        volume.addView(key("+", "volume_up", size = 22f, plain = true).apply { contentDescription = "Subir volumen" },
            LinearLayout.LayoutParams(0, dp(54), 1f))
        volumeRow.addView(volume, LinearLayout.LayoutParams(0, dp(54), 1f).apply { marginEnd = dp(10) })
        // Silencio: ícono y texto juntos en el centro del botón.
        volumeRow.addView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            contentDescription = "Silencio"
            isClickable = true
            background = RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)),
                rounded(getColor(R.color.panel), getColor(R.color.border_strong)), null)
            setOnClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                send("mute")
            }
            addView(icon(R.drawable.ic_volume_off, getColor(R.color.violet), 20))
            addView(TextView(this@TvActivity).apply {
                text = "Silencio"
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
                setPadding(dp(8), 0, 0, 0)
            })
        }, LinearLayout.LayoutParams(0, dp(54), 1f))
        list.addView(volumeRow, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4); bottomMargin = dp(10) })

        row(list, tile(R.drawable.ic_rewind, "Retroceder", "rewind"), tile(R.drawable.ic_tab_settings, "Panel", "settings"),
            tile(R.drawable.ic_forward, "Adelantar", "forward"))

        list.addView(section("ENTRADAS"))
        val inputs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (n in 1..4) inputs.addView(key("HDMI $n", "hdmi$n", fg = R.color.accent_light, size = 13f).apply {
            typeface = Typeface.DEFAULT_BOLD
        }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { if (n < 4) marginEnd = dp(8) })
        list.addView(inputs)

        list.addView(section("APLICACIONES"))
        apps = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(apps)
    }

    // --- Vista ---------------------------------------------------------------------------

    private fun section(title: String): TextView =
        monoLabel(title, getColor(R.color.muted)).apply { setPadding(dp(2), dp(20), 0, dp(10)) }

    /** Botón de encendido redondo del encabezado: rojo con brillo si la tele está prendida. */
    private fun paintPower() {
        val on = isOn == true
        power.layoutParams = LinearLayout.LayoutParams(dp(46), dp(46))
        power.background = RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)), GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(getColor(if (on) R.color.error_dark else R.color.panel_light))
            setStroke(dp(1), getColor(if (on) R.color.error else R.color.border_strong))
        }, null)
        power.elevation = if (on) dp(6).toFloat() else 0f
        power.centerIcon(R.drawable.ic_power, getColor(if (on) R.color.error else R.color.muted))
    }

    /** Un botón del control: fondo redondeado con onda al tocar; ``oval`` para el OK, ``plain`` sin fondo. */
    private fun key(label: String, action: String, bg: Int = R.color.panel, fg: Int = R.color.text,
                    size: Float = 15f, oval: Boolean = false, plain: Boolean = false): TextView = TextView(this).apply {
        text = label
        gravity = Gravity.CENTER
        textSize = size
        setTextColor(getColor(fg))
        if (oval) typeface = Typeface.DEFAULT_BOLD
        val fill = if (plain) null else GradientDrawable().apply {
            setColor(getColor(bg))
            if (oval) setShape(GradientDrawable.OVAL) else cornerRadius = dp(12).toFloat()
            setStroke(dp(1), getColor(if (oval) R.color.cyan else R.color.border))
        }
        background = RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)), fill, null)
        isClickable = true
        isFocusable = true
        setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            send(action)
        }
    }

    /** Botón del diseño con el ícono arriba y el nombre debajo (Atrás, Inicio, Pausa…). */
    private fun tile(icon: Int, label: String, action: String): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER
        minimumHeight = dp(64)
        background = RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)),
            rounded(getColor(R.color.panel), getColor(R.color.border)), null)
        isClickable = true
        contentDescription = label
        setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            send(action)
        }
        addView(icon(icon, getColor(R.color.cyan), 20))
        addView(TextView(this@TvActivity).apply {
            text = label
            gravity = Gravity.CENTER  // el LinearLayout lo estira a todo el ancho: el texto se centra aquí
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(getColor(R.color.text))
            setPadding(0, dp(4), 0, 0)
        })
    }

    /** Fila de tres botones del mismo ancho. */
    private fun row(parent: LinearLayout, vararg views: View) {
        val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((i, v) in views.withIndex()) line.addView(v, LinearLayout.LayoutParams(0, -2, 1f).apply {
            if (i < views.size - 1) marginEnd = dp(10)
        })
        parent.addView(line, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
    }

    /** Cruz circular: aro exterior, aro interior con brillo, las cuatro flechas y el OK en el centro. */
    private fun dpad(): View {
        val ring = dp(260)
        val pad = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(getColor(R.color.panel))
                setStroke(dp(1), getColor(R.color.border_strong))
            }
            elevation = dp(8).toFloat()
        }
        pad.addView(View(this).apply {  // aro interior
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(getColor(R.color.panel_light))
                setStroke(dp(1), getColor(R.color.border))
            }
        }, FrameLayout.LayoutParams(ring - dp(28), ring - dp(28), Gravity.CENTER))
        fun arrow(icon: Int, action: String, description: String, gravity: Int) {
            val key = key("", action, plain = true).apply {
                contentDescription = description
                centerIcon(icon, getColor(R.color.accent_light), 28)
            }
            pad.addView(key, FrameLayout.LayoutParams(dp(68), dp(68), gravity).apply { setMargins(dp(14), dp(14), dp(14), dp(14)) })
        }
        arrow(R.drawable.ic_up, "up", "Arriba", Gravity.TOP or Gravity.CENTER_HORIZONTAL)
        arrow(R.drawable.ic_down, "down", "Abajo", Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL)
        arrow(R.drawable.ic_left, "left", "Izquierda", Gravity.START or Gravity.CENTER_VERTICAL)
        arrow(R.drawable.ic_right, "right", "Derecha", Gravity.END or Gravity.CENTER_VERTICAL)
        pad.addView(key("OK", "ok", R.color.cyan_dark, R.color.text, 18f, oval = true).apply {
            typeface = headingFont()
            letterSpacing = 0.14f
            elevation = dp(6).toFloat()
        }, FrameLayout.LayoutParams(dp(96), dp(96), Gravity.CENTER))
        return FrameLayout(this).apply {
            clipChildren = false
            setPadding(0, dp(6), 0, dp(6))
            addView(pad, FrameLayout.LayoutParams(ring, ring, Gravity.CENTER))
        }
    }

    // --- Datos -----------------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        val client = jarvisApi() ?: return finish()
        val mine = ++generation
        thread(name = "tele") {
            while (mine == generation) {
                try {
                    val data = client.getJson("/api/tv")
                    ui.post { if (mine == generation) render(data) }
                } catch (e: ApiException) {
                    ui.post { showProblem("Sin tele", e.message ?: "La tele no está disponible.") }
                } catch (e: Exception) {
                    ui.post { showProblem("Sin PC", "Sin conexión con la PC; reintentando…") }
                }
                Thread.sleep(3000)
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
    }

    private fun showState(text: String, color: Int, on: Boolean?) {
        state.text = "●  $text"
        state.setTextColor(getColor(color))
        if (on != isOn) {
            isOn = on
            paintPower()
        }
    }

    private fun showProblem(title: String, text: String) {
        showState(title.uppercase(), R.color.error, null)
        detail.text = text
    }

    private fun render(data: JSONObject) {
        val name = data.optString("name").ifEmpty { "La tele" }
        when {
            !data.optBoolean("paired") ->
                showProblem("Sin vincular", "Vincúlala en Jarvis: ⚙ Ajustes → Televisor.")
            !data.optBoolean("connected") ->
                showProblem("Sin conexión", "Puede estar apagada del todo o sin Wi-Fi.")
            data.has("on") && !data.isNull("on") && !data.optBoolean("on") -> {
                showState("TELE APAGADA", R.color.muted, false)
                detail.text = "$name en reposo: el botón de arriba la enciende."
            }
            else -> {
                showState("TELE ENCENDIDA", R.color.accent_light, true)
                val parts = mutableListOf(name)
                data.optString("appName").takeIf { it.isNotEmpty() }?.let { parts.add(it) }
                if (data.has("volume") && !data.isNull("volume")) {
                    parts.add("Volumen ${data.optInt("volume")}" + if (data.optBoolean("muted")) " · silenciada" else "")
                }
                detail.text = parts.joinToString(" · ")
            }
        }
        val list = data.optJSONArray("apps") ?: return
        if (list.toString() == appsKey) return
        appsKey = list.toString()
        apps.removeAllViews()
        var line: LinearLayout? = null
        for (i in 0 until list.length()) {
            if (i % 3 == 0) {
                line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                apps.addView(line, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
            }
            val app = list.getJSONObject(i)
            line!!.addView(key(app.optString("name"), "app:" + app.optString("id"), size = 13f).apply {
                typeface = Typeface.DEFAULT_BOLD
                maxLines = 2
                setPadding(dp(4), 0, dp(4), 0)
            }, LinearLayout.LayoutParams(0, dp(52), 1f).apply { if (i % 3 < 2) marginEnd = dp(10) })
        }
        val missing = 3 - list.length() % 3
        if (missing in 1..2) repeat(missing) { k ->
            line?.addView(View(this), LinearLayout.LayoutParams(0, dp(52), 1f).apply {
                if (list.length() % 3 + k < 2) marginEnd = dp(10)
            })
        }
    }

    /** Un botón del control: la PC lo hace y devuelve el estado nuevo. */
    private fun send(action: String) {
        val client = jarvisApi() ?: return
        thread {
            try {
                val answer = client.postJson("/api/tv", JSONObject().put("action", action))
                answer.optJSONObject("tv")?.let { data -> ui.post { render(data) } }
            } catch (e: Exception) {
                ui.post { Toast.makeText(this, e.message ?: "No pude hablar con Jarvis.", Toast.LENGTH_LONG).show() }
            }
        }
    }
}
