package com.jarvis.movil

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.RemoteViews
import android.widget.Toast
import kotlin.concurrent.thread

/**
 * Widget de la pantalla principal (2026-12-16, pedido del usuario): un botón que enciende la PC con Wake-on-LAN.
 * Usa lo mismo que «Encender la PC» de Ajustes y de la notificación (`Wake.send`): los datos que la PC dio por
 * /api/wol mientras estaba encendida y el paquete mágico por la red de casa. El aviso sale como Toast y, unos
 * segundos, en el propio widget.
 */
class PcWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) = paint(context, null)

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_WAKE) return super.onReceive(context, intent)
        paint(context, "Enviando…")
        val pending = goAsync()
        thread(name = "widget-pc") {
            val message = Wake.send(context)
            val ok = message.startsWith("Señal enviada")
            val main = Handler(Looper.getMainLooper())
            main.post { Toast.makeText(context, message, Toast.LENGTH_LONG).show() }
            paint(context, if (ok) "Señal enviada" else "Ver aviso")
            Thread.sleep(RESTORE_MS)
            paint(context, null)
            pending.finish()
        }
    }

    companion object {
        const val ACTION_WAKE = "com.jarvis.movil.PC_ENCENDER"
        private const val RESTORE_MS = 4000L

        /** Pinta todos los widgets; ``notice`` reemplaza «Encender» mientras dura el envío. */
        fun paint(context: Context, notice: String?) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, PcWidget::class.java))
            if (ids.isEmpty()) return
            val views = RemoteViews(context.packageName, R.layout.widget_pc)
            views.setTextViewText(R.id.widget_pc_state, (notice ?: "Encender").uppercase())
            val tap = Intent(context, PcWidget::class.java).setAction(ACTION_WAKE)
            views.setOnClickPendingIntent(R.id.widget_pc_root, PendingIntent.getBroadcast(
                context, 1, tap, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            manager.updateAppWidget(ids, views)
        }
    }
}
