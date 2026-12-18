/* Sanghavi ERP — 3D Industrial Telemetry & Pipe-Coil Digital Twin (Design Vault Three.js) */
let THREE = null;
const cleanups = [];

async function loadThree() {
  if (THREE) return THREE;
  try {
    THREE = await import('/vendor/three.module.min.js');
    return THREE;
  } catch {
    return null;
  }
}

function destroyAll() {
  while (cleanups.length) {
    try { cleanups.pop()(); } catch {}
  }
}

function makeRenderer(canvasOrContainer, alpha = true) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  return renderer;
}

async function mountLoginHero(canvas) {
  if (!canvas || !(await loadThree())) return;
  try {
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.1, 100);
    camera.position.set(0, 1.5, 9);

    const group = new THREE.Group();
    scene.add(group);

    // Extruded drip-pipe coil rings
    const ringMat = new THREE.MeshStandardMaterial({ color: 0x0f8b7d, roughness: 0.35, metalness: 0.45, wireframe: false });
    const wireMat = new THREE.MeshBasicMaterial({ color: 0x2dd4bf, wireframe: true, transparent: true, opacity: 0.28 });
    for (let i = 0; i < 4; i++) {
      const geo = new THREE.TorusGeometry(2.1 + i * 0.28, 0.11, 16, 64);
      const mesh = new THREE.Mesh(geo, i % 2 === 0 ? ringMat : wireMat);
      mesh.rotation.x = Math.PI * 0.38 + i * 0.08;
      mesh.position.z = -1.2 + i * 0.2;
      group.add(mesh);
    }

    // Telemetry grid floor
    const grid = new THREE.GridHelper(24, 24, 0x14b8a6, 0x1e2d36);
    grid.position.y = -2.8;
    grid.material.transparent = true;
    grid.material.opacity = 0.22;
    scene.add(grid);

    // Floating nodes
    const pGeo = new THREE.BufferGeometry();
    const count = 90;
    const pos = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      pos[i * 3] = (Math.random() - 0.5) * 16;
      pos[i * 3 + 1] = (Math.random() - 0.5) * 8;
      pos[i * 3 + 2] = (Math.random() - 0.5) * 8;
    }
    pGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const pts = new THREE.Points(pGeo, new THREE.PointsMaterial({ color: 0x2dd4bf, size: 0.06, transparent: true, opacity: 0.6 }));
    scene.add(pts);

    scene.add(new THREE.AmbientLight(0xffffff, 0.7));
    const dir = new THREE.DirectionalLight(0x5eead4, 1.4);
    dir.position.set(5, 8, 6);
    scene.add(dir);

    let mx = 0, my = 0;
    const onMove = e => {
      mx = (e.clientX / window.innerWidth - 0.5) * 0.6;
      my = (e.clientY / window.innerHeight - 0.5) * 0.4;
    };
    window.addEventListener('mousemove', onMove, { passive: true });

    const onResize = () => {
      renderer.setSize(window.innerWidth, window.innerHeight);
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
    };
    onResize();
    window.addEventListener('resize', onResize);

    let raf = 0;
    const tick = t => {
      if (!canvas.isConnected) return;
      raf = requestAnimationFrame(tick);
      group.rotation.y = t * 0.00025 + mx;
      group.rotation.x = my * 0.5;
      pts.rotation.y = -t * 0.00008;
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(tick);

    cleanups.push(() => {
      cancelAnimationFrame(raf);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('resize', onResize);
      renderer.dispose();
    });
  } catch {}
}

