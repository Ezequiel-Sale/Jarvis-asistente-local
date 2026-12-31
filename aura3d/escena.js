// AURA 3D (2026-12-16, pedido del usuario): la habitación del usuario en three.js, la primera pestaña de AURA.
//
// Se arma con habitacion.json (muebles y aparatos con su posición). Se gira con el mouse o el dedo, tiene vistas
// rápidas y las paredes que quedan entre la cámara y el cuarto se ocultan solas. Los aparatos (foco, enchufe con su
// velador, tele y cámaras) se resaltan al pasar el mouse, muestran su estado y, al tocarlos, se avisa a Jarvis
// (POST ./abrir {id, vista, clave} con la clave de la sesión); Jarvis abre su vista. El estado llega con window.aura.estado({...}).
// Solo dibuja cuando algo cambia: quieta no gasta placa de video.

import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { RoundedBoxGeometry } from './vendor/RoundedBoxGeometry.js';
import { RoomEnvironment } from './vendor/RoomEnvironment.js';
import { crearCielo } from './cielo.js';
import { ELEGIDO, HOMENAJES, volver } from './elegido.js';
import { crearAmbiente } from './ambientes.js';

const CIAN = new THREE.Color('#42E8D8');
const lienzo = document.getElementById('escena');
const globo = document.getElementById('globo');
const MOVIMIENTO_REDUCIDO = matchMedia('(prefers-reduced-motion: reduce)');

// --- Motor ---------------------------------------------------------------------------------------------
const renderer = new THREE.WebGLRenderer({ canvas: lienzo, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.shadowMap.autoUpdate = false; // la escena es quieta: las sombras se recalculan solo cuando cambia algo
renderer.toneMapping = THREE.NeutralToneMapping; // ACES corría los tonos: el azul salía violeta y el rojo, naranja (2026-12-24)
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.autoClear = false; // primero el cielo (telón de fondo, cielo.js), después la habitación encima
const scene = new THREE.Scene();
scene.background = new THREE.Color('#07111C');
scene.fog = new THREE.Fog('#07111C', 10, 24);
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.28;
const camara = new THREE.PerspectiveCamera(38, 1, 0.05, 60);
const controles = new OrbitControls(camara, lienzo);
controles.enableDamping = false;
controles.maxPolarAngle = 1.4;
controles.minDistance = 1.2;
controles.maxDistance = 14;
controles.enablePan = false;
controles.mouseButtons.MIDDLE = null; // la rueda (clic) prende y apaga focos y enchufes; girarla sigue acercando

let pendiente = false;
function cuadro() {
  pendiente = false;
  paredesSegunCamara();
  renderer.clear();
  if (afuera) { afuera.dibujar(renderer, camara); renderer.clearDepth(); }
  renderer.render(scene, camara);
  moverGlobo();
  if (HAB && !window.aura.lista) { window.aura.lista = true; document.body.classList.add('lista'); }
}
function dibujar() {
  if (pendiente) return;
  // Oculta (Jarvis la prepara antes de mostrarla) no hay cuadros de animación: se dibuja directo, una vez.
  if (document.hidden) { if (!window.aura.lista) cuadro(); return; }
  pendiente = true;
  requestAnimationFrame(cuadro);
}
function sombrasYDibujar() { renderer.shadowMap.needsUpdate = true; dibujar(); }
controles.addEventListener('change', dibujar);
document.addEventListener('visibilitychange', dibujar);
// Si la placa de video suelta el 3D (pestaña oculta, otro programa pesado), three.js lo rearma: se vuelve a dibujar.
lienzo.addEventListener('webglcontextlost', (e) => e.preventDefault());
lienzo.addEventListener('webglcontextrestored', () => sombrasYDibujar());
new ResizeObserver(() => {
  const w = lienzo.clientWidth, h = lienzo.clientHeight;
  if (!w || !h) return;
  // En vertical (el celular) se abre más el ángulo para que entre la habitación entera.
  renderer.setSize(w, h, false); camara.aspect = w / h; camara.fov = w < h ? 62 : 38; camara.updateProjectionMatrix(); dibujar();
}).observe(lienzo);

// --- Texturas hechas por código (sin archivos ni internet) ------------------------------------------------
function textura(w, h, pintar, repetir) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; pintar(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  if (repetir) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(...repetir); }
  return t;
}
function ruido(g, w, h, a) {
  const d = g.getImageData(0, 0, w, h);
  for (let i = 0; i < d.data.length; i += 4) { const n = (Math.random() - 0.5) * a; d.data[i] += n; d.data[i + 1] += n; d.data[i + 2] += n; }
  g.putImageData(d, 0, 0);
}
const PISO = textura(1024, 1024, (g, w, h) => {
  const tablas = 8, alto = h / tablas;
  for (let f = 0; f < tablas; f++) {
    let x = -Math.random() * 300;
    while (x < w) {
      const largo = 260 + Math.random() * 300, t = 0.85 + Math.random() * 0.3;
      g.fillStyle = `rgb(${Math.round(150 * t)},${Math.round(108 * t)},${Math.round(72 * t)})`; g.fillRect(x, f * alto, largo, alto);
      for (let k = 0; k < 14; k++) {
        g.strokeStyle = `rgba(70,45,25,${0.08 + Math.random() * 0.12})`; g.lineWidth = 1 + Math.random() * 2; g.beginPath();
        const y = f * alto + Math.random() * alto; g.moveTo(x, y);
        g.bezierCurveTo(x + largo * 0.3, y + (Math.random() - 0.5) * 18, x + largo * 0.7, y + (Math.random() - 0.5) * 18, x + largo, y); g.stroke();
      }
      g.fillStyle = 'rgba(40,25,15,0.55)'; g.fillRect(x, f * alto, 2, alto); x += largo;
    }
    g.fillStyle = 'rgba(40,25,15,0.6)'; g.fillRect(0, f * alto, w, 2);
  }
  ruido(g, w, h, 14);
}, [2.2, 2.2]);
const PARED = textura(512, 512, (g, w, h) => { g.fillStyle = '#d8d3cb'; g.fillRect(0, 0, w, h); ruido(g, w, h, 10); }, [3, 2]);
const tela = (color) => textura(256, 256, (g, w, h) => {
  g.fillStyle = color; g.fillRect(0, 0, w, h);
  for (let y = 0; y < h; y += 3) { g.fillStyle = 'rgba(255,255,255,0.035)'; g.fillRect(0, y, w, 1); }
  ruido(g, w, h, 12);
}, [4, 4]);
const PANTALLA_JARVIS = textura(640, 380, (g, w, h) => {
  g.fillStyle = '#07111C'; g.fillRect(0, 0, w, h); g.fillStyle = '#0D1B2A'; g.fillRect(0, 0, 120, h);
  for (let i = 0; i < 7; i++) { g.fillStyle = i === 2 ? '#42E8D8' : '#24445A'; g.fillRect(18, 40 + i * 34, 80, 8); }
  const gr = g.createRadialGradient(380, 190, 10, 380, 190, 120);
  gr.addColorStop(0, 'rgba(66,232,216,0.9)'); gr.addColorStop(0.5, 'rgba(66,232,216,0.25)'); gr.addColorStop(1, 'rgba(66,232,216,0)');
  g.fillStyle = gr; g.fillRect(240, 50, 280, 280); g.strokeStyle = '#42E8D8'; g.lineWidth = 3; g.beginPath(); g.arc(380, 190, 70, 0, 7); g.stroke();
});
const PANTALLA_CODIGO = textura(640, 380, (g, w, h) => {
  g.fillStyle = '#0B1320'; g.fillRect(0, 0, w, h);
  const colores = ['#A98BFF', '#42E8D8', '#E8F0FA', '#8293A8', '#FFC777'];
  for (let y = 24; y < h - 10; y += 18) {
    let x = 24 + (Math.random() * 4 | 0) * 22;
    for (let k = 2 + (Math.random() * 5 | 0); k > 0; k--) { const l = 30 + Math.random() * 90; g.globalAlpha = 0.75; g.fillStyle = colores[(Math.random() * 5) | 0]; g.fillRect(x, y, l, 7); x += l + 10; }
  }
  g.globalAlpha = 1;
});
const PANTALLA_TELE = textura(800, 460, (g, w, h) => {
  const cielo = g.createLinearGradient(0, 0, 0, h); cielo.addColorStop(0, '#1d3d78'); cielo.addColorStop(0.55, '#e88a5a'); cielo.addColorStop(1, '#2a1c2e');
  g.fillStyle = cielo; g.fillRect(0, 0, w, h); g.fillStyle = '#ffd39a'; g.beginPath(); g.arc(560, 270, 40, 0, 7); g.fill();
  g.fillStyle = '#2a2038'; g.beginPath(); g.moveTo(0, 330); g.lineTo(180, 230); g.lineTo(330, 310); g.lineTo(520, 200); g.lineTo(800, 320); g.lineTo(800, 460); g.lineTo(0, 460); g.fill();
  g.fillStyle = '#17121f'; g.beginPath(); g.moveTo(0, 390); g.lineTo(260, 320); g.lineTo(470, 380); g.lineTo(800, 350); g.lineTo(800, 460); g.lineTo(0, 460); g.fill();
});

// --- Ayudas para armar ---------------------------------------------------------------------------------
const mat = (o) => new THREE.MeshStandardMaterial(o);
function caja(padre, w, h, d, m, x, y, z, r) {
  const me = new THREE.Mesh(r ? new RoundedBoxGeometry(w, h, d, 4, r) : new THREE.BoxGeometry(w, h, d), m);
  me.position.set(x, y, z); me.castShadow = me.receiveShadow = true; padre.add(me); return me;
}
function cilindro(padre, rt, rb, h, m, x, y, z, seg = 32) {
  const me = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, seg), m);
  me.position.set(x, y, z); me.castShadow = me.receiveShadow = true; padre.add(me); return me;
}
function grupo(x, y, z, rot) {
  const g = new THREE.Group(); g.position.set(x, y || 0, z); g.rotation.y = -(rot || 0) * Math.PI / 180; scene.add(g); return g;
}
const METAL = mat({ color: '#1c1f24', roughness: 0.4, metalness: 0.6 });
// Aparatos en la pared (2026-12-16): su frente (+x) mira hacia adentro del cuarto.
const GIRO_PARED = { este: 180, oeste: 0, norte: 90, sur: -90 };
const BLANCO = mat({ color: '#f2f0ec', roughness: 0.6 });

