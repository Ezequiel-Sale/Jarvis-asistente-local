package com.jarvis.movil

import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * AURA → Luces (2026-12-15): los focos inteligentes desde el celular. Diseño «A · Consola» (2026-12-21, el mismo de
 * la PC), en una columna: arriba una fila por luz (su aro, nombre, cómo está e interruptor; tocarla la elige) y
 * «Todas las luces» si hay varias; debajo el panel de la elegida (el aro grande con su brillo, el brillo, Blanco ·
 * Color · Escenas y «apagar en»); al final la MÚSICA (sincronizar con lo que suena en la PC y su estilo).
 * GET /api/lights cada 3 s mientras está a la vista; cada orden es POST /api/lights {action, light, …}, que la PC
 * hace con la herramienta lights_control.
 */
class LightsActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var list: LinearLayout
    private lateinit var summary: TextView
    private lateinit var notice: TextView
    private lateinit var cards: LinearLayout
    private lateinit var musicHolder: LinearLayout
    private lateinit var ring: SegmentRing
    private lateinit var place: TextView
    private lateinit var lightName: TextView
    private lateinit var lightDetail: TextView
    private lateinit var brightness: SeekBar
    private var dragging = false
    private lateinit var modeBody: LinearLayout
    private val modeButtons = mutableMapOf<String, TextView>()
    private val timerChips = mutableMapOf<Int, TextView>()

    @Volatile
    private var generation = 0
    private var data: JSONObject? = null
    private var selected: String? = null
    private var mode = "scenes"
    private var style = "ritmo"
    private var speed = 50
    private var whiteLevel = 100
    private var temperature = 50
    private var colorLevel = 100
    private var hue = 200
    private var renderedKey = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "lights").apply()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("AURA"))
        root.addView(auraBar(this, "lights"))
        list = LinearLayout(this).apply {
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
            text = "Tus luces"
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

        // El panel de la luz elegida.
        val panel = card(false)
        list.addView(panel)
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        ring = SegmentRing(this)
        top.addView(ring, LinearLayout.LayoutParams(dp(104), dp(104)))
        val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        place = monoLabel("", getColor(R.color.violet), 10f)
        texts.addView(place)
        lightName = TextView(this).apply {
            textSize = 22f
            typeface = headingFont()
            setTextColor(getColor(R.color.text))
        }
        texts.addView(lightName)
        lightDetail = TextView(this).apply {
            textSize = 13f
            setTextColor(getColor(R.color.muted))
        }
        texts.addView(lightDetail)
        top.addView(texts, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(16) })
        panel.addView(top)
        panel.addView(label("BRILLO"))
        brightness = SeekBar(this).apply {
            min = 1
            max = 100
            thumbTintList = ColorStateList.valueOf(getColor(R.color.text))
            progressTintList = ColorStateList.valueOf(getColor(R.color.cyan))
            progressBackgroundTintList = ColorStateList.valueOf(getColor(R.color.border_strong))
            setPadding(dp(14), dp(14), dp(14), dp(14))
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(bar: SeekBar, progress: Int, fromUser: Boolean) {}
                override fun onStartTrackingTouch(bar: SeekBar) { dragging = true }
                override fun onStopTrackingTouch(bar: SeekBar) {
                    dragging = false
                    // El de lo que esté haciendo la luz, también una escena (2026-12-21).
                    send(JSONObject().put("action", "brightness").put("level", bar.progress))
                }
            })
        }
        panel.addView(brightness)

        // Blanco · Color · Escenas.
        val modes = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = rounded(getColor(R.color.panel), getColor(R.color.border))
            setPadding(dp(3), dp(3), dp(3), dp(3))
        }
        for ((key, label) in listOf("white" to "Blanco", "color" to "Color", "scenes" to "Escenas")) {
            val button = TextView(this).apply {
                text = label
                gravity = Gravity.CENTER
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setPadding(0, dp(10), 0, dp(10))
                setOnClickListener { mode = key; renderMode() }
            }
            modeButtons[key] = button
            modes.addView(button, LinearLayout.LayoutParams(0, -2, 1f))
        }
        panel.addView(modes, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        modeBody = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        panel.addView(modeBody, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })

        // Apagar en…
        panel.addView(monoLabel("APAGAR EN", getColor(R.color.muted)).apply { setPadding(dp(2), dp(16), 0, dp(8)) })
        val chips = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (minutes in listOf(15, 30, 60, 120, 0)) {
            val chip = TextView(this).apply {
                text = when (minutes) { 0 -> "✕"; in 1..59 -> "$minutes′"; else -> "${minutes / 60} h" }
                gravity = Gravity.CENTER
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                contentDescription = if (minutes == 0) "Cancelar el apagado" else "Apagar en ${text}"
                setOnClickListener { send(JSONObject().put("action", "timer").put("minutes", minutes)) }
            }
            timerChips[minutes] = chip
            chips.addView(chip, LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (minutes != 0) marginEnd = dp(8) })
        }
        panel.addView(chips)
        musicHolder = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(musicHolder)
        renderMode()
    }

    // --- Datos -----------------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        val client = jarvisApi() ?: return finish()
        val mine = ++generation
        thread(name = "luces") {
            while (mine == generation) {
                try {
                    val answer = client.getJson("/api/lights", 20000)
                    ui.post { if (mine == generation) render(answer) }
                } catch (e: ApiException) {
                    ui.post { showNotice(e.message ?: "Las luces no están disponibles.", true) }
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

    private fun lights(): JSONArray = data?.optJSONArray("lights") ?: JSONArray()

    private fun selectedLight(): JSONObject? {
        val all = lights()
        if (all.length() == 0) return null
        if (selected == "all") return all.getJSONObject(0)
        for (i in 0 until all.length()) if (all.getJSONObject(i).optString("id") == selected) return all.getJSONObject(i)
        return null
    }

    private fun send(body: JSONObject) {
        val client = jarvisApi() ?: return
        val light = selected ?: return showNotice("Primero sumá un foco desde Jarvis en la PC (AURA → Luces).", true)
        // La música es para las luces elegidas en su tarjeta, no para la del panel.
        if (!body.has("light") && body.optString("action") != "music") body.put("light", if (light == "all") "todas" else light)
        showNotice("Ajustando…", false)
        thread {
            try {
                val answer = client.postJson("/api/lights", body, 60000)
                ui.post {
                    showNotice(answer.optString("text"), false)
                    answer.optJSONObject("lights")?.let { render(it) }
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

    private fun render(answer: JSONObject) {
        data = answer
        AuraBadge.remember(this, answer)
        val all = lights()
        val ids = (0 until all.length()).map { all.getJSONObject(it).optString("id") }
        if (selected !in ids && !(selected == "all" && ids.size > 1)) selected = ids.firstOrNull()
        val on = (0 until all.length()).count { all.getJSONObject(it).optJSONObject("state")?.optBoolean("encendida") == true }
        summary.text = if (ids.isEmpty()) "SIN FOCOS" else "$on DE ${ids.size} PRENDIDA${if (ids.size != 1) "S" else ""}"
        val key = answer.toString() + selected
        if (key != renderedKey) {
            renderedKey = key
            renderCards()
            renderMode()
        }
    }

    private fun renderCards() {
        cards.removeAllViews()
        musicHolder.removeAllViews()
        val all = lights()
        val music = data?.optJSONObject("music")
        val playing = music?.optJSONArray("lights")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
        if (all.length() == 0) {
            cards.addView(card(false).apply {
                addView(TextView(this@LightsActivity).apply {
                    text = "Todavía no hay focos. Agregalos en la app Smart Life y tocá «Buscar focos nuevos» en " +
                        "Jarvis (AURA → Luces, en la PC)."
                    textSize = 14f
                    setTextColor(getColor(R.color.muted))
                })
            })
        }
        if (all.length() > 1) {
            val on = (0 until all.length()).count { all.getJSONObject(it).optJSONObject("state")?.optBoolean("encendida") == true }
            cards.addView(lightRow("all", "Todas las luces", "$on de ${all.length()} prendidas", on > 0,
                (0 until all.length()).flatMap { i -> ringColors(all.getJSONObject(i)).let { c -> List(8) { c[it * c.size / 8] } } }))
        }
        for (i in 0 until all.length()) {
            val light = all.getJSONObject(i)
            val state = light.optJSONObject("state")
            val error = light.optString("error").takeIf { it.isNotEmpty() && it != "null" }
            val id = light.optString("id")
            cards.addView(lightRow(id, light.optString("name"), detail(state, error, id in playing, short = true),
                if (error != null) null else state?.optBoolean("encendida"), ringColors(light).toList()))
        }
        renderPanel(playing)
        musicHolder.addView(musicCard(music))
    }

    private fun lightRow(id: String, name: String, detail: String, on: Boolean?, colors: List<Int>): View {
        val small = SegmentRing(this, 8).apply { set(colors.toIntArray()) }
        return consolaRow(small, name, detail, id == selected, SwitchView(this, on) {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            send(JSONObject().put("action", if (on == true) "off" else "on").put("light", if (id == "all") "todas" else id))
        }) { selected = id; renderedKey = ""; data?.let { render(it) } }
    }

    /** Arriba del panel: el aro grande, el lugar, el nombre, cómo está y el brillo. */
    private fun renderPanel(playing: List<String>) {
        val all = lights()
        val light = selectedLight()
        val group = selected == "all"
        val litStates = (0 until all.length()).mapNotNull { all.getJSONObject(it).optJSONObject("state") }
            .filter { it.optBoolean("encendida") }
        val state = light?.optJSONObject("state")
        val error = light?.optString("error")?.takeIf { it.isNotEmpty() && it != "null" }
        val levels = if (group) litStates.map { it.optInt("brillo") } else listOfNotNull(
            state?.takeIf { error == null && it.optBoolean("encendida") }?.optInt("brillo"))
        val level = if (levels.isEmpty()) null else levels.sum() / levels.size
        val colors = if (group) (0 until all.length()).flatMap { i -> ringColors(all.getJSONObject(i)).let { c -> List(16) { c[it * c.size / 16] } } }
            else light?.let { ringColors(it).toList() } ?: emptyList()
        ring.set(colors.toIntArray(), level?.toString() ?: "")
        place.text = when { light == null -> ""; group -> "TODA LA CASA"; else -> light.optString("place").ifEmpty { "Sin lugar" }.uppercase() }
        lightName.text = when { light == null -> "Sin luces todavía"; group -> "Todas las luces"; else -> light.optString("name") }
        lightDetail.text = when {
            light == null -> "Sumalas en Smart Life y tocá «Buscar focos nuevos» en la PC."
            group -> "${litStates.size} de ${all.length()} prendidas"
            else -> detail(state, error, light.optString("id") in playing)
        }
        if (level != null && !dragging) brightness.progress = level
    }

    /** Los colores del aro: lo que hace la luz, más oscuro con menos brillo (apagada: gris). */
    private fun ringColors(light: JSONObject): IntArray {
        val state = light.optJSONObject("state")
        val error = light.optString("error").takeIf { it.isNotEmpty() && it != "null" }
        if (error != null || state == null || !state.optBoolean("encendida")) return intArrayOf(getColor(R.color.border))
        val shade = 0.3f + 0.7f * state.optInt("brillo", 100) / 100f
        val base = if (state.optString("modo") == "escena") {
            val scenes = data?.optJSONArray("scenes") ?: JSONArray()
            val scene = (0 until scenes.length()).map { scenes.getJSONObject(it) }.firstOrNull { it.optString("key") == state.optString("escena") }
            val list = scene?.optJSONArray("colors")
            if (list != null && list.length() > 0) IntArray(list.length()) { Color.parseColor(list.getString(it)) } else intArrayOf(getColor(R.color.violet))
        } else intArrayOf(lightColor(state))
        return base.map { blend(Color.BLACK, it, shade) }.toIntArray()
    }

    private fun card(chosen: Boolean): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = touchable(getColor(R.color.panel), getColor(if (chosen) R.color.cyan else R.color.border), 16)
        setPadding(dp(16), dp(14), dp(16), dp(14))
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) }
    }

    private fun musicCard(music: JSONObject?): View {
        val active = music?.optBoolean("active") == true
        val game = if (active && music?.isNull("game") == false) music.optString("game") else ""
        return card(active).apply {
            addView(monoLabel(if (game.isEmpty()) "MÚSICA" else "JUEGO", getColor(R.color.violet), 10f))
            addView(TextView(this@LightsActivity).apply {
                text = if (game.isNotEmpty()) "Las luces siguen $game: la vida y los golpes." else if (active) "La luz sigue lo que suena en la PC." else
                    "La luz sigue lo que suena en la PC (Spotify, YouTube, juegos)."
                textSize = 13f
                setTextColor(getColor(R.color.muted))
                setPadding(0, dp(6), 0, dp(10))
            })
            val styles = LinearLayout(this@LightsActivity).apply { orientation = LinearLayout.HORIZONTAL }
            val options = music?.optJSONArray("styles") ?: JSONArray()
            if (active) style = music?.optString("style")?.ifEmpty { style } ?: style
            for (i in 0 until options.length()) {
                val option = options.getJSONObject(i)
                val key = option.optString("key")
                styles.addView(chip(option.optString("name"), key == style) {
                    style = key
                    if (active && game.isEmpty()) send(musicBody(true)) else { renderedKey = ""; data?.let { render(it) } }
                }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (i < options.length() - 1) marginEnd = dp(6) })
            }
            addView(styles)
            if (game.isEmpty() && lights().length() > 1) addView(followers(music), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
            addView(android.widget.Button(this@LightsActivity).apply {
                text = if (active) "■  Detener" else "▶  Sincronizar"
                neon(primary = true, color = if (active) R.color.violet else R.color.cyan)
                setOnClickListener {
                    it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    send(musicBody(!active))
                }
            }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        }
    }

    /** Qué luces siguen la música (2026-12-24): una por botón; tocarla la suma o la saca, también con la música andando. */
    private fun followers(music: JSONObject?): View {
        val all = lights()
        val ids = (0 until all.length()).map { all.getJSONObject(it).optString("id") }
        val chosen = music?.optJSONArray("chosen")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: ids
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(monoLabel("LUCES QUE LA SIGUEN", getColor(R.color.muted), 10f))
            for (pair in ids.indices.chunked(2)) {
                val row = LinearLayout(this@LightsActivity).apply { orientation = LinearLayout.HORIZONTAL }
                for ((n, i) in pair.withIndex()) {
                    val follows = ids[i] in chosen
                    row.addView(chip((if (follows) "✓  " else "＋  ") + all.getJSONObject(i).optString("name"), follows) {
                        if (follows && chosen.size == 1) showNotice("Tiene que quedar al menos una luz. Para cortar la música, tocá «Detener».", true)
                        else {
                            music?.put("chosen", JSONArray(if (follows) chosen - ids[i] else chosen + ids[i]))  // se ve ya; la respuesta lo confirma
                            send(JSONObject().put("action", if (follows) "music_remove" else "music_add").put("light", ids[i]))
                            renderedKey = ""
                            data?.let { render(it) }
                        }
                    }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (n < pair.size - 1) marginEnd = dp(6) })
                }
                addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
            }
        }
    }

    private fun musicBody(enabled: Boolean): JSONObject = JSONObject().put("action", "music").put("enabled", enabled).apply {
        if (enabled) put("style", style).put("color", hexOfHue(hue))
    }

    private fun chip(label: String, active: Boolean, onClick: () -> Unit): TextView = TextView(this).apply {
        text = label
        gravity = Gravity.CENTER
        textSize = 13f
        typeface = Typeface.DEFAULT_BOLD
        setTextColor(getColor(if (active) R.color.bg else R.color.accent_light))
        background = touchable(getColor(if (active) R.color.cyan else R.color.panel_light),
            if (active) null else getColor(R.color.border), 10)
        isClickable = true
        setOnClickListener { onClick() }
    }

    private fun renderMode() {
        for ((key, button) in modeButtons) {
            val active = key == mode
            button.setTextColor(getColor(if (active) R.color.cyan else R.color.muted))
            button.background = if (active) rounded(getColor(R.color.panel_light)) else null
        }
        val state = selectedLight()?.optJSONObject("state")
        val remaining = state?.optInt("minutos_restantes") ?: 0
        for ((minutes, chip) in timerChips) {
            val active = minutes > 0 && remaining > 0 && minutes == listOf(15, 30, 60, 120).firstOrNull { it >= remaining }
            chip.setTextColor(getColor(if (active) R.color.bg else if (minutes == 0) R.color.error else R.color.accent_light))
            chip.background = touchable(getColor(if (active) R.color.cyan else R.color.panel_light),
                if (active) null else getColor(R.color.border), 22)
        }
        modeBody.removeAllViews()
        when (mode) {
            "white" -> renderWhite(state)
            "color" -> renderColor(state)
            else -> renderScenes(state)
        }
    }

    private fun label(text: String) = monoLabel(text, getColor(R.color.violet), 10f).apply { setPadding(dp(2), dp(12), 0, dp(4)) }

    private fun slider(value: Int, min: Int, gradient: IntArray?, onDone: (Int) -> Unit): SeekBar = SeekBar(this).apply {
        this.min = min
        max = 100
        progress = value
        thumbTintList = ColorStateList.valueOf(getColor(R.color.text))
        if (gradient != null) {
            progressDrawable = GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT, gradient).apply {
                cornerRadius = dp(4).toFloat()
            }
            minHeight = dp(8)
            maxHeight = dp(8)
        } else {
            progressTintList = ColorStateList.valueOf(getColor(R.color.cyan))
            progressBackgroundTintList = ColorStateList.valueOf(getColor(R.color.border_strong))
        }
        setPadding(dp(14), dp(14), dp(14), dp(14))
        setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(bar: SeekBar, progress: Int, fromUser: Boolean) {}
            override fun onStartTrackingTouch(bar: SeekBar) {}
            override fun onStopTrackingTouch(bar: SeekBar) = onDone(bar.progress)
        })
    }

    private fun renderWhite(state: JSONObject?) {
        if (state?.optString("modo") == "blanco") temperature = state.optInt("temperatura", temperature)
        whiteLevel = brightness.progress
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(label("TEMPERATURA · CÁLIDA → FRÍA"))
        box.addView(slider(temperature, 0, intArrayOf(Color.parseColor("#FFB45E"), Color.parseColor("#DCECFF"))) {
            temperature = it; sendWhite()
        })
        val tones = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((i, pair) in listOf("Cálida" to 0, "Neutra" to 50, "Fría" to 100).withIndex()) {
            tones.addView(chip(pair.first, false) { temperature = pair.second; sendWhite() },
                LinearLayout.LayoutParams(0, dp(42), 1f).apply { if (i < 2) marginEnd = dp(8) })
        }
        box.addView(tones, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        modeBody.addView(box)
    }

    private fun sendWhite() = send(JSONObject().put("action", "white").put("level", whiteLevel).put("temperature", temperature))

    private fun renderColor(state: JSONObject?) {
        colorLevel = brightness.progress
        if (state?.optString("modo") == "color") {
            state.optString("color").takeIf { it.startsWith("#") }?.let {
                val hsv = FloatArray(3)
                Color.colorToHSV(Color.parseColor(it), hsv)
                hue = hsv[0].toInt()
            }
        }
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(label("COLORES RÁPIDOS"))
        val colors = data?.optJSONArray("colors") ?: JSONArray()
        var row: LinearLayout? = null
        for (i in 0 until colors.length()) {
            if (i % 6 == 0) {
                row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                box.addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
            }
            val item = colors.getJSONObject(i)
            val hex = item.optString("hex")
            row!!.addView(View(this).apply {
                contentDescription = item.optString("name")
                background = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    setColor(Color.parseColor(hex))
                    setStroke(dp(2), getColor(R.color.border_strong))
                }
                setOnClickListener {
                    val hsv = FloatArray(3)
                    Color.colorToHSV(Color.parseColor(hex), hsv)
                    hue = hsv[0].toInt()
                    send(JSONObject().put("action", "color").put("color", hex).put("level", colorLevel))
                }
            }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { marginEnd = dp(8) })
        }
        box.addView(label("TONO"))
        val rainbow = IntArray(7) { Color.HSVToColor(floatArrayOf(it * 60f, 1f, 1f)) }
        box.addView(SeekBar(this).also { bar ->
            bar.max = 359
            bar.progress = hue
            bar.progressDrawable = GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT, rainbow).apply {
                cornerRadius = dp(4).toFloat()
            }
            bar.thumbTintList = ColorStateList.valueOf(getColor(R.color.text))
            bar.minHeight = dp(8)
            bar.maxHeight = dp(8)
            bar.setPadding(dp(14), dp(14), dp(14), dp(14))
            bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(b: SeekBar, progress: Int, fromUser: Boolean) {}
                override fun onStartTrackingTouch(b: SeekBar) {}
                override fun onStopTrackingTouch(b: SeekBar) {
                    hue = b.progress
                    send(JSONObject().put("action", "color").put("color", hexOfHue(hue)).put("level", colorLevel))
                }
            })
        })
        modeBody.addView(box)
    }

    private fun renderScenes(state: JSONObject?) {
        val current = if (state?.optBoolean("encendida") == true && state.optString("modo") == "escena")
            state.optString("escena") else ""
        val scenes = data?.optJSONArray("scenes") ?: JSONArray()
        var row: LinearLayout? = null
        for (i in 0 until scenes.length()) {
            if (i % 2 == 0) {
                row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                modeBody.addView(row, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
            }
            val scene = scenes.getJSONObject(i)
            val key = scene.optString("key")
            val chosen = key == current
            val tile = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = touchable(getColor(R.color.panel), getColor(if (chosen) R.color.cyan else R.color.border), 12)
                setPadding(dp(1), dp(1), dp(1), dp(1))
                clipToOutline = true
                isClickable = true
                setOnClickListener {
                    val body = JSONObject().put("action", "scene").put("scene", key).put("speed", speed)
                    if (key == "respirar") body.put("color", hexOfHue(hue))
                    send(body)
                }
            }
            val colors = scene.optJSONArray("colors") ?: JSONArray()
            tile.addView(Strip(this, IntArray(colors.length()) { Color.parseColor(colors.getString(it)) }),
                LinearLayout.LayoutParams(-1, dp(40)))
            tile.addView(TextView(this).apply {
                text = scene.optString("name") + if (chosen) "  ●" else ""
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
                setPadding(dp(12), dp(8), dp(12), dp(10))
            })
            row!!.addView(tile, LinearLayout.LayoutParams(0, -2, 1f).apply { if (i % 2 == 0) marginEnd = dp(10) })
        }
        if (scenes.length() % 2 == 1) row?.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        modeBody.addView(label("VELOCIDAD DE LOS EFECTOS"))
        modeBody.addView(slider(speed, 1, null) {
            speed = it
            if (state?.optString("modo") == "escena" && current.isNotEmpty() && scenes.let { s ->
                    (0 until s.length()).any { j -> s.getJSONObject(j).optString("key") == current &&
                        s.getJSONObject(j).optBoolean("effect") } }) {
                val body = JSONObject().put("action", "scene").put("scene", current).put("speed", speed)
                if (current == "respirar") body.put("color", hexOfHue(hue))
                send(body)
            }
        })
    }

    // --- Ayudas ----------------------------------------------------------------------------

    private fun detail(state: JSONObject?, error: String?, playing: Boolean, short: Boolean = false): String {
        if (error != null) return if (short) "No responde" else "No responde: ¿está prendido de la pared?"
        if (state == null) return "Leyendo…"
        if (!state.optBoolean("encendida")) return "Apagada"
        val parts = mutableListOf<String>()
        when {
            playing -> parts.add("Siguiendo la música")
            state.optString("modo") == "escena" -> parts += listOf((if (short) "" else "Escena ") + sceneName(state.optString("escena")),
                "${state.optInt("brillo")} %")
            state.optString("modo") == "color" -> parts += listOf("Color", "${state.optInt("brillo")} %")
            else -> {
                val t = state.optInt("temperatura")
                parts += listOf("Blanco " + if (t < 34) "cálido" else if (t > 66) "frío" else "neutro", "${state.optInt("brillo")} %")
            }
        }
        val minutes = state.optInt("minutos_restantes")
        if (minutes > 0 && !short) parts.add("se apaga en $minutes min")
        return parts.joinToString(" · ")
    }

    private fun sceneName(key: String): String {
        val scenes = data?.optJSONArray("scenes") ?: return key
        for (i in 0 until scenes.length()) if (scenes.getJSONObject(i).optString("key") == key) return scenes.getJSONObject(i).optString("name")
        return key
    }

    private fun lightColor(state: JSONObject?): Int {
        if (state == null || !state.optBoolean("encendida")) return getColor(R.color.border_strong)
        val color = state.optString("color")
        return when (state.optString("modo")) {
            "color", "musica" -> if (color.startsWith("#")) Color.parseColor(color) else getColor(R.color.cyan)
            "escena" -> getColor(R.color.violet)
            else -> blend(Color.parseColor("#FFC777"), Color.parseColor("#E8F3FF"), state.optInt("temperatura") / 100f)
        }
    }

    private fun blend(a: Int, b: Int, t: Float): Int = Color.rgb(
        (Color.red(a) + (Color.red(b) - Color.red(a)) * t).toInt(),
        (Color.green(a) + (Color.green(b) - Color.green(a)) * t).toInt(),
        (Color.blue(a) + (Color.blue(b) - Color.blue(a)) * t).toInt())

    private fun hexOfHue(h: Int): String = "#%06x".format(Color.HSVToColor(floatArrayOf(h.toFloat(), 1f, 1f)) and 0xFFFFFF)

    /** Tira con los colores de una escena, en degradé. */
    private class Strip(context: LightsActivity, private val colors: IntArray) : View(context) {
        private val paint = Paint()

        override fun onDraw(canvas: Canvas) {
            val list = when (colors.size) { 0 -> intArrayOf(Color.DKGRAY, Color.DKGRAY); 1 -> intArrayOf(colors[0], colors[0]); else -> colors }
            paint.shader = LinearGradient(0f, 0f, width.toFloat(), 0f, list, null, Shader.TileMode.CLAMP)
            canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), paint)
        }
    }
}

