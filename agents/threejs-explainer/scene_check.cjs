// Runtime check for model-written scene code: runs buildScene/update with the real three.js
// (vendor/three.cjs, same revision as the page's CDN copy) inside a fresh vm context.
// No host object enters the context and string code generation is off, so the model code
// only sees three.js and inert DOM stubs. Prints one JSON line: {ok, error?, shown?, labels?, texts?}.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const [, , scenePath, secondsArg] = process.argv;
const seconds = Number(secondsArg) || 20;
const three = fs.readFileSync(path.join(__dirname, "vendor", "three.cjs"), "utf8");
const code = fs.readFileSync(scenePath, "utf8");

const context = vm.createContext({}, { codeGeneration: { strings: false, wasm: false } });
const source = `
"use strict";
var __texts = 0;  // canvas fillText/strokeText calls: a label really has text on it
var __stub = (function () {
  const target = function () {};
  const handler = {
    get(_, key) {
      if (key === Symbol.toPrimitive) return () => 0;
      if (key === "fillText" || key === "strokeText") return function () { __texts++; return proxy; };
      if (key === "then") return undefined;
      if (key === "width" || key === "height") return 256;
      return proxy;
    },
    set() { return true; },
    apply() { return proxy; },
    construct() { return proxy; },
  };
  const proxy = new Proxy(target, handler);
  return proxy;
})();
var window = globalThis, self = globalThis;
var document = __stub, navigator = __stub, performance = { now: () => 0 };
var requestAnimationFrame = () => 0, cancelAnimationFrame = () => {};
var AbortController = function () { this.signal = {}; this.abort = () => {}; };
var innerWidth = 1080, innerHeight = 1920, devicePixelRatio = 1;
var module = { exports: {} };
(function (exports, module) {
${three}
})(module.exports, module);
(function () {
  const THREE = module.exports;
  try {
    const { buildScene, update } = (() => {
${code}
return { buildScene, update };
    })();
    const scene = new THREE.Scene();  // same names as the page shell: model code may see them too
    const camera = new THREE.PerspectiveCamera(50, 1080 / 1920, 0.1, 100);
    const renderer = __stub;
    camera.position.set(0, 0, 5);  // shell default; the model may override it in buildScene
    buildScene(THREE, scene, camera, renderer);
    // "Shown" = drawable, visible all the way up to the scene, with a finite world matrix (a NaN position
    // is dropped by the GPU but passes Frustum.intersectsObject, since every NaN comparison is false),
    // inside the camera frustum, and covering pixels: a mesh needs width AND height on screen (a flat
    // plane seen edge-on draws nothing), a line or point cloud needs length. Checked in sampled frames.
    const seen = (o) => { for (let p = o; p; p = p.parent) if (!p.visible) return false; return true; };
    const finite = (mx) => mx.elements.every(Number.isFinite);
    const frustum = new THREE.Frustum(), m = new THREE.Matrix4(), v = new THREE.Vector3();
    const W = 1080, H = 1920, MIN_PX = 2;
    const onScreen = (o) => {
      if (o.isSprite) return true;  // camera-facing quad: frustum test is enough
      const g = o.geometry;
      if (!g || !g.attributes || !g.attributes.position) return false;
      if (!g.boundingBox) g.computeBoundingBox();
      const b = g.boundingBox;
      if (!b || !Number.isFinite(b.min.x) || !Number.isFinite(b.max.x)) return false;
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, front = 0;
      for (let i = 0; i < 8; i++) {
        v.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z);
        v.applyMatrix4(o.matrixWorld).applyMatrix4(camera.matrixWorldInverse);
        if (!(v.z < -camera.near)) continue;  // behind the camera: no pixel from this corner
        front++;
        v.applyMatrix4(camera.projectionMatrix);
        x0 = Math.min(x0, v.x); x1 = Math.max(x1, v.x); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y);
      }
      if (!front) return false;
      const w = (Math.min(x1, 1) - Math.max(x0, -1)) * W / 2, h = (Math.min(y1, 1) - Math.max(y0, -1)) * H / 2;
      if (!(w >= 0 && h >= 0)) return false;
      return o.isMesh ? w >= MIN_PX && h >= MIN_PX : Math.max(w, h) >= MIN_PX;
    };
    // An ArrowHelper (line + cone) counts as one object; a label is a sprite or a mesh (e.g. plane) carrying a
    // texture map (CanvasTexture drawn with fillText; the text itself is verified through __texts).
    const unit = (o) => (o.parent && o.parent.type === "ArrowHelper" ? o.parent : o);
    // A material that draws nothing visible: visible:false, colorWrite:false, or opacity < 0.05 (covers
    // transparent + opacity 0). An object with only such materials is neither shown nor a label.
    const drawsPixels = (mt) => mt.visible !== false && mt.colorWrite !== false && !(mt.opacity < 0.05);
    const inkVisible = (o) => {
      const mats = [].concat(o.material || []);
      return mats.length === 0 || mats.some(drawsPixels);
    };
    const isLabel = (o) => !!(o.material && o.material.map && (o.isSprite || o.isMesh));
    let shown = 0, labels = 0;
    for (const t of [0, 0.5, ${seconds} / 2, ${seconds} - 0.5, ${seconds}]) {
      update(t);
      scene.updateMatrixWorld(true); camera.updateMatrixWorld(true);
      frustum.setFromProjectionMatrix(m.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse));
      const units = new Set(); let lab = 0;
      scene.traverse((o) => {
        if (!(o.isMesh || o.isLine || o.isPoints || o.isSprite) || !seen(o) || !finite(o.matrixWorld)) return;
        if (o.frustumCulled && !(o.isSprite ? frustum.intersectsSprite(o) : frustum.intersectsObject(o))) return;
        if (!inkVisible(o) || !onScreen(o)) return;
        units.add(unit(o));
        if (isLabel(o)) lab++;
      });
      shown = Math.max(shown, units.size); labels = Math.max(labels, lab);
    }
    return JSON.stringify({ ok: true, shown, labels, texts: __texts });
  } catch (e) {
    const name = (e && e.name) || "Error";
    return JSON.stringify({ ok: false, error: name + ": " + String((e && e.message) || e).slice(0, 200) });
  }
})();
`;
let result;
try {
  result = vm.runInContext(source, context, { timeout: 5000, filename: "sahne.js" });
} catch (e) {
  result = JSON.stringify({ ok: false, error: String((e && e.message) || e).slice(0, 200) });
}
process.stdout.write(result + "\n");
