package com.jarvis.movil

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.LayerDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

fun Context.dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

fun Context.jarvisApi(): Api? {
    val prefs = getSharedPreferences("jarvis", Context.MODE_PRIVATE)
    val base = prefs.getString("base", null)
    val token = prefs.getString("token", null)
    return if (base.isNullOrEmpty() || token.isNullOrEmpty()) null else Api(base, token)
}

fun Context.rounded(color: Int, stroke: Int? = null): GradientDrawable = GradientDrawable().apply {
    setColor(color)
    cornerRadius = dp(12).toFloat()
    if (stroke != null) setStroke(dp(1), stroke)
}

/** Letra de títulos y etiquetas del tema Nébula: condensada y espaciada (como la Bahnschrift de la PC). */
fun headingFont(bold: Boolean = true): Typeface =
    Typeface.create("sans-serif-condensed", if (bold) Typeface.BOLD else Typeface.NORMAL)

fun Context.monoLabel(text: String, color: Int, size: Float = 11f): TextView = TextView(this).apply {
    this.text = text
    setTextColor(color)
    textSize = size
    typeface = headingFont()
    letterSpacing = 0.16f
}

/** Ícono de trazo (``R.drawable.ic_*``) pintado de un color. */
fun Context.icon(res: Int, color: Int, size: Int = 22): ImageView = ImageView(this).apply {
    setImageResource(res)
    imageTintList = ColorStateList.valueOf(color)
    layoutParams = LinearLayout.LayoutParams(dp(size), dp(size))
}

/** Fondo con onda al tocar: relleno, borde opcional y esquinas (``radius`` < 0 = óvalo). */
fun Context.touchable(fill: Int, stroke: Int? = null, radius: Int = 12): RippleDrawable {
    val shape = GradientDrawable().apply {
        setColor(fill)
        if (radius < 0) setShape(GradientDrawable.OVAL) else cornerRadius = dp(radius).toFloat()
        if (stroke != null) setStroke(dp(1), stroke)
    }
    return RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)), shape, null)
}

/**
 * Botón del tema Nébula: ``primary`` = relleno azul eléctrico con texto oscuro; si no, contorno.
 * ``color`` cambia el acento (violeta para acciones de Jarvis, rojo para las destructivas).
 */
fun Button.neon(primary: Boolean = true, color: Int = R.color.cyan) {
    val c = context
    backgroundTintList = null
    stateListAnimator = null
    background = if (primary) c.touchable(c.getColor(color))
    else c.touchable(c.getColor(R.color.panel_light), c.getColor(if (color == R.color.cyan) R.color.border_strong else color))
    setTextColor(c.getColor(if (primary) R.color.bg else if (color == R.color.cyan) R.color.text else color))
    typeface = headingFont()
    letterSpacing = 0.1f
    isAllCaps = true
    minHeight = c.dp(48)
    setPadding(c.dp(14), 0, c.dp(14), 0)
}

/** Botón del micrófono (y otros de un solo ícono): dibujo centrado; ``active`` lo enciende en magenta. */
fun Button.iconButton(res: Int, active: Boolean = false, primary: Boolean = false) {
    val c = context
    text = ""
    backgroundTintList = null
    stateListAnimator = null
    val tint = c.getColor(if (primary) R.color.bg else if (active) R.color.violet_light else R.color.accent_light)
    background = when {
        primary -> c.touchable(c.getColor(R.color.cyan))
        active -> c.touchable(c.getColor(R.color.violet_dark), c.getColor(R.color.violet))
        else -> c.touchable(c.getColor(R.color.panel_light), c.getColor(R.color.border_strong))
    }
    val image = c.getDrawable(res)!!.mutate().apply { setTint(tint) }
    foreground = LayerDrawable(arrayOf(image)).apply {
        setLayerGravity(0, Gravity.CENTER)
        setLayerSize(0, c.dp(22), c.dp(22))
    }
}

