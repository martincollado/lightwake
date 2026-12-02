// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the scene: the hero photograph turned into a world, one cinema camera and the
// viewfinder layers of the product drawn over it.
//
// The photograph becomes a mesh displaced by its depth map (public/landing/depth-rg.png, made with
// scripts/landing_depth.py). The camera travels one curve through nine keys as the page scrolls, and
// the day goes from dawn to golden hour. The example ("Low Tide") is invented: the sun times are the
// engine's for that place and date, and the tide has no source, which the labels say.
//
// Loaded only in the browser, on demand (main.ts), so three.js never reaches the server bundle.
import * as THREE from 'three';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { ShaderPass } from 'three/examples/jsm/postprocessing/ShaderPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { type Box, boxesMeet, edgeShift, pad2 } from './chapters.ts';
import {
  FINISH_FRAGMENT,
  FRAME_FRAGMENT,
  PHOTO_FRAGMENT,
  PHOTO_VERTEX,
  QUAD_VERTEX,
} from './shaders.ts';

/** Room kept between a label and the side of the screen, in pixels. */
const TAG_MARGIN = 16;
/** Pixels of air between a label and the text of the chapter. */
const TAG_AIR = 8;
const TAG_KEYS = [
  'shot11',
  'shot12',
  'shot21',
  'shot13',
  'sunrise',
  'golden',
  'blue',
  'tide',
  'camera',
] as const;
type TagKey = (typeof TAG_KEYS)[number];

/** What the scene writes over the photograph, in the page language (the `landing` catalogue). */
export interface SceneCopy {
  /** Per label: [title, detail]. */
  tags: Record<TagKey, string[]>;
  hud: {
    clock: string;
    light: string;
    lights: { night: string; blue: string; first: string; golden: string };
    sun: string;
    shot: string;
    tide: string;
    timecode: string;
  };
}

export interface WorldOptions {
  /** Layer the labels are added to. */
  ar: HTMLElement;
  hud: HTMLElement;
  lbTop: HTMLElement;
  lbBottom: HTMLElement;
  /** Timecode inside the lower letterbox bar. */
  tc: HTMLElement;
  scrim: HTMLElement;
  /** The text being read now: a label that meets it goes out. */
  reading: () => Box[];
  /** The chapter named on the rail: a label beside it stops short of it. */
  railNow: () => Box | null;
  /** The opaque block after the journey: once it covers the screen the scene stops drawing. */
  cover: HTMLElement;
  copy: SceneCopy;
  /** Scroll progress along the chapters (0…8). */
  scrollS: () => number;
  onFrame?: (s: number) => void;
  /** The frame rate is too low to be worth it: the caller goes back to the stills. */
  onSlow?: () => void;
}

export interface World {
  /** Puts the camera at `s` at once (a cut), without travelling there. */
  setS(s: number): void;
  dispose(): void;
}

const IMG_W = 1376;
const IMG_H = 768;
const ASPECT = IMG_W / IMG_H;
/** Assumed vertical field of view of the aerial photograph. */
const F0 = 50;
/** Nearest and farthest depth (the sky). */
const ZN = 6;
const ZF = 150;
const TAN0 = Math.tan(THREE.MathUtils.degToRad(F0 / 2));
/** Vertical field of view of a 200 mm lens on full frame (24 mm tall). */
const LENS_200 = 2 * Math.atan(12 / 200);
const MAX_DOLLY_FOV = 68;
/** Median frame time above this (ms) means the scene is not worth running. */
const SLOW_FRAME_MS = 34;

type Samples = Float32Array | Uint8ClampedArray;
const at = (values: Samples, index: number): number => values[index] as number;

const loadImage = (src: string): Promise<HTMLImageElement> =>
  new Promise((resolve, reject) => {
    const image = new Image();
    image.decoding = 'async';
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error(`image failed: ${src}`));
    image.src = src;
  });
