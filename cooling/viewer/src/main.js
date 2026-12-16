// BC-250 LLM Tower — interactive 3D cooling viewer.
// Bundled with esbuild into a single offline HTML (see build.mjs). The GLB is embedded as base64.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { CSS2DRenderer, CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js';

const M = window.__MODEL__;            // dimensions from cad/out/model.json
const params = new URLSearchParams(location.search.slice(1) + '&' + location.hash.slice(1));
const SHOT = params.get('ui') === '0'; // screenshot mode: no UI chrome

// ---------------------------------------------------------------- renderer / scene
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.localClippingEnabled = true;
document.getElementById('stage').appendChild(renderer.domElement);

const labelRenderer = new CSS2DRenderer();
labelRenderer.setSize(innerWidth, innerHeight);
labelRenderer.domElement.className = 'labels';
document.getElementById('stage').appendChild(labelRenderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0f141b);
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

const camera = new THREE.PerspectiveCamera(32, innerWidth / innerHeight, 1, 6000);
const controls = new OrbitControls(camera, labelRenderer.domElement);
controls.enableDamping = true;

const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(400, 700, -300);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, { left: -600, right: 600, top: 600, bottom: -600, near: 10, far: 2500 });
scene.add(sun, new THREE.HemisphereLight(0xbfd4ff, 0x20242c, 0.6));

// ---------------------------------------------------------------- model
const clipPlane = new THREE.Plane(new THREE.Vector3(0, -1, 0), -10.5);
const towers = [];      // root groups (1 normally, 3 in rack view)
const named = {};       // name -> mesh (first tower)

// explode offsets in BOARD frame (mm)
const EXPLODE = {
  cool_intake_duct: [110, 0, 0], fan_intake_frame: [190, 0, 0], fan_intake_rotor: [190, 0, 0],
  cool_roof_sleeve: [0, 0, 70], cool_exhaust_hood: [0, 0, 120],
  fan_exhaust_frame: [0, 0, 185], fan_exhaust_rotor: [0, 0, 185],
  board_heatsink: [0, 0, 38], board_heatpipes: [0, 0, 38], tim_ptm7950: [0, 0, 16],
  board_backplate: [0, 0, -34], tim_gddr6_pads: [0, 0, -17],
  cool_bp_pad: [0, 0, -60], cool_bp_heatsink: [0, 0, -80],
  fan_backplate_frame: [0, 0, -140], fan_backplate_rotor: [0, 0, -140],
  psu_flexatx: [0, -70, 0], psu_cable8: [0, -70, 0],
  case_shell: [0, 0, 0], case_divider: [0, 0, 0],
};
const EXPLODE_ONLY = ['tim_ptm7950', 'tim_gddr6_pads', 'board_gddr6']; // hidden unless exploded

function b64ToBuf(b64) {
  const s = atob(b64); const u = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
  return u.buffer;
}

function prepMaterials(root) {
  root.traverse(o => {
    if (!o.isMesh) return;
    o.castShadow = o.receiveShadow = !o.name.startsWith('case_');
    const m = o.material = o.material.clone();
    m.clippingPlanes = [];
    m.clipShadows = true;
    if (o.name.startsWith('case_')) { m.opacity = Math.min(m.opacity, 0.22); m.transparent = true; m.depthWrite = false; m.side = THREE.DoubleSide; }
    if (o.name.startsWith('cool_')) m.side = THREE.DoubleSide;
    o.userData.home = o.position.clone();
  });
}

