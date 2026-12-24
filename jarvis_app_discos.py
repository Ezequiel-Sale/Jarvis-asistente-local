"""Discos (2026-12-24): medir en segundo plano, lo que pinta la vista (``jarvis_ui_discos``), la pregunta por voz y borrar lo
que el usuario marcó y confirmó.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_discos``. Todo lo que lee o borra
corre en otro hilo y vuelve como evento ``discos_*`` (``_on_discos_evento``), sin tocar Tk desde el hilo.
"""

import logging
import threading
import time

import jarvis_discos

_SEPARADOR = "|"  # «cómo|id» en los argumentos de la herramienta (no puede estar en una ruta de Windows)


class DiscosMixin:
    def _discos_jugando(self) -> bool:
        vigilante = getattr(self, "games_watcher", None)
        return bool(vigilante is not None and vigilante.jugando)

    def _discos_abrir(self, unidad: str | None = None) -> None:
        """Desde Inicio o Sistema: abre la página y, si se pide, ese disco (los datos pueden llegar después)."""
        self._show_page("discos")
        vista = self.__dict__.get("_vista_discos")
        if unidad and vista is not None:
            vista.elegir_disco(unidad)

    def _discos_entrar(self) -> None:
        self._discos_cargar()

    def _discos_cargar(self, *, medir: bool = False) -> None:
        """Muestra lo guardado y mide si se pide (⟳), si no hay nada o si es de hace más de un día."""
        if self.__dict__.get("_discos_leyendo"):
            return
        self._discos_leyendo = True
        jugando = self._discos_jugando()  # medir usa el disco: con un juego abierto, solo si se pide

        def correr() -> None:
            try:
                datos = jarvis_discos.leer_cache()
                if datos is not None:
                    self._discos_publicar(datos)
                viejo = datos is None or time.time() - datos["momento"] > jarvis_discos.FRESCURA
                if medir or (viejo and not jugando):
                    self.events.put(("discos_info", "Midiendo los discos… puede tardar un par de minutos."))
                    self._discos_publicar(jarvis_discos.medir())
                elif datos is None:
                    self.events.put(("discos_info", "Hay un juego abierto: tocá ⟳ si querés medir igual."))
            except Exception as error:
                logging.exception("No se pudieron medir los discos.")
                self.events.put(("discos_error", str(error) or "No pude medir los discos."))
            finally:
                self._discos_leyendo = False

        threading.Thread(target=correr, name="JarvisDiscos", daemon=True).start()

    def _discos_publicar(self, datos: dict) -> None:
        """Corre en un hilo: los discos y sus carpetas enseguida; las sugerencias, que tardan unos segundos, después."""
        base = {"discos": jarvis_discos.discos(), "arboles": datos["arboles"], "momento": datos["momento"]}
        self.events.put(("discos_datos", {**base, "revisar": None}))
        self.events.put(("discos_datos", {**base, "revisar": jarvis_discos.sugerencias(datos["arboles"])}))

    def _discos_liberar(self, elegidas: list) -> None:
        """Lo marcado en la vista, ya confirmado ahí: pasa por ``free_disk_items`` (supervisión y registro)."""
        if self.busy or self._pending_plan_reply is not None:
            self.events.put(("discos_error", "Esperá a que termine lo que estoy haciendo y volvé a tocar."))
            return
        self._start_direct_tool_action("free_disk_items", {"items": [f"{s.como}{_SEPARADOR}{s.id}" for s in elegidas]},
                                       "Borrar lo marcado en Discos")

    def _tool_free_disk_items(self, items: list) -> str:
        datos = jarvis_discos.leer_cache()
        if datos is None:
            raise RuntimeError("No tengo la medición de los discos: tocá ⟳ en Discos.")
        pedidos = [(clave, como) for como, _, clave in (str(i).partition(_SEPARADOR) for i in items)]
        texto = jarvis_discos.describir(jarvis_discos.liberar(pedidos, datos["arboles"]))
        self.events.put(("discos_liberado", texto.replace("**", "")))
        return texto

    def _tool_disk_space_report(self, disk: str | None = None, cleanup: bool = False) -> str:
        datos = jarvis_discos.leer_cache() or jarvis_discos.medir()
        return jarvis_discos.informe(datos["arboles"], disk, cleanup, revisar=jarvis_discos.sugerencias(datos["arboles"]))

    def _on_discos_evento(self, evento: tuple) -> None:
        vista = self.__dict__.get("_vista_discos")
        if vista is None:
            return
        if evento[0] == "discos_datos":
            vista.pintar(evento[1])
        elif evento[0] == "discos_info":
            vista.mostrar(evento[1])
        elif evento[0] == "discos_error":
            vista.mostrar_error(evento[1])
        elif evento[0] == "discos_liberado":
            vista.al_liberar(evento[1])
            self._discos_cargar(medir=True)
