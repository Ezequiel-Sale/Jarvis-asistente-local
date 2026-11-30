// Jarvis para Brave: pulsa solo «Omitir intro», «Omitir créditos» y parecidos en cuanto aparecen
// (2026-11-23, pedido del usuario para Crunchyroll) y «Haz clic aquí para actualizar el reproductor»
// del error de red de Twitch (n.º 2000; 2026-11-28). Corre dentro de las páginas de streaming de
// manifest.json, también en el iframe del reproductor. No lee ni envía nada: solo mira el texto
// de los botones de esta página.
(() => {
  // background.js también lo inyecta en las pestañas que ya estaban abiertas al instalar o recargar
  // la extensión (el manifiesto solo llega a las páginas que se cargan después): una sola copia.
  if (window.__jarvisSaltar) return;
  window.__jarvisSaltar = true;
  const OMITIR = /^(?:omitir|saltar|skip)\s+(?:la\s+|el\s+)?(?:intro|introducci[oó]n|opening|apertura|cr[eé]ditos|credits|ending|resumen|recap)$/i;
  // Twitch, tras un error de red: el botón que vuelve a cargar el reproductor.
  const RECARGAR = /^(?:haz\s+clic\s+aqu[ií]\s+para\s+(?:actualizar|recargar)\s+el\s+reproductor|click\s+here\s+to\s+(?:refresh|reload)\s+the\s+player)$/i;
  const ESPERA_RECARGA_MS = 10000;  // si el error vuelve enseguida, no recarga sin parar
  let ultimaRecarga = 0;
  // Botón → texto con el que se pulsó. Crunchyroll reutiliza el mismo botón: lo esconde tras la
  // intro y lo vuelve a mostrar como «Omitir créditos» (2026-11-23: con un WeakSet ya no se
  // pulsaba). Se olvida cuando el botón desaparece, y se vuelve a pulsar si cambia el texto.
  const pulsados = new Map();

  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  };

  function revisar() {
    for (const boton of [...pulsados.keys()]) {
      if (!boton.isConnected || !visible(boton)) pulsados.delete(boton);
    }
    // El elemento MÁS INTERNO con ese texto (el <span> del botón): el clic sube desde ahí hasta el
    // botón real. 2026-11-23: se tomaba el primero, a veces el contenedor de afuera del botón, y
    // ese clic no llegaba al botón.
    const texto = (el) => (el.innerText || el.textContent || el.getAttribute("aria-label") || "")
      .replace(/\s+/g, " ").trim();
    const omite = (el) => {
      const t = texto(el);
      return t.length > 0 && t.length <= 60 && (OMITIR.test(t) || RECARGAR.test(t));
    };
    // Primero los botones mismos: en Twitch el texto de «actualizar el reproductor» va en un <p> o
    // directo en el botón, que la búsqueda de abajo (span/div más interno) no tomaba (2026-11-28).
    for (const boton of document.querySelectorAll("button, [role=button]")) {
      if (!omite(boton) || boton.querySelector("button, [role=button]")) continue;
      const dicho = texto(boton);
      if (pulsados.get(boton) === dicho || !visible(boton)) continue;
      if (RECARGAR.test(dicho)) {
        if (Date.now() - ultimaRecarga < ESPERA_RECARGA_MS) continue;
        ultimaRecarga = Date.now();
      }
      pulsados.set(boton, dicho);
      boton.click();
      console.info(`Jarvis: pulsé «${dicho}».`);
      return;
    }
    for (const el of document.querySelectorAll("button, [role=button], [data-testid*=skip i], span, div")) {
      if (el.childElementCount > 2 || !omite(el)) continue;
      if ([...el.children].some(omite)) continue;  // hay uno más adentro: se toma ese
      const dicho = texto(el);
      const boton = el.closest("button, [role=button]") || el.closest("[data-testid*=skip i]") || el;
      if (pulsados.get(boton) === dicho || !visible(boton) || !visible(el)) continue;
      if (RECARGAR.test(dicho)) {
        if (Date.now() - ultimaRecarga < ESPERA_RECARGA_MS) continue;
        ultimaRecarga = Date.now();
      }
      pulsados.set(boton, dicho);
      el.click();
      console.info(`Jarvis: pulsé «${dicho}».`);
      return;
    }
  }

  let pendiente = false;
  const programar = () => {
    if (pendiente) return;
    pendiente = true;
    setTimeout(() => { pendiente = false; revisar(); }, 250);
  };
  new MutationObserver(programar).observe(document.documentElement, {childList: true, subtree: true, characterData: true});
  setInterval(revisar, 1000);  // por si el botón aparece sin cambios en el DOM (solo se hace visible)
})();