/** Ícono centrado encima de la vista (como primer plano), sin texto: para botones de un solo dibujo. */
fun View.centerIcon(res: Int, color: Int, size: Int = 22) {
    val image = context.getDrawable(res)!!.mutate().apply { setTint(color) }
    foreground = LayerDrawable(arrayOf(image)).apply {
        setLayerGravity(0, Gravity.CENTER)
        setLayerSize(0, context.dp(size), context.dp(size))
    }
    if (this is TextView) text = ""
}

/** Anillo con el porcentaje en el centro (Equipo: CPU, GPU, RAM), como en el diseño. */
class RingGauge(context: Context) : View(context) {
    private var value: Float? = null
    private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(6).toFloat()
        color = context.getColor(R.color.border)
    }
    private val arc = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(6).toFloat()
        strokeCap = Paint.Cap.ROUND
    }
    private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.text)
        textAlign = Paint.Align.CENTER
        textSize = context.dp(17).toFloat()
        typeface = headingFont()
    }

    fun setValue(value: Float?, color: Int) {
        this.value = value
        arc.color = color
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val pad = track.strokeWidth
        val box = android.graphics.RectF(pad, pad, width - pad, height - pad)
        canvas.drawOval(box, track)
        val v = value
        if (v != null) canvas.drawArc(box, -90f, 360f * (v / 100f).coerceIn(0f, 1f), false, arc)
        val text = if (v == null) "—" else "%.0f%%".format(v)
        canvas.drawText(text, width / 2f, height / 2f - (label.descent() + label.ascent()) / 2, label)
    }
}

/** Marco que, con ``fixedRatio``, mide 16:9 según su ancho (el vídeo de la PC en vertical). */
class AspectFrame(context: Context) : android.widget.FrameLayout(context) {
    var fixedRatio = true
        set(value) { field = value; requestLayout() }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        if (!fixedRatio) return super.onMeasure(widthMeasureSpec, heightMeasureSpec)
        val width = MeasureSpec.getSize(widthMeasureSpec)
        super.onMeasure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(width * 9 / 16, MeasureSpec.EXACTLY))
    }

    /** Los gestos sobre el vídeo (zoom, touchpad, marcar zona) no desplazan la página de abajo. */
    override fun dispatchTouchEvent(event: android.view.MotionEvent): Boolean {
        if (event.actionMasked == android.view.MotionEvent.ACTION_DOWN) parent?.requestDisallowInterceptTouchEvent(true)
        return super.dispatchTouchEvent(event)
    }
}

/** Las cuatro esquinas azules del marco del vídeo (decoración; no recibe toques). */
class Brackets(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(2).toFloat()
        color = context.getColor(R.color.cyan)
    }

    init {
        isClickable = false
        isFocusable = false
    }

    override fun onDraw(canvas: Canvas) {
        val m = context.dp(10).toFloat()
        val l = context.dp(16).toFloat()
        val w = width.toFloat()
        val h = height.toFloat()
        val path = Path().apply {
            moveTo(m, m + l); lineTo(m, m); lineTo(m + l, m)
            moveTo(w - m - l, m); lineTo(w - m, m); lineTo(w - m, m + l)
            moveTo(m, h - m - l); lineTo(m, h - m); lineTo(m + l, h - m)
            moveTo(w - m - l, h - m); lineTo(w - m, h - m); lineTo(w - m, h - m - l)
        }
        canvas.drawPath(path, paint)
    }
}