async function mountFactoryTwin(container, machines, onFocus) {
  if (!container || !(await loadThree())) return;
  try {
    const renderer = makeRenderer(container, true);
    const w = container.clientWidth || 560, h = container.clientHeight || 290;
    renderer.setSize(w, h);
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, w / h, 0.1, 100);
    camera.position.set(0, 4.6, 8.6);
    camera.lookAt(0, 0.4, 0);

    scene.add(new THREE.AmbientLight(0xdbeafe, 0.75));
    const key = new THREE.DirectionalLight(0x5eead4, 1.35);
    key.position.set(6, 10, 7);
    scene.add(key);

    const grid = new THREE.GridHelper(16, 16, 0x14b8a6, 0x1a3038);
    grid.material.transparent = true;
    grid.material.opacity = 0.35;
    scene.add(grid);

    const list = (machines && machines.length) ? machines : [{ machine: 'M01', status: 'OK', utilisation_pct: 80 }];
    const spacing = Math.min(2.6, 9.2 / Math.max(list.length, 1));
    const startX = -((list.length - 1) * spacing) / 2;
    const bays = [];

    list.forEach((m, idx) => {
      const bay = new THREE.Group();
      bay.position.set(startX + idx * spacing, 0, 0);

      const st = String(m.status || '').toUpperCase();
      const color = st.includes('HIGH') || st.includes('FAIL') || (m.rejection_pct || 0) > 5
        ? 0xef4444
        : st.includes('WARN') || (m.missing_entry_days || []).length
          ? 0xf59e0b
          : 0x10b981;

      // Extruder pedestal
      const base = new THREE.Mesh(
        new THREE.BoxGeometry(1.45, 0.32, 1.8),
        new THREE.MeshStandardMaterial({ color: 0x162830, roughness: 0.45, metalness: 0.5 })
      );
      base.position.y = 0.16;
      bay.add(base);

      // Machine body
      const body = new THREE.Mesh(
        new THREE.BoxGeometry(1.05, 0.85, 1.25),
        new THREE.MeshStandardMaterial({ color: 0x1f3a44, roughness: 0.35, metalness: 0.6 })
      );
      body.position.set(0, 0.72, -0.15);
      bay.add(body);

      // Spinning pipe coil reel
      const coil = new THREE.Mesh(
        new THREE.TorusGeometry(0.36, 0.11, 14, 36),
        new THREE.MeshStandardMaterial({ color: 0x14b8a6, roughness: 0.3, metalness: 0.4 })
      );
      coil.position.set(0, 0.88, 0.62);
      bay.add(coil);

      // Status beacon ring
      const beacon = new THREE.Mesh(
        new THREE.CylinderGeometry(0.14, 0.14, 0.18, 20),
        new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.85 })
      );
      beacon.position.set(0, 1.26, -0.15);
      bay.add(beacon);

      // Utilisation column bar behind machine
      const pct = Math.max(0.12, Math.min(1.1, (Number(m.utilisation_pct) || 35) / 100));
      const bar = new THREE.Mesh(
        new THREE.BoxGeometry(0.28, pct * 1.6, 0.28),
        new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.35, transparent: true, opacity: 0.88 })
      );
      bar.position.set(0, (pct * 1.6) / 2, -1.15);
      bay.add(bar);

      bay.userData = { m, coil, beacon, index: idx };
      scene.add(bay);
      bays.push(bay);
    });

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let activeIdx = 0;
    let hovered = false;

    const onMove = e => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(bays, true);
      if (hits.length) {
        hovered = true;
        let obj = hits[0].object;
        while (obj && obj.userData.index === undefined) obj = obj.parent;
        if (obj && obj.userData.m) {
          activeIdx = obj.userData.index;
          if (onFocus) onFocus(obj.userData.m);
        }
      } else {
        hovered = false;
      }
    };
    renderer.domElement.addEventListener('pointermove', onMove);

    const ro = new ResizeObserver(() => {
      if (!container.isConnected) return;
      const nw = container.clientWidth || 560, nh = container.clientHeight || 290;
      renderer.setSize(nw, nh);
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
    });
    ro.observe(container);

    if (onFocus && bays[0]) onFocus(bays[0].userData.m);

    let raf = 0;
    let lastCycle = 0;
    const tick = t => {
      if (!container.isConnected) return;
      raf = requestAnimationFrame(tick);
      if (!hovered && bays.length > 1 && t - lastCycle > 3400) {
        lastCycle = t;
        activeIdx = (activeIdx + 1) % bays.length;
        if (onFocus) onFocus(bays[activeIdx].userData.m);
      }
      bays.forEach((b, i) => {
        b.userData.coil.rotation.z = t * 0.0018;
        const targetY = i === activeIdx ? 0.14 : 0;
        b.position.y += (targetY - b.position.y) * 0.1;
      });
      camera.position.x = Math.sin(t * 0.00025) * 0.9;
      camera.lookAt(0, 0.45, 0);
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(tick);

    cleanups.push(() => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      renderer.domElement.removeEventListener('pointermove', onMove);
      renderer.dispose();
    });
  } catch {}
}

let coilCtl = null;
async function mountCoilPreview(container, initialStatus = 'STABLE') {
  if (!container || !(await loadThree())) return;
  try {
    const renderer = makeRenderer(container, true);
    const w = container.clientWidth || 160, h = container.clientHeight || 140;
    renderer.setSize(w, h);
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, w / h, 0.1, 50);
    camera.position.set(0, 1.3, 4.1);
    camera.lookAt(0, 0, 0);

    scene.add(new THREE.AmbientLight(0xffffff, 0.8));
    const dir = new THREE.DirectionalLight(0x5eead4, 1.5);
    dir.position.set(3, 5, 4);
    scene.add(dir);

    const coilGroup = new THREE.Group();
    const mat = new THREE.MeshStandardMaterial({ color: 0x14b8a6, roughness: 0.28, metalness: 0.55 });
    for (let i = -2; i <= 2; i++) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(0.95, 0.12, 16, 48), mat);
      ring.position.z = i * 0.18;
      coilGroup.add(ring);
    }
    const core = new THREE.Mesh(
      new THREE.CylinderGeometry(0.75, 0.75, 0.95, 24, 1, true),
      new THREE.MeshBasicMaterial({ color: 0x2dd4bf, wireframe: true, transparent: true, opacity: 0.25 })
    );
    core.rotation.x = Math.PI / 2;
    coilGroup.add(core);
    scene.add(coilGroup);

    let mode = initialStatus;
    let spinBoost = 0;
    coilCtl = {
      setState(st) {
        mode = st;
        const c = st === 'STABLE' ? 0x10b981 : st === 'UNSTABLE' ? 0xf59e0b : st === 'DISCONNECTED' ? 0x64748b : 0x14b8a6;
        mat.color.setHex(c);
      },
      pulse() { spinBoost = 0.35; }
    };
    coilCtl.setState(initialStatus);

    let raf = 0;
    const tick = t => {
      if (!container.isConnected) return;
      raf = requestAnimationFrame(tick);
      coilGroup.rotation.y += 0.012 + spinBoost;
      spinBoost *= 0.92;
      coilGroup.rotation.x = mode === 'UNSTABLE' ? Math.sin(t * 0.018) * 0.22 : 0.28;
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(tick);

    cleanups.push(() => {
      cancelAnimationFrame(raf);
      renderer.dispose();
      coilCtl = null;
    });
  } catch {}
}

window.SG3D = {
  mountLoginHero,
  mountFactoryTwin,
  mountCoilPreview,
  setCoilState: st => coilCtl?.setState(st),
  pulseCoil: () => coilCtl?.pulse(),
  destroyAll
};
