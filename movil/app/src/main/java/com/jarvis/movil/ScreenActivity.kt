package com.jarvis.movil

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.SharedPreferences
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.text.SpannableString
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.graphics.SurfaceTexture
import android.view.Surface
import android.view.TextureView
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.content.Intent
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicLong
import kotlin.concurrent.thread

/**
 * Pantallas de la PC en vivo (solo ver) y una caja para darle órdenes a Jarvis sobre
 * lo que se ve. Pide capturas JPEG seguidas a /api/screen; no es vídeo, son unos
 * cuadros por segundo. La respuesta de Jarvis aparece debajo de la imagen.
 *
 * Calidad: AUTO (60 FPS con Wi-Fi, AHORRO con datos móviles), 60 FPS y 30 FPS
 * (vídeo H.264 de /api/video, decodificado por hardware), FLUIDO (imágenes, el
 * siguiente cuadro apenas llega el anterior), HD (~4 por segundo) o AHORRO (~2).
 * «TODOS» y los celulares o PCs donde el vídeo falla usan FLUIDO.
 *
 * En vertical, como el diseño «Jarvis móvil futurista»: monitores, vídeo, calidad y tarjetas
 * Touchpad (pide el control a la PC: riesgo alto, se aprueba con huella), «¿Qué es esto?»
 * (marcar una zona y preguntar), Teclado y Pantalla completa; el audio de la PC (solo con
 * vídeo) se activa en el encabezado. En horizontal el vídeo ocupa toda la pantalla.
 * El puntero de la PC se dibuja encima (OverlayView).
 */
class ScreenActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var screenRoot: FrameLayout
    private lateinit var image: ZoomImageView
    private lateinit var video: ZoomTextureView

    @Volatile
    private var videoSurface: Surface? = null

    @Volatile
    private var videoFailed = false
    private lateinit var topBar: LinearLayout
    private lateinit var monitors: LinearLayout
    private lateinit var quality: TextView
    private lateinit var info: TextView
    private lateinit var bottom: LinearLayout
    private lateinit var reply: TextView
    private lateinit var input: EditText
    private lateinit var mic: Button
    private lateinit var overlay: OverlayView
    private lateinit var selectChip: View
    private lateinit var padChip: View
    private lateinit var audioChip: TextView
    private lateinit var keys: LinearLayout
    private lateinit var handle: TextView
    private var keysWanted = false

    /** En pantalla completa las barras se ocultan solas (2026-12-15, pedido del usuario: tapaban el vídeo). */
    private val hideBars = Runnable { setBars(false) }
    private val BARS_MS = 3500L
    private var sender: TouchpadSender? = null
    private var touchpadOn = false

    @Volatile
    private var audioOn = false

    private val ui = Handler(Looper.getMainLooper())
    private var recorder: Recorder? = null
    private var question: AlertDialog? = null
    private var questionId: String? = null

    /** Las preguntas abiertas en la PC, de la más vieja a la más nueva; se muestran de a una. */
    private var asking = emptyList<JSONObject>()
    private val answered = HashSet<String>()

    /** La pregunta que está pidiendo la huella: mientras tanto, las demás esperan. */
    private var authenticating: String? = null

    @Volatile
    private var generation = 0

    @Volatile
    private var monitor = 0

    /** fps > 0: vídeo; si no, imágenes JPEG con esa calidad y pausa. */
    private class Quality(val name: String, val width: Int, val jpeg: Int, val intervalMs: Long, val fps: Int = 0)

    private val video60 = Quality("60 FPS", 1920, 0, 0, fps = 60)
    private val video30 = Quality("30 FPS", 1920, 0, 0, fps = 30)
    private val fluid = Quality("FLUIDO", 1600, 55, 0)
    private val hd = Quality("HD", 1600, 60, 250)
    private val economy = Quality("AHORRO", 960, 40, 500)
    private val modes = listOf("AUTO", "60 FPS", "30 FPS", "FLUIDO", "HD", "AHORRO")

    @Volatile
    private var mode = "AUTO"

    @Volatile
    private var onWifi = false

    private fun api(): Api? {
        val base = prefs.getString("base", null)
        val token = prefs.getString("token", null)
        return if (base.isNullOrEmpty() || token.isNullOrEmpty()) null else Api(base, token)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    // --- Interfaz -----------------------------------------------------------------

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("jarvis", MODE_PRIVATE)
        monitor = prefs.getInt("pantalla", -1)
        mode = prefs.getString("pantalla_calidad", "AUTO")?.takeIf { it in modes } ?: "AUTO"
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        // El vídeo, la imagen y la capa de toques viven en el «escenario» (stage). En vertical va
        // dentro del panel del diseño «Jarvis móvil futurista» (monitores, calidad, tarjetas,
        // órdenes y pestañas); en horizontal, o con «Pantalla completa», ocupa toda la pantalla.
        stage = AspectFrame(this).apply {
            background = rounded(getColor(R.color.panel_light), getColor(R.color.border_strong))
            clipToOutline = true
        }
        // El vídeo queda siempre debajo (una TextureView oculta no crea su superficie);
        // en modo vídeo se quita la imagen de encima.
        video = ZoomTextureView(this)
        video.zoom.onTap = { toggleBars() }
        video.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) {
                videoSurface = Surface(texture)
            }

            override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {}

            override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean {
                videoSurface = null
                return true
            }

            override fun onSurfaceTextureUpdated(texture: SurfaceTexture) {}
        }
        stage.addView(video, FrameLayout.LayoutParams(-1, -1))
        image = ZoomImageView(this)
        image.zoom.onTap = { toggleBars() }
        stage.addView(image, FrameLayout.LayoutParams(-1, -1))
        overlay = OverlayView(this).apply { zoom = image.zoom }
        image.zoom.onChange = { overlay.invalidate() }
        video.zoom.onChange = { overlay.invalidate() }
        overlay.onSelected = { x, y, w, h -> askAboutZone(x, y, w, h) }
        stage.addView(overlay, FrameLayout.LayoutParams(-1, -1))
        brackets = Brackets(this)
        stage.addView(brackets, FrameLayout.LayoutParams(-1, -1))
        info = TextView(this).apply {
            setTextColor(getColor(R.color.muted))
            textSize = 11f
            setPadding(dp(8), dp(3), dp(8), dp(3))
            background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(0x99000000.toInt()) }
        }
        stage.addView(info, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END).apply { setMargins(dp(8), dp(8), dp(8), 0) })
        quality = TextView(this).apply {  // «AUTO · 60 FPS · AUDIO», abajo en el centro
            setTextColor(getColor(R.color.accent_light))
            textSize = 11f
            typeface = headingFont()
            letterSpacing = 0.06f
            setPadding(dp(10), dp(3), dp(10), dp(3))
            background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(0xCC05070C.toInt()) }
        }
        stage.addView(quality, FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply {
            bottomMargin = dp(10)
        })

        // --- Vertical: el panel del diseño ---
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        audioOn = prefs.getBoolean("pantalla_audio", false)
        audioChip = TextView(this).apply { setOnClickListener { toggleAudio() } }
        refreshAudioChip()
        val live = statusPill("").apply {
            text = SpannableString("●  EN VIVO").apply {
                setSpan(ForegroundColorSpan(getColor(R.color.error)), 0, 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            setTextColor(getColor(R.color.text))
        }
        panel.addView(header("Pantalla", audioChip, live))
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(12))
        }
        panel.addView(ScrollView(this).apply { addView(body) }, LinearLayout.LayoutParams(-1, 0, 1f))

        monitors = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = rounded(getColor(R.color.panel), getColor(R.color.border))
            setPadding(dp(4), dp(4), dp(4), dp(4))
        }
        body.addView(monitors, LinearLayout.LayoutParams(-1, -2))
        stageSlot = FrameLayout(this)
        body.addView(stageSlot, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })

        val qualityRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        qualityRow.addView(monoLabel("CALIDAD", getColor(R.color.muted)), LinearLayout.LayoutParams(0, -2, 1f))
        qualityChips = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        qualityRow.addView(qualityChips)
        body.addView(qualityRow, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) })

        val grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val first = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val second = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        padChip = actionCard(R.drawable.ic_tab_screen, R.color.accent_light, "Touchpad", "Desactivado") { toggleTouchpad() }
        padSubtitle = (padChip as LinearLayout).getChildAt(2) as TextView
        selectChip = actionCard(R.drawable.ic_zone, R.color.violet, "¿Qué es esto?", "Marca una zona") { toggleSelect() }
        val keyboard = actionCard(R.drawable.ic_keyboard, R.color.cyan, "Teclado", "Escribe en la PC") {
            if (touchpadOn) typeOnPc() else toast("Activa el touchpad para escribir en la PC.")
        }
        val full = actionCard(R.drawable.ic_fullscreen, R.color.cyan, "Pantalla completa", "Girar a horizontal") {
            requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
        first.addView(padChip, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(10) })
        first.addView(selectChip, LinearLayout.LayoutParams(0, -2, 1f))
        second.addView(keyboard, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(10) })
        second.addView(full, LinearLayout.LayoutParams(0, -2, 1f))
        grid.addView(first)
        grid.addView(second, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        body.addView(grid, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) })

        reply = TextView(this).apply {
            setTextColor(getColor(R.color.text))
            textSize = 14f
            maxLines = 4
            visibility = View.GONE
            background = rounded(getColor(R.color.panel_light), getColor(R.color.border))
            setPadding(dp(12), dp(10), dp(12), dp(10))
            setOnClickListener { maxLines = if (maxLines == 4) 30 else 4 }
        }
        body.addView(reply, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })

        keys = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            visibility = View.GONE
            setPadding(0, 0, 0, dp(6))
        }
        for ((label, action) in listOf("⌨" to "type", "⏎" to "enter", "⌫" to "backspace", "Esc" to "esc",
            "Tab" to "tab", "Alt+Tab" to "alttab", "⊞" to "win")) {
            keys.addView(chip(label, R.color.cyan) {
                if (action == "type") typeOnPc() else sender?.key(action)
                if (landscape) setBars(true)  // usándolas, no se van
            }.apply { background = rounded(getColor(R.color.panel_light), getColor(R.color.border)); gravity = Gravity.CENTER },
                LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(3) })
        }

        bottom = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.panel))
            setPadding(dp(12), dp(10), dp(12), dp(10))
        }
        keysSlot = FrameLayout(this)
        bottom.addView(keysSlot)
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        input = EditText(this).apply {
            hint = "Ordena algo sobre esta pantalla…"
            setHintTextColor(getColor(R.color.muted))
            setTextColor(getColor(R.color.text))
            textSize = 15f
            maxLines = 3
            imeOptions = EditorInfo.IME_ACTION_SEND
            setBackgroundResource(R.drawable.bg_input)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            minHeight = dp(48)
            setOnEditorActionListener { _, action, _ ->
                if (action == EditorInfo.IME_ACTION_SEND) { send(); true } else false
            }
        }
        row.addView(input, LinearLayout.LayoutParams(0, -2, 1f))
        mic = button("") { toggleMic() }.apply { iconButton(R.drawable.ic_mic) }
        row.addView(mic, LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginStart = dp(8) })
        row.addView(button("") { send() }.apply { iconButton(R.drawable.ic_send, primary = true) },
            LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginStart = dp(6) })
        bottom.addView(row)
        panel.addView(bottom)
        panel.addView(Tabs.bar(this, "screen"))

        // --- Horizontal: solo el vídeo, con una barra que se oculta al tocar ---
        fullscreen = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(0xE60A0F1A.toInt())
            setPadding(dp(6), dp(4), dp(10), dp(4))
        }
        topBar.addView(chip("", R.color.text) { exitFullscreen() }.apply {
            contentDescription = "Salir de pantalla completa"
            centerIcon(R.drawable.ic_close, getColor(R.color.text))
            minWidth = dp(48)
            minHeight = dp(44)
        })
        fullTitle = monoLabel("", getColor(R.color.accent_light), 12f)
        topBar.addView(fullTitle, LinearLayout.LayoutParams(0, -2, 1f))
        fullKeysSlot = FrameLayout(this)
        // Con las barras ocultas, un botoncito en la esquina las vuelve a mostrar (con el touchpad, el toque es un clic
        // en la PC y no sirve para eso).
        handle = TextView(this).apply {
            contentDescription = "Mostrar los controles"
            centerIcon(R.drawable.ic_menu, getColor(R.color.accent_light), 20)
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(0x9905070C.toInt()) }
            alpha = 0.7f
            visibility = View.GONE
            setOnClickListener { setBars(true) }
        }

        screenRoot = FrameLayout(this).apply { setBackgroundColor(getColor(R.color.bg)) }
        setContentView(screenRoot)
        applyLayout(resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE)
        refreshQuality()
    }

    // --- Vertical y pantalla completa ---------------------------------------------------

    private lateinit var stage: AspectFrame
    private lateinit var brackets: View
    private lateinit var panel: LinearLayout
    private lateinit var fullscreen: FrameLayout
    private lateinit var stageSlot: FrameLayout
    private lateinit var keysSlot: FrameLayout
    private lateinit var fullKeysSlot: FrameLayout
    private lateinit var qualityChips: LinearLayout
    private lateinit var padSubtitle: TextView
    private lateinit var fullTitle: TextView
    private var landscape = false

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applyLayout(newConfig.orientation == Configuration.ORIENTATION_LANDSCAPE)
    }

    /** Pasa el escenario (vídeo) y las teclas del touchpad al panel vertical o a la pantalla completa. */
    private fun applyLayout(wide: Boolean) {
        landscape = wide
        (stage.parent as? ViewGroup)?.removeView(stage)
        (keys.parent as? ViewGroup)?.removeView(keys)
        screenRoot.removeAllViews()
        if (wide) {
            stage.fixedRatio = false
            stage.background = null
            brackets.visibility = View.GONE
            fullscreen.removeAllViews()
            fullscreen.addView(stage, FrameLayout.LayoutParams(-1, -1))
            fullscreen.addView(topBar, FrameLayout.LayoutParams(-1, -2, Gravity.TOP))
            fullscreen.addView(keys, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM).apply {
                setMargins(dp(8), 0, dp(8), dp(8))
            })
            (handle.parent as? ViewGroup)?.removeView(handle)
            fullscreen.addView(handle, FrameLayout.LayoutParams(dp(40), dp(40), Gravity.TOP or Gravity.START).apply {
                setMargins(dp(10), dp(10), 0, 0)
            })
            screenRoot.addView(fullscreen, FrameLayout.LayoutParams(-1, -1))
            systemBars(false)
            setBars(true)
        } else {
            stage.fixedRatio = true
            stage.background = rounded(getColor(R.color.panel_light), getColor(R.color.border_strong))
            brackets.visibility = View.VISIBLE
            stageSlot.addView(stage, FrameLayout.LayoutParams(-1, -2))
            keysSlot.addView(keys, FrameLayout.LayoutParams(-1, -2))
            screenRoot.addView(panel, FrameLayout.LayoutParams(-1, -1))
            systemBars(true)
            ui.removeCallbacks(hideBars)
            info.visibility = View.VISIBLE
            quality.visibility = View.VISIBLE
            keys.visibility = if (keysWanted) View.VISIBLE else View.GONE
        }
    }

    private fun exitFullscreen() {
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
    }

    @Suppress("DEPRECATION")
    private fun systemBars(show: Boolean) {
        if (Build.VERSION.SDK_INT >= 30) {
            val controller = window.insetsController ?: return
            if (show) controller.show(WindowInsets.Type.systemBars())
            else {
                controller.hide(WindowInsets.Type.systemBars())
                controller.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            window.decorView.systemUiVisibility = if (show) 0 else
                (View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY)
        }
    }

    /** Tarjeta de acción del diseño: ícono, título y una línea debajo; se enciende si está activa. */
    private fun actionCard(icon: Int, iconColor: Int, title: String, subtitle: String, action: () -> Unit): View =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            minimumHeight = dp(92)
            setPadding(dp(14), dp(14), dp(14), dp(12))
            isClickable = true
            setOnClickListener { action() }
            addView(View(this@ScreenActivity).apply { centerIcon(icon, getColor(iconColor), 22) },
                LinearLayout.LayoutParams(dp(24), dp(24)))
            addView(TextView(this@ScreenActivity).apply {
                text = title
                textSize = 15f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(getColor(R.color.text))
                setPadding(0, dp(10), 0, dp(2))
            })
            addView(TextView(this@ScreenActivity).apply {
                text = subtitle
                textSize = 12f
                setTextColor(getColor(R.color.muted))
            })
            paintCard(this, false, R.color.cyan)
        }

    private fun paintCard(card: View, active: Boolean, accent: Int) {
        card.background = if (active) touchable(getColor(if (accent == R.color.violet) R.color.violet_dark else R.color.cyan_dark),
            getColor(accent)) else touchable(getColor(R.color.panel), getColor(R.color.border))
    }

    /** Las cuatro calidades del diseño (Auto, Baja, Media, Alta) sobre los modos de siempre. */
    private val qualityOptions = listOf("Auto" to "AUTO", "Baja" to "AHORRO", "Media" to "30 FPS", "Alta" to "60 FPS")

    private fun showQualityChips() {
        qualityChips.removeAllViews()
        for ((label, value) in qualityOptions) {
            val selected = mode == value
            qualityChips.addView(TextView(this).apply {
                text = label
                textSize = 12f
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.CENTER
                minWidth = dp(52)
                setPadding(dp(12), 0, dp(12), 0)
                setTextColor(getColor(if (selected) R.color.bg else R.color.text))
                background = GradientDrawable().apply {
                    cornerRadius = dp(18).toFloat()
                    if (selected) setColor(getColor(R.color.cyan)) else setStroke(dp(1), getColor(R.color.border_strong))
                }
                setOnClickListener {
                    mode = value
                    prefs.edit().putString("pantalla_calidad", mode).apply()
                    refreshQuality()
                }
            }, LinearLayout.LayoutParams(-2, dp(36)).apply { marginStart = dp(6) })
        }
    }

    private fun chip(text: String, color: Int, action: () -> Unit): TextView = TextView(this).apply {
        this.text = text
        setTextColor(getColor(color))
        textSize = 13f
        typeface = headingFont()
        letterSpacing = 0.08f
        setPadding(dp(12), dp(10), dp(12), dp(10))
        setOnClickListener { action() }
    }

    private fun button(text: String, action: () -> Unit): Button = Button(this).apply {
        this.text = text
        textSize = 18f
        setTextColor(getColor(R.color.bg))
        backgroundTintList = getColorStateList(R.color.cyan)
        setPadding(0, 0, 0, 0)
        setOnClickListener { action() }
    }

    /** En pantalla completa, un toque muestra u oculta la barra de arriba, los datos del vídeo y las teclas. */
    private fun toggleBars() {
        if (!landscape) return
        setBars(topBar.visibility != View.VISIBLE)
    }

    /** Muestra u oculta los controles de la pantalla completa; a la vista, se van solos a los ``BARS_MS``. */
    private fun setBars(show: Boolean) {
        ui.removeCallbacks(hideBars)
        if (!landscape) return
        val state = if (show) View.VISIBLE else View.GONE
        topBar.visibility = state
        info.visibility = state
        quality.visibility = state
        keys.visibility = if (show && keysWanted) View.VISIBLE else View.GONE
        handle.visibility = if (show) View.GONE else View.VISIBLE
        if (show) ui.postDelayed(hideBars, BARS_MS)
    }

    // --- Puntero, «¿Qué es esto?», touchpad y audio -------------------------------------

    private fun parseCursor(header: String?): Pair<Float, Float>? {
        val parts = header?.split(",") ?: return null
        if (parts.size != 2) return null
        val x = parts[0].toFloatOrNull() ?: return null
        val y = parts[1].toFloatOrNull() ?: return null
        return x to y
    }

    private fun toggleSelect() {
        if (overlay.mode == OverlayView.Mode.SELECT) {
            overlay.mode = if (touchpadOn) OverlayView.Mode.TOUCHPAD else OverlayView.Mode.NONE
            paintCard(selectChip, false, R.color.violet)
            return
        }
        overlay.mode = OverlayView.Mode.SELECT
        paintCard(selectChip, true, R.color.violet)
        showReply("Marca con el dedo la zona sobre la que quieres preguntar.")
    }

    private fun askAboutZone(x: Float, y: Float, w: Float, h: Float) {
        val field = EditText(this).apply {
            setText("¿Qué es esto?")
            selectAll()
        }
        AlertDialog.Builder(this)
            .setTitle("Preguntar sobre la zona")
            .setView(field)
            .setPositiveButton("Preguntar") { _, _ ->
                val client = api() ?: return@setPositiveButton
                val body = JSONObject().put("n", monitor).put("x", x).put("y", y).put("w", w).put("h", h)
                    .put("question", field.text.toString())
                showReply("Analizando la zona… (puede tardar un poco)")
                thread {
                    try {
                        client.postJson("/api/vision", body)
                    } catch (e: Exception) {
                        ui.post { toast(e.message ?: "No pude enviar la zona.") }
                    }
                }
            }
            .setNegativeButton("Cancelar", null)
            .setOnDismissListener { if (overlay.mode == OverlayView.Mode.SELECT) toggleSelect() }
            .show()
    }

    /** Pide el control a la PC; se activa cuando llega el evento «control» (tras aprobarlo). */
    private fun toggleTouchpad() {
        val client = api() ?: return
        val on = !touchpadOn
        if (!on) setTouchpad(false)
        // Si se pudo tocar el botón, no hay ninguna huella a la vista: nada de antes puede trabar este pedido.
        Lock.cancel()
        authenticating = null
        answered.clear()
        thread {
            try {
                val reply = client.postJson("/api/control", JSONObject().put("on", on))
                ui.post {
                    when {
                        reply.optBoolean("active") -> setTouchpad(true)
                        reply.optBoolean("pending") ->
                            showReply("Esperando que apruebes el control (en la PC o aquí con tu huella)…")
                    }
                }
            } catch (e: Exception) {
                ui.post { toast(e.message ?: "No pude pedir el control.") }
            }
        }
    }

    private fun setTouchpad(on: Boolean) {
        if (on == touchpadOn) return
        touchpadOn = on
        if (on) {
            val client = api() ?: return
            sender = TouchpadSender(client) { message ->
                ui.post { if (touchpadOn) info.text = message }
            }
            overlay.touchpad = sender  // sin esto los gestos no llegaban a ningún lado
            overlay.mode = OverlayView.Mode.TOUCHPAD
            showReply("Touchpad activo: un dedo mueve, toque = clic, dos dedos = clic derecho o desplazar, " +
                "mantener = arrastrar.")
        } else {
            sender?.stop()
            sender = null
            overlay.touchpad = null
            if (overlay.mode == OverlayView.Mode.TOUCHPAD) overlay.mode = OverlayView.Mode.NONE
        }
        paintCard(padChip, on, R.color.violet)
        padSubtitle.text = if (on) "Activado · riesgo alto" else "Desactivado"
        keysWanted = on
        keys.visibility = if (on && (!landscape || topBar.visibility == View.VISIBLE)) View.VISIBLE else View.GONE
    }

    private fun typeOnPc() {
        val field = EditText(this).apply { hint = "Texto para escribir en la PC" }
        AlertDialog.Builder(this)
            .setTitle("Escribir en la PC")
            .setView(field)
            .setPositiveButton("Escribir") { _, _ -> sender?.text(field.text.toString()) }
            .setNeutralButton("Escribir y ⏎") { _, _ ->
                sender?.text(field.text.toString())
                sender?.key("enter")
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun toggleAudio() {
        audioOn = !audioOn
        prefs.edit().putBoolean("pantalla_audio", audioOn).apply()
        refreshAudioChip()
        refreshQuality()
        if (audioOn && effective().fps == 0) toast("El audio de la PC llega solo en los modos de vídeo (60 o 30 FPS).")
    }

    private fun refreshAudioChip() {
        audioChip.contentDescription = if (audioOn) "Quitar el audio de la PC" else "Escuchar el audio de la PC"
        audioChip.minWidth = dp(44)
        audioChip.minHeight = dp(44)
        audioChip.centerIcon(if (audioOn) R.drawable.ic_volume else R.drawable.ic_volume_off,
            getColor(if (audioOn) R.color.accent_light else R.color.muted))
    }

    private fun toggleQuality() {
        mode = modes[(modes.indexOf(mode) + 1) % modes.size]
        prefs.edit().putString("pantalla_calidad", mode).apply()
        refreshQuality()
    }

    private fun current(): Quality = when (mode) {
        "60 FPS" -> video60
        "30 FPS" -> video30
        "FLUIDO" -> fluid
        "HD" -> hd
        "AHORRO" -> economy
        else -> if (onWifi) video60 else economy
    }

    /** Lo que de verdad se usa: el vídeo es de un monitor a la vez y puede fallar. */
    private fun effective(): Quality {
        val wanted = current()
        return if (wanted.fps > 0 && (monitor == 0 || videoFailed)) fluid else wanted
    }

    private fun refreshQuality() {
        val used = effective()
        val text = when {
            mode == "AUTO" -> "AUTO · ${used.name}"
            used.name != mode -> "$mode → ${used.name}"
            else -> mode
        }
        quality.text = if (audioOn && used.fps > 0) "$text · AUDIO" else text
        fullTitle.text = monitorName
        showQualityChips()
    }

    private var monitorName = ""

    /**
     * Wi-Fi o cable: alguna red (que no sea la VPN de Tailscale) con internet.
     * Con Tailscale activo la red «activa» es la VPN, por eso se miran todas.
     */
    @Suppress("DEPRECATION")
    private fun detectWifi(): Boolean {
        val manager = getSystemService(ConnectivityManager::class.java) ?: return false
        return manager.allNetworks.any { network ->
            val caps = manager.getNetworkCapabilities(network) ?: return@any false
            !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) &&
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                    caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
        }
    }

    /** Selector de monitores del diseño: botones del mismo ancho; el elegido, con borde azul. */
    private fun showMonitors(list: List<Pair<Int, String>>) {
        monitors.removeAllViews()
        for ((number, name) in list) {
            val selected = number == monitor
            if (selected) monitorName = name
            monitors.addView(chip(name, if (selected) R.color.accent_light else R.color.muted) {
                monitor = number
                prefs.edit().putInt("pantalla", number).apply()
                showMonitors(list)
                refreshQuality()
            }.apply {
                gravity = Gravity.CENTER
                maxLines = 1
                textSize = if (list.size > 3) 11f else 13f
                setPadding(dp(4), dp(12), dp(4), dp(12))
                background = if (selected) rounded(getColor(R.color.cyan_dark), getColor(R.color.cyan)) else null
            }, LinearLayout.LayoutParams(0, -2, 1f))
        }
        refreshQuality()
    }

    // --- Ciclo de vida ------------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        Lock.onStart(this, screenRoot)
        val client = api() ?: return finish()
        val mine = ++generation
        info.text = "Conectando…"
        thread(name = "pantallas") { loadMonitors(client, mine) }
        thread(name = "eventos-pantalla") { pollEvents(client, mine) }
    }

    @Deprecated("Solo para la pantalla de bloqueo de Android 8–9.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (!Lock.onActivityResult(requestCode, resultCode)) {
            @Suppress("DEPRECATION")
            super.onActivityResult(requestCode, resultCode, data)
        }
    }

    override fun onStop() {
        super.onStop()
        Lock.onStop()
        if (touchpadOn) {  // al salir de la vista, la PC deja de estar controlada
            val client = api()
            setTouchpad(false)
            thread {
                try {
                    client?.postJson("/api/control", JSONObject().put("on", false))
                } catch (e: Exception) {
                }
            }
        }
        generation++
        recorder?.stop()
        recorder = null
        mic.iconButton(R.drawable.ic_mic)
    }

    override fun onDestroy() {
        super.onDestroy()
        question?.dismiss()
        question = null
    }

    private fun loadMonitors(client: Api, mine: Int) {
        try {
            val reply = client.getJson("/api/screens")
            if (!reply.optBoolean("allowed")) {
                ui.post { info.text = "Ver la pantalla está desactivado en los Ajustes de Jarvis (App del celular)." }
                return
            }
            val screens = reply.getJSONArray("screens")
            val list = ArrayList<Pair<Int, String>>()
            var primary = 0
            for (i in 0 until screens.length()) {
                val screen = screens.getJSONObject(i)
                val number = screen.getInt("number")
                if (screen.optBoolean("primary")) primary = number
                list.add(number to "MONITOR $number")
            }
            if (list.size > 1) list.add(0 to "TODOS")
            if (list.none { it.first == monitor }) monitor = if (primary != 0) primary else list.firstOrNull()?.first ?: 0
            ui.post { if (mine == generation) showMonitors(list) }
            // En FLUIDO un segundo pedido viaja por la red mientras la PC captura el siguiente.
            thread(name = "pantallas-2") { frames(client, mine, helper = true) }
            frames(client, mine, helper = false)
        } catch (e: ApiException) {
            ui.post { if (e.code == 401) finish() else info.text = e.message }
        } catch (e: Exception) {
            ui.post { info.text = "No pude conectar con la PC." }
        }
    }

    private val requested = AtomicLong()
    private var lastShown = 0L  // solo en el hilo de la interfaz
    private val stats = Any()
    private var statFrames = 0
    private var statKb = 0
    private var statSince = SystemClock.elapsedRealtime()

    /** Cuadros/s y KB/s cada 2 s (o null si aún no toca mostrarlo). */
    private fun countFrame(bytes: Int): String? = synchronized(stats) {
        statFrames++
        statKb += bytes / 1024
        val now = SystemClock.elapsedRealtime()
        if (now - statSince < 2000) return null
        val seconds = (now - statSince) / 1000.0
        val line = String.format("%.1f cuadros/s · %d KB/s", statFrames / seconds, (statKb / seconds).toInt())
        statFrames = 0
        statKb = 0
        statSince = now
        line
    }

    /**
     * Pide cuadros seguidos, al ritmo de la calidad elegida (y de la red, en AUTO).
     * El ayudante solo trabaja en FLUIDO; si un cuadro llega después de uno más
     * nuevo, se descarta.
     */
    private fun frames(client: Api, mine: Int, helper: Boolean) {
        var checked = 0L
        while (mine == generation) {
            val start = SystemClock.elapsedRealtime()
            if (!helper && start - checked > 5000) {  // la red puede cambiar mientras se mira
                checked = start
                val wifi = detectWifi()
                if (wifi != onWifi) {
                    onWifi = wifi
                    ui.post { refreshQuality() }
                }
            }
            val quality = effective()
            if (helper && (quality.intervalMs > 0 || quality.fps > 0)) {
                Thread.sleep(300)
                continue
            }
            if (quality.fps > 0) {
                playVideo(client, mine, quality)
                continue
            }
            if (image.visibility != View.VISIBLE) ui.post {
                image.visibility = View.VISIBLE
                overlay.zoom = image.zoom
            }
            val wide = if (monitor == 0) 1.6 else 1.0
            val width = (quality.width * wide).toInt()
            val seq = requested.incrementAndGet()
            try {
                val (bytes, cursorHeader) = client.getFrame("/api/screen?n=$monitor&w=$width&q=${quality.jpeg}")
                val pointer = parseCursor(cursorHeader)
                val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                val text = countFrame(bytes.size)
                ui.post {
                    if (mine == generation && bitmap != null && seq > lastShown) {
                        lastShown = seq
                        image.setFrame(bitmap)
                        overlay.cursor = pointer
                    }
                    if (mine == generation && text != null) info.text = text
                }
            } catch (e: ApiException) {
                if (e.code == 401) {
                    ui.post { finish() }
                    return
                }
                if (!helper) ui.post { if (mine == generation) info.text = e.message }
                Thread.sleep(2000)
            } catch (e: Exception) {
                if (!helper) ui.post { if (mine == generation) info.text = "Sin conexión con la PC; reintentando…" }
                Thread.sleep(2000)
            }
            val pause = quality.intervalMs - (SystemClock.elapsedRealtime() - start)
            if (pause > 0) Thread.sleep(pause)
        }
    }

    /** Vídeo hasta que cambie el monitor o la calidad, se cierre la vista o falle. */
    private fun playVideo(client: Api, mine: Int, quality: Quality) {
        val surface = videoSurface
        if (surface == null) {
            Thread.sleep(100)
            return
        }
        val wantedMonitor = monitor
        val wantedAudio = audioOn
        ui.post {
            if (mine == generation) {
                image.visibility = View.GONE
                overlay.zoom = video.zoom
            }
        }
        val player = VideoPlayer(
            client, surface,
            running = { mine == generation && monitor == wantedMonitor && effective() === quality &&
                videoSurface === surface && audioOn == wantedAudio },
            onSize = { w, h -> ui.post { video.zoom.setContentSize(w, h) } },
            onFrame = { bytes ->
                val text = countFrame(bytes)
                if (text != null) ui.post { if (mine == generation) info.text = text }
            },
            onCursor = { pointer -> ui.post { overlay.cursor = pointer } },
        )
        val kbps = if (quality.fps >= 60) 10000 else 8000
        try {
            val sound = if (wantedAudio) "&audio=1" else ""
            player.play("/api/video?n=$wantedMonitor&fps=${quality.fps}&w=${quality.width}&kbps=$kbps$sound",
                quality.width, quality.width * 9 / 16)
        } catch (e: ApiException) {
            when (e.code) {
                401 -> ui.post { finish() }
                400, 404, 501 -> {
                    videoFailed = true
                    ui.post { info.text = "Vídeo no disponible (${e.message}); uso imágenes."; refreshQuality() }
                }
                else -> {
                    ui.post { if (mine == generation) info.text = e.message }
                    Thread.sleep(2000)
                }
            }
        } catch (e: java.io.IOException) {
            if (mine == generation) {
                ui.post { info.text = "Se cortó el vídeo; reconectando…" }
                Thread.sleep(1000)
            }
        } catch (e: Exception) {  // el decodificador del teléfono no pudo
            if (mine == generation && videoSurface === surface) {
                videoFailed = true
                ui.post { info.text = "Este celular no pudo reproducir el vídeo; uso imágenes."; refreshQuality() }
            }
        }
    }

    // --- Respuestas de Jarvis -------------------------------------------------------------

    private fun pollEvents(client: Api, mine: Int) {
        var last = -1
        while (mine == generation) {
            try {
                val initial = last < 0
                val reply = client.getJson("/api/events?since=$last&wait=${if (initial) 0 else 25}", 40000)
                last = reply.getInt("last")
                val events = if (initial) JSONArray() else reply.getJSONArray("events")  // lo anterior ya se vio en el chat
                ui.post {
                    if (mine != generation) return@post
                    if (initial) setTouchpad(reply.optBoolean("control"))
                    for (i in 0 until events.length()) {
                        val event = events.getJSONObject(i)
                        val text = event.optString("text")
                        when (event.optString("type")) {
                            "live", "assistant", "notice" ->
                                if (text.isNotEmpty() && !event.optBoolean("camera")) showReply(text)
                            "control" -> setTouchpad(event.optBoolean("active"))
                        }
                    }
                    syncQuestions(reply.optJSONArray("questions"))
                }
            } catch (e: ApiException) {
                if (e.code == 401) return
                Thread.sleep(3000)
            } catch (e: Exception) {
                Thread.sleep(3000)
            }
        }
    }

    private fun showReply(text: String) {
        reply.text = text
        reply.visibility = View.VISIBLE
    }

    /**
     * Lo que la PC sigue esperando. Una pregunta nueva no tapa a la que se está respondiendo ni a su huella:
     * espera su turno (2026-12-24: la de una rutina dejaba sin poder aprobar el control del mouse).
     */
    private fun syncQuestions(open: JSONArray?) {
        asking = if (open == null) emptyList() else List(open.length()) { open.getJSONObject(it) }
        val ids = asking.map { it.optString("qid") }.toSet()
        answered.retainAll(ids)
        if (questionId != null && questionId !in ids) {  // se respondió en la PC, o venció
            question?.dismiss()
            question = null
            questionId = null
        }
        if (authenticating != null && authenticating !in ids) {
            authenticating = null
            Lock.cancel()
        }
        showNextQuestion()
    }

    private fun showNextQuestion() {
        if (question != null || authenticating != null || isFinishing || isDestroyed) return
        ask(asking.firstOrNull { it.optString("qid") !in answered } ?: return)
    }

    private fun answer(qid: String, approve: Boolean) {
        val client = api() ?: return
        answered += qid
        thread {
            try {
                client.postJson("/api/answer", JSONObject().put("qid", qid).put("approve", approve))
            } catch (e: Exception) {
                ui.post {
                    toast(if (e is ApiException) e.message ?: "No pude enviar la respuesta."
                          else "No pude enviar la respuesta: prueba otra vez.")
                    if (e !is ApiException) {  // sin conexión: la pregunta sigue abierta
                        answered -= qid
                        showNextQuestion()
                    }
                }
            }
        }
        showNextQuestion()
    }

    private fun ask(event: JSONObject) {
        val qid = event.optString("qid")
        questionId = qid
        question = AlertDialog.Builder(this)
            .setTitle("Jarvis pregunta")
            .setMessage(event.optString("text"))
            .setPositiveButton(event.optString("yes", "SÍ")) { _, _ ->
                question = null
                questionId = null
                if (event.optBoolean("high")) {
                    authenticating = qid
                    Lock.authenticate(this, "Confirmar acción", event.optString("text").take(120),
                        onSuccess = {
                            if (authenticating == qid) authenticating = null
                            answer(qid, true)
                        },
                        onFail = {  // cancelada o no reconocida: vuelve a preguntar
                            if (authenticating == qid) {
                                authenticating = null
                                showNextQuestion()
                            }
                        })
                } else answer(qid, true)
            }
            .setNegativeButton(event.optString("no", "NO")) { _, _ ->
                question = null
                questionId = null
                answer(qid, false)
            }
            .setCancelable(false)
            .show()
    }

    // --- Enviar órdenes -------------------------------------------------------------------

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    private fun send() {
        val text = input.text.toString().trim()
        val client = api()
        if (text.isEmpty() || client == null) return
        input.setText("")
        showReply("Enviado: $text")
        thread {
            try {
                client.postJson("/api/message", JSONObject().put("text", text))
            } catch (e: Exception) {
                val reason = if (e is ApiException) e.message else "No pude conectar con Jarvis."
                ui.post {
                    toast(reason ?: "No pude enviar el mensaje.")
                    if (input.text.isEmpty()) input.setText(text)
                }
            }
        }
    }

    private fun toggleMic() {
        val current = recorder
        if (current != null) {
            recorder = null
            mic.iconButton(R.drawable.ic_mic)
            val wav = current.stop()
            val client = api()
            if (wav == null || client == null) {
                toast("No se grabó nada.")
                return
            }
            showReply("Enviando audio…")
            thread {
                try {
                    client.postWav("/api/audio", wav)
                } catch (e: Exception) {
                    val reason = if (e is ApiException) e.message else "No pude enviar el audio."
                    ui.post { toast(reason ?: "No pude enviar el audio.") }
                }
            }
            return
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)
            return
        }
        val fresh = Recorder()
        if (!fresh.start()) {
            toast("No pude usar el micrófono.")
            return
        }
        recorder = fresh
        mic.iconButton(R.drawable.ic_stop, active = true)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 1 && grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) toggleMic()
    }
}