/** Logo hexagonal del núcleo, como el del tema Nébula en la PC. */
class HexLogo(context: Context, attrs: android.util.AttributeSet? = null) : View(context, attrs) {
    private val outer = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(1).toFloat() * 1.5f
        color = context.getColor(R.color.cyan)
    }
    private val inner = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = context.getColor(R.color.violet) }

    private fun hexagon(cx: Float, cy: Float, r: Float): Path = Path().apply {
        for (i in 0 until 6) {
            val angle = Math.toRadians(60.0 * i - 90)
            val x = cx + r * Math.cos(angle).toFloat()
            val y = cy + r * Math.sin(angle).toFloat()
            if (i == 0) moveTo(x, y) else lineTo(x, y)
        }
        close()
    }

    override fun onDraw(canvas: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = minOf(width, height) / 2f - outer.strokeWidth
        canvas.drawPath(hexagon(cx, cy, r), outer)
        canvas.drawPath(hexagon(cx, cy, r * 0.5f), inner)
    }
}

/**
 * Encabezado común: logo, «J.A.R.V.I.S.», el nombre de la sección debajo y, a la derecha,
 * lo que la pantalla necesite (estado, botones).
 */
fun Activity.header(section: String, vararg trailing: View): LinearLayout = LinearLayout(this).apply {
    orientation = LinearLayout.HORIZONTAL
    gravity = Gravity.CENTER_VERTICAL
    background = LayerDrawable(arrayOf(
        GradientDrawable().apply { setColor(getColor(R.color.border)) },
        GradientDrawable().apply { setColor(getColor(R.color.panel)) },
    )).apply { setLayerInset(1, 0, 0, 0, dp(1)) }
    setPadding(dp(16), dp(12), dp(10), dp(12))
    addView(HexLogo(this@header), LinearLayout.LayoutParams(dp(30), dp(30)))
    val names = LinearLayout(this@header).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(10), 0, 0, 0)
    }
    names.addView(TextView(this@header).apply {
        text = "J.A.R.V.I.S."
        setTextColor(getColor(R.color.text))
        textSize = 16f
        typeface = headingFont()
        letterSpacing = 0.22f
    })
    names.addView(monoLabel(section.uppercase(), getColor(R.color.muted), 10f))
    addView(names, LinearLayout.LayoutParams(-2, -2))
    // AURA al lado de Jarvis, en todas las pantallas (2026-12-15, como en la PC).
    addView(View(this@header).apply { setBackgroundColor(getColor(R.color.border_strong)) },
        LinearLayout.LayoutParams(dp(1), dp(26)).apply { marginStart = dp(12); marginEnd = dp(10) })
    addView(AuraBadge(this@header, active = section.startsWith("AURA"), compact = trailing.size > 1))
    addView(View(this@header), LinearLayout.LayoutParams(0, 1, 1f))
    for (view in trailing) addView(view)
}

/**
 * Insignia de AURA (2026-12-15): un punto con el halo del color de las luces, «AURA» y cuántas están prendidas.
 * Tocarla abre la última pantalla de AURA (Luces, Tele o Cámaras). Los datos salen de /api/lights: los guarda
 * ``remember`` (la pantalla de Luces cada vez que se actualiza) y, si tienen más de 30 s, se piden al mostrarla.
 */
