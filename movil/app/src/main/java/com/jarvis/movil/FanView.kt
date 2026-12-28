package com.jarvis.movil

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import android.view.View
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Cómo se mueve una escena en un aro de luces: los colores de cada paso, dónde termina cada uno en la vuelta (0 a 1) y,
 * por cada LED, a qué velocidad la recorre y cuánto está corrido. Lo manda la PC (``fan`` y ``routes`` de /api/lights):
 * es lo mismo que mueve los ventiladores de verdad (``jarvis_ventiladores.Escena``).
 */
class FanScene(private val steps: IntArray, private val until: DoubleArray, private val jumps: Boolean,
               private val lapSeconds: Double, private val route: Array<DoubleArray>) {

    fun colorsAt(seconds: Double, into: IntArray) {
        for (led in into.indices) {
            val (rate, shift) = route[led * route.size / into.size]
            into[led] = colorAt((seconds / lapSeconds * rate + shift).mod(1.0))
        }
    }

    private fun colorAt(place: Double): Int {
        val step = until.indexOfFirst { place < it }.let { if (it < 0) steps.size - 1 else it }
        if (jumps) return steps[step]
        val from = if (step > 0) until[step - 1] else 0.0
        val rest = min(1.0, (place - from) / (until[step] - from)).let { it * it * (3 - 2 * it) }
        val a = steps[step]
        val b = steps[(step + 1) % steps.size]
        fun mix(x: Int, y: Int) = (x + (y - x) * rest).toInt()
        return Color.rgb(mix(Color.red(a), Color.red(b)), mix(Color.green(a), Color.green(b)), mix(Color.blue(a), Color.blue(b)))
    }

    companion object {
        /** ``speed``: de 1 a 100, la de la app. ``color``: el elegido, para «Respirar». Sin los datos de la PC, los colores
         *  de la escena giran. */
        fun from(scene: JSONObject, routes: JSONObject?, speed: Int, color: Int? = null): FanScene {
            val fan = scene.optJSONObject("fan")
            val list = fan?.optJSONArray("steps") ?: scene.optJSONArray("colors") ?: JSONArray()
            var steps = IntArray(list.length()) { Color.parseColor(list.getString(it)) }
            if (steps.isEmpty()) steps = intArrayOf(Color.DKGRAY)
            if (color != null && steps.size == 2) steps = intArrayOf(color, Color.rgb(Color.red(color) * 3 / 100,
                Color.green(color) * 3 / 100, Color.blue(color) * 3 / 100))
            val ends = fan?.optJSONArray("until")?.takeIf { it.length() == steps.size }
            val until = DoubleArray(steps.size) { ends?.getDouble(it) ?: ((it + 1.0) / steps.size) }
            val lap = fan?.optJSONArray("lap")  // con la velocidad en 1 y en 100
            val seconds = if (lap?.length() == 2) lap.getDouble(0) + (lap.getDouble(1) - lap.getDouble(0)) * (speed - 1) / 99 else 8.0
            val sent = fan?.let { routes?.optJSONArray(it.optString("route")) }?.takeIf { it.length() > 0 }
            val route = Array(sent?.length() ?: LEDS) { i ->
                sent?.getJSONArray(i)?.let { doubleArrayOf(it.getDouble(0), it.getDouble(1)) } ?: doubleArrayOf(1.0, i / LEDS.toDouble())
            }
            return FanScene(steps, until, fan?.optBoolean("jumps") == true, max(0.3, seconds), route)
        }

        const val LEDS = 16
    }
}

/**
 * Un ventilador RGB de PC andando con los colores de una escena (2026-12-28, pedido del usuario): el mismo dibujo de las
 * tarjetas de la PC (``jarvis_ui_ventilador``). Lo que no cambia se calcula una vez por tamaño y lo comparten todos: una
 * tapa con el marco, los brazos y el centro, transparente donde pasa la luz, y la sombra de las aspas, que gira. Por
 * cuadro solo se pintan los colores del aro debajo. No se anima solo: lo mueve la pantalla que lo muestra (``FanSpin``).
 */