// ---------------------------------------------------------------- airflow (board frame)
const fin = { cy: 10.5, cz: 14.6 };
function streams() {
  const xf = 155 + 3 + 34;                   // fan flange x
  const hoodTop = 27.6 + 0.6 + 6 + 3;
  const s = [];
  // 1) APU path: front intake -> transition -> sealed fin tunnel -> rear hood -> pull fan (+Z)
  for (const [dy, dz] of [[-38, -4], [0, 4], [38, -2], [-18, 8], [20, 2]]) {
    s.push({ kind: 'apu', pts: [
      [xf + 120, fin.cy + dy * 1.4, fin.cz + dz * 4], [xf + 25, fin.cy + dy * 1.2, fin.cz + dz * 2],
      [xf - 15, fin.cy + dy, fin.cz + dz], [143, fin.cy + dy, fin.cz + dz * 0.5],
      [20, fin.cy + dy, fin.cz + dz * 0.5], [-70, fin.cy + dy, fin.cz + 6],
      [-85, fin.cy + dy * 0.6, hoodTop + 10], [-85, fin.cy + dy * 0.6, hoodTop + 110]] });
  }
  // 2) GDDR6/backplate path: side intake -> impinge backplate heatsink -> rear-bottom slots
  for (const [dx, dy] of [[-30, -30], [30, 30], [0, 0], [-40, 35]]) {
    s.push({ kind: 'mem', pts: [
      [20 + dx, fin.cy + dy, -150], [20 + dx, fin.cy + dy, -40], [20 + dx * 0.5, fin.cy + dy, -18],
      [-60, fin.cy + dy * 0.5 + 25, -16], [-110, 72, -20], [-110, 130, -20]] });
  }
  // 3) PSU path: top vent -> PSU -> rear
  for (const dz of [-8, 8]) {
    s.push({ kind: 'psu', pts: [[-20, -260, fin.cz + dz], [-20, -175, fin.cz + dz], [-60, -125, fin.cz + dz],
      [-200, -125, fin.cz + dz]] });
  }
  return s;
}
const COLORS = { apu: [0x38bdf8, 0xf43f5e], mem: [0x34d399, 0xf59e0b], psu: [0xa78bfa, 0xe879f9] };

function makeAirflow() {
  const g = new THREE.Group(); g.name = 'airflow';
  const particles = [];
  for (const st of streams()) {
    const curve = new THREE.CatmullRomCurve3(st.pts.map(p => new THREE.Vector3(...p)), false, 'catmullrom', 0.2);
    const [c0, c1] = COLORS[st.kind];
    const n = 160, cols = [];
    const geo = new THREE.TubeGeometry(curve, n, 1.6, 8, false);
    const ca = new THREE.Color(c0), cb = new THREE.Color(c1);
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const t = Math.floor(i / 9) / n;
      const c = ca.clone().lerp(cb, THREE.MathUtils.smoothstep(t, 0.35, 0.8));
      cols.push(c.r, c.g, c.b);
    }
    geo.setAttribute('color', new THREE.Float32BufferAttribute(cols, 3));
    const tube = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.85 }));
    g.add(tube);
    // arrow head
    const end = curve.getPoint(1), dir = curve.getTangent(1);
    const cone = new THREE.Mesh(new THREE.ConeGeometry(5, 14, 16), new THREE.MeshBasicMaterial({ color: c1 }));
    cone.position.copy(end); cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    g.add(cone);
    for (let k = 0; k < 5; k++) {
      const p = new THREE.Mesh(new THREE.SphereGeometry(3, 10, 8), new THREE.MeshBasicMaterial({ color: 0xffffff }));
      p.userData = { curve, t: k / 5, ca, cb };
      g.add(p); particles.push(p);
    }
  }
  g.userData.particles = particles;
  return g;
}