class AuraBadge(context: Context, private val active: Boolean = false, private val compact: Boolean = false) :
    LinearLayout(context) {
    private val dot = object : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = context.dp(2).toFloat()
            color = context.getColor(R.color.violet)
        }

        override fun onDraw(canvas: Canvas) {
            val cx = width / 2f
            val cy = height / 2f
            val r = minOf(width, height) / 2f
            val c = color
            if (on > 0 && c != null) {
                paint.shader = android.graphics.RadialGradient(cx, cy, r, intArrayOf(c, android.graphics.Color.argb(110,
                    android.graphics.Color.red(c), android.graphics.Color.green(c), android.graphics.Color.blue(c)),
                    android.graphics.Color.TRANSPARENT), floatArrayOf(0f, 0.45f, 1f), android.graphics.Shader.TileMode.CLAMP)
                canvas.drawCircle(cx, cy, r, paint)
            } else canvas.drawCircle(cx, cy, r * 0.42f, ring)
        }
    }
    private val name = TextView(context)
    private val detail = TextView(context)
    private val prefs = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)
    private val on get() = prefs.getInt("aura_on", 0)
    private val total get() = prefs.getInt("aura_total", 0)
    private val color: Int? get() = prefs.getString("aura_color", null)?.let {
        try { android.graphics.Color.parseColor(it) } catch (e: IllegalArgumentException) { null }
    }

    init {
        orientation = HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        contentDescription = "AURA: luces, tele y cámaras"
        background = RippleDrawable(ColorStateList.valueOf(context.getColor(R.color.hover)), null, null)
        setPadding(context.dp(2), context.dp(4), context.dp(6), context.dp(4))
        addView(dot, LayoutParams(context.dp(22), context.dp(22)))
        val texts = LinearLayout(context).apply { orientation = VERTICAL; setPadding(context.dp(6), 0, 0, 0) }
        name.apply {
            text = "AURA"
            textSize = 14f
            typeface = headingFont()
            letterSpacing = 0.18f
            setTextColor(context.getColor(if (active) R.color.cyan else R.color.violet))
        }
        detail.apply {
            textSize = 9f
            typeface = headingFont()
            letterSpacing = 0.08f
            setTextColor(context.getColor(R.color.muted))
        }
        texts.addView(name)
        if (!compact) texts.addView(detail)  // con dos botones a la derecha no entra (p. ej. Pantalla)
        addView(texts)
        paint()
        setOnClickListener {
            val activity = context as? Activity ?: return@setOnClickListener
            val target = when (prefs.getString("aura", "room")) {
                "tv" -> TvActivity::class.java
                "cameras" -> CamerasActivity::class.java
                "plugs" -> PlugsActivity::class.java
                "energy" -> EnergyActivity::class.java
                "lights" -> LightsActivity::class.java
                else -> RoomActivity::class.java
            }
            if (activity.javaClass == target) return@setOnClickListener
            activity.startActivity(Intent(activity, target)
                .addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or Intent.FLAG_ACTIVITY_NO_ANIMATION))
            @Suppress("DEPRECATION")
            activity.overridePendingTransition(0, 0)
        }
    }

    private fun paint() {
        detail.text = when {
            total == 0 -> "LUCES · TELE"
            on == 1 -> "1 PRENDIDA"
            on > 1 -> "$on PRENDIDAS"
            else -> "APAGADAS"
        }
        dot.invalidate()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        paint()
        if (System.currentTimeMillis() - prefs.getLong("aura_leido", 0) < 30_000) return
        val client = context.jarvisApi() ?: return
        kotlin.concurrent.thread(name = "aura") {
            try {
                remember(context, client.getJson("/api/lights", 20000))
                post { paint() }
            } catch (e: Exception) {
                // Sin PC o sin luces: queda lo último que se supo.
            }
        }
    }

    companion object {
        /** Guarda cuántas luces hay prendidas y el color de la primera (para todas las insignias). */
        fun remember(context: Context, data: org.json.JSONObject) {
            val lights = data.optJSONArray("lights") ?: org.json.JSONArray()
            var on = 0
            var color: String? = null
            for (i in 0 until lights.length()) {
                val state = lights.getJSONObject(i).optJSONObject("state") ?: continue
                if (!state.optBoolean("encendida")) continue
                on++
                if (color == null) color = when (state.optString("modo")) {
                    "color", "musica" -> state.optString("color").takeIf { it.startsWith("#") } ?: "#3D8BFF"
                    "escena" -> "#C25BFF"
                    else -> if (state.optInt("temperatura") > 50) "#E8F3FF" else "#FFC777"
                }
            }
            context.getSharedPreferences("jarvis", Context.MODE_PRIVATE).edit()
                .putInt("aura_on", on).putInt("aura_total", lights.length()).putString("aura_color", color)
                .putLong("aura_leido", System.currentTimeMillis()).apply()
        }
    }
}

