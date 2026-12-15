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
    addView(names, LinearLayout.LayoutParams(0, -2, 1f))
    for (view in trailing) addView(view)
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
 * Pestañas de abajo: Chat · Pantalla · Música · AURA · Atajos · Equipo · Ajustes, con íconos de trazo. AURA
 * (2026-12-15) reúne Luces, Tele y Cámaras (``auraBar`` arriba) y abre la última de las tres que se vio.
 */
object Tabs {
    private data class Tab(val key: String, val label: String, val icon: Int, val target: Class<*>)

    private val items = listOf(
        Tab("chat", "Chat", R.drawable.ic_tab_chat, MainActivity::class.java),
        Tab("screen", "Pantalla", R.drawable.ic_tab_screen, ScreenActivity::class.java),
        Tab("music", "Música", R.drawable.ic_tab_music, MusicActivity::class.java),
        Tab("aura", "AURA", R.drawable.ic_tab_aura, LightsActivity::class.java),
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
                            activity.getSharedPreferences("jarvis", Context.MODE_PRIVATE).getString("aura", "lights")) {
                            "tv" -> TvActivity::class.java
                            "cameras" -> CamerasActivity::class.java
                            else -> LightsActivity::class.java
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

