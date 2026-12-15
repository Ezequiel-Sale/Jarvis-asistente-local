"""Focos inteligentes (AURA, 2026-12-15): herramientas ``lights_control`` y ``lights_status``.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Toda la lógica está en ``jarvis_focos``;
los handlers corren en el hilo de ``tool_registry`` (hablan por la red con los focos) y no tocan Tk.
"""

import jarvis_focos


class FocosMixin:
    def _tool_lights_control(self, action: str, light: str | None = None, level: int | None = None,
                             color: str | None = None, temperature: int | None = None) -> str:
        try:
            return jarvis_focos.controlar(action, light, nivel=level, color=color, temperatura=temperature)
        except (jarvis_focos.FocosNoConfigurados, jarvis_focos.FocoNoEncontrado) as error:
            raise RuntimeError(str(error)) from error

    def _tool_lights_status(self, light: str | None = None) -> str:
        try:
            return jarvis_focos.describir_estado(light)
        except (jarvis_focos.FocosNoConfigurados, jarvis_focos.FocoNoEncontrado) as error:
            raise RuntimeError(str(error)) from error
