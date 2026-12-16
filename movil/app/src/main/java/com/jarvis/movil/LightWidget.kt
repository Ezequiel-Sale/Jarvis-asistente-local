package com.jarvis.movil

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Widget de la pantalla principal (2026-12-16, pedido del usuario): un botón que prende y apaga el foco del techo.
 * Usa la vinculación de la app (base y token) y la misma ruta que la pestaña Luces: POST /api/lights
 * {action: "toggle", light: <id>}. El foco es el primero que devuelve GET /api/lights (por ahora hay uno); su id,
 * nombre y estado quedan en las preferencias para pintar el widget sin esperar a la PC.
 */
class LightWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        paint(context, null)
        val pending = goAsync()
        thread(name = "widget-foco") {
            try {
                val client = context.jarvisApi() ?: return@thread paint(context, "Vinculá Jarvis")
                remember(context, client.getJson("/api/lights", 8000))
                paint(context, null)
            } catch (e: Exception) {
                paint(context, "Sin conexión")
            } finally {
                pending.finish()
            }
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_TOGGLE) return super.onReceive(context, intent)
        paint(context, "…")
        val pending = goAsync()
        thread(name = "widget-foco") {
            try {
                val client = context.jarvisApi() ?: return@thread paint(context, "Vinculá Jarvis")
                var id = prefs(context).getString(KEY_ID, null)
                if (id == null) {
                    remember(context, client.getJson("/api/lights", 8000))
                    id = prefs(context).getString(KEY_ID, null) ?: return@thread paint(context, "Sin focos")
                }
                val answer = client.postJson("/api/lights", JSONObject().put("action", "toggle").put("light", id), 9000)
                answer.optJSONObject("lights")?.let { remember(context, it) }
                paint(context, null)
            } catch (e: ApiException) {
                paint(context, "Falló")
            } catch (e: Exception) {
                paint(context, "Sin conexión")
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        const val ACTION_TOGGLE = "com.jarvis.movil.FOCO_TOGGLE"
        private const val KEY_ID = "widget_foco_id"
        private const val KEY_NAME = "widget_foco_nombre"
        private const val KEY_ON = "widget_foco_on"
        private const val KEY_COLOR = "widget_foco_color"

        private fun prefs(context: Context) = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

        /** Guarda el foco del widget (el que ya tenía, si sigue; si no, el primero) y su estado. */
        fun remember(context: Context, data: JSONObject) {
            val lights = data.optJSONArray("lights") ?: return
            if (lights.length() == 0) return
            val saved = prefs(context).getString(KEY_ID, null)
            val light = (0 until lights.length()).map { lights.getJSONObject(it) }
                .firstOrNull { it.optString("id") == saved } ?: lights.getJSONObject(0)
            val state = light.optJSONObject("state")
            prefs(context).edit()
                .putString(KEY_ID, light.optString("id"))
                .putString(KEY_NAME, light.optString("name").ifEmpty { "Foco" })
                .putBoolean(KEY_ON, state?.optBoolean("encendida") == true)
                .putString(KEY_COLOR, state?.optString("color")?.takeIf { it.startsWith("#") })
                .apply()
        }

        /** Pinta todos los widgets con lo guardado; ``notice`` reemplaza el nombre mientras dura una orden o un error. */
        fun paint(context: Context, notice: String?) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, LightWidget::class.java))
            if (ids.isEmpty()) return
            val p = prefs(context)
            val on = p.getBoolean(KEY_ON, false)
            val glow = if (on) {
                p.getString(KEY_COLOR, null)?.let { runCatching { android.graphics.Color.parseColor(it) }.getOrNull() }
                    ?: 0xFFFFD27A.toInt()
            } else context.getColor(R.color.muted)
            val views = RemoteViews(context.packageName, R.layout.widget_light)
            views.setInt(R.id.widget_bulb, "setColorFilter", glow)
            views.setInt(R.id.widget_root, "setBackgroundResource", if (on) R.drawable.bg_widget_on else R.drawable.bg_widget)
            views.setTextViewText(R.id.widget_name, notice ?: p.getString(KEY_NAME, "Foco"))
            views.setTextViewText(R.id.widget_state, if (on) "PRENDIDO" else "APAGADO")
            val tap = Intent(context, LightWidget::class.java).setAction(ACTION_TOGGLE)
            views.setOnClickPendingIntent(R.id.widget_root, PendingIntent.getBroadcast(
                context, 0, tap, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            manager.updateAppWidget(ids, views)
        }
    }
}