// ---------------------------------------------------------------- labels
const LABELS = [
  ['fan_intake_frame', 'Intake fan 120 mm (push)', [40, 0, 0]],
  ['cool_intake_duct', 'Transition duct 120 → 119×26', [0, 0, 70]],
  ['cool_roof_sleeve', 'Fin-tunnel roof (sealed)', [0, -40, 30]],
  ['cool_exhaust_hood', 'Rear hood', [0, 60, 0]],
  ['fan_exhaust_frame', 'Pull fan 120 mm (exhaust)', [0, 0, 40]],
  ['cool_bp_heatsink', 'Backplate heatsink 120×120×20', [0, 60, 0]],
  ['fan_backplate_frame', 'Slim fan 120×15 → GDDR6', [0, 0, -30]],
  ['psu_flexatx', 'FlexATX PSU (own fan)', [0, -50, 0]],
  ['board_io', 'Rear I/O', [-30, 0, 0]],
  ['board_heatsink', 'Stock fin stack 252×119×26', [0, 70, 30]],
];
function makeLabels(root) {
  const out = [];
  for (const [name, text, off] of LABELS) {
    const m = root.getObjectByName(name); if (!m) continue;
    const bb = new THREE.Box3().setFromObject(m);
    const c = bb.getCenter(new THREE.Vector3());
    const div = document.createElement('div'); div.className = 'lbl'; div.textContent = text;
    const o = new CSS2DObject(div);
    // position in root-local coords (board frame)
    const local = root.worldToLocal(c.clone()).add(new THREE.Vector3(...off));
    o.position.copy(local); o.userData.target = name; root.add(o); out.push(o);
  }
  return out;
}

// ---------------------------------------------------------------- state & views
const state = { shell: true, airflow: true, labels: true, explode: 0, section: false, rack: false, only: null };
let airflowGroups = [], labelObjs = [];

function applyState() {
  for (const root of towers) {
    root.traverse(o => {
      if (!o.isMesh || !o.userData.home) return;
      const isCase = o.name.startsWith('case_');
      o.visible = (!isCase || state.shell) && (!EXPLODE_ONLY.includes(o.name) || state.explode > 0.05);
      const v = EXPLODE[o.name] || [0, 0, 0];
      o.position.copy(o.userData.home).add(new THREE.Vector3(...v).multiplyScalar(state.explode));
      o.material.clippingPlanes = state.section ? [clipPlane] : [];
      if (o.name === 'cool_roof_sleeve' || o.name === 'cool_intake_duct' || o.name === 'cool_exhaust_hood') {
        o.material.transparent = !!state.xray; o.material.opacity = state.xray ? 0.35 : 1; o.material.depthWrite = !state.xray;
      }
    });
    const af = root.getObjectByName('airflow'); if (af) af.visible = state.airflow && state.explode < 0.05;
  }
  for (const l of labelObjs) {
    const m = towers[0].getObjectByName(l.userData.target);
    l.visible = state.labels && m && m.visible && (!state.only || state.only.includes(l.userData.target));
    if (m) { // follow explode
      const v = EXPLODE[l.userData.target] || [0, 0, 0];
      l.position.copy(l.userData.base).add(new THREE.Vector3(...v).multiplyScalar(state.explode));
    }
  }
  towers.forEach((t, i) => (t.visible = i === 0 || state.rack));
  syncUI();
}

const HERO_L = ['fan_intake_frame', 'cool_intake_duct', 'fan_exhaust_frame', 'psu_flexatx', 'board_io', 'cool_roof_sleeve'];
const VIEWS = {
  hero:     { s: { xray: false, shell: true, airflow: true, labels: true, explode: 0, section: false, rack: false, only: HERO_L }, cam: [620, 330, -560], tgt: [20, -20, 0] },
  exploded: { s: { xray: false, shell: false, airflow: false, labels: true, explode: 1, section: false, rack: false, only: null }, cam: [760, 380, -700], tgt: [40, -30, 0] },
  airflow:  { s: { xray: true, shell: false, airflow: true, labels: true, explode: 0, section: false, rack: false, only: ['fan_intake_frame', 'fan_exhaust_frame', 'board_heatsink'] }, cam: [520, 380, -620], tgt: [20, -10, 0] },
  section:  { s: { xray: false, shell: true, airflow: true, labels: false, explode: 0, section: true, rack: false, only: null }, cam: [120, 820, -420], tgt: [30, -40, 0] },
  backplate:{ s: { xray: false, shell: false, airflow: true, labels: true, explode: 0, section: false, rack: false, only: ['cool_bp_heatsink', 'fan_backplate_frame', 'psu_flexatx'] }, cam: [380, 260, 620], tgt: [0, -10, 0] },
  duct:     { s: { xray: true, shell: false, airflow: true, labels: true, explode: 0, section: false, rack: false, only: ['cool_intake_duct', 'fan_intake_frame', 'cool_roof_sleeve'] }, cam: [430, 150, -230], tgt: [170, 0, -10] },
  rack:     { s: { xray: false, shell: true, airflow: true, labels: false, explode: 0, section: false, rack: true, only: null }, cam: [1050, 760, -820], tgt: [0, -20, 180] },
};
function setView(name) {
  const v = VIEWS[name] || VIEWS.hero;
  Object.assign(state, v.s);
  camera.position.set(...v.cam); controls.target.set(...v.tgt); controls.update();
  applyState();
}