// La ambientación elegida (ambientes.js); null: la habitación original.
const AMB = crearAmbiente(ELEGIDO, { THREE, RoundedBoxGeometry, scene, mat, caja, cilindro, grupo, textura, ruido, METAL, PANTALLA_JARVIS }, HOMENAJES);

// --- Muebles (cada uno en su propio sistema: el frente mira a +x) -------------------------------------------
const MUEBLES = {
  cama(g) { // 2 plazas (1,40 × 1,90); la cabecera en -x
    caja(g, 1.95, 0.28, 1.46, mat({ color: '#5b3d29', roughness: 0.55 }), 0.02, 0.16, 0, 0.02);
    caja(g, 0.08, 1.05, 1.56, mat({ map: tela('#6d727c'), roughness: 0.95 }), -0.92, 0.6, 0, 0.035);
    caja(g, 1.88, 0.24, 1.4, mat({ color: '#efece6', roughness: 0.9 }), 0.02, 0.42, 0, 0.06);
    caja(g, 1.35, 0.1, 1.5, mat({ map: tela('#344566'), roughness: 0.92 }), 0.27, 0.57, 0, 0.05);
    caja(g, 0.3, 0.03, 1.46, mat({ map: tela('#5b4a3e'), roughness: 0.97 }), 0.8, 0.622, 0, 0.012);
    for (const z of [-0.37, 0.37]) caja(g, 0.38, 0.14, 0.62, mat({ map: tela('#ece8e1'), roughness: 0.95 }), -0.62, 0.62, z, 0.06);
  },
  alfombra(g) { caja(g, 2.2, 0.012, 1.6, mat({ map: tela('#7d7f86'), roughness: 1 }), 0, 0.006, 0, 0.005); },
  mesa_de_luz(g) {
    caja(g, 0.45, 0.5, 0.4, mat({ color: '#9a7652', roughness: 0.5 }), 0, 0.25, 0, 0.015);
    caja(g, 0.38, 0.005, 0.005, mat({ color: '#3b2a1c' }), 0, 0.33, 0.205);
    cilindro(g, 0.012, 0.012, 0.004, mat({ color: '#c9b79c', metalness: 0.8, roughness: 0.3 }), 0, 0.4, 0.202);
  },
  escritorio(g) { // la persona se sienta del lado -x
    caja(g, 0.7, 0.035, 1.8, mat({ color: '#a07b56', roughness: 0.45 }), 0, 0.74, 0, 0.01);
    for (const [x, z] of [[-0.3, -0.84], [-0.3, 0.84], [0.3, -0.84], [0.3, 0.84]]) caja(g, 0.04, 0.72, 0.04, METAL, x, 0.36, z);
    const monitor = (z, tex, giro) => {
      const m = new THREE.Group();
      const marco = new THREE.Mesh(new RoundedBoxGeometry(0.03, 0.38, 0.63, 3, 0.008), mat({ color: '#111317', roughness: 0.35 }));
      marco.castShadow = true; m.add(marco);
      const pan = new THREE.Mesh(new THREE.PlaneGeometry(0.6, 0.34), mat({ map: tex, emissive: '#ffffff', emissiveMap: tex, emissiveIntensity: 0.9, roughness: 0.2 }));
      pan.rotation.y = -Math.PI / 2; pan.position.x = -0.0155; m.add(pan);
      m.position.set(0.12, 1.04, z); m.rotation.y = giro; g.add(m);
      caja(g, 0.04, 0.26, 0.05, METAL, 0.16, 0.87, z); caja(g, 0.2, 0.012, 0.22, METAL, 0.14, 0.763, z);
    };
    monitor(-0.35, PANTALLA_CODIGO, -0.12); monitor(0.34, PANTALLA_JARVIS, 0.12);
    caja(g, 0.16, 0.02, 0.44, mat({ color: '#1a1d22', roughness: 0.6 }), -0.18, 0.768, 0, 0.006);
    caja(g, 0.1, 0.025, 0.06, mat({ color: '#1a1d22', roughness: 0.5 }), -0.15, 0.77, 0.42, 0.012);
  },
  silla(g) {
    const negro = mat({ color: '#25272c', roughness: 0.8 });
    caja(g, 0.5, 0.08, 0.5, negro, 0, 0.48, 0, 0.03); caja(g, 0.07, 0.62, 0.48, negro, -0.25, 0.86, 0, 0.035);
    cilindro(g, 0.025, 0.025, 0.36, METAL, 0, 0.26, 0);
    for (let i = 0; i < 5; i++) { const a = i / 5 * Math.PI * 2; caja(g, 0.3, 0.025, 0.04, METAL, Math.cos(a) * 0.15, 0.06, Math.sin(a) * 0.15).rotation.y = -a; }
  },
};

