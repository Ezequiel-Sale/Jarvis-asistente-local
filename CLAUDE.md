# CLAUDE.md

Asistente de escritorio local (Windows, Python/Tkinter) controlado por voz y texto, en español.

**Antes de cualquier tarea, lee [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)**: arquitectura, módulos, BD, herramientas, convenciones y reglas que no deben romperse. Si cambias algo que ese documento describe, actualízalo en la misma tarea.

## Comandos

- Ejecutar: `.venv313/Scripts/python.exe jarvis_app.py`
- Tests: `.venv313/Scripts/python.exe tests/correr.py` (igual que `-m unittest discover -s tests`, pero las ventanas de Tk de los tests se abren en el monitor secundario, para no tapar el principal)
- Todos los tests: `.venv313/Scripts/python.exe tests/correr_todo.py` (repartidos en procesos, sin ventanas a la vista, ~3 min; no a la vez que el build)
- Build: `.venv313/Scripts/pyinstaller.exe Jarvis.spec` (dependencias de build: `requirements-dev.txt`; para la voz en la GPU, `requirements-gpu.txt`, que reemplaza `onnxruntime` por `onnxruntime-directml`)
- CI: GitHub Actions ejecuta los tests en Windows en cada push a `main` (`.github/workflows/tests.yml`). Las versiones de `requirements.txt` están fijadas.

Usa `.venv313` (Python 3.13); `.venv` está incompleto.

## Reglas clave

- Las herramientas de riesgo HIGH siempre requieren confirmación; los planes de varios pasos se aprueban completos antes de ejecutarse. Aprobar el plan completo (que muestra cada paso y su riesgo) cuenta como esa confirmación, salvo para `CONFIRMACION_PROPIA` de `jarvis_agent` (energía, liberar disco, clics en pantalla, control remoto del celular) y las acciones destructivas MCP, que siempre preguntan aparte.
- Toda acción se ejecuta con `tool_registry.execute` (tiempo máximo, cancelación, verificación y registro). Cada herramienta nueva lleva `label`, `timeout_seconds` y, si se puede, un verificador en `jarvis_verifiers.py`.
- No toques widgets Tk desde hilos secundarios: publica eventos en `self.events`.
- Un comando nuevo se enruta **una sola vez**, en `OrdenesMixin._enrutar_literal` (`jarvis_app_ordenes.py`): sirve para lo escrito, lo dicho y las frases con varias órdenes. El patrón solo necesita la forma de «tú» sin tildes (las demás conjugaciones las resuelve `jarvis_frases`) y la frase va al banco de `tests/test_enrutador.py`.
- `JarvisApp` (`jarvis_app.py`: arranque, bucle de eventos, bandeja, vigilantes y cierre) hereda de mixins por tema en `jarvis_app_*.py`; un método nuevo va en el mixin de su tema. Los tests parchean el módulo donde vive el nombre (p. ej. `jarvis_app_ordenes.procesar_con_herramientas`).
- Una vista o un botón nuevo se prueba **como lo toca el usuario**, en `tests/test_clics_ventana.py`: la clase real, recién abierta y sin datos precargados. Probar la vista suelta y ya con datos no alcanza (2026-12-24: Discos se entregó así y no abría).
- Los cambios de esquema van en `init_db.sql` más una migración condicional en `core.inicializar_base_datos()`.
- `jarvis_memory.db` contiene datos personales: no la uses en tests ni vuelques su contenido.
- Textos para el usuario, errores y logs, en español.