class FanView(context: Context, private val scene: FanScene, private val backdrop: Int) : View(context) {
    private val leds = IntArray(FanScene.LEDS)
    private val mixed = IntArray(FanScene.LEDS)
    private val tints = IntArray(RADII.size * SLICES)  // un color por punto de la malla
    private val light = Paint()
    private val image = Paint(Paint.FILTER_BITMAP_FLAG)

    init {
        // Antes de Android 10 la placa de video ignora los colores de la malla.
        if (android.os.Build.VERSION.SDK_INT < 29) setLayerType(LAYER_TYPE_SOFTWARE, null)
    }

    override fun onMeasure(widthSpec: Int, heightSpec: Int) {
        val side = MeasureSpec.getSize(widthSpec)
        setMeasuredDimension(side, side)
    }

    override fun onDraw(canvas: Canvas) {
        val side = min(width, height)
        if (side < 8) return
        val half = side / 2f
        val art = artOf(side, backdrop) { postInvalidate() } ?: return
        val now = SystemClock.uptimeMillis() / 1000.0
        scene.colorsAt(now, leds)
        for (led in leds.indices) mixed[led] = blurred(led)
        for (slice in 0 until SLICES) {
            val crisp = between(leds, slice)
            val soft = between(mixed, slice)  // en las aspas la luz llega mezclada de los LED vecinos
            // El centro del tubo de luz se ve casi blanco, según cuánta luz haya.
            val white = max(Color.red(crisp), max(Color.green(crisp), Color.blue(crisp))) * 38 / 100
            val core = Color.rgb(min(255, Color.red(crisp) + white), min(255, Color.green(crisp) + white), min(255, Color.blue(crisp) + white))
            for (ring in RADII.indices) tints[ring * SLICES + slice] = if (ring < 2) soft else if (ring == CORE) core else crisp
        }
        // Una malla con un color por punto: la pinta la placa de video, sin armar un degradé nuevo en cada cuadro.
        canvas.drawVertices(Canvas.VertexMode.TRIANGLES, art.points.size, art.points, 0, null, 0, tints, 0, MESH, 0, MESH.size, light)
        canvas.save()
        canvas.rotate((now * BLADES_PER_SECOND % BLADES).toFloat() * 360f / BLADES, half, half)
        canvas.drawBitmap(art.blades, 0f, 0f, image)
        canvas.restore()
        canvas.drawBitmap(art.cover, 0f, 0f, null)
    }

    /** El color de una porción de la vuelta: entre dos LED, la mezcla. */
    private fun between(colors: IntArray, slice: Int): Int {
        val a = colors[slice / PER_LED]
        val rest = slice % PER_LED
        if (rest == 0) return a
        val b = colors[(slice / PER_LED + 1) % colors.size]
        fun mix(x: Int, y: Int) = x + (y - x) * rest / PER_LED
        return Color.rgb(mix(Color.red(a), Color.red(b)), mix(Color.green(a), Color.green(b)), mix(Color.blue(a), Color.blue(b)))
    }

    private fun blurred(led: Int): Int {
        var r = 0f
        var g = 0f
        var b = 0f
        for (far in -NEAR..NEAR) {
            val color = leds[(led + far + leds.size) % leds.size]
            r += Color.red(color) * WEIGHTS[abs(far)]
            g += Color.green(color) * WEIGHTS[abs(far)]
            b += Color.blue(color) * WEIGHTS[abs(far)]
        }
        return Color.rgb(r.toInt(), g.toInt(), b.toInt())
    }

    private class Art(val side: Int, val backdrop: Int, val cover: Bitmap, val blades: Bitmap, val points: FloatArray)