// --- Aparatos: cada uno guarda cómo mostrar su estado --------------------------------------------------------
const APARATOS = {};
// Cada aparato con materiales propios: si compartiera el blanco con los zócalos, resaltarlo los pintaba de cian.
function marcar(objeto, id) {
  objeto.traverse(h => { h.userData.id = id; if (h.isMesh && !h.userData.propio) { h.material = h.material.clone(); h.userData.propio = true; } });
  return objeto;
}

// El color de una luz en este momento (2026-12-24, pedido del usuario: que coincida con la vista Luces). Una escena
// recorre sus pasos como el aro de esa vista; con la música, el color llega de Jarvis (VIVO, ver seguirVivo).
// Devuelve {color: tono puro, fuerza: 0 a 1, aro: 16 colores o null}.
const LED_ARO = 16;
let VIVO = {};
const hexARgb = (h) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
function pasoDeEscena(escena, t, rapidez, corrido) {
  const n = escena.pasos.length, lugar = (((t / escena.vuelta * rapidez + corrido) % 1) + 1) % 1;
  const i = Math.max(0, escena.hasta.findIndex(h => lugar < h)), desde = i ? escena.hasta[i - 1] : 0;
  const r = escena.salta ? 0 : Math.min(1, (lugar - desde) / (escena.hasta[i] - desde)), k = r * r * (3 - 2 * r);
  const a = hexARgb(escena.pasos[i]), b = hexARgb(escena.pasos[(i + 1) % n]);
  return a.map((x, j) => x + (b[j] - x) * k);
}
function luzAhora(e, conAro) {
  const vivo = e.en_vivo && VIVO[e.id], brillo = (vivo ? vivo.brillo : e.brillo ?? 100) / 100;
  let rgb, aro = null;
  if (vivo) {
    rgb = hexARgb(vivo.color).map(x => x * brillo); if (conAro && vivo.aro) aro = vivo.aro.map(hexARgb);
  } else if (e.escena) {
    const t = performance.now() / 1000, paso = (v, d) => pasoDeEscena(e.escena, t, v, d).map(x => x * brillo);
    if (conAro && e.escena.gira) aro = e.escena.recorrido.map(([v, d]) => paso(v, d)); // cómo se mueve cada escena
    rgb = paso(1, 0);
  } else rgb = hexARgb(e.color || '#ffd9a6').map(x => x * brillo);
  if (aro) rgb = [0, 1, 2].map(j => aro.reduce((s, c) => s + c[j], 0) / aro.length); // lo que sale de la torre: la mezcla
  const fuerza = Math.max(...rgb) / 255, puro = rgb.map(x => x / (255 * fuerza || 1));
  return { color: new THREE.Color().setRGB(...puro, THREE.SRGBColorSpace), fuerza, aro };
}
const intensidad = (maxima, fuerza) => maxima * (0.05 + 0.95 * fuerza); // al 10 % se tiene que notar que está al 10 %
const textoLuz = (e, on, prendida, apagada) => e.detalle || (on ? `${prendida} · ${Math.round(e.brillo ?? 100)} %` : apagada);

// Foco en la pared (luz ambiental, p. ej. detrás de los monitores): un aplique chico y una luz que apunta a la
// pared, así ilumina solo esa pared (con la silueta de lo que tenga adelante) y no el cuarto entero.
function focoDePared(a) {
  const g = grupo(a.x, a.y ?? 1.2, a.z, GIRO_PARED[a.pared]);
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.05, 0.02, 32), BLANCO);
  base.rotation.z = Math.PI / 2; base.position.x = 0.01; g.add(base); // sin sombra: se dibujaba sobre la pared
  const bulbo = new THREE.Mesh(new THREE.SphereGeometry(0.04, 32, 32), mat({ color: '#fff', emissive: '#ffe2b0', emissiveIntensity: 4 }));
  bulbo.position.x = 0.055; g.add(bulbo);
  // La luz sale de entre lo que tenga adelante (los monitores) y la pared, y apunta a la pared: un halo amplio
  // alrededor, con la silueta recortada, sin iluminar el cuarto.
  const luz = new THREE.SpotLight('#ffd9a6', 8, 3, 1.25, 1, 1.2);
  luz.position.set(0.22, 0, 0); // las tres: una SpotLight nace en y = 1 y la luz salía un metro arriba del foco
  luz.target.position.set(-1, 0, 0); g.add(luz, luz.target);
  luz.castShadow = true; luz.shadow.mapSize.set(1024, 1024); luz.shadow.bias = -0.002; luz.shadow.normalBias = 0.02;
  const pintar = (e) => {
    const on = !!e.encendida, { color, fuerza } = luzAhora(e);
    luz.intensity = on ? intensidad(luz.userData.maxima, fuerza) : 0; luz.color.copy(color);
    bulbo.material.emissive.copy(color); bulbo.material.emissiveIntensity = on ? 0.6 + 1.4 * fuerza : 0.04;
  };
  return { objeto: marcar(g, a.id), dePared: true, pintar, mostrar(e) {
    // Con lugar adelante, la luz se separa y baña la pared. Pegada (detrás de los monitores) se abre casi 180° y
    // cae más despacio, para que el halo asome por todos lados; ahí no hace falta sombra: no hay nada en el medio.
    const lugar = luz.position.x = lugarParaLaLuz(g, a.id), pegada = lugar < 0.45;
    luz.angle = pegada ? 1.54 : 1.25; luz.penumbra = pegada ? 0.25 : 1; luz.decay = pegada ? 0.3 : 1.2; luz.castShadow = !pegada; luz.distance = pegada ? 1.8 : 3;
    luz.userData.maxima = pegada ? 10 : 9 * Math.pow(lugar, 1.2);
    pintar(e);
    return textoLuz(e, e.encendida, 'Prendida', 'Apagada');
  } };
}
// Cuánto se puede separar la luz de la pared sin pasar lo que el foco tenga adelante (los monitores).
const HALO_MAXIMO = 0.75, HALO_MINIMO = 0.15;
const rayoLuz = new THREE.Raycaster(), origenLuz = new THREE.Vector3(), frenteLuz = new THREE.Vector3();
function lugarParaLaLuz(g, id) {
  g.updateWorldMatrix(true, false);
  frenteLuz.set(1, 0, 0).transformDirection(g.matrixWorld); origenLuz.setFromMatrixPosition(g.matrixWorld).addScaledVector(frenteLuz, 0.02);
  rayoLuz.set(origenLuz, frenteLuz); rayoLuz.far = HALO_MAXIMO + 0.2;
  const tapa = rayoLuz.intersectObjects(scene.children, true).find(h => h.object.isMesh && h.object.userData.id !== id);
  return tapa ? Math.max(HALO_MINIMO, Math.min(HALO_MAXIMO, tapa.distance * 0.8)) : HALO_MAXIMO;
}

