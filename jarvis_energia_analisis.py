"""El análisis del consumo (2026-12-22, pedido del usuario: «ver cuánto gasto con mis equipos»).

Sin Tkinter. ``informe`` contesta «¿cuánto gasté esta semana?», «¿cuánto gastó la tele este mes?» o «¿qué gasta más?»;
``lineas`` arma el recuadro ANÁLISIS de la vista y del celular; ``resumen_semanal``, el aviso de los lunes; ``detectar``,
las órdenes directas. Todo sale de los kWh por día (``Consumo.kwh_por_dia``) y en pesos con el precio de la boleta.

Solo se compara con el período anterior si los aparatos ya se medían entonces: si no, la suba sería de mentira.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

import jarvis_energia as energia

PERIODOS = {"today": "hoy", "yesterday": "ayer", "week": "esta semana", "last_week": "la semana pasada",
            "month": "este mes", "last_month": "el mes pasado"}
PREFERENCIA_SEMANAL, PREFERENCIA_ULTIMA = "energia_resumen_semanal", "energia_resumen_ultima"
DIAS_MINIMOS_SEMANA = 4  # con menos días medidos no hay resumen de la semana


def rango(periodo: str, hoy: dt.date) -> tuple[dt.date, dt.date]:
    """(primer día, último día), los dos incluidos."""
    lunes, primero = hoy - dt.timedelta(days=hoy.weekday()), hoy.replace(day=1)
    un_dia = dt.timedelta(days=1)
    return {"today": (hoy, hoy), "yesterday": (hoy - un_dia, hoy - un_dia), "week": (lunes, hoy),
            "last_week": (lunes - 7 * un_dia, lunes - un_dia), "month": (primero, hoy),
            "last_month": ((primero - un_dia).replace(day=1), primero - un_dia)}[periodo]


def anterior(periodo: str, hoy: dt.date) -> tuple[dt.date, dt.date] | None:
    """El mismo tramo del período de antes (de lunes a martes contra lunes a martes). None: no se compara."""
    if periodo not in ("yesterday", "week", "last_week"):
        return None
    desde, hasta = rango(periodo, hoy)
    dias = dt.timedelta(days=1 if periodo == "yesterday" else 7)
    return desde - dias, hasta - dias


def sumar(dias: dict[str, float], desde: dt.date, hasta: dt.date) -> float:
    return sum(k for dia, k in dias.items() if desde.isoformat() <= dia <= hasta.isoformat())


def valor(kwh: float, precio: float) -> str:
    """«2,35 kWh ($ 553)»."""
    dinero = energia.pesos(kwh, precio)
    return energia.kwh(kwh) + (f" ({energia.plata(dinero)})" if dinero is not None else "")


def _cambio(ahora: float, antes: float) -> str | None:
    if antes < 0.05:
        return None
    porcentaje = round((ahora - antes) / antes * 100)
    return "casi lo mismo" if abs(porcentaje) < 5 else f"un {abs(porcentaje)} % {'más' if porcentaje > 0 else 'menos'}"


def _se_media(consumo, aparatos: list[dict], desde: dt.date) -> bool:
    """¿Se medían todos desde antes de ese día? (El primer día está incompleto: no alcanza.)"""
    primeros = [consumo.primer_dia(a["id"]) for a in aparatos]
    return all(p is not None and p < desde.isoformat() for p in primeros)


def por_dia_promedio(por_dia: dict[str, dict[str, float]], aparatos: list[dict], hoy: dt.date) -> float | None:
    """kWh de un día entero, con los últimos 7 completos (ni hoy ni el primero que se midió)."""
    base = por_dia.get(energia.APARATO_PC) or {}
    if not base:
        return None
    primero = min(base)
    dias = [(hoy - dt.timedelta(days=n)).isoformat() for n in range(1, 8)]
    completos = [d for d in dias if d > primero and d in base]
    if not completos:
        return None
    return sum(por_dia.get(a["id"], {}).get(d, 0.0) for a in aparatos for d in completos) / len(completos)


def ranking(por_dia: dict, aparatos: list[dict], desde: dt.date, hasta: dt.date) -> list[tuple[dict, float]]:
    filas = [(a, sumar(por_dia.get(a["id"], {}), desde, hasta)) for a in aparatos]
    return sorted((f for f in filas if f[1] > 0), key=lambda f: -f[1])


def buscar(nombre: str, aparatos: list[dict]) -> list[dict]:
    """«tele», «luz de la pc», «las luces» → los aparatos que nombra."""
    pedido = _limpio(nombre)
    if pedido in ("luz", "luces", "foco", "focos"):
        return [a for a in aparatos if a["id"].startswith(energia.PREFIJO_FOCO)]
    if pedido in ("compu", "computadora", "ordenador", "equipo"):
        pedido = "pc"
    exactos = [a for a in aparatos if _limpio(a["nombre"]) == pedido]
    return exactos or [a for a in aparatos if pedido and set(pedido.split()) <= set(_limpio(a["nombre"]).split())]


def informe(consumo, aparatos: list[dict], periodo: str, aparato: str | None, precio: float, hoy: dt.date | None = None) -> str:
    """La respuesta hablada. ValueError si el aparato no está."""
    hoy = hoy or dt.date.today()
    desde, hasta = rango(periodo, hoy)
    antes = anterior(periodo, hoy)
    por_dia = consumo.kwh_por_dia((antes[0] if antes else min(desde, hoy - dt.timedelta(days=8))).isoformat())
    cuando = PERIODOS[periodo]
    elegidos = buscar(aparato, aparatos) if aparato else aparatos
    if not elegidos:
        raise ValueError(f"No mido ningún aparato «{aparato}». Mido: " + ", ".join(a["nombre"] for a in aparatos) + ".")
    filas = ranking(por_dia, elegidos, desde, hasta)
    total = sum(k for _a, k in filas)
    quien = elegidos[0]["nombre"] if len(elegidos) == 1 else "las luces" if aparato else ""
    inicio = f"{cuando[0].upper()}{cuando[1:]} "
    if not filas:
        return inicio + (f"no tengo consumo anotado de {quien}." if quien else "no tengo consumo anotado.")
    if quien:
        texto = inicio + f"{quien} {'gastaron' if len(elegidos) > 1 else 'gastó'} {valor(total, precio)}."
    else:
        texto = inicio + f"gastaste {valor(total, precio)}."
        if len(filas) > 1:
            texto += " Lo que más gastó: " + ", ".join(f"{a['nombre']} {valor(k, precio)}" for a, k in filas[:3]) + "."
        sin_pc = sum(k for a, k in filas if a["id"] != energia.APARATO_PC)
        if 0 < sin_pc < total:
            texto += f" Sin contar la PC: {valor(sin_pc, precio)}."
    if antes and _se_media(consumo, elegidos, antes[0]):
        cambio = _cambio(total, sum(sumar(por_dia.get(a["id"], {}), *antes) for a in elegidos))
        if cambio:
            contra = "el día anterior" if periodo == "yesterday" else "la semana anterior"
            texto += f" Es {cambio} que {contra}" + (" a esta altura." if periodo == "week" else ".")
    if periodo == "month" and not aparato:
        dia = por_dia_promedio(por_dia, aparatos, hoy)
        if dia:
            texto += f" A este ritmo, un mes entero son {valor(dia * 30, precio)}."
    return texto


def lineas(consumo, aparatos: list[dict], precio: float, hoy: dt.date) -> list[dict[str, str]]:
    """[{titulo, texto}] del recuadro ANÁLISIS."""
    desde, hasta = rango("week", hoy)
    antes = anterior("week", hoy)
    por_dia = consumo.kwh_por_dia(antes[0].isoformat())
    filas = ranking(por_dia, aparatos, desde, hasta)
    total = sum(k for _a, k in filas)
    if not filas:
        return []
    salida = [{"titulo": "Esta semana", "texto": valor(total, precio)}]
    sin_pc = sum(k for a, k in filas if a["id"] != energia.APARATO_PC)
    if 0 < sin_pc < total:
        salida.append({"titulo": "Sin contar la PC", "texto": valor(sin_pc, precio)})
    if _se_media(consumo, aparatos, antes[0]):
        cambio = _cambio(total, sum(sumar(por_dia.get(a["id"], {}), *antes) for a in aparatos))
        if cambio:
            salida.append({"titulo": "Contra la semana pasada", "texto": cambio})
    dia = por_dia_promedio(por_dia, aparatos, hoy)
    salida.append({"titulo": "A este ritmo, un mes", "texto": valor(dia * 30, precio) if dia else "Falta medir un día entero"})
    apagada = consumo.kwh_en_huecos(desde.isoformat(), [a["id"] for a in aparatos])
    if apagada > 0:
        salida.append({"titulo": "Con la PC apagada", "texto": valor(apagada, precio)})
    return salida


def resumen_semanal(consumo, aparatos: list[dict], precio: float, hoy: dt.date) -> str | None:
    """El aviso de los lunes sobre la semana que terminó; None si se midieron pocos días."""
    desde, hasta = rango("last_week", hoy)
    por_dia = consumo.kwh_por_dia(desde.isoformat())
    medidos = {d for a in aparatos for d in por_dia.get(a["id"], {}) if desde.isoformat() <= d <= hasta.isoformat()}
    if len(medidos) < DIAS_MINIMOS_SEMANA:
        return None
    return "Resumen de energía. " + informe(consumo, aparatos, "last_week", None, precio, hoy)


def toca_semanal(ahora: dt.datetime, ultima: str | None, activo: str | None, inactivo: float | None) -> bool:
    """Una vez por semana, desde el lunes a las 10, la primera vez que se usa la PC."""
    if activo == "0" or (ahora.weekday() == 0 and ahora.hour < 10) or not 10 <= ahora.hour < 23:
        return False
    return ultima != semana_de(ahora.date()) and inactivo is not None and inactivo < 120


def semana_de(dia: dt.date) -> str:
    return (dia - dt.timedelta(days=dia.weekday())).isoformat()


# --- Órdenes directas ----------------------------------------------------------------------------------------
_RELLENO = {"el", "la", "los", "las", "de", "del", "en", "mi", "mis", "me", "he", "lo", "que", "jarvis", "por", "favor", "va", "voy",
            "a", "llevo", "lleva", "llevamos", "todo", "total", "casa", "aparatos", "equipos", "cosas", "y", "con"}
_ENERGIA = {"luz", "energia", "electricidad", "electrico", "plata", "kwh", "kilovatios"}
_PERIODO = (("last_week", r"(?:la )?semana pasada|(?:la )?ultima semana"), ("last_month", r"(?:el )?mes pasado|(?:el )?ultimo mes"),
            ("week", r"(?:en )?(?:esta|la) semana"), ("month", r"(?:en )?(?:este|el) mes|por mes|al mes|(?<=del )mes"), ("yesterday", r"ayer"),
            ("today", r"hoy"))


def _limpio(texto: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c))
    return " ".join(p for p in re.sub(r"[^a-z0-9 ]+", " ", plano).split() if p not in _RELLENO)


def _plano(texto: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plano).split())


def _separar_periodo(consulta: str) -> tuple[str | None, str]:
    for clave, patron in _PERIODO:
        nueva, veces = re.subn(rf"\b(?:de |del )?(?:{patron})\b", " ", consulta)
        if veces:
            return clave, " ".join(nueva.split())
    return None, consulta


def detectar(texto: str, nombres: list[str] | None = None) -> tuple[str, dict] | None:
    """«¿Cuánto gasté esta semana?», «¿cuánto gastó la tele este mes?», «¿qué gasta más?», «resumen de energía»,
    «desactivá el resumen semanal de energía». ``nombres``: los aparatos que se miden (por defecto, los de Jarvis).
    Sin período, «¿cuánto consume el ventilador?» es lo de ahora: eso lo contesta ``jarvis_enchufes``."""
    consulta = _plano(texto)
    if len(consulta) > 90 or not re.search(r"\b(?:gast|consum|energia|resumen semanal)", consulta):
        return None
    semanal = re.fullmatch(r"(?P<no>des)?(?:activ|habilit)\w* (?:el )?resumen semanal(?: (?:de|del) (?:la )?(?:energia|consumo|luz))?", consulta)
    if semanal:
        return "energy_report", {"weekly_summary": semanal["no"] is None}
    periodo, resto = _separar_periodo(consulta)
    if re.fullmatch(r"(?:(?:dame|deci|decime|mostra|mostrame|haceme|hace|quiero|leeme) )?(?:el |un )?(?:resumen|analisis|informe|reporte)"
                    r"(?: semanal)? (?:de la |del |de )(?:energia|consumo|luz|gasto de luz|consumo de energia)", resto):
        return "energy_report", {"period": periodo or "week"}
    if re.match(r"(?:que|cual|quien)\b", resto) and re.search(r"\bmas\b", resto) and re.search(r"\b(?:gast|consum)\w*", resto):
        sobra = set(_limpio(re.sub(r"\b(?:cual|quien|es|aparato|equipo|mas|(?:gast|consum)\w*)\b", " ", resto)).split())
        # «¿qué consume más memoria?» es de los programas; «¿qué consume más?» a secas, también.
        if not sobra - _ENERGIA and (periodo or sobra or "gast" in resto or "aparato" in resto):
            return "energy_report", {"period": periodo or "week"}
        return None
    if periodo is None or not re.search(r"\bcuant[oa]s?\b", resto) or not re.search(r"\b(?:gast|consum)\w*", resto):
        return None
    pedido = _limpio(re.sub(r"\b(?:cuant[oa]s?|(?:gast|consum)\w*|voy a|va a)\b", " ", resto))
    if not set(pedido.split()) - _ENERGIA:
        return "energy_report", {"period": periodo}
    aparatos = [{"id": energia.PREFIJO_FOCO + n if n.startswith("Luz ") else n, "nombre": n}
                for n in (nombres_medidos() if nombres is None else nombres)]
    return ("energy_report", {"period": periodo, "device": pedido}) if buscar(pedido, aparatos) else None


def nombres_medidos() -> list[str]:
    import jarvis_enchufes
    import jarvis_focos
    from jarvis_app_energia import nombre_de_luz

    return ["PC", "Monitores", "Tele", *(nombre_de_luz(f.nombre) for f in jarvis_focos.cargar() if not f.es_placa),
            *(e.nombre for e in jarvis_enchufes.cargar() if e.aparato != "tele")]