// ---------------------------------------------------------------- UI
function syncUI() {
  if (SHOT) return;
  for (const k of ['shell', 'airflow', 'labels', 'section', 'rack']) document.getElementById('cb_' + k).checked = state[k];
  document.getElementById('sl_explode').value = state.explode;
}
function buildUI() {
  const ui = document.getElementById('ui');
  if (SHOT) { ui.remove(); document.getElementById('legend').remove(); return; }
  ui.querySelectorAll('[data-view]').forEach(b => b.onclick = () => setView(b.dataset.view));
  for (const k of ['shell', 'airflow', 'labels', 'section', 'rack'])
    document.getElementById('cb_' + k).onchange = e => { state[k] = e.target.checked; applyState(); };
  document.getElementById('sl_explode').oninput = e => { state.explode = +e.target.value; applyState(); };
}

// ---------------------------------------------------------------- load
new GLTFLoader().parse(b64ToBuf(window.__GLB__), '', gltf => {
  const base = gltf.scene;
  for (let i = 0; i < 3; i++) {
    const root = new THREE.Group();
    const model = i === 0 ? base : base.clone(true);
    // board frame -> tower: rotate 180° about X so the connector edge (-Y) points UP and fins face -Z
    root.rotation.x = Math.PI;
    root.add(model);
    prepMaterials(root);
    root.add(makeAirflow());
    // 3-node lab: alternate mirrored towers -> intake faces intake (cold aisle), exhaust faces exhaust (hot aisle)
    if (i % 2 === 1) root.scale.z = -1;
    root.position.z = [0, 170, 366][i];
    scene.add(root); towers.push(root);
  }
  towers[0].updateMatrixWorld(true);
  labelObjs = makeLabels(towers[0]);
  labelObjs.forEach(l => (l.userData.base = l.position.clone()));
  airflowGroups = towers.map(t => t.getObjectByName('airflow'));
  // ground under the case bottom
  const bb = new THREE.Box3().setFromObject(towers[0].getObjectByName('case_shell'));
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(4000, 4000), new THREE.ShadowMaterial({ opacity: 0.35 }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = bb.min.y - 8; ground.receiveShadow = true;
  const grid = new THREE.GridHelper(4000, 80, 0x2a3442, 0x1a222c); grid.position.y = bb.min.y - 7.9;
  scene.add(ground, grid);
  buildUI();
  setView(params.get('view') || 'hero');
  let frames = 0;
  renderer.setAnimationLoop(() => {
    controls.update();
    if (!SHOT) for (const g of airflowGroups) for (const p of g.userData.particles) {
      p.userData.t = (p.userData.t + 0.0025) % 1;
      p.position.copy(p.userData.curve.getPoint(p.userData.t));
      p.material.color.copy(p.userData.ca).lerp(p.userData.cb, THREE.MathUtils.smoothstep(p.userData.t, 0.35, 0.8));
    } else for (const g of airflowGroups) for (const p of g.userData.particles) {
      p.position.copy(p.userData.curve.getPoint(p.userData.t));
    }
    renderer.render(scene, camera); labelRenderer.render(scene, camera);
    if (++frames === 20) window.__ready = true;
  });
}, err => { document.body.insertAdjacentHTML('beforeend', `<pre style="color:red">${err}</pre>`); });

addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight); labelRenderer.setSize(innerWidth, innerHeight);
});