// La luz general del cuarto depende solo de los focos del techo (una luz de pared ilumina su pared).
function ambiente() {
  const prendido = Object.values(APARATOS).some(ap => ap.fuente === 'luz' && !ap.dePared && !ap.sinVincular && ap.ultimo?.encendida);
  if (!cielo) return;
  // De día entra algo de la luz de afuera, con el color del cielo (cielo.js).
  cielo.color.copy(CIELO_BASE).lerp(luzDeAfuera.color, luzDeAfuera.cantidad * 0.6);
  cielo.intensity = (prendido ? 0.35 : 0.06) + 0.2 * luzDeAfuera.cantidad;
  if (AMB) {
    const deco = luzDeLaDecoracion(); AMB.encender(deco);
    if (!prendido) { cielo.color.lerp(new THREE.Color(AMB.relleno[0]), deco); cielo.intensity += AMB.relleno[1] * deco; }
    scene.environmentIntensity = 0.05 * deco;
  } else scene.environmentIntensity = 0;
  scene.environmentIntensity += (prendido ? 0.28 : 0.03) + 0.08 * luzDeAfuera.cantidad;
}
// Cuánto brilla la decoración (0 a 1): lo que la luz ambiental real; sin ella en Jarvis, la que esté prendida.
function luzDeLaDecoracion() {
  const luces = Object.values(APARATOS).filter(ap => ap.fuente === 'luz' && !ap.sinVincular && ap.ultimo), ambiental = luces.filter(ap => ap.id === 'foco-ambiental');
  const e = (ambiental.length ? ambiental : luces).map(ap => ap.ultimo).find(u => u.encendida);
  return e ? 0.35 + 0.65 * Math.min(100, e.brillo ?? 100) / 100 : 0;
}
const CIELO_BASE = new THREE.Color('#9fb7d6');
const luzDeAfuera = { color: CIELO_BASE.clone(), cantidad: 0 };

const ARMAR = {
  foco(a) {
    if (a.pared && GIRO_PARED[a.pared] != null) return focoDePared(a);
    const g = grupo(a.x, 0, a.z);
    const alto = HAB.alto;
    cilindro(g, 0.004, 0.004, alto - 2.28, mat({ color: '#111' }), 0, (alto + 2.28) / 2, 0, 8);
    cilindro(g, 0.025, 0.03, 0.06, BLANCO, 0, 2.26, 0);
    const bulbo = new THREE.Mesh(new THREE.SphereGeometry(0.055, 32, 32), mat({ color: '#fff', emissive: '#ffe2b0', emissiveIntensity: 6 }));
    bulbo.position.y = 2.18; g.add(bulbo);
    const luz = new THREE.PointLight('#ffd9a6', 9, 0, 2); luz.position.y = 2.14; luz.castShadow = true;
    luz.shadow.mapSize.set(2048, 2048); luz.shadow.bias = -0.0015; luz.shadow.normalBias = 0.02; luz.shadow.radius = 6; g.add(luz);
    const pintar = (e) => {
      const on = !!e.encendida, { color, fuerza } = luzAhora(e);
      luz.intensity = on ? intensidad(11, fuerza) : 0; luz.color.copy(color);
      bulbo.material.emissive.copy(color); bulbo.material.emissiveIntensity = on ? 0.6 + 1.9 * fuerza : 0.04;
    };
    return { objeto: marcar(g, a.id), pintar, mostrar(e) { pintar(e); return textoLuz(e, e.encendida, 'Prendida', 'Apagada'); } };
  },
  // La torre de la PC (2026-12-21): lateral de vidrio hacia el cuarto (-x) y los ventiladores encendidos adentro.
  torre(a) {
    const g = grupo(a.x, a.y, a.z);
    const ancho = 0.21, alto = 0.46, largo = 0.42, chapa = mat({ color: '#15171b', roughness: 0.45, metalness: 0.4 });
    caja(g, ancho, 0.02, largo, chapa, 0, 0.02, 0, 0.004); caja(g, ancho, 0.02, largo, chapa, 0, alto, 0, 0.004);
    caja(g, 0.012, alto - 0.02, largo, chapa, ancho / 2 - 0.006, alto / 2 + 0.01, 0);
    for (const z of [-largo / 2 + 0.006, largo / 2 - 0.006]) caja(g, ancho, alto - 0.02, 0.012, chapa, 0, alto / 2 + 0.01, z);
    caja(g, 0.02, 0.1, largo - 0.03, chapa, 0.02, 0.09, 0); // la tapa de la fuente
    const luces = [], aros = [];
    // Los LED del aro, uno por uno: la escena gira y la música hace el ecualizador, como en los ventiladores de verdad.
    const pixeles = new Uint8Array(LED_ARO * 4).fill(255), dibujoAro = new THREE.DataTexture(pixeles, LED_ARO, 1);
    dibujoAro.colorSpace = THREE.SRGBColorSpace; dibujoAro.wrapS = THREE.RepeatWrapping;
    dibujoAro.magFilter = dibujoAro.minFilter = THREE.LinearFilter; dibujoAro.needsUpdate = true;
    const ventilador = (x, y, z, giro) => {
      const f = new THREE.Group(); f.position.set(x, y, z); f.rotation.y = giro; g.add(f);
      const aro = new THREE.Mesh(new THREE.TorusGeometry(0.05, 0.006, 12, 40), mat({ color: '#2a2e34', emissive: '#ffffff', emissiveIntensity: 2, emissiveMap: dibujoAro }));
      const centro = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.018, 0.012, 24), mat({ color: '#2a2e34', emissive: '#ffffff', emissiveIntensity: 1 }));
      centro.rotation.x = Math.PI / 2; f.add(aro, centro); aros.push(aro); luces.push(centro);
      for (let i = 0; i < 7; i++) {
        const aspa = new THREE.Mesh(new THREE.BoxGeometry(0.012, 0.034, 0.003), mat({ color: '#30343b', roughness: 0.6 })), v = i / 7 * Math.PI * 2;
        aspa.position.set(Math.sin(v) * 0.031, Math.cos(v) * 0.031, 0); aspa.rotation.z = -v + 0.5; f.add(aspa);
      }
    };
    for (const y of [0.2, 0.31, 0.42]) ventilador(-0.05, y - 0.02, -0.14, Math.PI / 2 - 0.5); // los del frente, apenas girados para que se vean
    ventilador(-0.05, 0.32, 0.14, Math.PI / 2 + 0.5); // el de atrás
    ventilador(-0.05, 0.31, 0.01, Math.PI / 2); // el del procesador
    const vidrio = new THREE.Mesh(new THREE.PlaneGeometry(largo - 0.02, alto - 0.03), mat({ color: '#8fa3b8', roughness: 0.05, transparent: true, opacity: 0.12 }));
    vidrio.rotation.y = -Math.PI / 2; vidrio.position.set(-ancho / 2, alto / 2 + 0.01, 0); g.add(vidrio);
    const luz = new THREE.PointLight('#ffffff', 0.6, 1.6, 2); luz.position.set(-0.16, 0.28, 0); g.add(luz);
    // dePared: como la luz ambiental, no cuenta para la luz general del cuarto.
    const pintar = (e) => {
      const on = !!e.encendida, { color, fuerza, aro } = luzAhora(e, true);
      luz.intensity = on ? intensidad(0.9, fuerza) : 0; luz.color.copy(color);
      for (const m of luces) { m.material.emissive.copy(color); m.material.emissiveIntensity = on ? 0.1 + 1.2 * fuerza : 0.02; }
      const liso = [color.r, color.g, color.b].map(x => x * fuerza), c = new THREE.Color().setRGB(...liso);
      const uno = [c.r, c.g, c.b].map(x => Math.round(255 * (x <= 0.0031308 ? x * 12.92 : 1.055 * Math.pow(x, 1 / 2.4) - 0.055)));
      for (let i = 0; i < LED_ARO; i++) pixeles.set((aro ? aro[i] : uno).map(x => Math.max(0, Math.min(255, Math.round(x)))), i * 4);
      dibujoAro.needsUpdate = true;
      for (const m of aros) m.material.emissiveIntensity = on ? 1 : 0.02;
    };
    return { objeto: marcar(g, a.id), dePared: true, pintar, mostrar(e) { pintar(e); return textoLuz(e, e.encendida, 'Prendidos', 'Apagados'); } };
  },
  enchufe(a) {
    const enPared = a.pared && GIRO_PARED[a.pared] != null;
    const g = grupo(a.x, a.y, a.z, enPared ? GIRO_PARED[a.pared] : 0);
    const led = new THREE.Mesh(new THREE.SphereGeometry(0.004, 12, 12), mat({ color: '#42E8D8', emissive: '#42E8D8', emissiveIntensity: 6 }));
    if (enPared) { // pegado a la pared, con la cara hacia el cuarto
      caja(g, 0.045, 0.08, 0.08, BLANCO, 0.0225, 0, 0, 0.012);
      led.position.set(0.046, 0.025, 0.023);
    } else {
      caja(g, 0.08, 0.08, 0.045, BLANCO, 0, 0.04, 0, 0.012);
      led.position.set(0.023, 0.06, 0.023);
    }
    g.add(led);
    let v = null, pantalla = null, luz = null; // lo que tiene enchufado (el velador), si habitacion.json lo dice
    if (a.carga) {
      v = grupo(a.carga.x, a.y, a.carga.z);
      cilindro(v, 0.055, 0.065, 0.2, mat({ color: '#e4dccd', roughness: 0.35 }), 0, 0.1, 0);
      pantalla = cilindro(v, 0.09, 0.13, 0.17, mat({ color: '#f3e6cc', emissive: '#ffcf8a', emissiveIntensity: 1.6, roughness: 0.9, side: THREE.DoubleSide, transparent: true, opacity: 0.96 }), 0, 0.28, 0, 48);
      pantalla.castShadow = false;
      luz = new THREE.PointLight('#ffc98a', 3.2, 0, 2); luz.position.y = 0.28; luz.castShadow = true;
      luz.shadow.mapSize.set(1024, 1024); luz.shadow.bias = -0.003; luz.shadow.normalBias = 0.03; luz.shadow.radius = 5; v.add(luz);
      marcar(v, a.id);
    }
    return { objeto: marcar(g, a.id), extra: v, mostrar(e) {
      const on = !!e.encendido;
      if (luz) { luz.intensity = on ? 3.2 : 0; pantalla.material.emissiveIntensity = on ? 1.6 : 0; }
      const color = on ? '#42E8D8' : '#FF7188'; led.material.color.set(color); led.material.emissive.set(color);
      if (!on) return 'Apagado';
      return e.potencia != null ? `Prendido · ${String(Math.round(e.potencia * 10) / 10).replace('.', ',')} W` : 'Prendido';
    } };
  },
  tele(a) {
    const g = grupo(a.x, a.y, a.z, a.rot);
    const marco = new THREE.Mesh(new RoundedBoxGeometry(0.045, 0.72, 1.24, 3, 0.01), mat({ color: '#0d0f12', roughness: 0.3 }));
    marco.castShadow = true; g.add(marco);
    const pan = new THREE.Mesh(new THREE.PlaneGeometry(1.21, 0.69), mat({ map: AMB?.tele || PANTALLA_TELE, emissive: '#ffffff', emissiveMap: AMB?.tele || PANTALLA_TELE, emissiveIntensity: 0.85, roughness: 0.15 }));
    pan.rotation.y = Math.PI / 2; pan.position.x = 0.023; g.add(pan);
    return { objeto: marcar(g, a.id), mostrar(e) {
      const on = !!e.encendida;
      pan.material.emissiveIntensity = on ? 0.85 : 0; pan.material.color.set(on ? '#ffffff' : '#050608');
      return on ? (e.app ? `Prendida · ${e.app}` : 'Prendida') : 'Apagada';
    } };
  },
  camara(a) {
    const g = grupo(a.x, a.y, a.z, a.rot);
    const blanco = mat({ color: '#f1f1ee', roughness: 0.35 });
    const cuerpo = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.068, 0.3, 32), blanco); cuerpo.rotation.x = Math.PI / 2; cuerpo.castShadow = true; g.add(cuerpo);
    const visera = new THREE.Mesh(new THREE.BoxGeometry(0.165, 0.018, 0.24), blanco); visera.position.set(0, 0.078, -0.06); g.add(visera);
    const lente = new THREE.Mesh(new THREE.CircleGeometry(0.052, 32), mat({ color: '#05070a', roughness: 0.05, metalness: 0.5 })); lente.position.z = -0.151; lente.rotation.y = Math.PI; g.add(lente);
    const led = new THREE.Mesh(new THREE.SphereGeometry(0.008, 12, 12), mat({ color: '#42E8D8', emissive: '#42E8D8', emissiveIntensity: 5 })); led.position.set(0.04, -0.035, -0.15); g.add(led);
    const brazo = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.018, 0.21, 12), mat({ color: '#d9d9d6' })); brazo.position.set(0, -0.09, 0.09); g.add(brazo);
    g.rotation.x = 0.15;
    const soporte = grupo(a.x, a.y - 0.16, a.z + 0.13, a.rot); caja(soporte, 0.06, 0.2, 0.06, mat({ color: '#d9d9d6' }), 0, 0, 0);
    marcar(soporte, a.id);
    return { objeto: marcar(g, a.id), mostrar(e) {
      const vivo = e.vivo !== false, color = vivo ? '#42E8D8' : '#FF7188';
      led.material.color.set(color); led.material.emissive.set(color);
      return vivo ? 'En vivo' : 'Sin señal';
    } };
  },
};