/** Píldora de estado del encabezado («● PC EN LÍNEA»). */
fun Context.statusPill(text: String, color: Int = R.color.accent_light): TextView = TextView(this).apply {
    this.text = text
    textSize = 11f
    typeface = headingFont()
    letterSpacing = 0.08f
    setTextColor(getColor(color))
    background = GradientDrawable().apply {
        cornerRadius = dp(20).toFloat()
        setStroke(dp(1), getColor(R.color.border_strong))
    }
    setPadding(dp(10), dp(5), dp(10), dp(5))
}

/** Pantallas nuevas de la app: huella al volver (Lock) y barra de pestañas. */
abstract class JarvisActivity : Activity() {

    protected val content: ViewGroup get() = findViewById(android.R.id.content)

    override fun onStart() {
        super.onStart()
        Lock.onStart(this, content)
    }

    override fun onStop() {
        super.onStop()
        Lock.onStop()
    }

    @Deprecated("Solo para la pantalla de bloqueo de Android 8–9.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (!Lock.onActivityResult(requestCode, resultCode)) {
            @Suppress("DEPRECATION")
            super.onActivityResult(requestCode, resultCode, data)
        }
    }
}

/**
 * Pestañas de abajo: Chat · Pantalla · Música · Atajos · Equipo · Ajustes, con íconos de trazo. AURA (Luces,
 * Enchufes, Tele y Cámaras, con ``auraBar`` arriba) no es una pestaña: se abre con su insignia del encabezado (``AuraBadge``).
 */
object Tabs {
    private data class Tab(val key: String, val label: String, val icon: Int, val target: Class<*>)

    private val items = listOf(
        Tab("chat", "Chat", R.drawable.ic_tab_chat, MainActivity::class.java),
        Tab("screen", "Pantalla", R.drawable.ic_tab_screen, ScreenActivity::class.java),
        Tab("music", "Música", R.drawable.ic_tab_music, MusicActivity::class.java),
        Tab("shortcuts", "Atajos", R.drawable.ic_tab_shortcuts, ShortcutsActivity::class.java),
        Tab("status", "Equipo", R.drawable.ic_tab_status, StatusActivity::class.java),
        Tab("settings", "Ajustes", R.drawable.ic_tab_settings, SettingsActivity::class.java),
    )

    fun bar(activity: Activity, current: String): LinearLayout {
        val bar = LinearLayout(activity).apply {
            orientation = LinearLayout.HORIZONTAL
            background = LayerDrawable(arrayOf(
                GradientDrawable().apply { setColor(activity.getColor(R.color.border)) },
                GradientDrawable().apply { setColor(activity.getColor(R.color.panel)) },
            )).apply { setLayerInset(1, 0, activity.dp(1), 0, 0) }
        }
        for (tab in items) {
            val selected = tab.key == current
            val color = activity.getColor(if (selected) R.color.cyan else R.color.muted)
            val item = LinearLayout(activity).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                contentDescription = tab.label
                setPadding(0, 0, 0, activity.dp(6))
                if (!selected) {
                    background = RippleDrawable(ColorStateList.valueOf(activity.getColor(R.color.hover)), null, null)
                    setOnClickListener {
                        val target = if (tab.key != "aura") tab.target else when (
                            activity.getSharedPreferences("jarvis", Context.MODE_PRIVATE).getString("aura", "room")) {
                            "tv" -> TvActivity::class.java
                            "cameras" -> CamerasActivity::class.java
                            "plugs" -> PlugsActivity::class.java
                "energy" -> EnergyActivity::class.java
                            "lights" -> LightsActivity::class.java
                            else -> RoomActivity::class.java
                        }
                        activity.startActivity(Intent(activity, target)
                            .addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or Intent.FLAG_ACTIVITY_NO_ANIMATION))
                        @Suppress("DEPRECATION")
                        activity.overridePendingTransition(0, 0)
                    }
                }
            }
            // Línea de arriba: encendida en la pestaña actual.
            item.addView(View(activity).apply {
                setBackgroundColor(if (selected) color else 0)
            }, LinearLayout.LayoutParams(-1, activity.dp(2)))
            item.addView(activity.icon(tab.icon, color, 22).apply {
                (layoutParams as LinearLayout.LayoutParams).topMargin = activity.dp(7)
            })
            item.addView(TextView(activity).apply {
                text = tab.label
                gravity = Gravity.CENTER
                textSize = 10f  // 7 pestañas: «Pantalla» entra en pantallas de 360 dp
                maxLines = 1
                setTextColor(color)
                typeface = if (selected) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
                setPadding(0, activity.dp(3), 0, 0)
            })
            bar.addView(item, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
        return bar
    }
}

