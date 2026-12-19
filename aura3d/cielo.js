// El cielo de AURA 3D (2026-12-17, pedido del usuario): afuera de la habitación, el cielo de verdad.
//
// Jarvis manda el clima de la ciudad guardada (Open-Meteo: código WMO, día o noche, nubes, viento, salida y puesta
// del sol). Con eso se pinta una cúpula con degradé (día, noche, amanecer y atardecer), el sol o la luna (con su
// fase), estrellas, nubes, lluvia, nieve, niebla y relámpagos. Sin datos se arma con la hora (despejado).
// El sol y la luna cruzan el cielo del norte (hemisferio sur), como se ve desde las cámaras.
// El cielo es un telón de fondo: se dibuja con su propia cámara, que gira con la de la escena pero mira siempre
// un poco hacia arriba, así detrás de la habitación se ve cielo aunque se la mire desde arriba.
// Solo se anima lo que se mueve (nubes, lluvia, nieve, relámpagos) y a pocos cuadros por segundo; con «reducir
// movimiento» queda quieto.

import * as THREE from 'three';

const RADIO = 30;
const LLUVIA = new Set([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99]);
const NIEVE = new Set([71, 73, 75, 77, 85, 86]);
const TORMENTA = new Set([95, 96, 99]);
const NIEBLA = new Set([45, 48]);
const FUERTE = new Set([55, 57, 65, 67, 82, 75, 86, 99]);

// Colores de la cúpula: [arriba, horizonte].
const PALETA = {
  noche: ['#020711', '#0d1d33'], nocheNublada: ['#0a0d12', '#171c24'],
  dia: ['#2f74c8', '#a9d2f2'], diaNublado: ['#6c7a89', '#b8c0c8'], diaLluvia: ['#3c444e', '#6c7680'],
  crepusculo: ['#5b4a8c', '#ff8a3d'],
};
const c = (x) => new THREE.Color(x);
const mezclar = (a, b, k) => a.clone().lerp(b, Math.max(0, Math.min(1, k)));

function textura(w, h, pintar) {
  const lienzo = document.createElement('canvas'); lienzo.width = w; lienzo.height = h;
  pintar(lienzo.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(lienzo); t.colorSpace = THREE.SRGBColorSpace; return t;
}
function resplandor(nucleo, borde) {
  return textura(128, 128, (g) => {
    const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    r.addColorStop(0, nucleo); r.addColorStop(0.18, nucleo); r.addColorStop(0.32, borde); r.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  });
}
function nube(semilla) {
  let s = semilla; const azar = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
  return textura(256, 128, (g) => {
    for (let i = 0; i < 16; i++) {
      const x = 40 + azar() * 176, y = 64 + (azar() - 0.5) * 30, r = 22 + azar() * 30;
      const d = g.createRadialGradient(x, y, 0, x, y, r);
      d.addColorStop(0, 'rgba(255,255,255,0.55)'); d.addColorStop(1, 'rgba(255,255,255,0)');
      g.fillStyle = d; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
    }
  });
}
// La luna con su fase (0 nueva · 0.5 llena). En el hemisferio sur se ve espejada.
function pintarLuna(g, fase, sur) {
  g.clearRect(0, 0, 128, 128);
  const halo = g.createRadialGradient(64, 64, 20, 64, 64, 64);
  halo.addColorStop(0, 'rgba(200,215,255,0.35)'); halo.addColorStop(1, 'rgba(200,215,255,0)');
  g.fillStyle = halo; g.fillRect(0, 0, 128, 128);
  g.save(); g.translate(64, 64); if (sur) g.scale(-1, 1);
  g.fillStyle = '#1b2333'; g.beginPath(); g.arc(0, 0, 24, 0, 7); g.fill();
  // Parte iluminada: un semicírculo más una elipse que crece o se achica con la fase (creciente a la derecha).
  const k = Math.cos(fase * 2 * Math.PI); // 1 nueva · -1 llena
  const creciente = fase < 0.5;
  g.fillStyle = '#eef0f6'; g.beginPath();
  g.arc(0, 0, 24, -Math.PI / 2, Math.PI / 2, !creciente);
  g.ellipse(0, 0, Math.abs(k) * 24, 24, 0, Math.PI / 2, -Math.PI / 2, (k > 0) === creciente);
  g.fill();
  g.globalAlpha = 0.12; g.fillStyle = '#7a8090';
  for (const [x, y, r] of [[-7, -6, 5], [6, 5, 4], [-3, 10, 3], [9, -9, 3]]) { g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); }
  g.restore();
}
function faseLunar(fecha) {
  const dias = (fecha.getTime() - Date.UTC(2000, 0, 6, 18, 14)) / 864e5;
  return (((dias / 29.530588853) % 1) + 1) % 1;
}
function minutos(hhmm) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || ''); return m ? +m[1] * 60 + +m[2] : null;
}
// Dirección en el cielo para un arco de este (k=0) a oeste (k=1), pasando por el norte (−z) en el hemisferio sur.
function enArco(k, alto, sur) {
  const a = Math.PI * k, h = Math.sin(a) * alto;
  return new THREE.Vector3(Math.cos(a) * Math.cos(h), Math.sin(h), (sur ? -1 : 1) * Math.sin(a) * Math.cos(h) * 0.8).normalize();
}