// --- La habitación ---------------------------------------------------------------------------------------
let HAB, CONFIG, cielo, afuera = null, datosCielo = null;
const paredes = {};
function armar(config) {
  CONFIG = config; HAB = config.habitacion;
  const { ancho, fondo, alto } = HAB;
  const pared = AMB?.pared || mat({ map: PARED, roughness: 0.95 }), zocalo = AMB ? mat({ color: AMB.zocalo, roughness: 0.6 }) : BLANCO;
  caja(scene, ancho, 0.04, fondo, AMB?.piso || mat({ map: PISO, roughness: 0.62 }), ancho / 2, -0.02, fondo / 2);
  paredes.norte = caja(scene, ancho + 0.2, alto, 0.1, pared, ancho / 2, alto / 2, -0.05);
  paredes.sur = caja(scene, ancho + 0.2, alto, 0.1, pared, ancho / 2, alto / 2, fondo + 0.05);
  paredes.oeste = caja(scene, 0.1, alto, fondo + 0.2, pared, -0.05, alto / 2, fondo / 2);
  paredes.este = caja(scene, 0.1, alto, fondo + 0.2, pared, ancho + 0.05, alto / 2, fondo / 2);
  paredes.techo = caja(scene, ancho + 0.2, 0.06, fondo + 0.2, pared, ancho / 2, alto + 0.03, fondo / 2);
  caja(scene, ancho, 0.08, 0.015, zocalo, ancho / 2, 0.04, 0.008);
  caja(scene, 0.015, 0.08, fondo, zocalo, ancho - 0.008, 0.04, fondo / 2);
  // El terreno de afuera: un círculo que se desvanece en el cielo.
  const desvanecer = textura(256, 256, (g) => {
    const r = g.createRadialGradient(128, 128, 40, 128, 128, 128); r.addColorStop(0, '#fff'); r.addColorStop(1, '#000');
    g.fillStyle = r; g.fillRect(0, 0, 256, 256);
  });
  const exterior = new THREE.Mesh(new THREE.CircleGeometry(9, 64), mat({ color: '#0c1a26', roughness: 1, transparent: true, alphaMap: desvanecer }));
  exterior.rotation.x = -Math.PI / 2; exterior.position.set(ancho / 2, -0.05, fondo / 2); exterior.receiveShadow = true; scene.add(exterior);
  const norte = new THREE.Mesh(new THREE.PlaneGeometry(0.6, 0.6), new THREE.MeshBasicMaterial({ transparent: true, map: textura(256, 256, (g) => {
    g.fillStyle = '#42E8D8'; g.beginPath(); g.moveTo(128, 20); g.lineTo(190, 150); g.lineTo(128, 120); g.lineTo(66, 150); g.closePath(); g.fill();
    g.font = 'bold 72px system-ui'; g.textAlign = 'center'; g.fillText('N', 128, 230);
  }) }));
  norte.rotation.x = -Math.PI / 2; norte.position.set(-0.6, -0.04, -0.6); scene.add(norte);
  cielo = new THREE.HemisphereLight('#9fb7d6', '#2a2018', 0.35); scene.add(cielo);
  afuera = crearCielo(scene, { centro: new THREE.Vector3(ancho / 2, 0, fondo / 2), suelo: exterior.material,
                               evitar: { x0: -0.6, x1: ancho + 0.6, z0: -0.6, z1: fondo + 0.6 },
                               luz: (color, cantidad) => { luzDeAfuera.color.copy(color); luzDeAfuera.cantidad = cantidad; ambiente(); } });
  afuera.estado(datosCielo);
  for (const m of config.muebles) { const f = AMB?.muebles[m.tipo] || MUEBLES[m.tipo]; if (f) f(grupo(m.x, m.y, m.z, m.rot)); }
  for (const a of config.aparatos) {
    const f = ARMAR[a.tipo]; if (!f) continue;
    const hecho = f(a); APARATOS[a.id] = { ...a, ...hecho, dePared: !!hecho.dePared, texto: '' };
  }
  for (const ap of Object.values(APARATOS)) ap.texto = ap.mostrar({ encendida: true, encendido: true, vivo: true, brillo: 70 });
  AMB?.armar(); acomodarAdornos();
  const antes = volver(), v = antes?.posicion ? antes : config.vistas.general; camara.position.set(...v.posicion); controles.target.set(...v.mira); controles.update();
  if (antes?.datos) estado(antes.datos);
  sombrasYDibujar();
}