/** Selector de arriba de AURA: HABITACIÓN · LUCES · ENCHUFES · TELE · CÁMARAS (cada una es su pantalla; se recuerda la última). */
fun auraBar(activity: android.app.Activity, current: String): View {
    // Seis pestañas (2026-12-22: ENERGÍA): si no entran, la barra se desliza de costado.
    val bar = LinearLayout(activity).apply {
        orientation = LinearLayout.HORIZONTAL
        setBackgroundColor(activity.getColor(R.color.panel))
        setPadding(activity.dp(6), 0, activity.dp(6), 0)
    }
    for ((key, label, target) in listOf(Triple("room", "HABITACIÓN", RoomActivity::class.java),
            Triple("lights", "LUCES", LightsActivity::class.java),
            Triple("plugs", "ENCHUFES", PlugsActivity::class.java), Triple("energy", "ENERGÍA", EnergyActivity::class.java),
            Triple("tv", "TELE", TvActivity::class.java), Triple("cameras", "CÁMARAS", CamerasActivity::class.java))) {
        val active = key == current
        val item = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            if (!active) setOnClickListener {
                activity.startActivity(android.content.Intent(activity, target).addFlags(
                    android.content.Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or android.content.Intent.FLAG_ACTIVITY_NO_ANIMATION))
                @Suppress("DEPRECATION")
                activity.overridePendingTransition(0, 0)
            }
        }
        item.addView(activity.monoLabel(label, activity.getColor(if (active) R.color.cyan else R.color.muted), 10.5f).apply {
            maxLines = 1
            gravity = Gravity.CENTER
            setPadding(activity.dp(10), activity.dp(12), activity.dp(10), activity.dp(10))
        })
        item.addView(View(activity).apply { setBackgroundColor(if (active) activity.getColor(R.color.cyan) else 0) },
            LinearLayout.LayoutParams(-1, activity.dp(2)))
        bar.addView(item, LinearLayout.LayoutParams(-2, -2, 1f))
    }
    return android.widget.HorizontalScrollView(activity).apply {
        isFillViewport = true
        isHorizontalScrollBarEnabled = false
        setBackgroundColor(activity.getColor(R.color.panel))
        addView(bar, android.widget.FrameLayout.LayoutParams(-1, -2))
        if (current == "tv" || current == "cameras") post { fullScroll(View.FOCUS_RIGHT) }
    }
}
