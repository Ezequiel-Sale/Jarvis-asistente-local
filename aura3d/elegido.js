// Qué ambientación se muestra (2026-12-31). escena.js lo espera antes de armar nada.
//
// En la PC la recuerda Jarvis (aura3d_ambiente.json: la dirección de la página cambia en cada arranque y el navegador la
// olvidaría). El celular recuerda la suya; hasta que elige una, usa la de la PC. Cambiarla vuelve a cargar la página, con la
// cámara y las luces como estaban (``volver``).

import { AMBIENTES } from './ambientes.js';

const CELULAR = !!window.AuraApp, GUARDADO = 'aura-ambiente', VOLVER = 'aura-volver', VOLVER_MS = 30_000;
const jarvis = await fetch('ambiente.json', { cache: 'no-store' }).then(r => r.ok ? r.json() : {}).catch(() => ({}));
export const HOMENAJES = jarvis.homenajes ? await import('./homenajes.js').catch(() => null) : null;
export const LISTA = { original: { nombre: 'Original', colores: ['#d8d3cb', '#344566'] }, ...AMBIENTES, ...HOMENAJES?.AMBIENTES };

function guardado(donde, clave) { try { return donde().getItem(clave); } catch { return null; } }
const pedido = new URLSearchParams(location.search).get('ambiente') || (CELULAR && guardado(() => localStorage, GUARDADO)) || jarvis.ambiente;
export const ELEGIDO = Object.hasOwn(LISTA, pedido) ? pedido : 'original';

export async function elegir(nombre) {
  if (nombre === ELEGIDO || !Object.hasOwn(LISTA, nombre)) return;
  if (CELULAR) localStorage.setItem(GUARDADO, nombre);
  else {
    const r = await fetch('ambiente', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Aura-Clave': new URLSearchParams(location.search).get('clave') || '' },
                                        body: JSON.stringify({ clave: nombre }) });
    if (!r.ok) throw new Error(`Jarvis contestó ${r.status}`);
  }
  try { sessionStorage.setItem(VOLVER, JSON.stringify({ cuando: Date.now(), ...window.aura.comoEsta() })); } catch { /* sin eso, vuelve a la vista general */ }
  location.reload();
}

// Cómo estaba la vista antes de cambiar de ambiente; una sola vez.
export function volver() {
  try {
    const v = JSON.parse(sessionStorage.getItem(VOLVER)); sessionStorage.removeItem(VOLVER);
    return v && Date.now() - v.cuando < VOLVER_MS ? v : null;
  } catch { return null; }
}
