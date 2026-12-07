package com.jarvis.movil

import android.graphics.BitmapFactory
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/**
 * Detecciones de las cámaras (2026-12-07): las notificaciones de la campana de la PC, con su foto, en una
 * vista aparte del chat (como las burbujas de Jarvis). Se abre con la 🔔 de arriba del chat. Al abrirla
 * quedan leídas (también en la PC). GET /api/notifications, /api/notifications/image, POST …/read.
 */
class DetectionsActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var list: LinearLayout
    private val photos = HashMap<Int, android.graphics.Bitmap>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(LinearLayout(this).apply {
            setBackgroundColor(getColor(R.color.panel))
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), dp(10), dp(8), dp(10))
            addView(TextView(this@DetectionsActivity).apply {
                text = "←"
                textSize = 22f
                setTextColor(getColor(R.color.text))
                setPadding(dp(8), 0, dp(12), 0)
                contentDescription = "Volver al chat"
                setOnClickListener { finish() }
            })
            addView(TextView(this@DetectionsActivity).apply {
                text = "DETECCIONES"
                setTextColor(getColor(R.color.text))
                textSize = 16f
                typeface = headingFont()
                letterSpacing = 0.16f
            }, LinearLayout.LayoutParams(0, -2, 1f))
            addView(TextView(this@DetectionsActivity).apply {
                text = "⟳"
                textSize = 20f
                setTextColor(getColor(R.color.accent_light))
                setPadding(dp(12), 0, dp(12), 0)
                contentDescription = "Actualizar"
                setOnClickListener { load() }
            })
        })
        list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(16))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
    }

    override fun onStart() {
        super.onStart()
        load()
    }

    private fun load() {
        val client = jarvisApi() ?: return finish()
        if (list.childCount == 0) notice("Cargando…")
        thread {
            try {
                val answer = client.getJson("/api/notifications")
                ui.post { render(answer.optJSONArray("items") ?: JSONArray()) }
                if (answer.optInt("unread") > 0) client.postJson("/api/notifications/read", JSONObject())
            } catch (e: Exception) {
                ui.post {
                    list.removeAllViews()
                    notice((e as? ApiException)?.message ?: "No pude conectar con Jarvis.")
                }
            }
        }
    }

    private fun notice(text: String) {
        list.addView(TextView(this).apply {
            this.text = text
            setTextColor(getColor(R.color.muted))
            textSize = 14f
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(24), dp(12), dp(12))
        })
    }

    private fun render(items: JSONArray) {
        list.removeAllViews()
        if (items.length() == 0) {
            notice("No hay detecciones todavía. Cuando una cámara vea a alguien, aparece acá con su foto.")
            return
        }
        for (i in 0 until items.length()) addItem(items.getJSONObject(i))
    }

    /** Una burbuja como las de Jarvis en el chat: hora, texto y la foto (tocarla la agranda). */
    private fun addItem(item: JSONObject) {
        val alarm = item.optBoolean("alarm")
        val unread = !item.optBoolean("read")
        val bubble = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(getColor(R.color.panel_light))
                cornerRadius = dp(14).toFloat()
                setStroke(dp(1), getColor(when {
                    alarm -> R.color.error
                    unread -> R.color.border_strong
                    else -> R.color.border
                }))
            }
            setPadding(dp(14), dp(9), dp(14), dp(10))
        }
        val header = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        header.addView(TextView(this).apply {
            text = if (alarm) "ALERTA" else "CÁMARAS"
            setTextColor(getColor(if (alarm) R.color.error else R.color.violet))
            textSize = 10f
            typeface = headingFont()
            letterSpacing = 0.16f
        })
        header.addView(TextView(this).apply {
            text = time(item.optLong("ts"))
            setTextColor(getColor(R.color.muted))
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setPadding(dp(10), 0, 0, 0)
        })
        if (unread) header.addView(TextView(this).apply {
            text = "NUEVA"
            setTextColor(getColor(R.color.cyan))
            textSize = 10f
            typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            setPadding(dp(10), 0, 0, 0)
        })
        bubble.addView(header)
        bubble.addView(TextView(this).apply {
            text = item.optString("text")
            setTextColor(getColor(R.color.text))
            textSize = 16f
            setLineSpacing(dp(2).toFloat(), 1f)
            setTextIsSelectable(true)
        })
        if (item.optBoolean("image")) addPhoto(bubble, item.optInt("id"))
        list.addView(bubble, LinearLayout.LayoutParams(-1, -2).apply {
            topMargin = dp(5)
            bottomMargin = dp(5)
        })
    }

    private fun addPhoto(bubble: LinearLayout, id: Int) {
        val image = ImageView(this).apply {
            adjustViewBounds = true
            setPadding(0, dp(8), 0, 0)
        }
        bubble.addView(image)
        val cached = photos[id]
        if (cached != null) {
            show(image, cached)
            return
        }
        val client = jarvisApi() ?: return
        thread {
            try {
                val bytes = client.getBytes("/api/notifications/image?id=$id")
                val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return@thread
                ui.post {
                    photos[id] = bitmap
                    show(image, bitmap)
                }
            } catch (e: Exception) {
                ui.post { bubble.removeView(image) }  // la foto ya no está en la PC
            }
        }
    }

    private fun show(image: ImageView, bitmap: android.graphics.Bitmap) {
        image.setImageBitmap(bitmap)
        image.setOnClickListener { showPhoto(bitmap) }
    }

    /** «hoy 14:22», «ayer 09:05» o «04/12 18:30», como en la campana de la PC. */
    private fun time(ts: Long): String {
        val moment = Date(ts * 1000)
        val day = SimpleDateFormat("yyyyMMdd", Locale.ROOT)
        val hour = SimpleDateFormat("HH:mm", Locale.ROOT).format(moment)
        val now = System.currentTimeMillis()
        return when (day.format(moment)) {
            day.format(Date(now)) -> "hoy $hour"
            day.format(Date(now - 86_400_000L)) -> "ayer $hour"
            else -> SimpleDateFormat("dd/MM HH:mm", Locale.ROOT).format(moment)
        }
    }
}
