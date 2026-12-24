package com.jarvis.movil

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import java.io.ByteArrayInputStream
import kotlin.concurrent.thread

/**
 * AURA → HABITACIÓN (2026-12-16): la habitación del usuario en 3D (three.js), la misma página que en la PC.
 *
 * La página vive en Jarvis (``aura3d/``): el WebView la pide a «https://aura.jarvis/…» y cada archivo se intercepta y
 * se trae de /api/aura3d/archivos/… con el token de la app (nada sale a internet). Cada 3 s, mientras está a la vista,
 * GET /api/aura3d/estado y se le pasa a ``window.aura.estado``. Tocar un aparato llama a ``AuraApp.abrir`` (interfaz de
 * JavaScript), que abre Luces, Enchufes, Tele o Cámaras (con esa cámara ampliada); mantener apretado el foco o el
 * enchufe llama a ``AuraApp.alternar``, que lo prende o apaga.
 */
class RoomActivity : JarvisActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private lateinit var web: WebView
    private lateinit var notice: TextView

    @Volatile
    private var generation = 0

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        getSharedPreferences("jarvis", MODE_PRIVATE).edit().putString("aura", "room").apply()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
            fitsSystemWindows = true
        }
        root.addView(header("AURA"))
        root.addView(auraBar(this, "room"))
        val box = FrameLayout(this)
        web = WebView(this).apply {
            setBackgroundColor(getColor(R.color.bg))
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.setSupportZoom(false)
            overScrollMode = View.OVER_SCROLL_NEVER
            addJavascriptInterface(Bridge(), "AuraApp")
            webViewClient = Loader()
        }
        box.addView(web, FrameLayout.LayoutParams(-1, -1))
        notice = TextView(this).apply {
            textSize = 13f
            setTextColor(getColor(R.color.error))
            setBackgroundColor(getColor(R.color.bg))  // tapa los botones de la vista: encima no se leía
            setPadding(dp(16), dp(12), dp(16), dp(12))
            visibility = View.GONE
        }
        box.addView(notice, FrameLayout.LayoutParams(-1, -2))
        root.addView(box, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(Tabs.bar(this, "aura"))
        setContentView(root)
        if (jarvisApi() == null) return finish()
        web.loadUrl("https://aura.jarvis/index.html")
    }

    override fun onStart() {
        super.onStart()
        web.onResume()
        val client = jarvisApi() ?: return
        val mine = ++generation
        thread(name = "habitacion") {
            while (mine == generation) {
                try {
                    val estado = client.getJson("/api/aura3d/estado", 20000).toString()
                    ui.post {
                        if (mine == generation) {
                            notice.visibility = View.GONE
                            web.evaluateJavascript("window.aura && window.aura.estado($estado)", null)
                        }
                    }
                } catch (e: Exception) {
                    ui.post { showNotice(e.message ?: "Sin conexión con la PC; reintentando…") }
                }
                Thread.sleep(3000)
            }
        }
    }

    override fun onStop() {
        super.onStop()
        generation++
        web.onPause() // quieta y oculta no dibuja
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }

    private fun showNotice(text: String) {
        notice.text = text
        notice.visibility = View.VISIBLE
    }

    /** Cada archivo de la página se trae de Jarvis con el token (la página nunca sale a internet). */
    private inner class Loader : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
            val url = request.url
            if (url.host != "aura.jarvis") return WebResourceResponse("text/plain", "utf-8", 404, "Fuera de la habitacion", emptyMap(), ByteArrayInputStream(ByteArray(0)))
            val path = url.path?.trimStart('/').orEmpty().ifEmpty { "index.html" }
            if (!Regex("[A-Za-z0-9_./-]{1,80}").matches(path) || ".." in path) return null
            if (path == "favicon.ico") return missing(404)  // el WebView lo pide solo; no es de la habitación
            val mime = when (path.substringAfterLast('.')) {
                "html" -> "text/html"
                "js" -> "text/javascript"
                "json" -> "application/json"
                else -> "text/plain"
            }
            return try {
                val bytes = jarvisApi()?.getBytes("/api/aura3d/archivos/$path", 20000) ?: return null
                WebResourceResponse(mime, "utf-8", ByteArrayInputStream(bytes))
            } catch (e: Exception) {
                // Solo avisa si falta algo de la página: un pedido de más no es un error de la habitación (2026-12-24).
                if (mime != "text/plain") ui.post { showNotice("No pude cargar la habitación: ${e.message ?: "sin conexión"}") }
                missing(502)
            }
        }

        private fun missing(code: Int) =
            WebResourceResponse("text/plain", "utf-8", code, "No disponible", emptyMap(), ByteArrayInputStream(ByteArray(0)))
    }

    /** Lo que la página puede pedirle a la app: abrir la vista de un aparato, o prender o apagar un foco o un enchufe
     *  (mantenerlo apretado; 2026-12-16). */
    private inner class Bridge {
        @JavascriptInterface
        fun alternar(fuente: String, clave: String) {
            val client = jarvisApi() ?: return
            val (ruta, campo) = when (fuente) {
                "luz" -> "/api/lights" to "light"
                "enchufe" -> "/api/plugs" to "plug"
                else -> return
            }
            thread {
                try {
                    val cuerpo = org.json.JSONObject().put("action", "toggle")
                    if (clave.isNotEmpty()) cuerpo.put(campo, clave.take(60))
                    client.postJson(ruta, cuerpo, 30000)
                } catch (e: Exception) {
                    ui.post { showNotice(e.message ?: "No pude hablar con Jarvis.") }
                }
            }
        }

        @JavascriptInterface
        fun abrir(vista: String, clave: String) {
            val destino = when (vista) {
                "luces" -> LightsActivity::class.java
                "enchufes" -> PlugsActivity::class.java
                "tele" -> TvActivity::class.java
                "camaras" -> CamerasActivity::class.java
                else -> return
            }
            ui.post {
                startActivity(Intent(this@RoomActivity, destino)
                    .putExtra("camara", clave.take(40))
                    .addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or Intent.FLAG_ACTIVITY_NO_ANIMATION))
                @Suppress("DEPRECATION")
                overridePendingTransition(0, 0)
            }
        }
    }
}