    companion object {
        private const val BLADES = 7
        private const val BLADES_PER_SECOND = 2.6
        private const val NEAR = 4
        private const val PER_LED = 4
        private const val SLICES = FanScene.LEDS * PER_LED
        // Los anillos de la malla: centro y aspas (luz mezclada), y desde el hueco hacia afuera, el tubo y su resplandor.
        private val RADII = floatArrayOf(0f, 0.75f, 0.751f, 0.785f, 0.828f, 0.871f, 1.45f)
        private const val CORE = 4  // el centro del tubo
        private val MESH = ShortArray((RADII.size - 1) * SLICES * 6).also { mesh ->
            var n = 0
            for (ring in 0 until RADII.size - 1) for (slice in 0 until SLICES) {
                val a = ring * SLICES + slice
                val b = ring * SLICES + (slice + 1) % SLICES
                for (point in intArrayOf(a, b, a + SLICES, b, b + SLICES, a + SLICES)) mesh[n++] = point.toShort()
            }
        }
        private val WEIGHTS = FloatArray(NEAR + 1) { exp(-(it / 2.2f).pow(2)) }.let { w ->
            val total = w[0] + 2 * w.drop(1).sum()
            FloatArray(w.size) { w[it] / total }
        }
        // Los últimos: el de la escena puesta tiene otro fondo y las columnas pueden diferir en un píxel. Con uno solo
        // guardado se rehacía en cada cuadro (7 cuadros por segundo en el emulador).
        private const val KEPT = 6
        private val drawn = ArrayDeque<Art>()
        private val waiting = mutableMapOf<Pair<Int, Int>, MutableList<() -> Unit>>()

        /** El dibujo guardado; si falta, se calcula en otro hilo (son ~60 000 píxeles: trababa la pantalla al abrirla) y se
         *  avisa con ``ready``. Mientras tanto, uno del mismo tamaño con otro fondo, si hay. */
        private fun artOf(side: Int, backdrop: Int, ready: () -> Unit): Art? = synchronized(drawn) {
            drawn.firstOrNull { it.side == side && it.backdrop == backdrop }?.let { return it }
            val key = side to backdrop
            val queue = waiting[key]
            if (queue != null) queue.add(ready) else {
                waiting[key] = mutableListOf(ready)
                kotlin.concurrent.thread(name = "ventilador-dibujo") {
                    val art = draw(side, backdrop)
                    synchronized(drawn) {
                        if (drawn.size == KEPT) drawn.removeFirst()
                        drawn.addLast(art)
                        waiting.remove(key)
                    }?.forEach { it() }
                }
            }
            drawn.lastOrNull { it.side == side }
        }

        /** El dibujo de ``jarvis_ui_ventilador._dibujo``: mismas medidas (el radio va de 0 a 1). */
        private fun draw(side: Int, backdrop: Int): Art {
            val cover = IntArray(side * side)
            val blades = IntArray(side * side)
            val edge = 3f / side
            fun full(distance: Float) = (0.5f - distance / edge).coerceIn(0f, 1f)  // 1 adentro (distancia negativa)
            val turn = 360f / BLADES
            for (row in 0 until side) for (column in 0 until side) {
                val x = (column + 0.5f) / side * 2 - 1
                val y = (row + 0.5f) / side * 2 - 1
                val radius = hypot(x, y)
                // El marco (un cuadrado de esquinas redondas con sus cuatro tornillos), el hueco, los brazos en X y el centro.
                val qx = abs(x) - (0.985f - 0.17f)
                val qy = abs(y) - (0.985f - 0.17f)
                val frame = full(hypot(max(qx, 0f), max(qy, 0f)) + min(max(qx, qy), 0f) - 0.17f)
                var gray = 37 - 9 * y
                val screw = hypot(abs(x) - 0.82f, abs(y) - 0.82f)
                gray += (66 - gray) * full(screw - 0.1f)
                gray += (8 - gray) * full(screw - 0.055f)
                val hole = full(radius - 0.93f)
                val arm = min(abs(x - y), abs(x + y)) / sqrt(2f)
                val arms = full(arm - 0.06f) * (1 - full(radius - 0.3f)) * full(radius - 0.96f)
                val ring = full(radius - 0.9f) * (1 - full(radius - 0.755f)) * (1 - arms)
                val center = full(radius - 0.335f) * (1 - full(radius - 0.255f)) * (1 - arms)
                val cap = full(radius - 0.255f)
                val sweepArea = full(radius - 0.735f) * (1 - full(radius - 0.335f)) * (1 - arms)
                gray = gray * (1 - hole) + 9 * hole
                gray = gray * (1 - arms) + (30 - 6 * y + 10 * full(arm - 0.02f)) * arms
                gray = gray * (1 - cap) + 11 * cap
                val tube = ring * (0.72f + 0.28f * cos(((radius - 0.828f) / 0.08f).coerceIn(-1f, 1f) * PI.toFloat() / 2))
                val glow = exp(-max(radius - 0.9f, 0f) / 0.07f) * 0.42f * frame * (1 - arms) * (1 - full(radius - 0.9f))
                val open = (tube + center + glow + arms * 0.10f + cap * 0.05f + sweepArea * (0.5f + 0.3f * radius)).coerceIn(0f, 1f)
                // Encima de la luz: deja pasar «open» y suma el gris de la pieza.
                val alpha = 1 - open
                fun over(channel: Int, tint: Float): Int =
                    if (alpha < 0.004f) 0 else ((gray * tint * frame + channel * (1 - frame)) / alpha).toInt().coerceIn(0, 255)
                cover[row * side + column] = Color.argb((alpha * 255 + 0.5f).toInt(),
                    over(Color.red(backdrop), 1f), over(Color.green(backdrop), 1f), over(Color.blue(backdrop), 1.12f))
                // Las aspas: curvas, cada una con un borde claro que se apaga hacia atrás.
                if (radius < 0.76f) {
                    val angle = Math.toDegrees(atan2(x, -y).toDouble()).toFloat()
                    val place = (angle - 58 * radius).mod(turn) / turn
                    var lit = 0.34f + 0.66f * place.pow(1.3f)
                    if (place > 0.9f) lit *= 1 - (place - 0.9f) / 0.1f * 0.75f
                    // Solo sobre las aspas: el centro iluminado queda como está.
                    blades[row * side + column] = Color.argb(((1 - lit) * 255 * (1 - full(radius - 0.335f))).toInt(), 0, 0, 0)
                }
            }
            return Art(side, backdrop, Bitmap.createBitmap(cover, side, side, Bitmap.Config.ARGB_8888),
                Bitmap.createBitmap(blades, side, side, Bitmap.Config.ARGB_8888),
                FloatArray(RADII.size * SLICES * 2) {
                    val turned = 2 * PI * (it / 2 % SLICES) / SLICES  // desde arriba, como un reloj
                    val reach = RADII[it / 2 / SLICES] * side / 2
                    side / 2f + reach * (if (it % 2 == 0) sin(turned) else -cos(turned)).toFloat()
                })
        }
    }
}

/**
 * Hace andar los ventiladores de una pantalla mientras se ven: ~30 cuadros por segundo, solo los que están a la vista. Con
 * las animaciones del celular apagadas (o el ahorro de batería) quedan quietos.
 */
class FanSpin(private val fans: List<FanView>) : Runnable {
    private val ui = android.os.Handler(android.os.Looper.getMainLooper())
    private val seen = android.graphics.Rect()

    fun start() {
        stop()
        ui.post(this)
    }

    fun stop() = ui.removeCallbacks(this)

    override fun run() {
        val moving = android.animation.ValueAnimator.areAnimatorsEnabled()
        if (moving) for (fan in fans) if (fan.getLocalVisibleRect(seen)) fan.invalidate()
        ui.postDelayed(this, if (moving && fans.isNotEmpty()) 33L else 1000L)
    }
}
