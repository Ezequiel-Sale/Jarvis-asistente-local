// Las ambientaciones de AURA 3D (2026-12-31, pedido del usuario): los mismos muebles y aparatos, en el mismo lugar; cambian los
// materiales, las paredes y la decoración. Se eligen con el botón «Ambiente» (elegido.js) y escena.js las arma.
//
// - Las luces de la decoración acompañan a la luz ambiental real (``encender``): el modelo no muestra una luz que en el cuarto
//   está apagada. - La decoración no recibe clics (``raycast`` vacío): no tapa los aparatos ni sus lugares en la pared.
// - homenajes.js (tres mundos de videojuegos) queda solo en la PC del usuario, fuera de git; sin él, están los de acá.

export const AMBIENTES = {
  arcade: { nombre: 'Arcade', colores: ['#241a52', '#FF2E88'] },
  hangar: { nombre: 'Hangar', colores: ['#c2c9cf', '#FF6A1A'] },
  refugio: { nombre: 'Refugio', colores: ['#3f5e49', '#FFC46B'] },
};

export function crearAmbiente(nombre, K, homenajes = null) {
  const { THREE, mat, caja, cilindro, grupo, textura, ruido, METAL, RoundedBoxGeometry } = K;
  const PI = Math.PI;
  let semilla = 7; const azar = () => (semilla = (semilla * 16807) % 2147483647) / 2147483647;
  const luces = []; // {encender(n)}
  const zona = {}; // un grupo por pared: se oculta con ella
  for (const p of ['norte', 'este', 'oeste', 'sur']) { zona[p] = new THREE.Group(); K.scene.add(zona[p]); }
  const enZona = (z, x, y, zz, rot = 0) => { const g = new THREE.Group(); g.position.set(x, y, zz); g.rotation.y = -rot * PI / 180; zona[z].add(g); return g; };

  // --- Ayudas ---
  function plano(padre, w, h, material, x, y, z, ry = 0, sombra = true) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), material); m.position.set(x, y, z); m.rotation.y = ry; m.receiveShadow = sombra; padre.add(m); return m;
  }
  // Dibujo que brilla: el trazo nítido encima de su propio resplandor (más barato que un efecto de brillo en toda la pantalla).
  function brilloso(w, h, pintar, ppm = 400, halo = 1) {
    const W = Math.round(w * ppm), H = Math.round(h * ppm);
    const c = document.createElement('canvas'); c.width = W; c.height = H; pintar(c.getContext('2d'), W, H);
    return textura(W, H, (g) => {
      g.globalCompositeOperation = 'lighter';
      g.globalAlpha = 0.55 * halo; g.filter = `blur(${ppm * 0.07}px)`; g.drawImage(c, 0, 0);
      g.globalAlpha = 0.6 * halo; g.filter = `blur(${ppm * 0.022}px)`; g.drawImage(c, 0, 0);
      g.globalAlpha = 1; g.filter = 'none'; g.drawImage(c, 0, 0);
    });
  }
  function cartel(padre, w, h, pintar, x, y, z, ry = 0, fuerza = 1, ppm = 400, halo = 1) {
    const m = new THREE.MeshBasicMaterial({ map: brilloso(w, h, pintar, ppm, halo), transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false, fog: false });
    const p = plano(padre, w, h, m, x, y, z, ry, false); p.renderOrder = 2;
    luces.push({ encender: (n) => { m.opacity = 0.07 + 0.93 * fuerza * n; } }); return p;
  }
  function led(padre, w, h, d, color, x, y, z) {
    const vivo = new THREE.Color(color), m = new THREE.MeshBasicMaterial({ toneMapped: false, fog: false });
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m); b.position.set(x, y, z); padre.add(b);
    luces.push({ encender: (n) => m.color.set('#23262c').lerp(vivo, n) }); return b;
  }
  const degrade = textura(8, 128, (g) => { const r = g.createLinearGradient(0, 0, 0, 128); r.addColorStop(0, '#fff'); r.addColorStop(0.35, '#555'); r.addColorStop(1, '#000'); g.fillStyle = r; g.fillRect(0, 0, 8, 128); });
  const redondo = textura(128, 128, (g) => { const r = g.createRadialGradient(64, 64, 0, 64, 64, 64); r.addColorStop(0, '#fff'); r.addColorStop(0.25, '#777'); r.addColorStop(1, '#000'); g.fillStyle = r; g.fillRect(0, 0, 128, 128); });
  function baño(padre, w, h, color, x, y, z, rx, ry, fuerza, mapa = degrade) { // luz pintada sobre una superficie
    const m = new THREE.MeshBasicMaterial({ map: mapa, color, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
    const p = plano(padre, w, h, m, x, y, z, 0, false); p.rotation.set(rx, ry, 0); p.renderOrder = 1;
    luces.push({ encender: (n) => { m.opacity = fuerza * n; } }); return p;
  }
  function luz(padre, color, fuerza, alcance, x, y, z) {
    const l = new THREE.PointLight(color, fuerza, alcance, 1.6); l.position.set(x, y, z); padre.add(l);
    luces.push({ encender: (n) => { l.intensity = fuerza * n; } });
  }
  function resplandecer(material, fuerza, apagado = 0) { luces.push({ encender: (n) => { material.emissiveIntensity = apagado + (fuerza - apagado) * n; } }); return material; }
  // Adornos de esquina: van en la del sudeste o, si ahí está la torre de la PC (el usuario la mueve), en la del nordeste.
  const esquineros = [];
  const esquinero = (g, dx = 0, dz = 0) => { g.traverse(o => { o.raycast = () => {}; }); esquineros.push({ g, dx, dz }); return g; };
  function acomodar(torre) {
    const sudeste = !torre || Math.hypot(torre.x - 3.64, torre.z - 2.68) > 0.8;
    for (const { g, dx, dz } of esquineros) { g.position.x = 3.64 + dx; g.position.z = sudeste ? 2.68 + dz : 0.32 - dz; }
  }
  const pantallaDe = (tex, f = 0.95) => mat({ map: tex, emissive: '#ffffff', emissiveMap: tex, emissiveIntensity: f, roughness: 0.25 });
  function sprite(g, filas, colores, x, y, t) { filas.forEach((f, j) => [...f].forEach((c, i) => { if (colores[c]) { g.fillStyle = colores[c]; g.fillRect(x + i * t, y + j * t, t + 0.5, t + 0.5); } })); }
  const NAVE = ['...a...', '..aaa..', '..aba..', '.aaaaa.', 'aacacaa', 'a.c.c.a'];
  const BICHO = ['.a...a.', 'aaaaaaa', 'ab.a.ba', 'aaaaaaa', '.a.a.a.', 'a.....a'];

  // --- Muebles con el estilo de cada uno ---
  const tejido = (pintar, w = 512, h = 512) => textura(w, h, (g) => { pintar(g, w, h); for (let y = 0; y < h; y += 3) { g.fillStyle = 'rgba(255,255,255,0.03)'; g.fillRect(0, y, w, 1); } ruido(g, w, h, 12); });
  const liso = (c) => tejido((g, w, h) => { g.fillStyle = c; g.fillRect(0, 0, w, h); }, 256, 256);
  function cama(o) {
    return (g) => {
      caja(g, 1.95, 0.2, 1.46, mat({ color: o.base, roughness: 0.5, metalness: o.metal || 0 }), 0.02, 0.2, 0, 0.02);
      caja(g, 0.08, 1.05, 1.56, mat({ map: liso(o.cabecera), roughness: 0.85 }), -0.92, 0.6, 0, 0.035);
      if (o.canal) for (let i = -3; i <= 3; i++) caja(g, 0.03, 0.56, 0.19, mat({ map: liso(o.canal), roughness: 0.8 }), -0.872, 0.83, i * 0.21, 0.014);
      caja(g, 1.88, 0.24, 1.4, mat({ color: o.sabana, roughness: 0.9 }), 0.02, 0.42, 0, 0.06);
      caja(g, 1.35, 0.1, 1.5, mat({ map: o.acolchado, roughness: 0.92 }), 0.27, 0.57, 0, 0.05);
      caja(g, 0.34, 0.03, 1.47, mat({ map: o.manta, roughness: 0.97 }), 0.74, 0.622, 0, 0.012);
      for (const z of [-0.37, 0.37]) caja(g, 0.38, 0.14, 0.62, mat({ map: liso(o.almohada), roughness: 0.95 }), -0.62, 0.62, z, 0.06);
      if (o.abajo) { // tira de LED debajo: la luz cae al piso
        led(g, 1.86, 0.012, 0.012, o.abajo, 0.02, 0.095, 0.722); led(g, 0.012, 0.012, 1.42, o.abajo, 0.99, 0.095, 0);
        baño(g, 2.0, 0.5, o.abajo, 0.02, 0.016, 0.96, -PI / 2, 0, 0.5); const p = baño(g, 1.5, 0.5, o.abajo, 1.23, 0.017, 0, -PI / 2, 0, 0.5); p.rotation.set(-PI / 2, 0, PI / 2);
      }
    };
  }
  function mesaDeLuz(o) {
    return (g) => {
      caja(g, 0.45, 0.5, 0.4, mat({ color: o.cuerpo, roughness: 0.5, metalness: o.metal || 0 }), 0, 0.25, 0, 0.015);
      for (const y of [0.17, 0.36]) { caja(g, 0.39, 0.15, 0.012, mat({ color: o.cajon, roughness: 0.5 }), 0, y, 0.203, 0.004); caja(g, 0.1, 0.014, 0.014, mat({ color: o.manija, metalness: 0.7, roughness: 0.3 }), 0, y + 0.03, 0.214, 0.005); }
    };
  }
  function silla(o) { // butaca: asiento con bordes, respaldo con hombros y cojín
    return (g) => {
      g.rotation.y += 0.42; // apenas girada: se ven los monitores y se le ve la forma
      const t = mat({ map: liso(o.tapizado), roughness: o.brillo ?? 0.7 }), a = mat({ map: liso(o.acento), roughness: 0.6 });
      caja(g, 0.5, 0.09, 0.4, t, 0, 0.47, 0, 0.035); for (const z of [-0.23, 0.23]) caja(g, 0.5, 0.13, 0.1, a, 0, 0.49, z, 0.04);
      const r = new THREE.Group(); r.position.set(-0.25, 0.5, 0); r.rotation.z = 0.14; r.scale.y = 0.86; g.add(r);
      caja(r, 0.08, 0.78, 0.34, t, 0, 0.41, 0, 0.035); for (const z of [-0.2, 0.2]) { caja(r, 0.12, 0.44, 0.09, a, 0.02, 0.26, z, 0.035); caja(r, 0.11, 0.2, 0.09, a, 0.01, 0.62, z * 0.95, 0.035); }
      caja(r, 0.06, 0.12, 0.24, a, 0.06, 0.7, 0, 0.028);
      for (const z of [-0.29, 0.29]) { caja(g, 0.28, 0.03, 0.07, METAL, 0, 0.68, z, 0.012); caja(g, 0.04, 0.2, 0.03, METAL, -0.02, 0.58, z); }
      cilindro(g, 0.028, 0.028, 0.36, METAL, 0, 0.26, 0);
      for (let i = 0; i < 5; i++) { const v = i / 5 * PI * 2; caja(g, 0.3, 0.03, 0.045, o.pata ? mat({ color: o.pata, roughness: 0.4 }) : METAL, Math.cos(v) * 0.15, 0.06, Math.sin(v) * 0.15).rotation.y = -v; cilindro(g, 0.025, 0.025, 0.03, METAL, Math.cos(v) * 0.29, 0.025, Math.sin(v) * 0.29, 12).rotation.x = PI / 2; }
    };
  }
  function escritorio(o) {
    return (g) => {
      const tabla = mat({ color: o.tabla, map: o.veta || null, roughness: 0.42 });
      caja(g, 0.7, o.grosor || 0.035, 1.8, tabla, 0, 0.74, 0, 0.01);
      if (o.borde) { caja(g, 0.012, 0.03, 1.8, mat({ color: o.borde, roughness: 0.35 }), -0.352, 0.74, 0, 0.005); for (const z of [-0.902, 0.902]) caja(g, 0.7, 0.03, 0.012, mat({ color: o.borde, roughness: 0.35 }), 0, 0.74, z, 0.005); }
      const pata = mat({ color: o.pata, roughness: 0.4, metalness: o.patasMetal ?? 0.5 });
      for (const z of [-0.8, 0.8]) if (o.caballete) { caja(g, 0.06, 0.72, 0.06, pata, -0.2, 0.36, z).rotation.z = 0.16; caja(g, 0.06, 0.72, 0.06, pata, 0.2, 0.36, z).rotation.z = -0.16; caja(g, 0.46, 0.04, 0.04, pata, 0, 0.3, z); }
        else { caja(g, 0.07, 0.7, 0.05, pata, 0.05, 0.37, z); caja(g, 0.6, 0.035, 0.07, pata, 0, 0.02, z, 0.01); }
      caja(g, 0.4, 0.005, 1.0, mat({ map: o.alfombrilla, roughness: 0.95 }), -0.13, 0.76 + ((o.grosor || 0.035) - 0.035) / 2, 0, 0.002);
      const alto = 0.763 + ((o.grosor || 0.035) - 0.035) / 2;
      const monitor = (z, tex, giro) => {
        const m = new THREE.Group(), marco = new THREE.Mesh(new RoundedBoxGeometry(0.03, 0.38, 0.63, 3, 0.008), mat({ color: o.marco || '#111317', roughness: 0.35 }));
        marco.castShadow = true; m.add(marco); const pan = plano(m, 0.6, 0.34, pantallaDe(tex), -0.0155, 0, 0, -PI / 2, false); pan.receiveShadow = false;
        m.position.set(0.12, 1.04, z); m.rotation.y = giro; g.add(m); caja(g, 0.04, 0.26, 0.05, METAL, 0.16, 0.87, z); caja(g, 0.2, 0.012, 0.22, METAL, 0.14, alto, z);
      };
      monitor(-0.35, o.pantallas[0], -0.12); monitor(0.34, o.pantallas[1], 0.12);
      caja(g, 0.16, 0.022, 0.44, mat({ color: o.teclado, roughness: 0.6 }), -0.16, alto + 0.008, 0, 0.006);
      const teclas = textura(440, 160, (c, w, h) => { c.fillStyle = '#08090c'; c.fillRect(0, 0, w, h); for (let f = 0; f < 5; f++) for (let k = 0; k < 14; k++) { c.fillStyle = o.teclas(k / 13, f / 4); c.fillRect(8 + k * 30.5, 8 + f * 29.5, 25, 24); } });
      const mt = resplandecer(mat({ map: teclas, emissive: '#ffffff', emissiveMap: teclas, roughness: 0.7 }), 0.75, 0.02); const te = plano(g, 0.43, 0.15, mt, -0.16, alto + 0.0205, 0, 0, false); te.rotation.set(-PI / 2, 0, -PI / 2);
      caja(g, 0.1, 0.028, 0.06, mat({ color: o.teclado, roughness: 0.4 }), -0.15, alto + 0.01, 0.4, 0.012);
      // joystick, apoyado a la izquierda
      const j = new THREE.Group(); j.position.set(-0.2, alto + 0.025, -0.47); j.rotation.y = 0.5; g.add(j); const mj = mat({ color: o.mando, roughness: 0.45 });
      caja(j, 0.07, 0.03, 0.1, mj, 0, 0, 0, 0.014); for (const z of [-0.055, 0.055]) { const q = caja(j, 0.1, 0.032, 0.036, mj, -0.022, -0.003, z, 0.015); q.rotation.y = z > 0 ? 0.3 : -0.3; cilindro(j, 0.011, 0.011, 0.014, METAL, 0.005, 0.022, z * 0.55, 14); }
    };
  }
  const panelJarvis = K.PANTALLA_JARVIS;
  const vacio = () => {};

  // ==========================================================================================================
  // 1 · SALÓN DE ARCADE: alfombra de sala de juegos, laberinto de neón en la pared y una máquina propia.
  // ==========================================================================================================
  const arcade = () => {
    const AZUL = '#3D63FF', ROSA = '#FF2E88', AMAR = '#FFD23F', AGUA = '#19D3C5', NOCHE = '#1b1538';
    const piso = mat({ roughness: 1, map: textura(1024, 1024, (g, w, h) => {
      g.fillStyle = '#191333'; g.fillRect(0, 0, w, h); const col = [ROSA, AGUA, AMAR, AZUL, '#8D5BFF'];
      const formas = [
        (s) => { g.beginPath(); g.moveTo(-s, 0); for (let i = 0; i < 4; i++) g.quadraticCurveTo(-s + (i + 0.5) * s / 2, i % 2 ? s * 0.5 : -s * 0.5, -s + (i + 1) * s / 2, 0); g.stroke(); },
        (s) => { g.beginPath(); g.moveTo(0, -s * 0.7); g.lineTo(s * 0.7, s * 0.5); g.lineTo(-s * 0.7, s * 0.5); g.closePath(); g.stroke(); },
        (s) => { g.beginPath(); g.arc(0, 0, s * 0.5, 0, 7); g.fill(); g.globalCompositeOperation = 'source-over'; g.fillStyle = '#191333'; g.beginPath(); g.arc(s * 0.16, -s * 0.12, s * 0.36, 0, 7); g.fill(); },
        (s) => { for (let i = 0; i < 3; i++) g.fillRect(-s * 0.6, -s * 0.4 + i * s * 0.32, s * 1.2, s * 0.13); },
        (s) => { g.beginPath(); g.moveTo(-s * 0.7, s * 0.3); g.lineTo(-s * 0.25, -s * 0.35); g.lineTo(s * 0.15, s * 0.3); g.lineTo(s * 0.65, -s * 0.35); g.stroke(); },
      ];
      for (let i = 0; i < 46; i++) {
        const f = i % formas.length, c = col[(i * 3 + (i / 5 | 0)) % 5], x = ((i % 7) + 0.5 + (azar() - 0.5) * 0.7) * w / 7, y = ((i / 7 | 0) + 0.5 + (azar() - 0.5) * 0.7) * h / 7, s = 46 + azar() * 26, a = azar() * 6.3;
        for (const dx of [-w, 0, w]) for (const dy of [-h, 0, h]) { g.save(); g.translate(x + dx, y + dy); g.rotate(a); g.strokeStyle = g.fillStyle = c; g.lineWidth = 13; g.lineCap = g.lineJoin = 'round'; formas[f](s); g.restore(); }
      }
      for (let i = 0; i < 260; i++) { g.fillStyle = col[i % 5]; g.globalAlpha = 0.6; g.fillRect(azar() * w, azar() * h, 5, 5); } g.globalAlpha = 1; ruido(g, w, h, 30);
    }, [2, 1.5]) });
    const pared = mat({ roughness: 0.92, map: textura(256, 256, (g, w, h) => { g.fillStyle = '#3a2d6b'; g.fillRect(0, 0, w, h); ruido(g, w, h, 8); }, [3, 2]) });
    const juego = textura(640, 380, (g, w, h) => {
      g.fillStyle = '#080618'; g.fillRect(0, 0, w, h); for (let i = 0; i < 90; i++) { g.fillStyle = ['#fff', '#6f7cff', '#ff8fc0'][i % 3]; g.globalAlpha = 0.3 + azar() * 0.6; g.fillRect(azar() * w, azar() * h, 3, 3); } g.globalAlpha = 1;
      for (let f = 0; f < 3; f++) for (let i = 0; i < 7; i++) sprite(g, BICHO, { a: [ROSA, AMAR, AGUA][f], b: '#fff' }, 62 + i * 76, 54 + f * 58, 6);
      sprite(g, NAVE, { a: '#E8F0FA', b: AZUL, c: ROSA }, 300, 306, 7); g.fillStyle = AMAR; g.fillRect(322, 250, 5, 26); g.fillRect(322, 212, 5, 26);
      g.font = 'bold 24px Consolas, monospace'; g.fillStyle = '#fff'; g.fillText('PUNTOS 048200', 20, 32); g.fillStyle = ROSA; g.fillText('NIVEL 7', w - 120, 32);
    });
    const records = textura(800, 460, (g, w, h) => {
      g.fillStyle = '#0a0720'; g.fillRect(0, 0, w, h); g.textAlign = 'center'; g.font = 'bold 54px Consolas, monospace'; g.fillStyle = AMAR; g.fillText('MEJORES PUNTAJES', w / 2, 78);
      g.font = 'bold 38px Consolas, monospace'; [['1º', '999900', 'JRV', ROSA], ['2º', '842150', 'AUR', AGUA], ['3º', '731000', 'P-1', AZUL], ['4º', '615400', 'NEO', '#E8F0FA'], ['5º', '508250', 'ZEN', '#8D5BFF']].forEach(([a, b, c, k], i) => { g.fillStyle = k; g.fillText(`${a}   ${b}   ${c}`, w / 2, 158 + i * 58); });
      g.fillStyle = 'rgba(0,0,0,0.25)'; for (let y = 0; y < h; y += 4) g.fillRect(0, y, w, 1.5);
    });
    return {
      piso, pared, zocalo: '#120d26', relleno: ['#8f7bff', 0.55], tele: records, ambiental: '#FF2E88', torre: '#3D63FF',
      muebles: {
        alfombra: vacio,
        cama: cama({ base: '#14102a', cabecera: '#221a47', canal: '#33276a', sabana: '#d9d5ea', almohada: '#e9e6f4', abajo: AZUL, manta: tejido((g, w, h) => { [ROSA, '#FF7A3D', AMAR, AGUA, AZUL].forEach((c, i) => { g.fillStyle = c; g.fillRect(i * w / 5, 0, w / 5 + 1, h); }); }),
          acolchado: tejido((g, w, h) => { g.fillStyle = '#241b52'; g.fillRect(0, 0, w, h); for (let j = 0; j < 4; j++) for (let i = 0; i < 4; i++) sprite(g, (i + j) % 2 ? BICHO : NAVE, { a: '#4a3c93', b: '#241b52', c: '#4a3c93' }, 34 + i * 128, 38 + j * 128, 8); }) }),
        mesa_de_luz: mesaDeLuz({ cuerpo: '#171130', cajon: '#241b4a', manija: AMAR }),
        silla: silla({ tapizado: '#1a1530', acento: ROSA, pata: '#d8d6e6' }),
        escritorio: escritorio({ tabla: '#17122b', borde: ROSA, pata: '#0f0b1f', teclado: '#120e22', mando: AMAR, pantallas: [juego, panelJarvis], teclas: (x) => `hsl(${220 + x * 130},95%,62%)`,
          alfombrilla: textura(256, 512, (g, w, h) => { g.fillStyle = '#0f0b20'; g.fillRect(0, 0, w, h); g.strokeStyle = AZUL; g.lineWidth = 3; for (let i = 0; i < 9; i++) { g.beginPath(); g.moveTo(0, i * 64); g.lineTo(w, i * 64); g.stroke(); } for (let i = 1; i < 4; i++) { g.beginPath(); g.moveTo(i * 64, 0); g.lineTo(i * 64, h); g.stroke(); } }) }),
      },
      decorar() {
        const n = zona.norte, e = zona.este;
        // Zócalo alto con su moldura rosa, como el canto de las máquinas.
        caja(n, 4, 0.86, 0.012, mat({ color: '#15102b', roughness: 0.6 }), 2, 0.51, 0.007); led(n, 4, 0.018, 0.018, ROSA, 2, 0.95, 0.012);
        caja(e, 0.012, 0.86, 3, mat({ color: '#15102b', roughness: 0.6 }), 3.993, 0.51, 1.5); led(e, 0.018, 0.018, 3, ROSA, 3.988, 0.95, 1.5);
        plano(n, 4, 1.62, mat({ color: NOCHE, roughness: 0.9 }), 2, 1.78, 0.005);
        // El laberinto: paredes con doble línea; los puntos van por los pasillos.
        const C = 80, tramos = [[[0, 0], [20, 0]], [[0, 8], [20, 8]], [[1.5, 1.6], [4, 1.6], [4, 3.2]], [[1.5, 3.2], [2.4, 3.2]], [[1.5, 4.8], [1.5, 6.4], [4, 6.4]], [[3.2, 4.8], [5.6, 4.8]], [[5.6, 0], [5.6, 3.2], [7.2, 3.2]], [[5.6, 6.4], [7.4, 6.4]], [[7.2, 1.6], [9.2, 1.6]], [[8.9, 3.2], [8.9, 6.4]], [[8.9, 4.8], [7.3, 4.8]],
          [[10.8, 0], [10.8, 1.6]], [[10.5, 3.2], [12.4, 3.2], [12.4, 1.6]], [[10.5, 4.8], [10.5, 6.4], [12.2, 6.4]], [[12.2, 4.8], [14, 4.8], [14, 3.2]], [[14, 1.6], [16, 1.6]], [[13.8, 6.4], [15.6, 6.4], [15.6, 3.2], [17.2, 3.2]], [[17.6, 0], [17.6, 1.6]], [[17.2, 4.8], [18.6, 4.8]], [[17.2, 6.4], [17.2, 8]], [[18.8, 1.6], [18.8, 3.2]], [[18.8, 6.4], [20, 6.4]]];
        const lejos = (px, py) => { let d = 99; for (const t of tramos) for (let i = 1; i < t.length; i++) { const [a, b] = [t[i - 1], t[i]], L = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2, k = Math.max(0, Math.min(1, ((px - a[0]) * (b[0] - a[0]) + (py - a[1]) * (b[1] - a[1])) / L)); d = Math.min(d, Math.hypot(px - a[0] - k * (b[0] - a[0]), py - a[1] - k * (b[1] - a[1]))); } return d; };
        cartel(n, 4, 1.6, (g) => {
          g.lineCap = g.lineJoin = 'round'; const trazar = (a) => { g.lineWidth = a; for (const t of tramos) { g.beginPath(); t.forEach(([x, y], i) => i ? g.lineTo(x * C, y * C) : g.moveTo(x * C, y * C)); g.stroke(); } };
          g.strokeStyle = AZUL; trazar(46); g.globalCompositeOperation = 'destination-out'; trazar(34); g.globalCompositeOperation = 'source-over';
          g.fillStyle = AMAR; for (let y = 0.8; y < 8; y += 0.8) for (let x = 0.7; x < 20; x += 0.8) if (lejos(x, y) > 0.68 && !(x > 7.9 && x < 13 && y > 3.4 && y < 4.4)) { g.beginPath(); g.arc(x * C, y * C, 5, 0, 7); g.fill(); }
          sprite(g, NAVE, { a: '#ffffff', b: AMAR, c: ROSA }, 11.05 * C, 3.55 * C, 8); [ROSA, AGUA].forEach((c, i) => sprite(g, BICHO, { a: c, b: '#fff' }, (9.55 + 5.1 * i) * C, (3.62 - 1.6 * i) * C, 8));
        }, 2, 1.75, 0.012, 0, 0.95, 400, 0.8);
        baño(n, 4, 0.9, AZUL, 2, 0.02, 0.45, -PI / 2, 0, 0.12); luz(n, '#5B74FF', 2.6, 4, 1.4, 1.7, 0.55); luz(n, ROSA, 1.3, 2.6, 3.1, 1.0, 0.5);
        // La tele como marquesina: lamparitas alrededor.
        cartel(e, 1.62, 1.1, (g, w, h) => { g.fillStyle = AMAR; const m = 40; for (let i = 0; i <= 14; i++) for (const y of [m, h - m]) { g.beginPath(); g.arc(m + i * (w - 2 * m) / 14, y, 9, 0, 7); g.fill(); } for (let i = 1; i < 9; i++) for (const x of [m, w - m]) { g.beginPath(); g.arc(x, m + i * (h - 2 * m) / 9, 9, 0, 7); g.fill(); } }, 3.985, 1.85, 1.5, -PI / 2, 1);
        // La máquina.
        const g = grupo(2.3, 0, 0.06, 90); const costado = new THREE.Shape([[0, 0], [0.56, 0], [0.56, 0.78], [0.66, 0.86], [0.64, 0.93], [0.42, 1.0], [0.33, 1.44], [0.5, 1.5], [0.5, 1.76], [0, 1.76]].map(p => new THREE.Vector2(...p)));
        for (const z of [-0.31, 0.28]) { const m = new THREE.Mesh(new THREE.ExtrudeGeometry(costado, { depth: 0.03, bevelEnabled: false }), mat({ color: ROSA, roughness: 0.45 })); m.position.z = z; m.castShadow = m.receiveShadow = true; g.add(m); }
        const interior = new THREE.Shape([[0.01, 0.01], [0.53, 0.01], [0.53, 0.77], [0.63, 0.86], [0.61, 0.91], [0.39, 0.98], [0.3, 1.45], [0.47, 1.52], [0.47, 1.74], [0.01, 1.74]].map(p => new THREE.Vector2(...p)));
        const cuerpo = new THREE.Mesh(new THREE.ExtrudeGeometry(interior, { depth: 0.56, bevelEnabled: false }), mat({ color: '#120d26', roughness: 0.55 })); cuerpo.position.z = -0.28; cuerpo.castShadow = true; g.add(cuerpo);
        const pj = resplandecer(pantallaDe(juego), 1.1, 0.03), pp = plano(g, 0.5, 0.42, pj, 0.349, 1.215, 0, PI / 2, false); pp.rotation.order = 'YXZ'; pp.rotation.x = -0.19;
        const marq = textura(560, 220, (c, w, h) => { const d = c.createLinearGradient(0, 0, w, 0); d.addColorStop(0, ROSA); d.addColorStop(0.5, '#FF7A3D'); d.addColorStop(1, AMAR); c.fillStyle = d; c.fillRect(0, 0, w, h); c.fillStyle = '#1b1538'; c.font = '900 118px "Arial Black", Impact, sans-serif'; c.textAlign = 'center'; c.fillText('JARVIS', w / 2, 152); });
        plano(g, 0.55, 0.215, resplandecer(pantallaDe(marq), 1.25, 0.04), 0.473, 1.63, 0, PI / 2, false);
        const palo = cilindro(g, 0.007, 0.007, 0.07, METAL, 0.52, 0.985, 0.14, 10); palo.rotation.z = -0.25; const bola = new THREE.Mesh(new THREE.SphereGeometry(0.02, 16, 16), mat({ color: '#ff3b4e', roughness: 0.25 })); bola.position.set(0.53, 1.025, 0.14); g.add(bola);
        [[AMAR, 0.02], [AGUA, -0.05], ['#fff', -0.12]].forEach(([c, z], i) => { for (const x of [0.49, 0.55]) { const b = cilindro(g, 0.017, 0.017, 0.014, mat({ color: c, roughness: 0.3, emissive: c, emissiveIntensity: 0.25 }), x, x > 0.52 ? 0.938 : 0.955, z, 16); b.rotation.z = -0.3; } });
        caja(g, 0.01, 0.2, 0.16, mat({ color: '#2b2250', roughness: 0.5 }), 0.534, 0.36, 0, 0.004); for (const z of [-0.035, 0.035]) { const m = resplandecer(mat({ color: '#ff5b3d', emissive: '#ff5b3d' }), 1.6, 0.05); caja(g, 0.008, 0.045, 0.022, m, 0.541, 0.38, z); }
        luz(g, '#FF7A3D', 0.9, 1.6, 0.95, 1.35, 0); g.traverse(h => { h.raycast = () => {}; });
      },
    };
  };

  // ==========================================================================================================
  // 2 · HANGAR: cabina de una nave, clara y técnica; una compuerta redonda con aro de luz.
  // ==========================================================================================================
  const hangar = () => {
    const NAR = '#FF6A1A', HIELO = '#BFE9FF', GRIS = '#c2c9cf', OSC = '#2b3138';
    const paneles = (g, w, h, M) => { // M: pixeles por metro
      g.fillStyle = '#b4bcc3'; g.fillRect(0, 0, w, h);
      const alturas = [0, 0.5, 1.35, 2.2, 2.6]; for (let f = 0; f < 4; f++) { let x = f % 2 ? -0.35 * M : 0; while (x < w) { const a = (f === 1 || f === 2 ? 1 : 0.66) * M, y0 = h - alturas[f + 1] * M, y1 = h - alturas[f] * M, t = 184 + azar() * 16 | 0;
        g.fillStyle = `rgb(${t},${t + 7},${t + 12})`; g.fillRect(x + 3, y0 + 3, a - 6, y1 - y0 - 6); g.fillStyle = 'rgba(255,255,255,0.45)'; g.fillRect(x + 3, y0 + 3, a - 6, 2); g.fillStyle = '#5d666e'; g.fillRect(x, y0, 3, y1 - y0); g.fillRect(x, y0, a, 3);
        g.fillStyle = '#7b858e'; for (const [px, py] of [[14, 14], [a - 14, 14], [14, y1 - y0 - 14], [a - 14, y1 - y0 - 14]]) { g.beginPath(); g.arc(x + px, y0 + py, 3.2, 0, 7); g.fill(); }
        if (azar() > 0.72) { g.fillStyle = '#4b545c'; for (let k = 0; k < 6; k++) g.fillRect(x + a * 0.3, y0 + (y1 - y0) * 0.35 + k * 11, a * 0.4, 5); } x += a; } }
      ruido(g, w, h, 7);
    };
    const M = 400;
    const pared = mat({ roughness: 0.55, metalness: 0.15, map: textura(1600, 1040, (g, w, h) => paneles(g, w, h, M)) });
    const rayas = (g, x, y, w, h, paso = 40) => { g.save(); g.beginPath(); g.rect(x, y, w, h); g.clip(); g.fillStyle = NAR; g.fillRect(x, y, w, h); g.fillStyle = '#1d2126'; for (let i = -h; i < w + h; i += paso * 2) { g.beginPath(); g.moveTo(x + i, y + h); g.lineTo(x + i + h, y); g.lineTo(x + i + h + paso, y); g.lineTo(x + i + paso, y + h); g.fill(); } g.restore(); };
    const piso = mat({ roughness: 0.55, metalness: 0.1, map: textura(2048, 1536, (g, w, h) => { // 512 px por metro; arriba es el norte
      g.fillStyle = '#343a41'; g.fillRect(0, 0, w, h); for (let y = 0; y < 3; y++) for (let x = 0; x < 4; x++) { const t = 50 + azar() * 7 | 0; g.fillStyle = `rgb(${t},${t + 6},${t + 12})`; g.fillRect(x * 512 + 4, y * 512 + 4, 504, 504); }
      g.fillStyle = 'rgba(255,255,255,0.05)'; for (let y = 24; y < h; y += 32) for (let x = 24 + (y / 32 % 2 | 0) * 16; x < w; x += 32) g.fillRect(x, y, 9, 9);
      rayas(g, 470, 6, 850, 46, 34); g.fillStyle = NAR; g.fillRect(1090, 300, 14, 900); g.fillRect(1090, 1186, 760, 14);
      g.fillStyle = '#dfe5ea'; g.font = '900 150px "Arial Black", Impact, sans-serif'; g.fillText('BAHÍA 01', 330, 1430); g.fillStyle = NAR; for (let i = 0; i < 3; i++) { g.beginPath(); g.moveTo(1190 + i * 74, 1310); g.lineTo(1234 + i * 74, 1370); g.lineTo(1190 + i * 74, 1430); g.lineTo(1222 + i * 74, 1430); g.lineTo(1266 + i * 74, 1370); g.lineTo(1222 + i * 74, 1310); g.fill(); }
      ruido(g, w, h, 9);
    }) });
    const cabina = textura(640, 380, (g, w, h) => {
      const c = g.createRadialGradient(420, 210, 20, 420, 210, 420); c.addColorStop(0, '#16324a'); c.addColorStop(1, '#04080d'); g.fillStyle = c; g.fillRect(0, 0, w, h); for (let i = 0; i < 160; i++) { g.fillStyle = '#fff'; g.globalAlpha = azar(); g.fillRect(azar() * w, azar() * h, 2, 2); } g.globalAlpha = 1;
      const p = g.createRadialGradient(440, 170, 10, 480, 210, 130); p.addColorStop(0, '#ffb27a'); p.addColorStop(0.6, '#b4491a'); p.addColorStop(1, '#2a0f08'); g.fillStyle = p; g.beginPath(); g.arc(480, 210, 105, 0, 7); g.fill();
      g.strokeStyle = HIELO; g.lineWidth = 2; g.beginPath(); g.arc(250, 190, 60, 0, 7); g.moveTo(170, 190); g.lineTo(220, 190); g.moveTo(280, 190); g.lineTo(330, 190); g.moveTo(250, 110); g.lineTo(250, 160); g.moveTo(250, 220); g.lineTo(250, 270); g.stroke();
      g.fillStyle = HIELO; g.font = '18px Consolas, monospace'; g.fillText('VEL 2.410', 24, 40); g.fillText('ALT 38.0', 24, 64); g.fillStyle = NAR; g.fillRect(24, 330, 220, 12); g.fillStyle = HIELO; g.fillRect(24, 350, 300, 8);
    });
    const planeta = textura(800, 460, (g, w, h) => {
      g.fillStyle = '#04070c'; g.fillRect(0, 0, w, h); for (let i = 0; i < 240; i++) { g.fillStyle = '#fff'; g.globalAlpha = azar() * 0.9; const s = azar() > 0.94 ? 3 : 1.6; g.fillRect(azar() * w, azar() * h, s, s); } g.globalAlpha = 1;
      const p = g.createRadialGradient(330, 380, 60, 420, 620, 420); p.addColorStop(0, '#ffd7b0'); p.addColorStop(0.35, '#e0752f'); p.addColorStop(0.8, '#6b2712'); p.addColorStop(1, '#1c0b07'); g.fillStyle = p; g.beginPath(); g.arc(420, 620, 400, 0, 7); g.fill(); g.strokeStyle = 'rgba(255,190,140,0.55)'; g.lineWidth = 5; g.beginPath(); g.arc(420, 620, 402, 3.3, 6.1); g.stroke();
      g.fillStyle = '#cfd6dc'; g.beginPath(); g.arc(640, 110, 34, 0, 7); g.fill(); g.fillStyle = '#04070c'; g.beginPath(); g.arc(654, 102, 31, 0, 7); g.fill();
    });
    return {
      piso, pared, zocalo: '#4a525a', relleno: ['#a9c4d6', 0.4], tele: planeta, ambiental: '#BFE9FF', torre: '#FF6A1A',
      muebles: {
        alfombra: vacio,
        cama: cama({ base: '#d5dade', metal: 0.2, cabecera: '#3a424a', canal: '#535d66', sabana: '#e8ebee', almohada: '#f1f3f5', abajo: HIELO, manta: liso(NAR), acolchado: tejido((g, w, h) => { g.fillStyle = '#59636d'; g.fillRect(0, 0, w, h); g.strokeStyle = '#46505a'; g.lineWidth = 5; for (let i = -w; i < w * 2; i += 86) { g.beginPath(); g.moveTo(i, 0); g.lineTo(i + h, h); g.moveTo(i + h, 0); g.lineTo(i, h); g.stroke(); } }) }),
        mesa_de_luz: mesaDeLuz({ cuerpo: '#cdd3d8', cajon: '#dfe3e7', manija: NAR, metal: 0.2 }),
        silla: silla({ tapizado: '#e4e7ea', acento: NAR, brillo: 0.5, pata: '#3a424a' }),
        escritorio: escritorio({ tabla: '#dfe3e6', borde: '#3a424a', pata: NAR, patasMetal: 0.2, caballete: true, teclado: '#2b3138', mando: '#f2f3f4', pantallas: [cabina, panelJarvis], teclas: (x, y) => ((x * 13 | 0) + (y * 4 | 0)) % 9 === 0 ? NAR : '#9fd0ea',
          alfombrilla: textura(256, 512, (g, w, h) => { g.fillStyle = '#2b3138'; g.fillRect(0, 0, w, h); g.strokeStyle = '#4a545d'; g.lineWidth = 2; for (let r = 40; r < 420; r += 44) { g.beginPath(); g.arc(w / 2, h / 2, r, 0, 7); g.stroke(); } g.fillStyle = NAR; g.fillRect(0, h - 26, w, 26); }) }),
      },
      decorar() {
        const n = zona.norte, e = zona.este, hierro = mat({ color: '#4b545d', roughness: 0.42, metalness: 0.45 }), blanco = mat({ color: '#d9dee2', roughness: 0.4, metalness: 0.2 });
        // La compuerta: marco, hoja en tres gajos y aro de luz.
        const d = enZona('norte', 1.72, 1.28, 0), R = 0.98;
        const marco = new THREE.Mesh(new THREE.TorusGeometry(R, 0.085, 20, 72), hierro); marco.scale.z = 0.7; marco.castShadow = true; d.add(marco);
        const hoja = textura(1024, 1024, (g, w, h) => { const c = w / 2; g.fillStyle = '#a9b2ba'; g.fillRect(0, 0, w, h); for (let i = 0; i < 3; i++) { const a = -PI / 2 + i * PI * 2 / 3; g.save(); g.translate(c, c); g.rotate(a); g.fillStyle = ['#b8c0c7', '#a5aeb6', '#afb8c0'][i]; g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, c, 0, PI * 2 / 3); g.fill(); g.strokeStyle = '#3a424a'; g.lineWidth = 14; g.beginPath(); g.moveTo(0, 0); g.lineTo(c, 0); g.stroke(); g.restore(); g.save(); g.translate(c, c); g.rotate(a + PI / 3); g.strokeStyle = '#7d8790'; g.lineWidth = 8; g.strokeRect(170, -86, 210, 172); g.fillStyle = NAR; g.fillRect(410, -52, 26, 104); g.restore(); }
          g.fillStyle = '#4b545d'; g.beginPath(); g.arc(c, c, 128, 0, 7); g.fill(); g.fillStyle = '#e4e8eb'; g.beginPath(); g.arc(c, c, 104, 0, 7); g.fill(); g.fillStyle = '#2b3138'; g.font = '900 118px "Arial Black", Impact, sans-serif'; g.textAlign = 'center'; g.fillText('01', c, c + 42); ruido(g, w, h, 7); });
        const disco = new THREE.Mesh(new THREE.CircleGeometry(R - 0.03, 72), mat({ map: hoja, roughness: 0.45, metalness: 0.25 })); disco.position.z = 0.02; disco.receiveShadow = true; d.add(disco);
        for (let i = 0; i < 12; i++) { const a = i / 12 * PI * 2, b = cilindro(d, 0.02, 0.02, 0.03, blanco, Math.cos(a) * R, Math.sin(a) * R, 0.065, 12); b.rotation.x = PI / 2; }
        cartel(d, 2.5, 2.5, (g, w) => { g.strokeStyle = '#d9f2ff'; g.lineWidth = 12; g.beginPath(); g.arc(w / 2, w / 2, (R - 0.12) * 400, 0, 7); g.stroke(); }, 0, 0, 0.03, 0, 0.95, 400, 1.1);
        luz(d, HIELO, 3.2, 4.2, 0, 0.1, 0.75);
        // Caños por arriba y el que baja al escritorio.
        for (const [y, r, m] of [[2.42, 0.045, hierro], [2.31, 0.028, mat({ color: NAR, roughness: 0.4 })]]) { const c = cilindro(n, r, r, 4, m, 2, y, 0.06, 18); c.rotation.z = PI / 2; for (const x of [0.25, 0.7, 2.8, 3.4]) { const a = cilindro(n, r + 0.012, r + 0.012, 0.03, blanco, x, y, 0.06, 18); a.rotation.z = PI / 2; } }
        cilindro(n, 0.028, 0.028, 1.95, mat({ color: NAR, roughness: 0.4 }), 3.55, 1.33, 0.06, 18);
        // Tubos de luz a los costados y señalización.
        for (const x of [0.36, 2.86]) { caja(n, 0.09, 1.1, 0.03, hierro, x, 1.45, 0.018, 0.01); led(n, 0.035, 1.0, 0.012, '#e6f6ff', x, 1.45, 0.036); baño(n, 0.7, 1.4, HIELO, x, 1.45, 0.009, 0, 0, 0.35, redondo); }
        const rotulo = (padre, w, h, pintar, x, y, z, ry) => { const t = textura(w * 500, h * 500, pintar); return plano(padre, w, h, mat({ map: t, transparent: true, roughness: 0.6 }), x, y, z, ry); };
        rotulo(n, 0.5, 0.2, (g, w, h) => { g.fillStyle = NAR; g.fillRect(0, 0, w, h); g.fillStyle = '#1d2126'; g.font = '900 66px "Arial Black", Impact, sans-serif'; g.textAlign = 'center'; g.fillText('J-07', w / 2, 74); }, 3.3, 2.13, 0.006, 0);
        rotulo(e, 2.9, 0.1, (g, w, h) => rayas(g, 0, 0, w, h, 26), 3.994, 1.32, 1.5, -PI / 2);
        led(e, 0.014, 0.014, 1.36, '#e6f6ff', 3.985, 2.28, 1.5); baño(e, 1.6, 0.5, HIELO, 3.992, 2.02, 1.5, 0, -PI / 2, 0.35);
        // Cajones de carga.
        const cajon = (x, y, z, a, h, p, c, giro = 0) => { const g = grupo(x, y, z, giro); caja(g, a, h, p, mat({ color: c, roughness: 0.55, metalness: 0.15 }), 0, h / 2, 0, 0.02); for (const sx of [-1, 1]) for (const sz of [-1, 1]) caja(g, 0.05, h + 0.012, 0.05, hierro, sx * (a / 2 - 0.018), h / 2, sz * (p / 2 - 0.018), 0.008); caja(g, a * 0.5, 0.03, 0.02, hierro, 0, h * 0.7, p / 2 + 0.004, 0.006);
          const t = textura(256, 128, (q, w, k) => { q.fillStyle = '#eef1f3'; q.fillRect(0, 0, w, k); q.fillStyle = '#1d2126'; q.font = 'bold 40px Consolas, monospace'; q.fillText('CARGA', 18, 50); for (let i = 0; i < 26; i++) q.fillRect(18 + i * 8, 70, 1 + (i * 7 % 4), 40); }); plano(g, 0.16, 0.08, mat({ map: t }), 0, h * 0.35, p / 2 + 0.002); g.traverse(o => { o.raycast = () => {}; }); };
        cajon(2.86, 0, 0.27, 0.56, 0.36, 0.4, '#8b959e', 4); cajon(2.84, 0.372, 0.26, 0.42, 0.28, 0.34, NAR, -9); cajon(0.36, 0, 0.3, 0.5, 0.42, 0.42, '#5d666f', 0);
      },
    };
  };

  // ==========================================================================================================
  // 3 · REFUGIO DEL GREMIO: madera, verde y luz de lámpara; un mapa, un cofre y pociones que se encienden.
  // ==========================================================================================================
  const refugio = () => {
    const ORO = '#FFC46B', VERDE = '#3f5e49';
    const tablas = (g, w, h, n, base, vertical) => { const [L, A] = vertical ? [w, h] : [h, w], t = L / n; for (let f = 0; f < n; f++) { let p = vertical ? 0 : -azar() * 300; while (p < A) { const largo = vertical ? A : 260 + azar() * 300, k = 0.82 + azar() * 0.32; g.fillStyle = `rgb(${base.map(b => b * k | 0)})`; vertical ? g.fillRect(f * t, p, t, largo) : g.fillRect(p, f * t, largo, t);
        for (let i = 0; i < 10; i++) { g.strokeStyle = `rgba(30,15,6,${0.1 + azar() * 0.16})`; g.lineWidth = 1 + azar() * 2; g.beginPath(); const d = f * t + azar() * t; if (vertical) { g.moveTo(d, p); g.bezierCurveTo(d + 8, p + largo * 0.3, d - 8, p + largo * 0.7, d, p + largo); } else { g.moveTo(p, d); g.bezierCurveTo(p + largo * 0.3, d + 7, p + largo * 0.7, d - 7, p + largo, d); } g.stroke(); }
        g.fillStyle = 'rgba(20,10,5,0.65)'; vertical ? 0 : g.fillRect(p, f * t, 3, t); p += largo; } g.fillStyle = 'rgba(20,10,5,0.65)'; vertical ? g.fillRect(f * t, 0, 4, h) : g.fillRect(0, f * t, w, 3); } ruido(g, w, h, 12); };
    const piso = mat({ roughness: 0.6, map: textura(1024, 1024, (g, w, h) => tablas(g, w, h, 8, [112, 72, 44], false), [2, 1.6]) });
    const pared = mat({ roughness: 0.96, map: textura(512, 512, (g, w, h) => { g.fillStyle = VERDE; g.fillRect(0, 0, w, h); for (let i = 0; i < 260; i++) { g.fillStyle = `rgba(${azar() > 0.5 ? '255,255,255' : '0,0,0'},0.025)`; g.beginPath(); g.ellipse(azar() * w, azar() * h, 20 + azar() * 50, 8 + azar() * 18, azar() * 3, 0, 7); g.fill(); } ruido(g, w, h, 9); }, [3, 2]) });
    const veta = textura(512, 1024, (g, w, h) => tablas(g, w, h, 4, [150, 98, 58], true));
    const madera = mat({ map: veta, roughness: 0.5 }), oscura = mat({ color: '#4a2f1d', roughness: 0.55 }), laton = mat({ color: '#c8963e', metalness: 0.75, roughness: 0.32 });
    const pixel = (W, H, pintar) => (g, w, h) => { const c = document.createElement('canvas'); c.width = W; c.height = H; pintar(c.getContext('2d'), W, H); g.imageSmoothingEnabled = false; g.drawImage(c, 0, 0, w, h); };
    const paisaje = pixel(128, 76, (g, w, h) => {
      ['#26365c', '#3d5180', '#7a6d92', '#d98f6f', '#f3c079'].forEach((c, i) => { g.fillStyle = c; g.fillRect(0, i * 9, w, 9); }); g.fillStyle = '#ffe9b0'; g.beginPath(); g.arc(94, 32, 6, 0, 7); g.fill();
      const cerro = (c, y, a, f) => { g.fillStyle = c; for (let x = 0; x < w; x++) g.fillRect(x, y + Math.round(Math.sin(x * f) * a + Math.sin(x * f * 2.7) * a * 0.5), 1, h); }; cerro('#4c5d83', 38, 6, 0.09); cerro('#35593f', 48, 4, 0.07); cerro('#27452f', 58, 3, 0.12);
      g.fillStyle = '#5b4028'; g.fillRect(30, 44, 14, 14); g.fillStyle = '#8a3b2c'; for (let i = 0; i < 7; i++) g.fillRect(28 + i, 44 - i, 18 - i * 2, 1); g.fillStyle = '#ffd27a'; g.fillRect(34, 49, 3, 3); for (const x of [6, 14, 60, 70, 112, 120]) { g.fillStyle = '#1f3a27'; for (let i = 0; i < 9; i++) g.fillRect(x - (i >> 1), 44 + i, i + 1 - (i % 2), 1); g.fillStyle = '#3c2817'; g.fillRect(x, 53, 1, 4); }
      g.fillStyle = '#c94d4d'; g.fillRect(56, 60, 3, 5); g.fillStyle = '#f0c9a0'; g.fillRect(56, 57, 3, 3); g.fillStyle = '#e8edf2'; g.fillRect(60, 58, 1, 6);
      g.fillStyle = '#1a1310'; g.fillRect(3, 3, 42, 5); g.fillRect(3, 10, 34, 5); g.fillStyle = '#d8453f'; g.fillRect(4, 4, 33, 3); g.fillStyle = '#4b8fe0'; g.fillRect(4, 11, 24, 3);
    });
    const juego = textura(640, 380, paisaje), tele = textura(800, 460, pixel(134, 77, (g, w, h) => { // un fogón de noche
      ['#0d1730', '#132347', '#1d3560', '#2c4a72'].forEach((c, i) => { g.fillStyle = c; g.fillRect(0, i * 13, w, 13); }); for (let i = 0; i < 60; i++) { g.fillStyle = i % 5 ? '#8fa8d8' : '#fff'; g.fillRect(azar() * w | 0, azar() * 40 | 0, 1, 1); } g.fillStyle = '#e9e4c9'; g.beginPath(); g.arc(24, 16, 6, 0, 7); g.fill(); g.fillStyle = '#132347'; g.beginPath(); g.arc(27, 14, 5, 0, 7); g.fill();
      for (let x = 0; x < w; x += 6) { const a = 16 + (x * 37 % 13); g.fillStyle = x % 12 ? '#14291f' : '#0f2019'; for (let i = 0; i < a; i++) g.fillRect(x - (i >> 2), 54 - a + i, 1 + (i >> 1), 1); } g.fillStyle = '#1d3020'; g.fillRect(0, 53, w, h); const r = g.createRadialGradient(70, 60, 2, 70, 60, 34); r.addColorStop(0, 'rgba(255,170,70,0.75)'); r.addColorStop(1, 'rgba(255,150,60,0)'); g.fillStyle = r; g.fillRect(30, 26, 80, 51);
      g.fillStyle = '#6b4427'; g.fillRect(62, 64, 17, 3); g.fillRect(65, 62, 11, 2); [['#e8542a', 9], ['#ff9b35', 6], ['#ffe08a', 3]].forEach(([c, a]) => { g.fillStyle = c; for (let i = 0; i < a + 3; i++) { const k = Math.min(a, i + 1); g.fillRect(70 - (k >> 1), 62 - a - 2 + i, k, 1); } }); g.fillStyle = '#7a4a34'; g.fillRect(48, 57, 5, 8); g.fillStyle = '#f0c9a0'; g.fillRect(49, 53, 4, 4); g.fillStyle = '#3f6fa8'; g.fillRect(88, 57, 5, 8); g.fillStyle = '#d9a77c'; g.fillRect(88, 53, 4, 4); }));
    return {
      piso, pared, zocalo: '#3b2616', relleno: ['#ffcf9a', 0.32], tele, ambiental: '#FFB35C', torre: '#6FD08C',
      muebles: {
        alfombra(g) { caja(g, 2.35, 0.014, 1.85, mat({ roughness: 1, map: textura(1024, 800, (c, w, h) => { c.fillStyle = '#6e2f2a'; c.fillRect(0, 0, w, h); [[26, '#d9b26a', 8], [58, '#24423a', 26], [98, '#d9b26a', 6]].forEach(([m, k, a]) => { c.strokeStyle = k; c.lineWidth = a; c.strokeRect(m, m, w - 2 * m, h - 2 * m); });
          for (let i = 0; i < 9; i++) for (let j = 0; j < 6; j++) { const x = 170 + i * 86, y = 160 + j * 96; c.fillStyle = (i + j) % 2 ? '#d9b26a' : '#3c6a5a'; c.beginPath(); c.moveTo(x, y - 28); c.lineTo(x + 28, y); c.lineTo(x, y + 28); c.lineTo(x - 28, y); c.fill(); c.fillStyle = '#6e2f2a'; c.fillRect(x - 7, y - 7, 14, 14); } ruido(c, w, h, 26); }) }), 0.05, 0.007, 0, 0.005); },
        cama(g) {
          cama({ base: '#5a3820', cabecera: '#5a3820', sabana: '#efe6d3', almohada: '#f3ead8', manta: liso('#8c3b30'), acolchado: tejido((c, w, h) => { const k = ['#4f7a5f', '#c98a4b', '#e3cfa0', '#7a3b34', '#38566b']; for (let j = 0; j < 6; j++) for (let i = 0; i < 6; i++) { c.fillStyle = k[(i * 2 + j * 3) % 5]; c.fillRect(i * w / 6, j * h / 6, w / 6, h / 6); if ((i + j) % 3 === 0) { c.fillStyle = k[(i * 2 + j * 3 + 2) % 5]; c.beginPath(); c.moveTo((i + 0.5) * w / 6, j * h / 6 + 12); c.lineTo((i + 1) * w / 6 - 12, (j + 0.5) * h / 6); c.lineTo((i + 0.5) * w / 6, (j + 1) * h / 6 - 12); c.lineTo(i * w / 6 + 12, (j + 0.5) * h / 6); c.fill(); } } c.strokeStyle = 'rgba(40,25,15,0.5)'; c.setLineDash([7, 5]); c.lineWidth = 2; for (let i = 1; i < 6; i++) { c.strokeRect(i * w / 6, -5, 0.1, h + 9); c.strokeRect(-5, i * h / 6, w + 9, 0.1); } c.setLineDash([]); }) })(g);
          for (const z of [-0.78, 0.78]) { caja(g, 0.1, 1.24, 0.1, oscura, -0.92, 0.62, z, 0.012); const b = new THREE.Mesh(new THREE.SphereGeometry(0.06, 20, 16), laton); b.position.set(-0.92, 1.29, z); b.castShadow = true; g.add(b); }
          for (let i = -3; i <= 3; i++) caja(g, 0.02, 0.44, 0.17, madera, -0.872, 0.86, i * 0.2, 0.006);
        },
        mesa_de_luz: mesaDeLuz({ cuerpo: '#6d4527', cajon: '#86582f', manija: '#c8963e' }),
        silla: silla({ tapizado: '#6b3f26', acento: '#8a5836', brillo: 0.45, pata: '#4a2f1d' }),
        escritorio: escritorio({ tabla: '#ffffff', veta, grosor: 0.055, pata: '#5a3820', patasMetal: 0, caballete: true, teclado: '#3a2618', mando: '#5f8f6d', marco: '#2a1c12', pantallas: [juego, panelJarvis], teclas: (x, y) => ['#ffcf87', '#ffb45c', '#f7e3b8'][(x * 13 + y * 9 | 0) % 3],
          alfombrilla: textura(256, 512, (g, w, h) => { g.fillStyle = '#5b3823'; g.fillRect(0, 0, w, h); g.strokeStyle = '#d9b26a'; g.lineWidth = 3; g.strokeRect(12, 12, w - 24, h - 24); g.beginPath(); g.arc(w / 2, h / 2, 70, 0, 7); g.moveTo(w / 2, h / 2 - 90); g.lineTo(w / 2, h / 2 + 90); g.moveTo(w / 2 - 90, h / 2); g.lineTo(w / 2 + 90, h / 2); g.stroke(); ruido(g, w, h, 14); }) }),
      },
      decorar() {
        const n = zona.norte, e = zona.este, friso = mat({ roughness: 0.6, map: textura(1024, 256, (g, w, h) => tablas(g, w, h, 16, [104, 66, 39], true), [2, 1]) });
        caja(n, 4, 0.9, 0.018, friso, 2, 0.45, 0.01); caja(n, 4, 0.045, 0.05, oscura, 2, 0.92, 0.026, 0.008); caja(e, 0.018, 0.9, 3, friso, 3.99, 0.45, 1.5); caja(e, 0.05, 0.045, 3, oscura, 3.974, 0.92, 1.5, 0.008);
        caja(n, 4, 0.12, 0.09, oscura, 2, 2.53, 0.046, 0.01); caja(e, 0.09, 0.12, 3, oscura, 3.954, 2.53, 1.5, 0.01);
        // El mapa, colgado de una vara.
        const mapa = textura(1400, 900, (g, w, h) => {
          const f = g.createRadialGradient(w / 2, h / 2, 200, w / 2, h / 2, 850); f.addColorStop(0, '#ead6a6'); f.addColorStop(1, '#bd9656'); g.fillStyle = f; g.fillRect(0, 0, w, h);
          const isla = (cx, cy, rx, ry, k) => { g.beginPath(); for (let i = 0; i <= 80; i++) { const a = i / 80 * PI * 2, r = 1 + 0.13 * Math.sin(a * 3 + k) + 0.08 * Math.sin(a * 7 + k * 2) + 0.04 * Math.sin(a * 15 + k); const x = cx + Math.cos(a) * rx * r, y = cy + Math.sin(a) * ry * r; i ? g.lineTo(x, y) : g.moveTo(x, y); } g.closePath(); };
          for (const [x, y, a, b, k] of [[520, 440, 330, 250, 1], [1080, 300, 180, 140, 3], [1090, 660, 200, 120, 5]]) { for (let r = 3; r > 0; r--) { isla(x, y, a + r * 20, b + r * 20, k); g.strokeStyle = `rgba(62,105,112,${0.5 - r * 0.12})`; g.lineWidth = 3; g.stroke(); } isla(x, y, a, b, k); g.fillStyle = '#cdb87a'; g.fill(); g.strokeStyle = '#5a3a1e'; g.lineWidth = 6; g.stroke(); }
          g.lineWidth = 5; g.strokeStyle = '#5a3a1e'; for (const [x, y] of [[400, 330], [450, 310], [505, 335], [560, 315], [470, 365], [1060, 270], [1110, 285]]) { g.beginPath(); g.moveTo(x - 32, y + 28); g.lineTo(x, y - 30); g.lineTo(x + 32, y + 28); g.stroke(); g.fillStyle = 'rgba(90,58,30,0.35)'; g.beginPath(); g.moveTo(x, y - 30); g.lineTo(x + 32, y + 28); g.lineTo(x + 4, y + 28); g.fill(); }
          g.fillStyle = '#4d7350'; for (let i = 0; i < 46; i++) { const a = azar() * 6.3, r = azar(); const x = 640 + Math.cos(a) * r * 100, y = 540 + Math.sin(a) * r * 60; g.beginPath(); g.moveTo(x, y - 24); g.lineTo(x + 13, y + 6); g.lineTo(x - 13, y + 6); g.fill(); }
          g.fillStyle = '#5a3a1e'; g.fillRect(332, 498, 54, 38); g.fillRect(326, 476, 18, 60); g.fillRect(374, 476, 18, 60); g.setLineDash([22, 16]); g.strokeStyle = '#a5321f'; g.lineWidth = 8; g.beginPath(); g.moveTo(400, 520); g.bezierCurveTo(560, 460, 700, 420, 860, 480); g.bezierCurveTo(960, 520, 980, 600, 1080, 650); g.stroke(); g.setLineDash([]); g.lineWidth = 13; g.beginPath(); g.moveTo(1062, 632); g.lineTo(1102, 672); g.moveTo(1102, 632); g.lineTo(1062, 672); g.stroke();
          g.save(); g.translate(190, 740); g.fillStyle = '#5a3a1e'; for (let i = 0; i < 8; i++) { g.rotate(PI / 4); g.beginPath(); g.moveTo(0, i % 2 ? -92 : -62); g.lineTo(13, 0); g.lineTo(-13, 0); g.fill(); } g.restore(); g.fillStyle = '#5a3a1e'; g.font = 'italic bold 66px Georgia, serif'; g.textAlign = 'center'; g.fillText('Reino de Aura', w / 2 + 60, 96); g.lineWidth = 10; g.strokeRect(24, 24, w - 48, h - 48); ruido(g, w, h, 16);
        });
        const geo = new THREE.PlaneGeometry(1.75, 1.125, 28, 1), pos = geo.attributes.position; for (let i = 0; i < pos.count; i++) pos.setZ(i, 0.012 * Math.sin(pos.getX(i) * 7)); geo.computeVertexNormals();
        const tela = new THREE.Mesh(geo, mat({ map: mapa, roughness: 0.95 })); tela.position.set(1.08, 1.7, 0.035); tela.receiveShadow = tela.castShadow = true; n.add(tela); const vara = cilindro(n, 0.016, 0.016, 1.92, oscura, 1.08, 2.27, 0.05, 14); vara.rotation.z = PI / 2; for (const x of [0.12, 2.04]) { const b = new THREE.Mesh(new THREE.SphereGeometry(0.03, 16, 12), laton); b.position.set(x, 2.27, 0.05); n.add(b); }
        // Guirnalda de lamparitas.
        const halo = new THREE.SpriteMaterial({ map: redondo, color: ORO, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, fog: false }); luces.push({ encender: (k) => { halo.opacity = 0.75 * k; } }); const vidrio = resplandecer(mat({ color: '#ffe9c4', emissive: '#ffbf66' }), 3, 0.05), puntos = [];
        for (let i = 0; i <= 80; i++) { const t = i / 80, s = (t * 4) % 1; puntos.push(new THREE.Vector3(0.06 + t * 3.86, 2.46 - 0.17 * 4 * s * (1 - s), 0.1)); } const cable = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(puntos), 160, 0.004, 6), mat({ color: '#1a120c' })); n.add(cable);
        for (let i = 2; i < 80; i += 4) { const b = new THREE.Mesh(new THREE.SphereGeometry(0.02, 12, 10), vidrio); b.position.copy(puntos[i]); b.position.y -= 0.025; n.add(b); const s = new THREE.Sprite(halo); s.scale.setScalar(0.26); s.position.copy(b.position); s.position.z += 0.03; n.add(s); }
        luz(n, '#FFB35C', 2.4, 3.6, 1.1, 2.1, 0.6); luz(n, '#FFB35C', 1.8, 3, 3.0, 2.0, 0.6);
        // Estantes con cajas de juegos, pociones, planta y copa.
        const est = enZona('norte', -0.38, 0, 0), X = 2.9; for (const y of [1.18, 1.56, 1.94]) { caja(est, 1.05, 0.03, 0.2, madera, X, y, 0.11, 0.006); for (const x of [-0.42, 0.42]) caja(est, 0.025, 0.09, 0.15, oscura, X + x, y - 0.055, 0.085); }
        const lomos = (x0, y, cant) => { let x = x0; const k = ['#a8433a', '#d9a441', '#3f6f8c', '#5b8a63', '#7a4b7f', '#e3cfa0']; for (let i = 0; i < cant; i++) { const a = 0.028 + azar() * 0.022, h = 0.19 + azar() * 0.06; caja(est, a, h, 0.14, mat({ color: k[(i * 5 + cant) % 6], roughness: 0.7 }), x + a / 2, y + 0.015 + h / 2, 0.11, 0.004); caja(est, a * 0.7, 0.012, 0.002, laton, x + a / 2, y + h * 0.8, 0.181); x += a + 0.003; } };
        lomos(2.42, 1.94, 10); lomos(3.02, 1.56, 9);
        const pocion = (x, y, c, alto) => { const m = resplandecer(mat({ color: c, emissive: c, roughness: 0.15, transparent: true, opacity: 0.92 }), 1.5, 0.06), b = new THREE.Mesh(new THREE.SphereGeometry(0.052, 24, 18), m); b.position.set(x, y + 0.062, 0.12); b.scale.y = alto; est.add(b); cilindro(est, 0.016, 0.02, 0.06, mat({ color: '#dfeaf0', roughness: 0.1, transparent: true, opacity: 0.55 }), x, y + 0.062 + 0.052 * alto + 0.02, 0.12, 14); cilindro(est, 0.017, 0.015, 0.025, oscura, x, y + 0.062 + 0.052 * alto + 0.058, 0.12, 12); baño(est, 0.36, 0.36, c, x, y + 0.08, 0.02, 0, 0, 0.55, redondo); };
        pocion(2.5, 1.575, '#ff4438', 1); pocion(2.65, 1.575, '#3f8dff', 1.15); pocion(2.8, 1.575, '#49d977', 0.95);
        const planta = (padre, x, y, z, esc, hojas) => { const g = new THREE.Group(); g.position.set(x, y, z); g.scale.setScalar(esc); padre.add(g); cilindro(g, 0.09, 0.065, 0.13, mat({ color: '#b5673f', roughness: 0.85 }), 0, 0.065, 0, 24); const v = [mat({ color: '#4f8f57', roughness: 0.7 }), mat({ color: '#3a7347', roughness: 0.7 })]; for (let i = 0; i < hojas; i++) { const a = i * 2.4, inc = 0.35 + (i % 4) * 0.24, h = new THREE.Mesh(new THREE.SphereGeometry(0.1, 12, 8), v[i % 2]); h.scale.set(0.42, 1.5, 0.12); const p = new THREE.Group(); p.position.y = 0.12; p.rotation.set(0, a, inc); h.position.y = 0.16; p.add(h); h.castShadow = true; g.add(p); } return g; };
        planta(est, 3.27, 1.955, 0.12, 0.62, 12); const copa = new THREE.Group(); copa.position.set(2.56, 1.195, 0.12); est.add(copa); cilindro(copa, 0.045, 0.05, 0.03, oscura, 0, 0.015, 0, 20); cilindro(copa, 0.012, 0.02, 0.07, laton, 0, 0.065, 0, 14); cilindro(copa, 0.055, 0.022, 0.09, laton, 0, 0.145, 0, 24);
        for (const s of [-1, 1]) { const t = new THREE.Mesh(new THREE.TorusGeometry(0.026, 0.006, 8, 20), laton); t.position.set(s * 0.058, 0.15, 0); copa.add(t); } lomos(2.7, 1.18, 6); const cor = textura(180, 160, (g) => sprite(g, ['.aa.aa.', 'abaaaaa', 'aaaaaaa', '.aaaaa.', '..aaa..', '...a...'], { a: '#ff4f5e', b: '#ffd6da' }, 6, 4, 24)); const mc = resplandecer(mat({ map: cor, emissive: '#fff', emissiveMap: cor, transparent: true }), 1.1, 0.05); plano(est, 0.17, 0.15, mc, 3.06, 1.285, 0.14, 0, false);
        // El cofre, entreabierto.
        const c = grupo(2.66, 0, 0.3, 90), hierro = mat({ color: '#3b3f45', roughness: 0.45, metalness: 0.6 }); caja(c, 0.4, 0.28, 0.66, madera, 0, 0.14, 0, 0.012); const tapa = new THREE.Group(); tapa.position.set(-0.2, 0.285, 0); tapa.rotation.z = 0.42; c.add(tapa); const arco = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.66, 28, 1, false, 0, PI), madera); arco.rotation.set(PI / 2, 0, 0); arco.rotation.order = 'ZXY'; arco.rotation.set(PI / 2, 0, PI / 2); arco.position.x = 0.2; arco.castShadow = true; tapa.add(arco);
        for (const z of [-0.27, 0, 0.27]) caja(c, 0.412, 0.285, 0.05, hierro, 0, 0.143, z, 0.006); caja(c, 0.02, 0.1, 0.09, laton, 0.21, 0.22, 0, 0.008); const oro = resplandecer(mat({ color: '#ffcc55', emissive: '#ffa62b', roughness: 0.3, metalness: 0.5 }), 1.5, 0.05); caja(c, 0.36, 0.05, 0.6, oro, 0, 0.275, 0, 0.02); for (let i = 0; i < 26; i++) { const m = cilindro(c, 0.022, 0.022, 0.006, oro, (azar() - 0.5) * 0.3, 0.303 + azar() * 0.012, (azar() - 0.5) * 0.52, 14); m.rotation.set(azar() * 0.8, 0, azar() * 0.8); } luz(c, '#FFB03A', 0.9, 1.3, 0.3, 0.55, 0); c.traverse(o => { o.raycast = () => {}; });
        // Banderines del gremio a los lados de la tele y una planta en la esquina.
        for (const z of [0.5, 2.5]) { const t = textura(240, 480, (g, w, h) => { g.beginPath(); g.moveTo(0, 0); g.lineTo(w, 0); g.lineTo(w, h - 90); g.lineTo(w / 2, h); g.lineTo(0, h - 90); g.closePath(); g.clip(); g.fillStyle = '#7a2f2b'; g.fillRect(0, 0, w, h); g.strokeStyle = '#d9b26a'; g.lineWidth = 14; g.stroke(); g.fillStyle = '#d9b26a'; g.beginPath(); g.moveTo(w / 2, 110); g.lineTo(w / 2 + 62, 190); g.lineTo(w / 2, 300); g.lineTo(w / 2 - 62, 190); g.fill(); g.fillStyle = '#7a2f2b'; g.font = 'bold 92px Georgia, serif'; g.textAlign = 'center'; g.fillText('J', w / 2, 226); }); plano(e, 0.36, 0.72, mat({ map: t, transparent: true, alphaTest: 0.4, roughness: 0.95 }), 3.982, 1.86, z, -PI / 2); const b = cilindro(e, 0.012, 0.012, 0.44, laton, 3.972, 2.225, z, 12); b.rotation.x = PI / 2; }
        esquinero(planta(K.scene, 0, 0, 0, 2.2, 16));
      },
    };
  };

  const ayudas = { ...K, PI, azar, zona, enZona, plano, brilloso, cartel, led, baño, luz, resplandecer, pantallaDe, sprite, tejido, liso, cama, mesaDeLuz,
                   silla, escritorio, panelJarvis, vacio, luces, degrade, redondo, esquinero };
  const hecho = ({ arcade, hangar, refugio }[nombre] || homenajes?.mundos(ayudas)[nombre])?.(); if (!hecho) return null;
  return {
    ...hecho,
    armar() { hecho.decorar(); for (const z of Object.values(zona)) z.traverse(o => { o.raycast = () => {}; }); this.encender(1); },
    encender(n) { for (const l of luces) l.encender(n); },
    acomodar,
    paredes(visibles) { for (const [p, g] of Object.entries(zona)) g.visible = visibles[p].visible; },
  };
}