const clamp01 = (x: number): number => Math.min(1, Math.max(0, x));
const smooth = (a: number, b: number, x: number): number => {
  const t = clamp01((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const ease = (t: number): number => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
/** Fades in over a–b and out over c–d. */
const win = (a: number, b: number, c: number, d: number, x: number): number =>
  smooth(a, b, x) * (1 - smooth(c, d, x));

function context2d(width: number, height: number): CanvasRenderingContext2D {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  if (!context) throw new Error('2d canvas unavailable');
  return context;
}

/** The depth map (16 bits packed in red and green) as 0…1 disparity per pixel. */
function readDepth(image: HTMLImageElement): Float32Array {
  const context = context2d(IMG_W, IMG_H);
  context.drawImage(image, 0, 0, IMG_W, IMG_H);
  const data = context.getImageData(0, 0, IMG_W, IMG_H).data;
  const out = new Float32Array(IMG_W * IMG_H);
  for (let i = 0; i < out.length; i++)
    out[i] = (at(data, i * 4) * 256 + at(data, i * 4 + 1)) / 65535;
  return out;
}

/** A pencil frame drawn from the shot's own image: Sobel edges on paper and three washes of tone. */
function sketchCanvas(image: HTMLImageElement): HTMLCanvasElement {
  const W = IMG_W;
  const H = IMG_H;
  const context = context2d(W, H);
  context.drawImage(image, 0, 0, W, H);
  const source = context.getImageData(0, 0, W, H).data;
  const L = new Float32Array(W * H);
  for (let i = 0; i < L.length; i++)
    L[i] =
      (0.299 * at(source, i * 4) + 0.587 * at(source, i * 4 + 1) + 0.114 * at(source, i * 4 + 2)) /
      255;
  const out = context.createImageData(W, H);
  for (let y = 1; y < H - 1; y++)
    for (let x = 1; x < W - 1; x++) {
      const i = y * W + x;
      const gx =
        -at(L, i - W - 1) -
        2 * at(L, i - 1) -
        at(L, i + W - 1) +
        at(L, i - W + 1) +
        2 * at(L, i + 1) +
        at(L, i + W + 1);
      const gy =
        -at(L, i - W - 1) -
        2 * at(L, i - W) -
        at(L, i - W + 1) +
        at(L, i + W - 1) +
        2 * at(L, i + W) +
        at(L, i + W + 1);
      const edge = Math.min(1, Math.hypot(gx, gy) * 2.6);
      const l = at(L, i);
      const tone = l < 0.12 ? 0.62 : l < 0.28 ? 0.8 : l < 0.5 ? 0.9 : 1;
      const v = tone * (1 - edge * 0.85);
      out.data[i * 4] = 244 * v;
      out.data[i * 4 + 1] = 240 * v;
      out.data[i * 4 + 2] = 230 * v;
      out.data[i * 4 + 3] = 255;
    }
  context.putImageData(out, 0, 0);
  context.strokeStyle = 'rgba(30,30,30,.9)';
  context.lineWidth = 4;
  context.strokeRect(2, 2, W - 4, H - 4);
  return context.canvas;
}

interface CameraKey {
  p: THREE.Vector3;
  t: THREE.Vector3;
  f: number;
}

/** A line of the HUD with one highlighted value: "prefix <b>value</b> suffix". */
function hudSlot(template: string, key: string): { el: HTMLElement; set: (value: string) => void } {
  const [before = '', after = ''] = template.split(`{${key}}`);
  const el = document.createElement('div');
  const value = document.createElement('b');
  el.append(before, value, after);
  let shown = '';
  return {
    el,
    set(next) {
      if (next === shown) return;
      shown = next;
      value.textContent = next;
    },
  };
}

export async function createWorld(
  canvas: HTMLCanvasElement,
  options: WorldOptions,
): Promise<World> {
  const {
    ar,
    hud,
    lbTop,
    lbBottom,
    tc,
    scrim,
    reading,
    railNow,
    cover,
    copy,
    scrollS,
    onFrame,
    onSlow,
  } = options;

  const [photoImg, blurImg, depthImg, shotImg] = await Promise.all(
    [
      '/landing/photo.jpg',
      '/landing/photo-blur.jpg',
      '/landing/depth-rg.png',
      '/ejemplo/1.1.jpg',
    ].map(loadImage),
  );
  if (!photoImg || !blurImg || !depthImg || !shotImg) throw new Error('scene images missing');

  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: false,
    powerPreference: 'high-performance',
  });
  const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
  renderer.setPixelRatio(dpr);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  // Khronos PBR Neutral keeps the colour of the photograph (AgX and ACES shift it).
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.toneMappingExposure = 1;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x050505);
  const camera = new THREE.PerspectiveCamera(F0, 1, 0.05, 400);

  const disparity = readDepth(depthImg);
  const mirror = (value: number, size: number): number => {
    const period = 2 * (size - 1);
    const m = ((value % period) + period) % period;
    return m > size - 1 ? period - m : m;
  };
  /** Depth under a pixel of the photograph (mirrored outside it), bilinear. */
  const zAt = (px: number, py: number): number => {
    const x = mirror(px, IMG_W);
    const y = mirror(py, IMG_H);
    const x0 = Math.floor(x);
    const y0 = Math.floor(y);
    const x1 = Math.min(IMG_W - 1, x0 + 1);
    const y1 = Math.min(IMG_H - 1, y0 + 1);
    const fx = x - x0;
    const fy = y - y0;
    const d =
      (at(disparity, y0 * IMG_W + x0) * (1 - fx) + at(disparity, y0 * IMG_W + x1) * fx) * (1 - fy) +
      (at(disparity, y1 * IMG_W + x0) * (1 - fx) + at(disparity, y1 * IMG_W + x1) * fx) * fy;
    return 1 / (d * (1 / ZN - 1 / ZF) + 1 / ZF);
  };
  /** World point under a pixel of the photograph, at its own depth or at a given one (the sky). */
  const point = (px: number, py: number, z: number = zAt(px, py)): THREE.Vector3 =>
    new THREE.Vector3(
      ((px / IMG_W) * 2 - 1) * ASPECT * TAN0 * z,
      (1 - (py / IMG_H) * 2) * TAN0 * z,
      -z,
    );

  // --- The photograph as a displaced mesh ---
  // The mesh goes on past the photograph (mirrored and blurred) so the dolly zoom never shows an edge.
  const MARGIN = 0.6;
  const GW = 960;
  const GH = 536;
  const geometry = new THREE.PlaneGeometry(1, 1, GW, GH);
  const positions = geometry.getAttribute('position');
  const uvs = geometry.getAttribute('uv');
  const depths = new Float32Array(positions.count);
  for (let i = 0; i < positions.count; i++) {
    const u = -MARGIN + uvs.getX(i) * (1 + 2 * MARGIN);
    const v = -MARGIN + uvs.getY(i) * (1 + 2 * MARGIN);
    uvs.setXY(i, u, v);
    const px = u * (IMG_W - 1);
    const py = (1 - v) * (IMG_H - 1);
    const z = zAt(px, py);
    depths[i] = z;
    const p = point(px, py, z);
    positions.setXYZ(i, p.x, p.y, p.z);
  }
  // Depth edges: where the mesh stretches across a jump in depth, the shader drops the triangle.
  const edges = new Float32Array(positions.count);
  const NEIGHBOURS = [
    [1, 0],
    [-1, 0],
    [0, 1],
    [0, -1],
  ] as const;
  for (let j = 0; j <= GH; j++)
    for (let i = 0; i <= GW; i++) {
      const k = j * (GW + 1) + i;
      const z = at(depths, k);
      let jump = 0;
      for (const [di, dj] of NEIGHBOURS) {
        const ii = i + di;
        const jj = j + dj;
        if (ii < 0 || jj < 0 || ii > GW || jj > GH) continue;
        jump = Math.max(jump, Math.abs(at(depths, jj * (GW + 1) + ii) - z) / z);
      }
      edges[k] = jump;
    }
  geometry.setAttribute('aEdge', new THREE.BufferAttribute(edges, 1));
  geometry.computeBoundingSphere();

  const texture = (image: HTMLImageElement, mirrored = false): THREE.Texture => {
    const t = new THREE.Texture(image);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    if (mirrored) {
      t.wrapS = THREE.MirroredRepeatWrapping;
      t.wrapT = THREE.MirroredRepeatWrapping;
    }
    t.needsUpdate = true;
    return t;
  };
  const photoUniforms = {
    tPhoto: { value: texture(photoImg, true) },
    tBlur: { value: texture(blurImg, true) },
    uFocus: { value: 30 },
    uDof: { value: 0 },
    uBlurAll: { value: 0 },
    uRelight: { value: 0 },
    uWarm: { value: 0 },
    uExposure: { value: 1 },
    uDim: { value: 0 },
    uTime: { value: 0 },
    uSunDir: { value: new THREE.Vector3() },
    uSunCol: { value: new THREE.Color() },
    uCam: { value: new THREE.Vector3() },
  };
  const photoMaterial = new THREE.ShaderMaterial({
    uniforms: photoUniforms,
    vertexShader: PHOTO_VERTEX,
    fragmentShader: PHOTO_FRAGMENT,
  });
  const front = new THREE.Mesh(geometry, photoMaterial);
  front.renderOrder = 1;
  scene.add(front);

  // Background layer: the same photograph, blurred, on the depth "behind" (the local maximum,
  // smoothed). It fills the gaps the main layer leaves at depth jumps.
  {
    const BW = 320;
    const BH = 180;
    const backGeometry = new THREE.PlaneGeometry(1, 1, BW, BH);
    const bp = backGeometry.getAttribute('position');
    const bu = backGeometry.getAttribute('uv');
    const far = new Float32Array(bp.count);
    for (let i = 0; i < bp.count; i++) {
      const u = -MARGIN + bu.getX(i) * (1 + 2 * MARGIN);
      const v = -MARGIN + bu.getY(i) * (1 + 2 * MARGIN);
      bu.setXY(i, u, v);
      const px = u * (IMG_W - 1);
      const py = (1 - v) * (IMG_H - 1);
      let z = 0;
      for (let dy = -3; dy <= 3; dy++)
        for (let dx = -3; dx <= 3; dx++) z = Math.max(z, zAt(px + dx * 14, py + dy * 14));
      far[i] = z;
    }
    const pass = new Float32Array(bp.count);
    for (let round = 0; round < 3; round++) {
      for (let j = 0; j <= BH; j++)
        for (let i = 0; i <= BW; i++) {
          let sum = 0;
          let n = 0;
          for (let dj = -1; dj <= 1; dj++)
            for (let di = -1; di <= 1; di++) {
              const ii = i + di;
              const jj = j + dj;
              if (ii < 0 || jj < 0 || ii > BW || jj > BH) continue;
              sum += at(far, jj * (BW + 1) + ii);
              n++;
            }
          pass[j * (BW + 1) + i] = sum / n;
        }
      far.set(pass);
    }
    for (let i = 0; i < bp.count; i++) {
      const q = point(bu.getX(i) * (IMG_W - 1), (1 - bu.getY(i)) * (IMG_H - 1), at(far, i) * 1.02);
      bp.setXYZ(i, q.x, q.y, q.z);
    }
    backGeometry.setAttribute('aEdge', new THREE.BufferAttribute(new Float32Array(bp.count), 1));
    backGeometry.computeBoundingSphere();
    const back = new THREE.Mesh(
      backGeometry,
      new THREE.ShaderMaterial({
        uniforms: photoUniforms,
        vertexShader: PHOTO_VERTEX,
        fragmentShader: PHOTO_FRAGMENT,
        defines: { BG: 1 },
      }),
    );
    back.renderOrder = 0;
    scene.add(back);
  }

  // --- Places of the example over the photograph ---
  const P = {
    harbor: point(760, 468),
    breakwater: point(918, 418),
    pier: point(640, 468),
    market: point(532, 446),
    lighthouse: point(1150, 108),
    sunrise: point(1268, 96, 120),
  };
  const lift = (v: THREE.Vector3, h: number): THREE.Vector3 =>
    v.clone().add(new THREE.Vector3(0, h, 0));

  // --- Viewfinder layers: thin lines in WebGL, labels in the DOM ---
  // Fixed colours of the landing (DESIGN.md §2): the viewfinder line, the accent and the warning.
  const LINE = 0xfff4dc;
  const ACCENT = 0x4fb6bf;
  const WARN = 0xf5aa00;
  const lineMaterial = (color: number, dashed = false): THREE.LineBasicMaterial =>
    dashed
      ? new THREE.LineDashedMaterial({
          color,
          transparent: true,
          opacity: 0,
          dashSize: 0.6,
          gapSize: 0.45,
          depthTest: false,
          toneMapped: false,
        })
      : new THREE.LineBasicMaterial({
          color,
          transparent: true,
          opacity: 0,
          depthTest: false,
          toneMapped: false,
        });
  const line = (points: THREE.Vector3[], material: THREE.LineBasicMaterial): THREE.Line => {
    const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), material);
    l.computeLineDistances();
    l.renderOrder = 10;
    l.frustumCulled = false;
    scene.add(l);
    return l;
  };

  // Sun arc: from sunrise (behind the hills, where the photograph already brightens) towards the south.
  const sunPath = (t: number, z: number): THREE.Vector3 =>
    point(1268 - 980 * t, 96 - 330 * Math.sin(t * Math.PI * 0.62), z);
  const arcPoints: THREE.Vector3[] = [];
  for (let i = 0; i <= 64; i++) arcPoints.push(sunPath(i / 64, 120));
  const arcMaterial = lineMaterial(LINE);
  const preArcMaterial = lineMaterial(LINE, true);
  line(arcPoints, arcMaterial);
  line([point(1330, 175, 120), point(1300, 132, 120), P.sunrise], preArcMaterial);
  const sunMaterial = new THREE.MeshBasicMaterial({
    color: 0xffd9a0,
    transparent: true,
    opacity: 0,
    toneMapped: false,
    depthTest: false,
  });
  const sunDot = new THREE.Mesh(new THREE.SphereGeometry(0.9, 24, 16), sunMaterial);
  sunDot.renderOrder = 11;
  scene.add(sunDot);

  // Tide: the shoreline and a high-water line further up. Illustrative: the example has no tide source.
  const SHORE = [
    [930, 172],
    [860, 190],
    [780, 212],
    [700, 240],
    [640, 266],
    [602, 300],
    [578, 342],
    [583, 378],
    [604, 404],
    [640, 426],
    [676, 440],
  ] as const;
  const tideLowMaterial = lineMaterial(LINE);
  const tideHighMaterial = lineMaterial(WARN, true);
  line(
    SHORE.map(([x, y]) => lift(point(x, y), 0.05)),
    tideLowMaterial,
  );
  line(
    SHORE.map(([x, y]) => lift(point(x - 14, y - 9), 0.05)),
    tideHighMaterial,
  );

  // The cone of shot 1.1's camera: on the north breakwater, looking at the old pier, at 200 mm.
  const apex = lift(P.breakwater, 0.35);
  const aim = lift(P.pier, 0.6);
  const axis = aim.clone().sub(apex).normalize();
  const right = new THREE.Vector3().crossVectors(axis, new THREE.Vector3(0, 1, 0)).normalize();
  const up = new THREE.Vector3().crossVectors(right, axis).normalize();
  const coneLength = apex.distanceTo(aim) * 0.62;
  const frameH = 2 * coneLength * Math.tan(LENS_200 / 2);
  const frameW = frameH * ASPECT;
  const frameCentre = apex.clone().addScaledVector(axis, coneLength);
  const corner = (sx: number, sy: number): THREE.Vector3 =>
    frameCentre
      .clone()
      .addScaledVector(right, (sx * frameW) / 2)
      .addScaledVector(up, (sy * frameH) / 2);
  const c0 = corner(-1, -1);
  const c1 = corner(1, -1);
  const c2 = corner(1, 1);
  const c3 = corner(-1, 1);
  const coneMaterial = lineMaterial(ACCENT);
  for (const c of [c0, c1, c2, c3]) line([apex, c], coneMaterial);
  line([c0, c1, c2, c3, c0], coneMaterial);
  const coneFillMaterial = new THREE.MeshBasicMaterial({
    color: ACCENT,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
    depthWrite: false,
    depthTest: false,
    toneMapped: false,
  });
  const coneFill = new THREE.Mesh(
    new THREE.BufferGeometry().setFromPoints([
      apex,
      c0,
      c1,
      apex,
      c1,
      c2,
      apex,
      c2,
      c3,
      apex,
      c3,
      c0,
    ]),
    coneFillMaterial,
  );
  coneFill.renderOrder = 9;
  scene.add(coneFill);

  // The frame at the end of the cone: first the pencil sketch, then the shot's image.
  const sketchTexture = new THREE.CanvasTexture(sketchCanvas(shotImg));
  sketchTexture.colorSpace = THREE.SRGBColorSpace;
  const frameUniforms = {
    tSketch: { value: sketchTexture },
    tFinal: { value: texture(shotImg) },
    uMix: { value: 0 },
    uOpacity: { value: 0 },
    uTime: { value: 0 },
  };
  const frame = new THREE.Mesh(
    new THREE.PlaneGeometry(frameW, frameH),
    new THREE.ShaderMaterial({
      uniforms: frameUniforms,
      vertexShader: QUAD_VERTEX,
      fragmentShader: FRAME_FRAGMENT,
      transparent: true,
      depthTest: false,
      depthWrite: false,
    }),
  );
  frame.position.copy(frameCentre);
  frame.quaternion.setFromRotationMatrix(
    new THREE.Matrix4().makeBasis(right, up, axis.clone().negate()),
  );
  frame.renderOrder = 12;
  scene.add(frame);

  // DOM labels anchored to world points.
  interface Tag {
    el: HTMLElement;
    box: HTMLElement;
    /** Half the width of the box in pixels; 0 until measured, and again after a resize. */
    half: number;
    /** Height of the label, measured like `half`. */
    tall: number;
    /** Height of the label with its stem: how far its box stands above its point. */
    rise: number;
    /** 1 when nothing covers the label, 0 when the chapter text does; eased between the two. */
    clear: number;
    anchor: THREE.Vector3;
    flat: boolean;
  }
  const tag = (
    key: TagKey,
    anchor: THREE.Vector3,
    kind: 'live' | 'warn' | 'flat' | '' = '',
  ): Tag => {
    const [title = '', detail = ''] = copy.tags[key] ?? [];
    const el = document.createElement('div');
    el.className = kind ? `lw-tag lw-tag-${kind}` : 'lw-tag';
    const box = document.createElement('span');
    box.className = 'lw-tag-box';
    const t1 = document.createElement('span');
    t1.className = 'lw-tag-title';
    t1.textContent = title;
    const t2 = document.createElement('span');
    t2.className = 'lw-tag-detail';
    t2.textContent = detail;
    box.append(t1, t2);
    const stem = document.createElement('span');
    stem.className = 'lw-tag-stem';
    el.append(box, stem);
    ar.appendChild(el);
    return { el, box, half: 0, tall: 0, rise: 0, clear: 1, anchor, flat: kind === 'flat' };
  };
  const tags: Record<TagKey, Tag> = {
    shot11: tag('shot11', lift(P.breakwater, 0.05), 'live'),
    shot12: tag('shot12', lift(point(706, 452), 0.05)),
    shot21: tag('shot21', lift(P.market, 0.05)),
    shot13: tag('shot13', P.lighthouse),
    sunrise: tag('sunrise', P.sunrise, 'flat'),
    golden: tag('golden', sunPath(0.25, 120), 'flat'),
    blue: tag('blue', point(1318, 156, 120), 'flat'),
    tide: tag('tide', lift(point(612, 300), 0.05), 'warn'),
    camera: tag('camera', apex, 'live'),
  };

  // HUD: the example's clock and light, the sun or the shot's request, and the tide warning.
  const clock = hudSlot(copy.hud.clock, 'time');
  const light = hudSlot(copy.hud.light, 'light');
  const sunLine = document.createElement('div');
  const tideLine = document.createElement('div');
  tideLine.className = 'lw-warn';
  tideLine.textContent = copy.hud.tide;
  hud.replaceChildren(clock.el, light.el, sunLine, tideLine);
  let sunLineShot: boolean | null = null;
  let shownTimecode = '';

  // --- Post-processing ---
  const composer = new EffectComposer(renderer);
  composer.setPixelRatio(dpr);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.32, 0.55, 0.86));
  const finishUniforms = {
    tDiffuse: { value: null },
    uTime: { value: 0 },
    uGrain: { value: 0.045 },
    uVignette: { value: 0.32 },
    uRes: { value: new THREE.Vector2(1, 1) },
  };
  composer.addPass(
    new ShaderPass({
      uniforms: finishUniforms,
      vertexShader: QUAD_VERTEX,
      fragmentShader: FINISH_FRAGMENT,
    }),
  );
  composer.addPass(new OutputPass());

  // --- Camera: the keys of the one take ---
  const ORIGIN = new THREE.Vector3(0, 0, 0);
  const AHEAD = new THREE.Vector3(0, 0, -60);
  const BACK = 0.6;
  const insideCone = apex.clone().addScaledVector(axis, -BACK);
  const fovToFill = (scale: number): number =>
    THREE.MathUtils.radToDeg(2 * Math.atan(frameH / 2 / scale / (coneLength + BACK)));
  const dollyTarget = lift(P.breakwater, 0.2);
  const keys: CameraKey[] = [
    // 00 · The exact framing of the photograph.
    { p: ORIGIN.clone(), t: AHEAD.clone(), f: F0 },
    // 01 · A short track towards the harbour, hardly turning: the photograph does not show its seams.
    {
      p: ORIGIN.clone()
        .lerp(P.harbor, 0.14)
        .add(new THREE.Vector3(0, 0.25, 0)),
      t: AHEAD.clone().lerp(P.harbor, 0.4),
      f: F0,
    },
    // 02 · Dolly zoom on the breakwater: the camera moves in a little and the field opens (set below).
    // A longer move shows the photograph for what it is: stretched from the side, and its edges.
    {
      p: ORIGIN.clone()
        .lerp(P.breakwater, 0.2)
        .add(new THREE.Vector3(0, 0.3, 0)),
      // It turns only part of the way to the breakwater: further round, the end of the photograph
      // comes into the frame.
      t: AHEAD.clone().lerp(dollyTarget, 0.5),
      f: F0,
    },
    // 03 · Behind and above the shot's camera, on a long lens: the cone runs away to its frame.
    {
      p: apex
        .clone()
        .addScaledVector(axis, -2.6)
        .add(new THREE.Vector3(0, 3, 0))
        .addScaledVector(right, 0.9),
      t: frameCentre
        .clone()
        .addScaledVector(right, -frameW * 0.9)
        .add(new THREE.Vector3(0, -0.35, 0)),
      f: 19,
    },
    // 04–05 · Inside the cone: the frame fills the screen.
    { p: insideCone, t: frameCentre.clone(), f: fovToFill(0.78) },
    { p: insideCone.clone(), t: frameCentre.clone(), f: fovToFill(1) },
    // 06 · Out of the frame to the village, now golden (the town to the right: the text is on the left).
    {
      p: ORIGIN.clone()
        .lerp(P.harbor, 0.1)
        .add(new THREE.Vector3(0, 0.2, 0)),
      t: new THREE.Vector3(-13, 1.5, -60),
      f: F0,
    },
    // 07 · A slow drift towards the horizon.
    { p: ORIGIN.clone().lerp(point(900, 330), 0.1), t: point(1010, 240, 90), f: 46 },
    // 08 · Back to the framing of the start: the circle closes.
    { p: ORIGIN.clone(), t: AHEAD.clone(), f: F0 },
  ];
  const key = (index: number): CameraKey => keys[index] as CameraKey;
  const SEGMENTS = keys.length - 1;
  const dollyStart = key(1).p.distanceTo(dollyTarget);
  const dollyFov = (position: THREE.Vector3): number =>
    Math.min(
      MAX_DOLLY_FOV,
      THREE.MathUtils.radToDeg(
        2 * Math.atan(TAN0 * (dollyStart / Math.max(0.5, position.distanceTo(dollyTarget)))),
      ),
    );
  key(2).f = dollyFov(key(2).p);

  const curve = new THREE.CatmullRomCurve3(
    keys.map((k) => k.p),
    false,
    'centripetal',
    0.5,
  );
  const cameraPosition = new THREE.Vector3();
  const cameraTarget = new THREE.Vector3();
  function cameraAt(s: number): number {
    const k = Math.min(SEGMENTS - 1, Math.max(0, Math.floor(s)));
    const f = ease(clamp01(s - k));
    curve.getPoint((k + f) / SEGMENTS, cameraPosition);
    cameraTarget.lerpVectors(key(k).t, key(k + 1).t, f);
    // The vertigo: it moves in and opens the field, and the breakwater keeps its size.
    if (k === 1) return dollyFov(cameraPosition);
    return key(k).f + (key(k + 1).f - key(k).f) * f;
  }

  // --- Daylight: from dawn to golden hour ---
  const sunDirection = (elevation: number): THREE.Vector3 =>
    P.sunrise
      .clone()
      .normalize()
      .add(new THREE.Vector3(-0.15 * elevation, 0.12 + elevation * 0.55, 0))
      .normalize();
  const DAWN = new THREE.Color('#9fb4ff');
  const WARM = new THREE.Color('#ffb36b');
  const GOLD = new THREE.Color('#ffcf8f');
  const sunColour = new THREE.Color();

  // --- Loop ---
  let s = 0;
  let target = 0;
  let pointerX = 0;
  let pointerY = 0;
  let parallaxX = 0;
  let parallaxY = 0;
  let time = 0;
  let raf = 0;
  let last = 0;
  let running = false;
  let covered = false;
  let disposed = false;
  let skipped = 0;
  const samples: number[] = [];
  const projected = new THREE.Vector3();
  const cameraRight = new THREE.Vector3();
  const cameraUp = new THREE.Vector3();

  function update(dt: number): void {
    // Damped: the camera arrives late, like a crane.
    s += (target - s) * Math.min(1, dt * 3.2);
    parallaxX += (pointerX - parallaxX) * Math.min(1, dt * 2.5);
    parallaxY += (pointerY - parallaxY) * Math.min(1, dt * 2.5);
    time += dt;
    const fov = cameraAt(s);
    camera.position.copy(cameraPosition);
    camera.lookAt(cameraTarget);
    // Pointer parallax: very little, and almost none while looking through the shot's viewfinder.
    const parallax = 0.35 * (1 - win(3.4, 4.2, 5.2, 5.8, s));
    cameraRight.setFromMatrixColumn(camera.matrix, 0);
    cameraUp.setFromMatrixColumn(camera.matrix, 1);
    camera.position
      .addScaledVector(cameraRight, parallaxX * parallax)
      .addScaledVector(cameraUp, -parallaxY * parallax * 0.6);
    camera.lookAt(cameraTarget);
    // The field is fitted like `object-fit: cover`: a window wider than the photograph loses top and
    // bottom instead of seeing further to the sides, where the photograph ends. Inside the shot's
    // viewfinder the frame is fitted by its height, as it was.
    const wide = Math.min(1, ASPECT / camera.aspect);
    const fit = wide + (1 - wide) * win(2.4, 3, 5.2, 5.9, s);
    camera.fov = THREE.MathUtils.radToDeg(
      2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(fov / 2)) * fit),
    );
    camera.updateProjectionMatrix();

    const day = smooth(0.9, 2.6, s); // 05:58 → 07:00
    const late = smooth(5.3, 6, s); // → 07:26, full golden hour
    sunColour
      .copy(DAWN)
      .lerp(WARM, smooth(0.2, 0.7, day))
      .lerp(GOLD, smooth(0.7, 1, day));
    const inFrame = win(2.4, 3, 5.2, 5.9, s); // the world gives way to the shot's frame
    const calm = win(6.5, 6.95, 7.45, 7.9, s); // a quiet background to read the plans
    const U = photoUniforms;
    U.uSunDir.value.copy(sunDirection(day + late * 0.35));
    U.uSunCol.value.copy(sunColour);
    U.uCam.value.copy(camera.position);
    U.uRelight.value = 0.85 * day;
    U.uWarm.value = 0.75 * day * (1 - 0.6 * win(2.8, 3.6, 5.2, 5.8, s)) + 0.08 * late;
    U.uExposure.value = 1 + 0.18 * day + 0.06 * late;
    U.uFocus.value = camera.position.distanceTo(
      s < 1.5 || s > 5.4 ? P.harbor : s < 2.6 ? P.breakwater : frameCentre,
    );
    U.uDof.value =
      0.55 * smooth(0.6, 2.2, s) * (1 - 0.75 * smooth(5.4, 6, s)) * (1 - smooth(7.4, 8, s));
    U.uDim.value = inFrame * 0.9 + calm * 0.55;
    U.uBlurAll.value = Math.max(win(2.3, 2.9, 5.3, 5.9, s), calm * 0.92);
    U.uTime.value = time;

    // Layers per moment.
    const reality = win(1.35, 1.85, 2.6, 3, s);
    const pins = win(0.45, 0.95, 1.7, 2.1, s);
    const sun = Math.max(reality, win(5.95, 6.1, 6.45, 6.7, s));
    const cone = win(2.25, 2.75, 4, 4.4, s);
    // The labels come back to the rhythm of the MCP calls of chapter 6.
    const call = (from: number): number => win(from, from + 0.1, 6.45, 6.7, s);
    arcMaterial.opacity = 0.75 * sun;
    preArcMaterial.opacity = 0.55 * sun;
    sunMaterial.opacity = sun;
    sunDot.position.copy(sunPath(0.08 + 0.3 * day + 0.1 * late, 118));
    tideLowMaterial.opacity = 0.8 * sun;
    tideHighMaterial.opacity = 0.75 * sun;
    coneMaterial.opacity = 0.95 * cone;
    coneFillMaterial.opacity = 0.035 * cone;
    frameUniforms.uOpacity.value = smooth(2.6, 3.05, s) * (1 - smooth(5.2, 5.6, s));
    frameUniforms.uMix.value = smooth(3.55, 4.45, s);
    frameUniforms.uTime.value = time;
    const opacity: Record<TagKey, number> = {
      shot11: Math.max(pins, win(1.6, 2, 2.4, 2.7, s), call(5.66)),
      shot12: Math.max(pins, call(5.7)),
      shot21: Math.max(pins, call(5.74)),
      shot13: Math.max(pins, call(5.8)),
      sunrise: sun,
      golden: reality,
      blue: reality,
      tide: reality,
      camera: win(2.4, 2.8, 3.3, 3.6, s),
    };
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const read = reading();
    const rail = railNow();
    const ease = Math.min(1, dt * 6);
    for (const name of TAG_KEYS) {
      const item = tags[name];
      projected.copy(item.anchor).project(camera);
      const x = ((projected.x + 1) / 2) * width;
      const y = ((1 - projected.y) / 2) * height;
      // Never under the menu (a label stands above its point, so it needs its own height clear),
      // and gone once its point leaves the sides.
      const visible =
        projected.z < 1 &&
        Math.abs(projected.x) < 0.98 &&
        projected.y > -1.05 &&
        y > (item.flat ? 118 : 148);
      const wanted = visible ? opacity[name] : 0;
      if (wanted > 0.001) {
        // The stem stays on its point; the box slides so its text never leaves the screen.
        if (item.half === 0) {
          item.half = item.box.offsetWidth / 2;
          item.tall = item.box.offsetHeight;
          item.rise = item.el.offsetHeight;
        }
        const top = item.flat ? y - item.tall / 2 : y - item.rise;
        // Level with the chapter named on the rail, the screen ends where that name begins.
        const beside =
          rail !== null && top < rail.bottom + TAG_AIR && top + item.tall > rail.top - TAG_AIR;
        const edge = beside ? Math.min(width, rail.left - TAG_AIR + TAG_MARGIN) : width;
        const shift = edgeShift(x, item.half, edge, TAG_MARGIN);
        const box: Box = {
          left: x + shift - item.half,
          right: x + shift + item.half,
          top,
          bottom: top + item.tall,
        };
        const covered = read.some((text) => boxesMeet(box, text, TAG_AIR));
        item.clear += ((covered ? 0 : 1) - item.clear) * ease;
        item.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, ${item.flat ? '-50%' : '-100%'})`;
        item.box.style.transform = shift === 0 ? '' : `translateX(${shift.toFixed(1)}px)`;
      } else item.clear = 1;
      item.el.style.opacity = (wanted * item.clear).toFixed(3);
    }

    // 2.39:1 bars and timecode once the frame is the shot.
    const bars = win(4.2, 4.85, 5.05, 5.4, s);
    const bar = Math.max(0, (height - width / 2.39) / 2) * bars;
    lbTop.style.height = `${bar}px`;
    lbBottom.style.height = `${bar}px`;
    const timecode =
      bars > 0.05
        ? copy.hud.timecode.replace(
            '{tc}',
            `00:00:${pad2(2 + (time % 10))}:${pad2((time * 24) % 24)}`,
          )
        : '';
    if (timecode !== shownTimecode) {
      shownTimecode = timecode;
      tc.textContent = timecode;
    }
    scrim.style.opacity = String(1 - 0.55 * win(3.2, 4.6, 5.2, 5.6, s));

    // HUD: the clock of the example runs 05:58 → 07:26 with the day.
    const minutes = 358 + Math.round(62 * day + 26 * late);
    const lights = copy.hud.lights;
    hud.style.opacity = String(
      Math.max(smooth(0.3, 0.8, s) * (1 - smooth(4.3, 4.7, s)), win(5.7, 6, 6.45, 6.7, s)),
    );
    clock.set(`${pad2(minutes / 60)}:${pad2(minutes % 60)}`);
    light.set(
      minutes < 367
        ? lights.night
        : minutes < 382
          ? lights.blue
          : minutes < 402
            ? lights.first
            : lights.golden,
    );
    const shot = s > 2.3 && s < 5.4;
    if (shot !== sunLineShot) {
      sunLineShot = shot;
      sunLine.textContent = shot ? copy.hud.shot : copy.hud.sun;
      sunLine.className = shot ? 'lw-live' : '';
    }
    finishUniforms.uTime.value = time;
    onFrame?.(s);
  }

  const render = (): void => composer.render();

  function loop(now: number): void {
    if (!running) return;
    raf = requestAnimationFrame(loop);
    const dt = Math.min(0.05, (now - (last || now)) / 1000);
    if (last) {
      // The first frames compile shaders and upload textures: they do not count.
      if (skipped < 30) skipped++;
      // A gap this long is a throttled or backgrounded tab, not a slow machine.
      else if (now - last < 250) {
        samples.push(now - last);
        if (samples.length >= 120) {
          const median = [...samples].sort((a, b) => a - b)[60] ?? 0;
          samples.length = 0;
          if (median > SLOW_FRAME_MS) {
            onSlow?.();
            return;
          }
        }
      }
    }
    last = now;
    update(dt);
    render();
  }
  const startLoop = (): void => {
    if (running || disposed) return;
    running = true;
    last = 0;
    samples.length = 0;
    raf = requestAnimationFrame(loop);
  };
  const stopLoop = (): void => {
    running = false;
    cancelAnimationFrame(raf);
  };

  function resize(): void {
    for (const name of TAG_KEYS) tags[name].half = 0;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width === 0 || height === 0) return;
    renderer.setSize(width, height, false);
    composer.setSize(width, height);
    finishUniforms.uRes.value.set(width * dpr, height * dpr);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
  const onScroll = (): void => {
    target = scrollS();
  };
  const onPointer = (event: PointerEvent): void => {
    pointerX = event.clientX / innerWidth - 0.5;
    pointerY = event.clientY / innerHeight - 0.5;
  };
  const onVisibility = (): void => {
    if (document.hidden || covered) stopLoop();
    else startLoop();
  };
  const onContextLost = (event: Event): void => {
    event.preventDefault();
    onSlow?.();
  };
  // The scene stops drawing once the opaque block after the journey covers it.
  const coverWatch = new IntersectionObserver(
    ([entry]) => {
      covered = Boolean(entry?.isIntersecting && entry.intersectionRect.height >= innerHeight - 1);
      onVisibility();
    },
    { threshold: [0, 0.25, 0.5, 0.75, 1] },
  );
  coverWatch.observe(cover);
  addEventListener('scroll', onScroll, { passive: true });
  addEventListener('pointermove', onPointer, { passive: true });
  document.addEventListener('visibilitychange', onVisibility);
  canvas.addEventListener('webglcontextlost', onContextLost);
  const sizeWatch = new ResizeObserver(() => {
    resize();
    if (!disposed) render();
  });
  sizeWatch.observe(canvas);

  // A label measured before its font arrived is narrower than the one on screen.
  void document.fonts?.ready.then(() => {
    for (const name of TAG_KEYS) tags[name].half = 0;
  });

  resize();
  s = scrollS();
  target = s;
  update(0);
  render();
  onVisibility();

  return {
    setS(next) {
      s = next;
      target = next;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      stopLoop();
      sizeWatch.disconnect();
      coverWatch.disconnect();
      removeEventListener('scroll', onScroll);
      removeEventListener('pointermove', onPointer);
      document.removeEventListener('visibilitychange', onVisibility);
      canvas.removeEventListener('webglcontextlost', onContextLost);
      for (const name of TAG_KEYS) tags[name].el.remove();
      hud.replaceChildren();
      hud.style.opacity = '';
      tc.textContent = '';
      lbTop.style.height = '';
      lbBottom.style.height = '';
      scrim.style.opacity = '';
      const textures = new Set<THREE.Texture>();
      scene.traverse((object) => {
        const mesh = object as THREE.Mesh;
        mesh.geometry?.dispose();
        const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        for (const material of materials) {
          if (!material) continue;
          const uniforms = (material as THREE.ShaderMaterial).uniforms as
            | Record<string, { value: unknown }>
            | undefined;
          for (const uniform of Object.values(uniforms ?? {}))
            if (uniform.value instanceof THREE.Texture) textures.add(uniform.value);
          material.dispose();
        }
      });
      for (const item of textures) item.dispose();
      composer.dispose();
      renderer.dispose();
    },
  };
}