/**
 * Gráfico de línea de los últimos minutos (sin bibliotecas). ``limit`` dibuja una
 * línea roja punteada; los huecos (sin dato) cortan la línea.
 */
class ChartView(context: Context) : View(context) {
    private var values: List<Float?> = emptyList()
    private var maximum = 100f
    private var limit: Float? = null
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(2).toFloat()
        color = context.getColor(R.color.cyan)
    }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = context.getColor(R.color.cyan_dark)
    }
    private val danger = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(1).toFloat()
        color = context.getColor(R.color.error)
        pathEffect = DashPathEffect(floatArrayOf(10f, 8f), 0f)
    }
    private val grid = Paint().apply { color = context.getColor(R.color.border) }

    fun setData(values: List<Float?>, maximum: Float, limit: Float? = null, color: Int? = null) {
        this.values = values
        this.maximum = maxOf(maximum, values.filterNotNull().maxOrNull() ?: 0f, 1f)
        this.limit = limit
        if (color != null) line.color = color
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        canvas.drawLine(0f, h - 1, w, h - 1, grid)
        limit?.let {
            val y = h - h * (it / maximum)
            canvas.drawLine(0f, y, w, y, danger)
        }
        if (values.size < 2) return
        val step = w / (values.size - 1)
        val path = Path()
        val area = Path()
        var open = false
        var startX = 0f
        var lastX = 0f
        for ((i, value) in values.withIndex()) {
            val x = i * step
            if (value == null) {
                if (open) {
                    area.lineTo(lastX, h)
                    area.lineTo(startX, h)
                    area.close()
                }
                open = false
                continue
            }
            val y = h - h * (value / maximum).coerceIn(0f, 1f)
            if (!open) {
                path.moveTo(x, y)
                area.moveTo(x, h)
                area.lineTo(x, y)
                startX = x
                open = true
            } else {
                path.lineTo(x, y)
                area.lineTo(x, y)
            }
            lastX = x
        }
        if (open) {
            area.lineTo(lastX, h)
            area.lineTo(startX, h)
            area.close()
        }
        canvas.drawPath(area, fill)
        canvas.drawPath(path, line)
    }
}

/**
 * Una imagen a pantalla completa, sobre fondo negro: pellizcar para acercar, arrastrar para moverla y doble toque
 * para acercar o volver a encajar. Un toque, ✕ o «atrás» la cierran. ``extra``: un botón más abajo (p. ej. «▶ Clip»).
 * Devuelve la vista, para cambiarle la imagen después (la cámara en alta llega a los segundos).
 */
fun Activity.showPhoto(bitmap: android.graphics.Bitmap, extra: View? = null,
                       onClose: (() -> Unit)? = null): ZoomImageView {
    val dialog = android.app.Dialog(this, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
    val stage = android.widget.FrameLayout(this).apply { setBackgroundColor(android.graphics.Color.BLACK) }
    val view = ZoomImageView(this)
    view.zoom.onTap = { dialog.dismiss() }
    stage.addView(view, android.widget.FrameLayout.LayoutParams(-1, -1))
    stage.addView(TextView(this).apply {
        text = "✕"
        textSize = 22f
        setTextColor(getColor(R.color.text))
        setPadding(dp(18), dp(14), dp(18), dp(14))
        contentDescription = "Cerrar"
        setOnClickListener { dialog.dismiss() }
    }, android.widget.FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END))
    if (extra != null) {
        stage.addView(extra, android.widget.FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL)
            .apply { bottomMargin = dp(28) })
    }
    dialog.setOnDismissListener { onClose?.invoke() }
    dialog.setContentView(stage)
    dialog.show()
    view.post { view.setFrame(bitmap) }
    return view
}


