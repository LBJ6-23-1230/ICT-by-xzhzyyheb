// Build instructions and pinned dependency versions are in tools/ark-model/README.md.
import {
  ACESFilmicToneMapping, AmbientLight, Color, DataTexture, DirectionalLight, Group,
  HemisphereLight, LinearFilter, LinearMipmapLinearFilter, Matrix4, PerspectiveCamera, RepeatWrapping, Scene,
  Vector3, WebGLRenderer,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const defaultPaint = "#23634e";
const toHex = (value) => typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
const modelURL = new URL("jade-ark.glb", import.meta.url).href;

function light(scene, color, strength, position) {
  const lamp = new DirectionalLight(color, strength);
  lamp.position.set(...position);
  scene.add(lamp);
}

// glTF uses V = 1 - model altitude * .22 for hull materials.
function paintPattern(baseHex, style) {
  const n = 128, pixels = new Uint8Array(n * 4);
  const base = new Color(baseHex), tint = new Color("#c4ab75"), foam = new Color("#e0edde");
  const sample = new Color();
  for (let i = 0; i < n; i += 1) {
    const y = (1 - (i + .5) / n) / .22;
    sample.copy(base);
    if (style === "band" && y >= .63 && y < .72) sample.copy(tint);
    if (style === "waterline" && y >= .16 && y < .34) sample.copy(foam);
    if (style === "gradient") sample.multiplyScalar(.60 + .64 * Math.max(0, Math.min(1, y / 1.25)));
    pixels.set([sample.r * 255, sample.g * 255, sample.b * 255, 255], i * 4);
  }
  const map = new DataTexture(pixels, 1, n);
  map.minFilter = map.magFilter = LinearFilter;
  map.needsUpdate = true;
  return map;
}

// Subtle, deterministic weave and grain on top of the physical seams and planks.
function surfaceTexture(weave) {
  const size = 128, pixels = new Uint8Array(size * size * 4);
  let seed = 0x39a4;
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const grain = Math.sin(y * .69 + Math.sin(x * .049) * .8) * 11
        + Math.sin(y * 1.39 + Math.sin(x * .098) * .5) * 6;
      const fiber = ((x + y) % 4 === 0 ? -10 : 3) + (x % 4 === 0 ? -6 : 1);
      const value = Math.min(255, 241 + (weave ? fiber : grain) + (seed >>> 29) - 4);
      pixels.set([value, value, value, 255], 4 * (x + y * size));
    }
  }
  const map = new DataTexture(pixels, size, size);
  map.wrapS = map.wrapT = RepeatWrapping;
  map.repeat.set(weave ? 3 : 1, weave ? 3 : 2);
  map.generateMipmaps = true;
  map.minFilter = LinearMipmapLinearFilter;
  map.magFilter = LinearFilter;
  map.needsUpdate = true;
  return map;
}

export async function createRenderer() {
  const canvas = document.createElement("canvas");
  const gl = canvas.getContext("webgl2", {alpha:true, antialias:true, premultipliedAlpha:true, powerPreference:"low-power"});
  if (!gl) throw new Error("WebGL2 unavailable");
  const renderer = new WebGLRenderer({canvas, context:gl});
  renderer.setClearColor(0x000000, 0);
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.10;

  let lost = false;
  canvas.addEventListener("webglcontextlost", () => { lost = true; });
  let model;
  try {
    ({scene:model} = await new GLTFLoader().loadAsync(modelURL));
  } catch (error) {
    renderer.dispose();
    renderer.forceContextLoss();
    throw error;
  }

  const scene = new Scene();
  scene.add(new HemisphereLight("#f5fff8", "#709b89", 2.35), new AmbientLight("#ffffff", .40));
  light(scene, "#fff4dc", 3.0, [-4, 8, 5]);
  light(scene, "#c7f6e5", 1.7, [5, 4, -6]);
  light(scene, "#e9ffee", .85, [5, 1, 3]);

  // Normalize the authored X-forward ship to the workbench's Z-forward meters.
  const attitude = new Group();
  model.rotation.y = -Math.PI / 2;
  model.scale.setScalar(.56);
  model.position.set(0, -.28, -.06);
  attitude.add(model);
  scene.add(attitude);
  const camera = new PerspectiveCamera(45, 1, .1, 60);
  const basis = new Matrix4(), right = new Vector3(), up = new Vector3(), near = new Vector3();
  const wood = surfaceTexture(false), cloth = surfaceTexture(true);
  const paint = new Set(), rail = new Set(), stripe = new Set();

  model.traverse(node => {
    if (!node.isMesh) return;
    for (const material of [].concat(node.material)) {
      if (material.name.startsWith("HullPaint")) paint.add(material);
      if (material.name.startsWith("Bootstripe")) stripe.add(material);
      if (material.name.startsWith("Sheer stripe")) rail.add(material);
      if (material.name.startsWith("Teak")) material.map = wood;
      if (material.name.startsWith("Sails | cream")) material.map = cloth;
    }
  });

  let currentPaint = "", currentStyle = "", pattern;
  function setPaint(look) {
    const color = toHex(look.paint) ? look.paint : defaultPaint;
    const style = look.paintStyle || "solid";
    if (currentPaint === color && currentStyle === style) return;
    currentPaint = color;
    currentStyle = style;
    pattern?.dispose();
    pattern = ["band", "waterline", "gradient"].includes(style) ? paintPattern(color, style) : null;
    for (const material of paint) {
      material.map = pattern;
      material.color.set(pattern ? "#fff" : style === "trim" ? defaultPaint : color);
      material.needsUpdate = true;
    }
    for (const material of stripe) material.color.set(style === "stripe" ? "#eeeed6" : "#a8b789");
    for (const material of rail) material.color.set(style === "trim" ? color : "#dae2c8");
  }

  return {
    render(look, {width, height, dpr, scale, centerX, centerY, ca, sa, cp, sp, bob, roll}, context) {
      if (lost || gl.isContextLost()) return false;
      setPaint(look);
      const w = Math.round(width * dpr), h = Math.round(height * dpr);
      if (canvas.width !== w || canvas.height !== h) renderer.setSize(w, h, false);

      right.set(ca, 0, sa);
      up.set(sa * sp, cp, -ca * sp);
      near.set(-sa * cp, sp, ca * cp);
      basis.makeBasis(right, up, near);
      camera.quaternion.setFromRotationMatrix(basis);
      camera.position.copy(near).multiplyScalar(18);
      camera.position.y += 1.58;
      camera.fov = 2 * Math.atan(height / (36 * scale)) * 180 / Math.PI;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      camera.projectionMatrix.elements[8] = 1 - 2 * centerX / width;
      camera.projectionMatrix.elements[9] = 2 * centerY / height - 1;
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();

      attitude.position.y = bob;
      attitude.rotation.z = roll;
      renderer.render(scene, camera);
      // Composite immediately into the existing canvas, after its unchanged wake and shadow.
      if (gl.isContextLost()) return false;
      context.drawImage(canvas, 0, 0, width, height);
      return true;
    },
  };
}