// Paredes en modo «casa de muñecas»: la que queda entre la cámara y el cuarto no se dibuja.
function paredesSegunCamara() {
  if (!HAB) return;
  const p = camara.position;
  paredes.oeste.visible = p.x > 0; paredes.este.visible = p.x < HAB.ancho;
  paredes.norte.visible = p.z > 0; paredes.sur.visible = p.z < HAB.fondo;
  paredes.techo.visible = p.y < HAB.alto;
  AMB?.paredes(paredes);
}

// --- Vistas rápidas (con un viaje corto, salvo con «reducir movimiento») -----------------------------------
let viaje = null;
function irA(nombre) {
  const v = CONFIG.vistas[nombre]; if (!v) return;
  const desde = [camara.position.clone(), controles.target.clone()], hasta = [new THREE.Vector3(...v.posicion), new THREE.Vector3(...v.mira)];
  if (MOVIMIENTO_REDUCIDO.matches) { camara.position.copy(hasta[0]); controles.target.copy(hasta[1]); controles.update(); sombrasYDibujar(); return; }
  const inicio = performance.now(), dura = 650, id = viaje = Symbol();
  const paso = (t) => {
    if (viaje !== id) return;
    const k = Math.min(1, (t - inicio) / dura), s = k * k * (3 - 2 * k);
    camara.position.lerpVectors(desde[0], hasta[0], s); controles.target.lerpVectors(desde[1], hasta[1], s); controles.update();
    if (k < 1) requestAnimationFrame(paso); else sombrasYDibujar();
  };
  requestAnimationFrame(paso);
}