const INCLINACION = 0.22; // cuánto mira hacia arriba la cámara del cielo (rad)

export function crearCielo(scene, { centro, evitar, suelo, luz }) {
  const fondo = new THREE.Scene(), camCielo = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
  const grupo = new THREE.Group(); fondo.add(grupo);
  const mirada = new THREE.Vector3();
  const sinNiebla = (m) => { m.fog = false; m.toneMapped = false; m.depthWrite = false; return m; };

  // Cúpula con degradé.
  const lienzoCupula = document.createElement('canvas'); lienzoCupula.width = 2; lienzoCupula.height = 256;
  const texCupula = new THREE.CanvasTexture(lienzoCupula); texCupula.colorSpace = THREE.SRGBColorSpace;
  const cupula = new THREE.Mesh(new THREE.SphereGeometry(RADIO, 32, 24), sinNiebla(new THREE.MeshBasicMaterial({ map: texCupula, side: THREE.BackSide })));
  cupula.renderOrder = -10; grupo.add(cupula);

  // Estrellas.
  const n = 900, pos = new Float32Array(n * 3);
  let s = 7; const azar = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < n; i++) {
    const y = 0.08 + azar() * 0.92, a = azar() * Math.PI * 2, r = Math.sqrt(1 - y * y);
    pos.set([Math.cos(a) * r * (RADIO - 1), y * (RADIO - 1), Math.sin(a) * r * (RADIO - 1)], i * 3);
  }
  const geoEstrellas = new THREE.BufferGeometry(); geoEstrellas.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const estrellas = new THREE.Points(geoEstrellas, sinNiebla(new THREE.PointsMaterial({ color: '#dfe8ff', size: 1.6, sizeAttenuation: false, transparent: true })));
  estrellas.renderOrder = -9; grupo.add(estrellas);

  // Sol y luna.
  const sol = new THREE.Sprite(sinNiebla(new THREE.SpriteMaterial({ map: resplandor('#fffbe8', 'rgba(255,214,140,0.35)'), transparent: true })));
  sol.renderOrder = -8; grupo.add(sol);
  const lienzoLuna = document.createElement('canvas'); lienzoLuna.width = lienzoLuna.height = 128;
  const texLuna = new THREE.CanvasTexture(lienzoLuna); texLuna.colorSpace = THREE.SRGBColorSpace;
  const luna = new THREE.Sprite(sinNiebla(new THREE.SpriteMaterial({ map: texLuna, transparent: true })));
  luna.scale.setScalar(4.2); luna.renderOrder = -8; grupo.add(luna);

  // Nubes: sprites que giran despacio alrededor del cuarto.
  const nubes = new THREE.Group(); grupo.add(nubes);
  const texturasNube = [1, 2, 3, 4].map(nube);
  for (let i = 0; i < 18; i++) {
    const m = sinNiebla(new THREE.SpriteMaterial({ map: texturasNube[i % 4], transparent: true, opacity: 0 }));
    const sp = new THREE.Sprite(m); const a = (i / 18) * Math.PI * 2 + azar() * 0.3, alto = 0.04 + azar() * 0.4;
    sp.position.set(Math.cos(a) * Math.cos(alto) * (RADIO - 3), Math.sin(alto) * (RADIO - 3), Math.sin(a) * Math.cos(alto) * (RADIO - 3));
    const ancho = 9 + azar() * 7; sp.scale.set(ancho, ancho / 2, 1); sp.renderOrder = -7; sp.userData.orden = azar();
    nubes.add(sp);
  }

  // Lluvia y nieve: alrededor del cuarto (nunca adentro), en coordenadas de la escena.
  const GOTAS = 1400;
  const caer = new Float32Array(GOTAS * 3);
  const ubicarGota = (i, arriba) => {
    let x, z;
    do { x = centro.x + (azar() - 0.5) * 18; z = centro.z + (azar() - 0.5) * 18; }
    while (x > evitar.x0 && x < evitar.x1 && z > evitar.z0 && z < evitar.z1);
    caer.set([x, arriba ? 7 + azar() * 2 : azar() * 9, z], i * 3);
  };
  for (let i = 0; i < GOTAS; i++) ubicarGota(i, false);
  const lineas = new Float32Array(GOTAS * 6);
  const geoLluvia = new THREE.BufferGeometry(); geoLluvia.setAttribute('position', new THREE.BufferAttribute(lineas, 3));
  const lluvia = new THREE.LineSegments(geoLluvia, new THREE.LineBasicMaterial({ color: '#9fb4cc', transparent: true, opacity: 0.45, toneMapped: false }));
  lluvia.frustumCulled = false; scene.add(lluvia);
  const geoNieve = new THREE.BufferGeometry(); geoNieve.setAttribute('position', new THREE.BufferAttribute(caer, 3));
  const nieve = new THREE.Points(geoNieve, new THREE.PointsMaterial({ color: '#f4f8ff', size: 0.06, transparent: true, opacity: 0.9, toneMapped: false }));
  nieve.frustumCulled = false; scene.add(nieve);
  // La lluvia y la nieve no se tocan: para el rayo del clic cada gota «ocupa» un metro y tapaba los aparatos.
  lluvia.raycast = nieve.raycast = () => {};

  const niebla = scene.fog;
  let datos = null, gotas = 0, velocidad = 0, inclinacion = 0, relampago = 0, proximo = 0, luzBase = null;
  const reducido = matchMedia('(prefers-reduced-motion: reduce)');

  function pintarCupula(arriba, horizonte, brillo) {
    const g = lienzoCupula.getContext('2d'), d = g.createLinearGradient(0, 0, 0, 256);
    const hex = (x) => '#' + x.clone().multiplyScalar(brillo).getHexString();
    d.addColorStop(0, hex(arriba)); d.addColorStop(0.24, hex(arriba)); d.addColorStop(0.4, hex(mezclar(arriba, horizonte, 0.5)));
    d.addColorStop(0.5, hex(horizonte)); d.addColorStop(0.62, hex(mezclar(horizonte, c('#05080d'), 0.5))); d.addColorStop(1, hex(mezclar(horizonte, c('#05080d'), 0.85)));
    g.fillStyle = d; g.fillRect(0, 0, 2, 256); texCupula.needsUpdate = true;
  }

  // Todo lo que depende del clima y de la hora (se recalcula con cada dato y cada minuto).
  function aplicar() {
    const d = datos || {};
    const ahora = new Date(), m = d.minuto ?? ahora.getHours() * 60 + ahora.getMinutes(); // minuto: solo ?demo
    const salida = minutos(d.salida) ?? 7 * 60, puesta = minutos(d.puesta) ?? 20 * 60;
    const sur = d.sur ?? true, codigo = d.codigo ?? 0;
    // Luz del día: 0 de noche, 1 de día, con 40 min de transición alrededor de la salida y la puesta.
    const dia = Math.max(0, Math.min(1, Math.min((m - salida + 20) / 40, (puesta + 20 - m) / 40)));
    const ocaso = Math.max(0, 1 - Math.min(Math.abs(m - salida), Math.abs(m - puesta)) / 50);
    const lluvioso = LLUVIA.has(codigo) || NIEVE.has(codigo);
    const cubierto = Math.max(lluvioso ? 0.9 : 0, NIEBLA.has(codigo) ? 1 : 0, (d.nubes ?? (codigo >= 3 ? 90 : codigo * 25)) / 100);

    const diaColor = PALETA.dia.map(c), nublado = (LLUVIA.has(codigo) ? PALETA.diaLluvia : PALETA.diaNublado).map(c);
    const noche = PALETA.noche.map(c), nocheNub = PALETA.nocheNublada.map(c), cre = PALETA.crepusculo.map(c);
    let col = [0, 1].map(i => mezclar(mezclar(noche[i], nocheNub[i], cubierto), mezclar(diaColor[i], nublado[i], cubierto), dia));
    col = col.map((x, i) => mezclar(x, cre[i], ocaso * (1 - cubierto * 0.75) * (i ? 1 : 0.65)));
    pintarCupula(col[0], col[1], 1); cupula.material.color.setScalar(1);
    luzBase = col;

    // Niebla de la escena: el color del horizonte; con niebla de verdad, más cerca.
    niebla.color.copy(col[1]).multiplyScalar(0.6 + 0.4 * dia);
    niebla.near = NIEBLA.has(codigo) ? 7 : lluvioso ? 9 : 10; niebla.far = NIEBLA.has(codigo) ? 17 : lluvioso ? 21 : 24;
    scene.background = null;
    suelo.color.copy(mezclar(c('#0c1a26'), c('#344235'), dia * (1 - cubierto * 0.4)));

    // Sol (de día) y luna (de noche, con su fase), del este al oeste por el norte.
    const largoDia = Math.max(60, puesta - salida);
    sol.visible = dia > 0 && cubierto < 0.95;
    sol.position.copy(enArco(Math.max(0.02, Math.min(0.98, (m - salida) / largoDia)), 0.42, sur)).multiplyScalar(RADIO - 2);
    sol.scale.setScalar(ocaso > 0.3 ? 7 : 5.5);
    sol.material.color.copy(mezclar(c('#ffffff'), c('#ffb070'), ocaso));
    sol.material.opacity = dia * (1 - cubierto * 0.85);
    const fase = faseLunar(ahora);
    const largoNoche = 1440 - largoDia, enNoche = ((m - puesta + 1440) % 1440) / largoNoche;
    luna.visible = dia < 1 && enNoche < 1 && cubierto < 0.97;
    luna.position.copy(enArco(Math.max(0.03, Math.min(0.97, enNoche)), 0.4, sur)).multiplyScalar(RADIO - 2);
    luna.material.opacity = (1 - dia) * (1 - cubierto * 0.8);
    pintarLuna(lienzoLuna.getContext('2d'), fase, sur); texLuna.needsUpdate = true;
    estrellas.material.opacity = Math.max(0, 1 - dia * 1.6) * (1 - cubierto) * 0.95;
    estrellas.visible = estrellas.material.opacity > 0.02;

    // Nubes: cuántas según el porcentaje; claras de día, grises con lluvia, apenas visibles de noche.
    const cuantas = Math.round(Math.max(cubierto, (d.nubes ?? 0) / 100) * nubes.children.length);
    const tono = lluvioso ? mezclar(c('#4a525c'), c('#1a1e24'), 1 - dia) : mezclar(c('#f2f4f8'), c('#2a3240'), 1 - dia);
    if (ocaso > 0.2 && !lluvioso) tono.lerp(c('#f0a070'), ocaso * 0.5);
    nubes.children.slice().sort((a, b) => a.userData.orden - b.userData.orden).forEach((sp, i) => {
      sp.visible = i < cuantas; sp.material.color.copy(tono); sp.material.opacity = (lluvioso ? 0.95 : 0.8) * (0.5 + 0.5 * dia);
    });

    // Lluvia, nieve y tormenta.
    const fuerte = FUERTE.has(codigo), llovizna = codigo >= 51 && codigo <= 57;
    gotas = LLUVIA.has(codigo) ? (fuerte ? GOTAS : llovizna ? 350 : 800) : NIEVE.has(codigo) ? (fuerte ? 1100 : 600) : 0;
    velocidad = NIEVE.has(codigo) ? 0.9 : llovizna ? 6 : 9;
    inclinacion = Math.min(0.5, (d.viento ?? 0) / 60);
    lluvia.visible = LLUVIA.has(codigo); nieve.visible = NIEVE.has(codigo);
    geoLluvia.setDrawRange(0, gotas * 2); geoNieve.setDrawRange(0, gotas);
    lluvia.material.color.copy(dia > 0.5 ? c('#a8b8cc') : c('#5a6c84'));
    proximo = TORMENTA.has(codigo) ? (proximo || performance.now() + 3000) : 0;
    mover(0);

    // La luz que entra al cuarto: el color del cielo (de día, un poco más).
    luz(col[0], dia * (1 - cubierto * 0.55));
  }

  function mover(dt) {
    if (!gotas) return;
    for (let i = 0; i < gotas; i++) {
      const j = i * 3;
      caer[j + 1] -= velocidad * dt * (nieve.visible ? 0.6 + 0.4 * Math.sin(i) : 1);
      caer[j] += inclinacion * velocidad * dt * (nieve.visible ? Math.sin(i + caer[j + 1]) * 0.3 : 1);
      if (caer[j + 1] < 0) ubicarGota(i, true);
      if (lluvia.visible) {
        const k = i * 6, largo = 0.28;
        lineas[k] = caer[j]; lineas[k + 1] = caer[j + 1]; lineas[k + 2] = caer[j + 2];
        lineas[k + 3] = caer[j] - inclinacion * largo; lineas[k + 4] = caer[j + 1] + largo; lineas[k + 5] = caer[j + 2];
      }
    }
    geoLluvia.attributes.position.needsUpdate = true; geoNieve.attributes.position.needsUpdate = true;
  }

  return {
    // datos: lo que manda Jarvis (o null: se arma con la hora).
    estado(nuevo) { datos = nuevo || null; aplicar(); },
    reloj() { aplicar(); },
    // El telón: con el mismo ángulo y el mismo giro que la cámara de la escena, mirando un poco hacia arriba.
    dibujar(renderer, camara) {
      camara.getWorldDirection(mirada);
      camCielo.fov = camara.fov; camCielo.aspect = camara.aspect; camCielo.updateProjectionMatrix();
      camCielo.rotation.set(INCLINACION, Math.atan2(-mirada.x, -mirada.z), 0, 'YXZ');
      renderer.render(fondo, camCielo);
    },
    // Cuadros por segundo que hacen falta (0: quieto).
    fps() {
      if (reducido.matches) return 0;
      if (gotas) return 30;
      if (proximo) return 20;
      return nubes.children.some(n => n.visible) ? 8 : 0;
    },
    avanzar(dt, t) {
      nubes.rotation.y += dt * 0.006;
      mover(dt);
      if (proximo && t > proximo) { relampago = 1; proximo = t + 4000 + Math.random() * 9000; }
      if (relampago > 0) {
        relampago = Math.max(0, relampago - dt * 5);
        const k = 1 + relampago * 2.2 * (Math.random() < 0.3 ? 0.4 : 1);
        cupula.material.color.setScalar(k);
        luz(mezclar(luzBase[0], c('#dfe8ff'), relampago), 0.2 + relampago * 1.5);
        if (!relampago) aplicar();
      }
    },
  };
}
