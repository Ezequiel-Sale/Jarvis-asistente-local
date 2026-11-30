package com.jarvis.movil

import android.app.AlertDialog
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.content.res.ColorStateList
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import kotlin.concurrent.thread

/** Pestaña «Ajustes»: lo que antes estaba en el menú ⋮ del chat. */
class SettingsActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private val prefs by lazy { getSharedPreferences("jarvis", MODE_PRIVATE) }
    private lateinit var list: LinearLayout
    private lateinit var lockSwitch: Switch
    private lateinit var wakeInfo: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("Ajustes"))
        list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(16))
        }
        root.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "settings"))
        setContentView(root)

        // Agrupados en secciones plegables (diseño «Jarvis móvil futurista»): se abre una a la vez.
        val voice = section("VOZ Y AVISOS", "Respuestas habladas, notificaciones, auriculares", open = true)
        toggle(voice, "Leer las respuestas en voz alta", "Con la misma voz de Piper que la PC.", "leer", false) { on ->
            if (!on) Speaker.stop()
        }

        val notices = voice
        toggle(notices, "Avisar con la app cerrada",
            "Respuestas, recordatorios, alertas del equipo y confirmaciones como notificación.", "avisos", true) { on ->
            if (on) JarvisService.start(this) else JarvisService.stop(this)
        }
        toggle(notices, "Hablar con el botón de los auriculares",
            "Un pitido: grabando. Dos: enviado. Si suena música, el botón es de la música.", "auriculares", true) {
            JarvisService.stop(this)
            JarvisService.start(this)
        }

        val security = section("SEGURIDAD", "Huella al abrir y en acciones de riesgo alto")
        lockSwitch = toggle(security, "Pedir huella al abrir",
            "También al volver tras 2 minutos fuera. Las acciones de riesgo alto siempre la piden.",
            "huella", true, save = false) { on ->
            Lock.authenticate(this, "Cambiar el bloqueo de Jarvis", "Confirma que eres tú",
                onSuccess = { prefs.edit().putBoolean("huella", on).apply() },
                onFail = { lockSwitch.isChecked = !on })
        }

        val wake = section("ENCENDER LA PC", "Wake-on-LAN, solo en casa")
        wakeInfo = info("")
        wake.addView(wakeInfo)
        wake.addView(action("Encender la PC", R.color.cyan) {
            thread {
                val message = Wake.send(this)
                ui.post { toast(message) }
            }
        })
        refreshWake(Wake.saved(this))
        jarvisApi()?.let { client ->
            thread {
                val data = Wake.refresh(this, client)
                if (data != null) ui.post { refreshWake(data) }
            }
        }

        val actions = section("JARVIS", "Tareas en curso y actualizaciones")
        actions.addView(action("Cancelar lo que está haciendo", R.color.violet) {
            val client = jarvisApi() ?: return@action
            thread {
                val error = try {
                    client.postJson("/api/cancel")
                    null
                } catch (e: Exception) {
                    "No pude conectar con Jarvis."
                }
                ui.post { toast(error ?: "Le pedí a Jarvis que cancele.") }
            }
        })
        actions.addView(action("Buscar actualización", R.color.cyan, primary = false) {
            jarvisApi()?.let { Updater(this, it).check(manual = true) }
        })

        // Fuera de las secciones: lo destructivo, en rojo, y la versión.
        list.addView(action("Desvincular este celular", R.color.error, primary = false) {
            AlertDialog.Builder(this)
                .setMessage("¿Desvincular este celular? Para volver a usarlo tendrás que vincularlo con un código nuevo.")
                .setPositiveButton("Desvincular") { _, _ -> unpair() }
                .setNegativeButton("Cancelar", null)
                .show()
        }, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(6) })
        list.addView(TextView(this).apply {
            text = "Versión ${version()}  ·  PC ${prefs.getString("base", "")}"
            setTextColor(getColor(R.color.muted))
            textSize = 11f
            gravity = Gravity.CENTER
            setPadding(0, dp(12), 0, 0)
        })
    }

    /** Datos guardados del encendido remoto y lo que falta configurar en la PC. */
    private fun refreshWake(data: org.json.JSONObject?) {
        if (data == null) {
            wakeInfo.text = "Abre la app con la PC encendida para guardar sus datos de encendido."
            return
        }
        val tips = data.optJSONArray("tips")
        wakeInfo.text = buildString {
            append("Solo en casa (mismo Wi-Fi que la PC). PC por ")
            append(if (data.optBoolean("wifi")) "Wi-Fi: despierta desde «suspender», no desde apagado." else "cable.")
            if (tips != null && tips.length() > 0) {
                append("\n\nFalta en la PC:")
                for (i in 0 until tips.length()) append("\n• ").append(tips.getString(i))
            } else append("\nLa PC está lista para encenderse a distancia.")
        }
    }

    /** Secciones abiertas o cerradas: al abrir una se cierran las otras. */
    private val sections = mutableListOf<(Boolean) -> Unit>()

    /**
     * Sección plegable: cabecera (sigla, título, resumen, flecha) y, debajo, el cuerpo que devuelve,
     * donde van los ajustes. El borde se enciende cuando está abierta.
     */
    private fun section(name: String, summary: String, open: Boolean = false): LinearLayout {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(62)
            setPadding(dp(14), dp(8), dp(12), dp(8))
            isClickable = true
            background = RippleDrawable(ColorStateList.valueOf(getColor(R.color.hover)), null, null)
        }
        val badge = monoLabel(name.filter { it.isLetter() }.take(2), getColor(R.color.muted), 12f).apply {
            gravity = Gravity.CENTER
            letterSpacing = 0.04f
        }
        head.addView(badge, LinearLayout.LayoutParams(dp(38), dp(38)))
        val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), 0, dp(8), 0) }
        texts.addView(monoLabel(name, getColor(R.color.text), 14f).apply { letterSpacing = 0.12f })
        texts.addView(TextView(this).apply { text = summary; setTextColor(getColor(R.color.muted)); textSize = 12f })
        head.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
        val arrow = icon(R.drawable.ic_chevron, getColor(R.color.muted), 18)
        head.addView(arrow)
        box.addView(head)
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), 0, dp(14), dp(12))
        }
        box.addView(body)

        fun paint(expanded: Boolean) {
            body.visibility = if (expanded) View.VISIBLE else View.GONE
            arrow.rotation = if (expanded) 180f else 0f
            box.background = rounded(getColor(R.color.panel), getColor(if (expanded) R.color.border_strong else R.color.border))
            badge.background = rounded(getColor(if (expanded) R.color.cyan_dark else R.color.panel_light),
                getColor(if (expanded) R.color.cyan else R.color.border))
            badge.setTextColor(getColor(if (expanded) R.color.accent_light else R.color.muted))
        }
        sections.add(::paint)
        head.setOnClickListener {
            val expand = body.visibility != View.VISIBLE
            sections.forEach { it(false) }
            paint(expand)
        }
        paint(open)
        list.addView(box, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
        return body
    }

    private fun toggle(
        parent: LinearLayout, title: String, hint: String, key: String, default: Boolean,
        save: Boolean = true, onChange: (Boolean) -> Unit,
    ): Switch {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(10), 0, dp(10))
        }
        val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        texts.addView(TextView(this).apply { text = title; setTextColor(getColor(R.color.text)); textSize = 15f })
        texts.addView(TextView(this).apply { text = hint; setTextColor(getColor(R.color.muted)); textSize = 12f })
        row.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
        val switch = Switch(this).apply {
            isChecked = prefs.getBoolean(key, default)
            val states = arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf())
            thumbTintList = ColorStateList(states, intArrayOf(getColor(R.color.cyan), getColor(R.color.muted)))
            trackTintList = ColorStateList(states, intArrayOf(getColor(R.color.cyan_dark), getColor(R.color.border)))
            setOnCheckedChangeListener { button, on ->
                if (!button.isPressed) return@setOnCheckedChangeListener  // cambios hechos por código
                if (save) prefs.edit().putBoolean(key, on).apply()
                onChange(on)
            }
        }
        row.addView(switch)
        parent.addView(row)
        return switch
    }

    private fun info(text: String): TextView = TextView(this).apply {
        this.text = text
        setTextColor(getColor(R.color.muted))
        textSize = 12f
        setPadding(0, 0, 0, dp(6))
    }

    private fun action(text: String, color: Int, primary: Boolean = true, onClick: () -> Unit): Button = Button(this).apply {
        this.text = text
        neon(primary, color)
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
    }

    private fun version(): String {
        val info = packageManager.getPackageInfo(packageName, 0)
        val code = if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else @Suppress("DEPRECATION") info.versionCode.toLong()
        return "${info.versionName} ($code)"
    }

    private fun unpair() {
        prefs.edit().remove("token").apply()
        JarvisService.stop(this)
        Speaker.stop()
        startActivity(Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        finish()
    }

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()
}
