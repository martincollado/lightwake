// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the GLSL of the scene (world.ts). Kept apart so the scene reads as a scene.

export const QUAD_VERTEX = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

export const PHOTO_VERTEX = /* glsl */ `
  attribute float aEdge;
  varying vec2 vUv; varying vec3 vWorld; varying float vViewZ; varying float vEdge;
  void main() {
    vUv = uv; vEdge = aEdge;
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    vec4 mv = viewMatrix * w;
    vViewZ = -mv.z;
    gl_Position = projectionMatrix * mv;
  }
`;

/** The photograph on its mesh: depth of field, relighting from dawn to gold, a breathing sea. */
export const PHOTO_FRAGMENT = /* glsl */ `
  uniform sampler2D tPhoto, tBlur;
  uniform float uFocus, uDof, uBlurAll, uRelight, uWarm, uExposure, uDim, uTime;
  uniform vec3 uSunDir, uSunCol, uCam;
  varying vec2 vUv; varying vec3 vWorld; varying float vViewZ; varying float vEdge;
  float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
  float h21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float n2(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y);
  }
  void main() {
    #ifndef BG
    // Triangles across a jump in depth are stretched: they are not drawn; the background layer is behind.
    if (vEdge > 0.06 + 0.07 * h21(gl_FragCoord.xy)) discard;
    #endif
    vec3 base = texture2D(tBlur, vUv).rgb;
    float Lb = luma(base);
    vec2 inside = step(vec2(0.0), vUv) * step(vUv, vec2(1.0));
    float water = smoothstep(1.05, 1.3, base.b / max(base.r, 0.02)) * (1.0 - smoothstep(0.3, 0.45, Lb))
      * (1.0 - smoothstep(0.74, 0.8, vUv.y)) * inside.x * inside.y;
    // The sea breathes: a tiny tremor of the image, only where there is water.
    vec2 uv = vUv + water * 0.0011 * vec2(n2(vUv * 90.0 + uTime * 0.35) - 0.5, n2(vUv * 120.0 - uTime * 0.3) - 0.5);
    vec3 sharp = texture2D(tPhoto, uv).rgb;
    vec3 soft = texture2D(tBlur, uv).rgb;
    float coc = clamp(abs(vViewZ - uFocus) / max(uFocus, 0.001) * uDof, 0.0, 1.0);
    coc = max(coc, smoothstep(0.03, 0.07, vEdge));
    vec2 outside = max(-vUv, vUv - 1.0);
    float out_ = smoothstep(0.0, 0.06, max(outside.x, outside.y));
    coc = max(max(coc, out_), uBlurAll);
    #ifdef BG
    coc = 1.0;
    #endif
    vec3 c = mix(sharp, soft, coc);
    float L = luma(sharp);
    // Normal estimated from the geometry itself (the depth) to relight with the sun.
    vec3 n = normalize(cross(dFdx(vWorld), dFdy(vWorld)));
    if (dot(n, uCam - vWorld) < 0.0) n = -n;
    vec3 sd = normalize(uSunDir);
    float lam = max(dot(n, sd), 0.0);
    float dist = length(vWorld);
    float sky = smoothstep(90.0, 140.0, dist);
    vec3 lit = c * (0.58 + 1.3 * lam * uSunCol) + uSunCol * 0.03 * lam;
    float keep = smoothstep(0.62, 0.9, L); // street lamps and windows are not relit
    c = mix(c, lit, uRelight * (1.0 - keep) * (1.0 - sky));
    // Grade: from the blue of dawn to gold; the sky warms towards the sun and the far haze takes its tint.
    c *= mix(vec3(1.0), vec3(1.14, 1.0, 0.82), uWarm * (0.6 + 0.4 * sky));
    float toSun = smoothstep(0.0, 0.6, dot(normalize(vWorld - uCam), sd));
    c += uSunCol * sky * uWarm * 0.08 * toSun;
    c = mix(c, uSunCol * 0.5, uWarm * 0.07 * smoothstep(30.0, 110.0, dist) * (1.0 - sky));
    // Glitter of the low sun on the water, in the band that faces it.
    float glit = pow(n2(vUv * vec2(180.0, 420.0) + vec2(uTime * 0.5, -uTime * 0.35)), 11.0);
    c += uSunCol * water * uWarm * glit * 1.4 * exp(-pow((vUv.x - 0.93) / 0.11, 2.0)) * smoothstep(0.45, 0.8, vUv.y) * (1.0 - coc * 0.6);
    c *= uExposure * (1.0 - 0.35 * out_);
    c = mix(c, c * 0.18, uDim);
    gl_FragColor = vec4(c, 1.0);
    #include <colorspace_fragment>
  }
`;

/** The shot's frame: the pencil sketch gives way to the image, bottom to top, like a developing bath. */
export const FRAME_FRAGMENT = /* glsl */ `
  uniform sampler2D tSketch, tFinal; uniform float uMix, uOpacity, uTime;
  varying vec2 vUv;
  void main() {
    vec3 s = texture2D(tSketch, vUv).rgb;
    vec3 f = texture2D(tFinal, vUv).rgb;
    float k = smoothstep(0.0, 1.0, uMix);
    float wipe = smoothstep(k - 0.15, k + 0.15, 1.0 - vUv.y + 0.15 * sin(vUv.x * 9.0 + uTime));
    gl_FragColor = vec4(mix(f, s, wipe), uOpacity);
    #include <colorspace_fragment>
  }
`;

/** Finish: a very slight chromatic aberration towards the edges, vignette and film grain at 24 fps. */
export const FINISH_FRAGMENT = /* glsl */ `
  uniform sampler2D tDiffuse; uniform float uTime, uGrain, uVignette; uniform vec2 uRes;
  varying vec2 vUv;
  float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
  void main() {
    vec2 d = vUv - 0.5;
    float r2 = dot(d, d);
    vec2 off = d * r2 * 0.006;
    vec3 c = vec3(texture2D(tDiffuse, vUv + off).r, texture2D(tDiffuse, vUv).g, texture2D(tDiffuse, vUv - off).b);
    c *= 1.0 - uVignette * smoothstep(0.08, 0.7, r2 * 2.2);
    float g = hash(floor(vUv * uRes) + fract(uTime * 24.0) * 97.0) - 0.5;
    c += g * uGrain * (0.35 + 0.65 * smoothstep(0.0, 0.5, dot(c, vec3(0.333))));
    gl_FragColor = vec4(c, 1.0);
  }
`;