// --- Resaltar, globo y tocar ---------------------------------------------------------------------------
const rayo = new THREE.Raycaster(), punto = new THREE.Vector2();
let resaltado = '';
function aparatoEn(x, y) {
  const r = lienzo.getBoundingClientRect();
  punto.set((x - r.left) / r.width * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
  rayo.setFromCamera(punto, camara);
  const golpe = rayo.intersectObjects(scene.children, true).find(h => h.object.visible); // la primera cosa visible tapa lo de atrás
  return golpe ? (golpe.object.userData.id || '') : '';
}
function brillar(id, si) {
  const ap = APARATOS[id]; if (!ap) return;
  for (const o of [ap.objeto, ap.extra]) o && o.traverse(h => {
    if (!h.isMesh) return;
    const m = h.material;
    if (si) { h.userData.emisivo = [m.emissive.clone(), m.emissiveIntensity]; if (!m.emissiveMap) { m.emissive.copy(CIAN); m.emissiveIntensity = 0.35; } else m.emissiveIntensity += 0.35; }
    else if (h.userData.emisivo) { m.emissive.copy(h.userData.emisivo[0]); m.emissiveIntensity = h.userData.emisivo[1]; delete h.userData.emisivo; }
  });
}
function resaltar(id) {
  if (id === resaltado) return;
  if (resaltado) brillar(resaltado, false);
  resaltado = id;
  if (id) brillar(id, true);
  lienzo.style.cursor = id ? 'pointer' : 'grab';
  mostrarGlobo();
  dibujar();
}
const NOMBRE_VISTA = { luces: 'las luces', enchufes: 'los enchufes', tele: 'el control remoto', camaras: 'las cámaras' };
function mostrarGlobo() {
  const ap = APARATOS[resaltado];
  globo.hidden = !ap;
  if (!ap) return;
  globo.querySelector('.lugar').textContent = ap.lugar || '';
  globo.querySelector('.nombre').textContent = ap.nombre;
  globo.querySelector('.estado').textContent = ap.texto;
  const pc = !window.AuraApp;
  globo.querySelector('.accion').textContent = (pc ? 'Clic: abrir ' : 'Tocá para abrir ') + (NOMBRE_VISTA[ap.vista] || ap.vista)
    + (SE_ALTERNA.has(ap.fuente) ? (pc ? ' · rueda: prender o apagar · clic derecho: mover' : ' · mantené apretado: prender o apagar') : '')
    + (ap.provisorio ? ' · LUGAR PROVISORIO' : '');
  if (ap.sinVincular) globo.querySelector('.accion').textContent = 'Lugar reservado: sumalo en Smart Life y buscalo desde Jarvis';
  moverGlobo();
}
const BORDE_GLOBO = 8;
function moverGlobo() {
  const ap = APARATOS[resaltado]; if (!ap || globo.hidden) return;
  const c = new THREE.Box3().setFromObject(ap.objeto).getCenter(new THREE.Vector3()).project(camara);
  // Centrado arriba del aparato y siempre entero (2026-12-31: contra la pared del oeste se cortaba); si arriba no entra, abajo.
  const x = (c.x + 1) / 2 * lienzo.clientWidth, y = (1 - c.y) / 2 * lienzo.clientHeight, w = globo.offsetWidth, h = globo.offsetHeight;
  const entra = (desde, largo, total) => Math.max(BORDE_GLOBO, Math.min(desde, total - largo - BORDE_GLOBO));
  globo.style.left = `${entra(x - w / 2, w, lienzo.clientWidth)}px`;
  globo.style.top = `${entra(y - 16 - h >= BORDE_GLOBO ? y - 16 - h : y + 16, h, lienzo.clientHeight)}px`;
}
let inicio = null, apretado = null, moviendo = '';
const modo = document.getElementById('modo');
lienzo.addEventListener('pointerdown', (e) => {
  inicio = [e.clientX, e.clientY, e.button]; viaje = null;
  clearTimeout(apretado);
  if (e.pointerType === 'touch') { // mantener apretado en el celular: prender o apagar
    const [x, y] = [e.clientX, e.clientY];
    apretado = setTimeout(() => {
      if (!inicio || Math.hypot(inicio[0] - x, inicio[1] - y) > 6) return;
      const id = aparatoEn(x, y);
      if (id && SE_ALTERNA.has(APARATOS[id].fuente)) { inicio.usado = true; navigator.vibrate?.(30); alternar(id); }
    }, 550);
  }
});
lienzo.addEventListener('contextmenu', (e) => {
  e.preventDefault();
  const id = aparatoEn(e.clientX, e.clientY);
  if (!id || !SE_ALTERNA.has(APARATOS[id].fuente)) return;
  moviendo = id;
  modo.textContent = `Hacé clic donde va «${APARATOS[id].nombre}»: ${APARATOS[id].tipo === 'torre' ? 'el piso o una mesa' : 'el techo, una pared o una mesa'} (Esc cancela)`; modo.hidden = false;
});
addEventListener('keydown', (e) => { if (e.key === 'Escape' && moviendo) { moviendo = ''; modo.hidden = true; } });
lienzo.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); }); // sin el desplazamiento automático
lienzo.addEventListener('pointermove', (e) => { if (!inicio || e.pointerType === 'mouse' && e.buttons === 0) resaltar(aparatoEn(e.clientX, e.clientY)); });
lienzo.addEventListener('pointerleave', () => resaltar(''));
lienzo.addEventListener('pointerup', (e) => {
  const quieto = inicio && Math.hypot(e.clientX - inicio[0], e.clientY - inicio[1]) < 6;
  const boton = inicio ? inicio[2] : 0, usado = inicio && inicio.usado;
  inicio = null; clearTimeout(apretado);
  if (!quieto || usado) return;
  if (moviendo && boton === 0) { dejarEn(e.clientX, e.clientY); return; }
  const id = aparatoEn(e.clientX, e.clientY);
  if (!id) { resaltar(''); return; }
  if (boton === 1) alternar(id); else if (boton === 0) abrir(id);
});
// Clic con la rueda (2026-12-16, pedido del usuario): el foco o el enchufe se prende o se apaga sin salir de la
// habitación. La escena cambia ya (con lo último que se sabe) y Jarvis lo hace; la lectura siguiente confirma.
const SE_ALTERNA = new Set(['luz', 'enchufe']);
function alternar(id) {
  const ap = APARATOS[id]; if (!ap || !SE_ALTERNA.has(ap.fuente) || !ap.ultimo || ap.sinVincular) return;
  const clave = ap.fuente === 'luz' ? 'encendida' : 'encendido';
  ap.ultimo = { ...ap.ultimo, [clave]: !ap.ultimo[clave], detalle: '' };
  if (!ap.ultimo[clave] && 'potencia' in ap.ultimo) ap.ultimo.potencia = 0;
  ap.texto = ap.mostrar(ap.ultimo);
  ambiente(); mostrarGlobo(); sombrasYDibujar();
  if (window.aura.alAlternar) { window.aura.alAlternar(ap); return; }
  if (window.AuraApp && window.AuraApp.alternar) { window.AuraApp.alternar(ap.fuente, ap.ultimo.id || ap.clave || ''); return; }
  const permiso = new URLSearchParams(location.search).get('clave') || '';
  fetch('alternar', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Aura-Clave': permiso },
                      body: JSON.stringify({ fuente: ap.fuente, clave: ap.ultimo.id || ap.clave || '' }) })
    .catch(() => {});
}
function abrir(id) {
  const ap = APARATOS[id]; if (!ap) return;
  if (window.aura.alAbrir) { window.aura.alAbrir(ap); return; }
  if (window.AuraApp) { window.AuraApp.abrir(ap.vista, ap.clave || ''); return; } // la app del celular (WebView)
  const permiso = new URLSearchParams(location.search).get('clave') || ''; // la da Jarvis en la dirección
  fetch('abrir', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Aura-Clave': permiso },
                   body: JSON.stringify({ id: ap.id, vista: ap.vista, clave: ap.clave || '' }) })
    .catch(() => {});
}