/**
 * AURA, diseño «Consola» (2026-12-21, el mismo de la PC): un aro de segmentos, cada uno con su color, con un número y
 * una unidad en el centro. Luces: lo que está haciendo la luz; Enchufes: cuánto consume (los segmentos se llenan).
 */
class SegmentRing(context: Context, private val segments: Int = 16, private val gap: Float = 0.2f) : View(context) {
    private var colors = intArrayOf(context.getColor(R.color.border))
    private var big = ""
    private var small = ""
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val bigPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.text)
        textAlign = Paint.Align.CENTER
        typeface = headingFont()
    }
    private val smallPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.muted)
        textAlign = Paint.Align.CENTER
    }

    fun set(colors: IntArray, big: String = "", small: String = "") {
        this.colors = if (colors.isEmpty()) intArrayOf(context.getColor(R.color.border)) else colors
        this.big = big
        this.small = small
        contentDescription = listOf(big, small).filter { it.isNotEmpty() }.joinToString(" ")
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val size = minOf(width, height).toFloat()
        val stroke = size * 0.13f
        paint.strokeWidth = stroke
        val left = (width - size) / 2 + stroke / 2
        val top = (height - size) / 2 + stroke / 2
        val box = android.graphics.RectF(left, top, left + size - stroke, top + size - stroke)
        val step = 360f / segments
        for (i in 0 until segments) {
            paint.color = colors[i * colors.size / segments]
            canvas.drawArc(box, -90f + i * step, step * (1 - gap), false, paint)
        }
        if (big.isNotEmpty()) {
            bigPaint.textSize = size * if (small.isEmpty()) 0.26f else 0.24f
            val y = height / 2f + if (small.isEmpty()) bigPaint.textSize * 0.35f else 0f
            canvas.drawText(big, width / 2f, y, bigPaint)
        }
        if (small.isNotEmpty()) {
            smallPaint.textSize = size * 0.1f
            canvas.drawText(small, width / 2f, height / 2f + size * 0.17f, smallPaint)
        }
    }
}

/** Interruptor redondeado; ``on == null`` = sin respuesta (gris, sin acción). */
class SwitchView(context: Context, private val on: Boolean?, onClick: (View) -> Unit) : View(context) {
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
        canvas.drawRoundRect(android.graphics.RectF(0f, 0f, width.toFloat(), h), h / 2, h / 2, track)
        val x = if (on == true) width - h / 2 else h / 2
        canvas.drawCircle(x, h / 2, h / 2 - h * 0.14f, knob)
    }
}

/** Una fila de la lista de la Consola: el aro, el nombre, cómo está y el interruptor; tocarla la elige. */
fun Activity.consolaRow(ring: View, name: String, detail: String, chosen: Boolean, switch: View, onSelect: () -> Unit): LinearLayout =
    LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        background = touchable(getColor(if (chosen) R.color.panel_light else R.color.panel),
            getColor(if (chosen) R.color.cyan else R.color.border), 14)
        setPadding(dp(12), dp(10), dp(12), dp(10))
        isClickable = true
        setOnClickListener { onSelect() }
        addView(ring, LinearLayout.LayoutParams(dp(40), dp(40)))
        val texts = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        texts.addView(TextView(context).apply {
            text = name
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            setTextColor(getColor(R.color.text))
        })
        texts.addView(TextView(context).apply {
            text = detail
            textSize = 13f
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            setTextColor(getColor(R.color.muted))
        })
        addView(texts, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(12); marginEnd = dp(8) })
        addView(switch)
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) }
    }