// --- Estado en vivo ----------------------------------------------------------------------------------
// datos: {luces: [{id, encendida, color, brillo, detalle, escena: {pasos, vuelta, salta, gira}, en_vivo}], enchufes: [{id, encendido, potencia}], tele: {encendida, app},
//         camaras: {frente: {vivo}, salon: {vivo}}}. Cada aparato toma el suyo (por «clave» o el primero).
function elegir(lista, clave) { return (lista || []).find(x => x.id === clave) || (clave ? null : (lista || [])[0]); }
// Fase 5 (2026-12-16): Jarvis manda dónde va cada foco y enchufe real (datos.aparatos). Los de habitacion.json
// se atan a su aparato real; los nuevos se arman en su lugar (provisorio hasta que el usuario los mueva).
function usaAltura(ap) { return ap.fuente !== 'luz' || !!ap.pared || ap.tipo === 'torre'; } // el foco del techo cuelga a su altura fija
function moverAparato(ap, x, y, z) {
  const dy = usaAltura(ap) ? (y ?? 0) - (ap.y ?? 0) : 0;
  for (const o of [ap.objeto, ap.extra]) if (o) { o.position.x += x - ap.x; o.position.y += dy; o.position.z += z - ap.z; }
  ap.x = x; ap.z = z; if (usaAltura(ap)) ap.y = y ?? 0;
}
// Cambió de techo (o mesa) a pared, o al revés: se vuelve a armar con su forma nueva.
function rearmar(ap, x, y, z, pared) {
  if (resaltado === ap.id) brillar(ap.id, false);
  for (const o of [ap.objeto, ap.extra]) if (o) { scene.remove(o); o.traverse(h => { if (h.isMesh) { h.geometry.dispose(); h.material.dispose(); } }); }
  Object.assign(ap, { x, y, z, pared: pared || '' });
  const nuevo = ARMAR[ap.tipo]({ ...ap, carga: ap.pared ? null : ap.carga });
  ap.objeto = nuevo.objeto; ap.extra = nuevo.extra || null; ap.mostrar = nuevo.mostrar; ap.pintar = nuevo.pintar; ap.dePared = !!nuevo.dePared;
  ap.texto = ap.mostrar(ap.ultimo || { encendida: false, encendido: false });
  if (resaltado === ap.id) brillar(ap.id, true);
}
const acomodarAdornos = () => AMB?.acomodar(Object.values(APARATOS).find(ap => ap.tipo === 'torre' && !ap.sinVincular));
function ubicar(lista) {
  const atadas = new Set(lista.map(a => a.plantilla).filter(Boolean));
  for (const a of lista) {
    let ap = a.plantilla ? APARATOS[a.plantilla] : APARATOS[a.id];
    if (!ap) { const f = ARMAR[a.tipo]; if (!f) continue; const hecho = f(a); ap = APARATOS[a.id] = { ...a, ...hecho, dePared: !!hecho.dePared, texto: '' }; }
    if (ap.id !== moviendo) {
      if ((a.pared || '') !== (ap.pared || '')) rearmar(ap, a.x, a.y, a.z, a.pared);
      else if (Math.abs(ap.x - a.x) > 1e-3 || Math.abs(ap.z - a.z) > 1e-3 || (usaAltura(ap) && Math.abs((ap.y ?? 0) - (a.y ?? 0)) > 1e-3)) moverAparato(ap, a.x, a.y, a.z);
    }
    ap.clave = a.id; ap.provisorio = a.provisorio; ap.sinVincular = false;
    if (ap.tipo === 'torre') ap.objeto.traverse(h => { h.visible = true; });
    ap.nombre = a.nombre || ap.nombre; ap.lugar = a.lugar ?? ap.lugar; // los que puso el usuario en Luces y Enchufes
  }
  // Un lugar de habitacion.json sin aparato real todavía (p. ej. la luz ambiental antes de sumarla): apagado.
  for (const ap of Object.values(APARATOS)) {
    if (!SE_ALTERNA.has(ap.fuente) || atadas.has(ap.id) || lista.some(a => a.id === ap.id)) continue;
    ap.sinVincular = true; ap.ultimo = null; ap.mostrar({ encendida: false, encendido: false }); ap.texto = 'Todavía no está en Jarvis';
    if (ap.tipo === 'torre') ap.objeto.traverse(h => { h.visible = false; }); // sin luces que manejar, no se dibuja
  }
  acomodarAdornos();
}
function dejarEn(px, py) {
  const ap = APARATOS[moviendo]; moviendo = ''; modo.hidden = true;
  if (!ap) return;
  const r = lienzo.getBoundingClientRect();
  punto.set((px - r.left) / r.width * 2 - 1, -((py - r.top) / r.height) * 2 + 1);
  rayo.setFromCamera(punto, camara);
  const golpe = rayo.intersectObjects(scene.children, true).find(h => h.object.visible && h.object.userData.id !== ap.id);
  if (!golpe) return;
  const torre = ap.tipo === 'torre', borde = torre ? 0.23 : 0.08; // la torre se apoya: no cuelga ni va en la pared
  let x = Math.min(HAB.ancho - borde, Math.max(borde, golpe.point.x)), z = Math.min(HAB.fondo - borde, Math.max(borde, golpe.point.z));
  let y = Math.max(0, Math.min(HAB.alto - 0.1, golpe.point.y));
  // ¿Una pared? El aparato queda montado en ella (la cara de adentro).
  const pared = (Object.entries(paredes).find(([, m]) => m === golpe.object) || [''])[0];
  const enPared = GIRO_PARED[pared] != null && !torre ? pared : '';
  if (enPared === 'este') x = HAB.ancho; else if (enPared === 'oeste') x = 0;
  else if (enPared === 'norte') z = 0; else if (enPared === 'sur') z = HAB.fondo;
  if (enPared) y = Math.max(0.1, Math.min(HAB.alto - 0.15, y));
  else if (torre) y = pared || y > 1.6 ? 0 : y; // sobre el piso o la mesa
  else if (ap.fuente === 'luz') y = 0; // en el techo, colgando
  if ((ap.pared || '') !== enPared) rearmar(ap, x, y, z, enPared); else moverAparato(ap, x, y, z);
  ap.provisorio = false; acomodarAdornos();
  mostrarGlobo(); sombrasYDibujar();
  if (window.aura.alUbicar) { window.aura.alUbicar(ap); return; }
  const permiso = new URLSearchParams(location.search).get('clave') || '';
  fetch('ubicar', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Aura-Clave': permiso },
                    body: JSON.stringify({ clave: ap.clave || ap.id, x, y, z, pared: enPared }) }).catch(() => {});
}
// Las luces que se mueven: las que tienen una escena de más de un color y las que siguen la música. Solo mientras
// Jarvis siga mandando el estado (en otra pestaña deja de hacerlo): quieta u oculta, la página no gasta placa de video.
const ESPERA_ESTADO_MS = 12000, CUADROS_LUCES = 12;
let ultimoEstado = -1e9, siguiendo = false;
const alDia = () => performance.now() - ultimoEstado < ESPERA_ESTADO_MS && !document.hidden;
const seMueve = (ap) => ap.fuente === 'luz' && ap.pintar && ap.ultimo?.encendida
  && (ap.ultimo.en_vivo || ap.ultimo.escena && new Set(ap.ultimo.escena.pasos).size > 1);
const hayLucesEnMovimiento = () => alDia() && Object.values(APARATOS).some(seMueve);
function pintarLuces() { for (const ap of Object.values(APARATOS)) if (seMueve(ap)) ap.pintar(ap.ultimo); }
async function seguirVivo() {
  if (siguiendo) return;
  siguiendo = true;
  try {
    while (alDia() && Object.values(APARATOS).some(ap => ap.ultimo?.en_vivo)) {
      const r = await fetch('vivo.json', { cache: 'no-store' }); if (!r.ok) break;
      VIVO = (await r.json()).luces || {};
      if (!Object.keys(VIVO).length) break; // terminó: el próximo estado trae cómo quedaron
      await new Promise(listo => setTimeout(listo, 70));
    }
  } catch { /* sin conexión: se prueba de nuevo con el próximo estado */ }
  siguiendo = false;
}
let ultimosDatos = null;
const comoEsta = () => ({ datos: ultimosDatos, posicion: camara.position.toArray(), mira: controles.target.toArray() });
function estado(datos) {
  ultimoEstado = performance.now(); ultimosDatos = datos;
  if (datos.aparatos) ubicar(datos.aparatos);
  if (datos.cielo !== undefined && JSON.stringify(datos.cielo) !== JSON.stringify(datosCielo)) {
    datosCielo = datos.cielo; afuera?.estado(datosCielo); mostrarAfuera();
  }
  for (const ap of Object.values(APARATOS)) {
    let e = null;
    if (ap.fuente === 'luz') e = elegir(datos.luces, ap.clave);
    else if (ap.fuente === 'enchufe') e = elegir(datos.enchufes, ap.clave);
    else if (ap.fuente === 'tele') e = datos.tele;
    else if (ap.fuente === 'camara') e = (datos.camaras || {})[ap.clave];
    if (e) { ap.ultimo = e; ap.texto = ap.mostrar(e); }
  }
  ambiente();
  mostrarGlobo();
  sombrasYDibujar();
  seguirVivo();
}

// El cartel de afuera («Afuera · 18 °C · parcialmente nublado») y el reloj del cielo (amanecer y atardecer).
function mostrarAfuera() {
  const cartel = document.getElementById('afuera'); if (!cartel) return;
  const d = datosCielo;
  cartel.hidden = !d;
  if (d) cartel.textContent = `Afuera · ${d.temperatura != null ? Math.round(d.temperatura) + ' °C · ' : ''}${d.texto || ''}`;
}
setInterval(() => { if (afuera) { afuera.reloj(); dibujar(); } }, 60_000);
// Lo que se mueve en el cielo (nubes, lluvia, nieve, relámpagos), a pocos cuadros por segundo y solo a la vista.
let ultimoLatido = 0, ultimasLuces = 0;
function latido(t) {
  requestAnimationFrame(latido);
  if (t - ultimasLuces >= 1000 / CUADROS_LUCES - 2 && hayLucesEnMovimiento()) { ultimasLuces = t; pintarLuces(); dibujar(); }
  const fps = afuera && !document.hidden ? afuera.fps() : 0;
  if (!fps || t - ultimoLatido < 1000 / fps - 2) return;
  const dt = ultimoLatido ? Math.min(0.15, (t - ultimoLatido) / 1000) : 0; ultimoLatido = t;
  afuera.avanzar(dt, t); dibujar();
}
requestAnimationFrame(latido);

window.aura = { estado, comoEsta, irA, abrir, alternar, en: aparatoEn, alAbrir: null, alAlternar: null, aparatos: APARATOS, dibujar: sombrasYDibujar, lista: false };
fetch('habitacion.json', { cache: 'no-store' }).then(r => r.json()).then(armar).then(() => {
  window.dispatchEvent(new Event('aura-lista'));
});
