// The viewer: draws the edit at the playhead with WebGL (grades through the same baked cube the export
// uses), and plays it, keeping each clip's video and sound in step with one clock.
import { S, P, on, emit, asset, track, fadeGain, volumeDB, frameAt, sourceTime, speedAt, fps, duration, tc } from './state.js';

const canvas = document.getElementById('screen');
const note = document.getElementById('viewerNote');
let gl, prog, buf, loc = {};
let quality = 0.5;
let needsDraw = true;

const media = new Map();   // clip id -> { el, kind, lastUsed, tex }
const images = new Map();  // asset id -> { img, tex, ok }
const luts = new Map();    // grade key -> { tex, ok }
const texts = new Map();   // key -> { canvas, tex }
let actx = null;
const gains = new Map();   // clip id -> GainNode

// r: where the layer goes in the frame; src: which part of the source shows (a crop), both as x, y, w, h fractions.
const VS = `attribute vec2 p; uniform vec4 r; uniform vec4 src; varying vec2 uv; varying vec2 lp;
void main(){ lp = p; uv = src.xy + p * src.zw; vec2 q = r.xy + p * r.zw; gl_Position = vec4(q.x*2.0-1.0, 1.0-q.y*2.0, 0.0, 1.0); }`;
// Transitions (tmode: which shape, tprog 0..1) and up to four effects (fxT: which, fxA: how much), as server/fx.py.
const FS = `precision mediump float; varying vec2 uv; varying vec2 lp;
uniform sampler2D tex; uniform sampler2D lut; uniform float hasLut; uniform float alpha;
uniform vec4 solid; uniform float isSolid; uniform vec4 crop;
uniform float tmode; uniform float tprog; uniform float aspect; uniform float time;
uniform vec4 fxT; uniform vec4 fxA; uniform vec3 duoA; uniform vec3 duoB;
float is(float t, float k){ return step(abs(t - k), 0.5); }
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
vec4 S(vec2 q){ return texture2D(tex, crop.xy + clamp(q, 0.0, 1.0) * crop.zw); }
float tmask(float m, float p, vec2 q){
  if (m < 0.5) return 1.0;
  float x = q.x, y = q.y;
  vec2 d = vec2((x - 0.5) * aspect, y - 0.5); float R = length(vec2(0.5 * aspect, 0.5));
  if (m < 1.5) return step(x, p);
  if (m < 2.5) return step(1.0 - p, x);
  if (m < 3.5) return step(1.0 - p, y);
  if (m < 4.5) return step(y, p);
  if (m < 5.5) return step((x + y) / 2.0, p);
  if (m < 6.5) return clamp((p * 1.3 - x) / 0.3, 0.0, 1.0);
  if (m < 7.5) return step(length(d), p * R);
  if (m < 8.5) return step((1.0 - p) * R, length(d));
  if (m < 9.5) return step(abs(x - 0.5) + abs(y - 0.5), p);
  if (m < 10.5) return step(max(abs(x - 0.5), abs(y - 0.5)), p / 2.0);
  if (m < 11.5) return step(mod(atan(d.x, -d.y) + 6.2831853, 6.2831853) / 6.2831853, p);
  if (m < 12.5) return step(fract(y * 10.0), p);
  if (m < 13.5) return step(fract(x * 10.0), p);
  if (m < 14.5) return step(mod(floor(x * 12.0) * 7.0 + floor(y * 12.0) * 13.0, 23.0) / 23.0, p);
  return 1.0;
}
vec2 uvFx(float t, float a, vec2 q){
  if (is(t, 9.0) > 0.5) q.x = 1.0 - q.x;
  if (is(t, 10.0) > 0.5) q.y = 1.0 - q.y;
  if (is(t, 11.0) > 0.5 && q.x > 0.5) q.x = 1.0 - q.x;
  if (is(t, 8.0) > 0.5) { float n = 1080.0 / (4.0 + 36.0 * a); vec2 N = vec2(n * aspect, n); q = (floor(q * N) + 0.5) / N; }
  if (is(t, 18.0) > 0.5) { float m = 0.03 * (0.25 + 0.75 * a) / 1.07;
    q = (q - 0.5) / 1.07 + 0.5 + vec2(m * sin(time * 37.0) * cos(time * 13.0), m * aspect * cos(time * 29.0) * sin(time * 17.0)); }
  return q;
}
vec4 blur9(vec2 q, vec2 o){
  vec4 s = vec4(0.0);
  for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++) s += S(q + o * vec2(float(i), float(j)));
  for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++) s += S(q + o * 2.2 * vec2(float(i), float(j)));
  return s / 18.0;
}
vec4 sampleFx(float t, float a, vec2 q, vec4 c){
  vec2 o1 = vec2(1.5 / 1080.0 / aspect, 1.5 / 1080.0);
  if (is(t, 1.0) > 0.5) return blur9(q, o1 * (0.3 + 12.0 * a));
  if (is(t, 2.0) > 0.5) return c + (c - blur9(q, o1)) * (0.5 + 2.0 * a);
  if (is(t, 13.0) > 0.5) { vec4 g = blur9(q, o1 * 12.0); return vec4(1.0 - (1.0 - c.rgb) * (1.0 - g.rgb * (0.25 + 0.55 * a)), c.a); }
  if (is(t, 12.0) > 0.5 || is(t, 17.0) > 0.5) { float k = is(t, 12.0) > 0.5 ? 2.0 + 18.0 * a : 2.0 + 5.0 * a; vec2 d = vec2(k / 1080.0 / aspect, 0.0);
    return vec4(S(q - d).r, c.g, S(q + d).b, c.a); }
  if (is(t, 14.0) > 0.5) {
    float l = dot(S(q + vec2(o1.x, 0.0)).rgb - S(q - vec2(o1.x, 0.0)).rgb, vec3(.333)), m = dot(S(q + vec2(0.0, o1.y)).rgb - S(q - vec2(0.0, o1.y)).rgb, vec3(.333));
    return vec4(c.rgb * clamp(length(vec2(l, m)) * (6.0 + 10.0 * a), 0.0, 1.0), c.a); }
  if (is(t, 15.0) > 0.5) return vec4(vec3(0.5) + (S(q + o1).rgb - S(q - o1).rgb) * 2.0, c.a);
  return c;
}
vec3 hue(vec3 c, float deg){
  float a = radians(deg); vec3 k = vec3(0.57735);
  return c * cos(a) + cross(k, c) * sin(a) + k * dot(k, c) * (1.0 - cos(a));
}
vec3 colourFx(float t, float a, vec2 q, vec3 c){
  if (is(t, 5.0) > 0.5) c = mix(c, vec3(dot(c, vec3(.393, .769, .189)), dot(c, vec3(.349, .686, .168)), dot(c, vec3(.272, .534, .131))), a);
  if (is(t, 6.0) > 0.5) c = 1.0 - c;
  if (is(t, 7.0) > 0.5) { float L = max(2.0, floor(16.0 - 13.0 * a + 0.5)); c = (floor(c * L) + 0.5) / L; }
  if (is(t, 4.0) > 0.5 || is(t, 17.0) > 0.5) c += (hash(q * vec2(731.0, 977.0) + time) - 0.5) * (is(t, 4.0) > 0.5 ? 0.04 + 0.22 * a : 0.03 + 0.1 * a);
  if (is(t, 17.0) > 0.5) c = mix(vec3(dot(c, vec3(.299, .587, .114))), c, 1.1 + 0.4 * a) * 1.04;
  if (is(t, 3.0) > 0.5) c *= 1.0 - smoothstep(0.35, 1.0, length((q - 0.5) * vec2(aspect, 1.0)) / length(vec2(aspect, 1.0) * 0.5)) * (0.35 + 0.6 * a);
  if (is(t, 16.0) > 0.5) c = hue(c, time * (60.0 + 300.0 * a));
  if (is(t, 19.0) > 0.5) { float b = 0.06 + 0.08 * a; if (q.y < b || q.y > 1.0 - b) c = vec3(0.0); }
  if (is(t, 20.0) > 0.5) c = mix(duoA, duoB, dot(c, vec3(.299, .587, .114)));
  return c;
}
vec3 look(vec3 c){
  float n = 32.0; c = clamp(c, 0.0, 1.0);
  float b = c.b * (n - 1.0); float b0 = floor(b); float b1 = min(n - 1.0, b0 + 1.0); float f = b - b0;
  vec2 o = vec2((c.r * (n - 1.0) + 0.5) / (n * n), (c.g * (n - 1.0) + 0.5) / n);
  vec3 x = texture2D(lut, o + vec2(b0 / n, 0.0)).rgb; vec3 y = texture2D(lut, o + vec2(b1 / n, 0.0)).rgb;
  return mix(x, y, f);
}
void main(){
  vec4 c;
  vec2 q = lp;
  if (isSolid > 0.5) c = solid;
  else if (fxT.x < 0.5) c = texture2D(tex, uv);
  else {
    q = uvFx(fxT.w, fxA.w, uvFx(fxT.z, fxA.z, uvFx(fxT.y, fxA.y, uvFx(fxT.x, fxA.x, q))));
    c = S(q);
    c = sampleFx(fxT.x, fxA.x, q, c); c = sampleFx(fxT.y, fxA.y, q, c); c = sampleFx(fxT.z, fxA.z, q, c); c = sampleFx(fxT.w, fxA.w, q, c);
  }
  if (hasLut > 0.5) c.rgb = look(c.rgb);
  if (fxT.x > 0.5 && isSolid < 0.5) {
    c.rgb = colourFx(fxT.w, fxA.w, q, colourFx(fxT.z, fxA.z, q, colourFx(fxT.y, fxA.y, q, colourFx(fxT.x, fxA.x, q, c.rgb))));
    c.rgb = clamp(c.rgb, 0.0, 1.0);
  }
  float a = c.a * alpha * tmask(tmode, tprog, lp);
  gl_FragColor = vec4(c.rgb * a, a);
}`;

function initGL() {
  gl = canvas.getContext('webgl', { premultipliedAlpha: true, alpha: false, preserveDrawingBuffer: true });
  if (!gl) { note.textContent = 'This browser has no WebGL; the viewer is off.'; return; }
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s)); return s; };
  prog = gl.createProgram();
  gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS));
  gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(prog);
  gl.useProgram(prog);
  buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const p = gl.getAttribLocation(prog, 'p');
  gl.enableVertexAttribArray(p);
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
  for (const n of ['r', 'src', 'crop', 'tex', 'lut', 'hasLut', 'alpha', 'solid', 'isSolid', 'tmode', 'tprog', 'aspect', 'time', 'fxT', 'fxA', 'duoA', 'duoB'])
    loc[n] = gl.getUniformLocation(prog, n);
  gl.uniform1i(loc.tex, 0);
  gl.uniform1i(loc.lut, 1);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
}

function newTex() {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}

export function resize() {
  const p = P();
  if (!p) return;
  canvas.width = Math.max(2, Math.round(p.width * quality));
  canvas.height = Math.max(2, Math.round(p.height * quality));
  const box = canvas.parentElement.getBoundingClientRect();
  const k = Math.min((box.width - 36) / p.width, (box.height - 18) / p.height);
  canvas.style.width = `${Math.max(10, p.width * k)}px`;
  canvas.style.height = `${Math.max(10, p.height * k)}px`;
  texts.clear();
  needsDraw = true;
}

const fileURL = a => `/api/media/${S.pid}/${a.id}/file`;
const gradeKey = g => JSON.stringify(['look', 'lookIntensity', 'exposure', 'contrast', 'saturation', 'temperature', 'tint', 'shadows', 'midtones', 'highlights'].map(k => g?.[k] ?? null));
const neutral = g => !g || (!g.look && !['exposure', 'contrast', 'saturation', 'temperature', 'tint'].some(k => Math.abs(g[k] || 0) > 1e-9)
  && !['shadows', 'midtones', 'highlights'].some(k => g[k] && (Math.abs(g[k].x) > 1e-9 || Math.abs(g[k].y) > 1e-9)));

function lutFor(g) {
  if (neutral(g)) return null;
  const key = gradeKey(g);
  let l = luts.get(key);
  if (!l) {
    l = { tex: null, ok: false };
    luts.set(key, l);
    const img = new Image();
    img.onload = () => {
      l.tex = newTex();
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      l.ok = true; needsDraw = true;
    };
    img.src = `/api/lut?grade=${encodeURIComponent(JSON.stringify(g))}`;
  }
  return l.ok ? l.tex : null;
}

// ------------------------------------------------------------- What shows at a time

const order = () => new Map(P().videoTracks.map((t, i) => [t.id, i]));
const MASKS = { wipe: 1, wipeLeft: 2, wipeUp: 3, wipeDown: 4, wipeDiagonal: 5, softWipe: 6, circleOpen: 7, circleClose: 8, diamond: 9,
  boxOpen: 10, clockWipe: 11, blinds: 12, bars: 13, checker: 14 };
const SLIDES = { slideLeft: [1, 0], slideRight: [-1, 0], slideUp: [0, 1], slideDown: [0, -1] };
const ZOOMS = { zoomIn: .6, zoomOut: 1.5 };
const DIPS = new Set(['dipToBlack', 'dipToWhite', 'flash']);
const EFFECTS = ['blur', 'sharpen', 'vignette', 'grain', 'sepia', 'invert', 'posterize', 'pixelate', 'flipH', 'flipV', 'mirror', 'rgbSplit',
  'glow', 'edges', 'emboss', 'hueCycle', 'vhs', 'shake', 'letterbox', 'duotone'];
const rgb = h => { const s = String(h || '').replace('#', ''); return [0, 2, 4].map(i => (parseInt(s.slice(i, i + 2), 16) || 0) / 255); };
const ease = k => 1 - Math.pow(1 - Math.min(1, Math.max(0, k)), 3);
function transitionProgress(c, t) {
  const li = leadIn(c);
  return li > 0 ? Math.min(1, Math.max(0, (t - (c.start - li)) / li)) : 1;
}

export function leadIn(c) {
  const t = c.transitionIn;
  if (!t || DIPS.has(t.kind)) return 0;
  return t.duration || .5;
}

function layersAt(t) {
  const p = P(), o = order();
  const hidden = new Set(p.videoTracks.filter(x => x.hidden).map(x => x.id));
  return p.clips.filter(c => c.kind !== 'audio' && o.has(c.trackID) && !hidden.has(c.trackID)
    && t >= c.start - leadIn(c) - 1e-6 && t < c.start + c.duration - 1e-6)
    .sort((a, b) => o.get(a.trackID) - o.get(b.trackID) || a.start - b.start);
}

function dipOut(c) {
  // Dip to black also takes the clip before it out over the first half.
  const next = P().clips.find(n => n.trackID === c.trackID && n.transitionIn?.kind === 'dipToBlack' && Math.abs(n.start - (c.start + c.duration)) < 1e-3);
  return next ? (next.transitionIn.duration || .5) / 2 : 0;
}

function alphaOf(c, t) {
  let a = fadeGain(c, t);
  const tr = c.transitionIn, li = leadIn(c);
  // Fades: a dissolve and the zooms (a shape that can't be drawn, on a moving clip, fades too).
  if (li > 0 && (tr?.kind === 'dissolve' || tr?.kind in ZOOMS || (tr?.kind in MASKS && c.transform?.to))) a *= transitionProgress(c, t);
  if (tr?.kind === 'dipToBlack') a *= Math.min(1, Math.max(0, (t - c.start) / ((tr.duration || .5) / 2)));
  const d = dipOut(c);
  if (d > 0) a *= Math.min(1, Math.max(0, (c.start + c.duration - t) / d));
  return a;
}

function cropOf(c) {
  const cr = c.transform?.crop;
  if (!cr) return [0, 0, 1, 1];
  return [cr.l || 0, cr.t || 0, Math.max(.02, 1 - (cr.l || 0) - (cr.r || 0)), Math.max(.02, 1 - (cr.t || 0) - (cr.b || 0))];
}

function rectOf(c, a, W, H, t) {
  let fw = W, fh = H;
  const [, , cw, ch] = cropOf(c);
  if (a?.width) { const aw = a.width * cw, ah = a.height * ch, s = Math.min(W / aw, H / ah); fw = aw * s; fh = ah * s; }
  const [sc, fx, fy] = frameAt(c, t);  // a zoom/pan moves across the clip
  const w = fw * sc, h = fh * sc;
  const x = W / 2 + fx * W - w / 2, y = H / 2 + fy * H - h / 2;
  return [x / W, y / H, w / W, h / H];
}

// Styled text comes from the server (the same picture the export uses), cached by its settings and the frame size.
function textTex(c) {
  const key = JSON.stringify(c.text) + canvas.width + 'x' + canvas.height;
  let tx = texts.get(key);
  if (tx) return tx.ok ? tx : null;
  tx = { ok: false, tex: null, left: 0, top: 0, w: 0, h: 0 };
  if (texts.size > 120) { for (const v of texts.values()) if (v.tex) gl.deleteTexture(v.tex); texts.clear(); }
  texts.set(key, tx);
  fetch('/api/textfx', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: c.text, w: canvas.width, h: canvas.height, k: canvas.height / 1080 }) })
    .then(async r => {
      if (!r.ok) throw new Error(await r.text());
      tx.left = +r.headers.get('X-Left'); tx.top = +r.headers.get('X-Top');
      const bmp = await createImageBitmap(await r.blob(), { premultiplyAlpha: 'none' });
      tx.w = bmp.width; tx.h = bmp.height;
      tx.tex = newTex();
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bmp);
      tx.ok = true; needsDraw = true;
    }).catch(e => { console.warn('text', e); texts.delete(key); });
  return null;
}

/** A text animation at tau seconds into the clip: [scale, dx, dy] (dx, dy as fractions of the frame), as textfx's. */
function textAnim(name, tau, dur) {
  const ease = k => 1 - Math.pow(1 - Math.min(1, Math.max(0, k)), 3);
  if (name === 'pop') { const k = Math.min(1, Math.max(0, tau / .35)); return [k < .6 ? .4 + .75 * k / .6 : 1.15 - .15 * (k - .6) / .4, 0, 0]; }
  if (name === 'zoom') return [1 + .1 * Math.min(1, Math.max(0, tau / Math.max(.1, dur))), 0, 0];
  const e = 1 - ease(tau / .4);
  if (name === 'slide_up') return [1, 0, e * .08];
  if (name === 'slide_down') return [1, 0, -e * .08];
  if (name === 'slide_left') return [1, e * .12, 0];
  if (name === 'slide_right') return [1, -e * .12, 0];
  return [1, 0, 0];
}

function imageTex(a) {
  let im = images.get(a.id);
  if (!im) {
    // Big pictures play from a smaller browser copy (made on the server): wait for it, as videos do.
    if (a.needsProxy && a.status?.proxy !== 'ready') return null;
    im = { img: new Image(), tex: null, ok: false, used: performance.now() };
    images.set(a.id, im);
    im.img.decoding = 'async';
    im.img.src = fileURL(a);
    // decode() unpacks the file off the main thread, so the upload below doesn't stall playback.
    im.img.decode().then(() => {
      if (images.get(a.id) !== im) return;
      im.tex = newTex(); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, im.img); im.ok = true; needsDraw = true;
    }).catch(() => setTimeout(() => { if (images.get(a.id) === im) images.delete(a.id); }, 3000));  // try again later
  }
  im.used = performance.now();
  return im.ok ? im.tex : null;
}
/** Pictures off screen for a while give their memory back (a montage of hundreds would fill the GPU). */
function dropOldImages() {
  const now = performance.now();
  for (const [id, im] of images) if (now - im.used > 20000) {
    if (im.tex) gl.deleteTexture(im.tex);
    im.img.removeAttribute('src');
    images.delete(id);
  }
}

function mediaFor(c, kind) {
  let m = media.get(c.id);
  const a = asset(c.assetID);
  if (!a) return null;
  if (m && m.assetID !== a.id) { dropMedia(c.id); m = null; }
  if (!m) {
    if (a.needsProxy && a.status?.proxy !== 'ready') return null;
    const el = document.createElement(kind === 'video' ? 'video' : 'audio');
    el.preload = 'auto'; el.crossOrigin = 'anonymous'; el.playsInline = true;
    if (kind === 'video') el.muted = true;
    el.src = fileURL(a);
    el.addEventListener('seeked', () => { needsDraw = true; });
    el.addEventListener('loadeddata', () => { needsDraw = true; });
    m = { el, kind, assetID: a.id, lastUsed: performance.now(), tex: kind === 'video' ? newTex() : null };
    media.set(c.id, m);
    if (kind === 'audio' && actx) hookAudio(c.id, m);
  }
  m.lastUsed = performance.now();
  return m;
}

// Every sound goes through one master (left/right analysers on it feed the meters), then out.
let master = null, meterL = null, meterR = null;
function masterOut() {
  if (master) return master;
  master = actx.createGain();
  master.connect(actx.destination);
  const split = actx.createChannelSplitter(2);
  master.connect(split);
  meterL = actx.createAnalyser(); meterR = actx.createAnalyser();
  meterL.fftSize = meterR.fftSize = 2048;
  split.connect(meterL, 0); split.connect(meterR, 1);
  requestAnimationFrame(drawMeter);
  return master;
}
const meterCanvas = document.getElementById('meter');
const peaks = [-90, -90], holds = [{ db: -90, t: 0 }, { db: -90, t: 0 }];
const meterBuf = new Float32Array(2048);  // (not buf: that is the WebGL vertex buffer)
function drawMeter(now) {
  requestAnimationFrame(drawMeter);
  if (!meterCanvas) return;
  const g = meterCanvas.getContext('2d'), W = meterCanvas.width, H = meterCanvas.height;
  g.clearRect(0, 0, W, H);
  [meterL, meterR].forEach((an, i) => {
    let peak = 0;
    if (an && S.playing) { an.getFloatTimeDomainData(meterBuf); for (const v of meterBuf) peak = Math.max(peak, Math.abs(v)); }
    const db = peak > 0 ? 20 * Math.log10(peak) : -90;
    peaks[i] = Math.max(db, peaks[i] - 1.2);  // falls back about 70 dB a second
    if (db >= holds[i].db || now - holds[i].t > 1200) holds[i] = { db, t: now };
    const x = d => Math.max(0, Math.min(1, (d + 60) / 60)) * W;
    const y = i * (H / 2) + 1, h = H / 2 - 2;
    g.fillStyle = '#222'; g.fillRect(0, y, W, h);
    const grad = g.createLinearGradient(0, 0, W, 0);
    grad.addColorStop(0, '#3fae6a'); grad.addColorStop(.75, '#3fae6a'); grad.addColorStop(.9, '#e6c34a'); grad.addColorStop(1, '#e5533d');
    g.fillStyle = grad; g.fillRect(0, y, x(peaks[i]), h);
    g.fillStyle = holds[i].db > -1 ? '#ff5a3c' : '#ddd'; g.fillRect(Math.min(W - 2, x(holds[i].db)), y, 2, h);
  });
}

function hookAudio(id, m) {
  if (m.node || !actx) return;
  try {
    m.node = actx.createMediaElementSource(m.el);
    const g = actx.createGain();
    m.node.connect(g).connect(masterOut());
    m.gain = g;
    // Before the first play there is no AudioContext, so the level went on the element itself; from now on the gain
    // node carries it, so put the element back to full or the two multiply (a muted track would stay silent for good).
    m.el.volume = 1;
    m.fxKey = '[]';
    gains.set(id, g);
  } catch (e) { console.warn(e); }
}

// Audio effects in the preview, close to what the export's FFmpeg filters do (server/fx.py). The noise gate and
// noise reduction have no Web Audio equivalent, so the preview plays without them (the export has them).
let impulses = new Map();
function impulse(seconds) {
  const key = seconds.toFixed(2);
  if (impulses.has(key)) return impulses.get(key);
  const n = Math.round(actx.sampleRate * seconds), buf = actx.createBuffer(2, n, actx.sampleRate);
  for (let ch = 0; ch < 2; ch++) {
    const d = buf.getChannelData(ch);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 2.6);
  }
  impulses.set(key, buf);
  return buf;
}
function fxNode(e) {
  const a = Math.max(0, Math.min(1, e.amount ?? .5)), A = actx;
  const gainDB = db => { const g = A.createGain(); g.gain.value = Math.pow(10, db / 20); return g; };
  const biquad = (type, f, extra = {}) => { const b = A.createBiquadFilter(); b.type = type; b.frequency.value = f; if (extra.gain != null) b.gain.value = extra.gain; if (extra.Q != null) b.Q.value = extra.Q; return b; };
  const chain = nodes => { for (let i = 0; i < nodes.length - 1; i++) nodes[i].connect(nodes[i + 1]); return { input: nodes[0], output: nodes[nodes.length - 1] }; };
  const wetDry = (wetPath, wet) => {
    const input = A.createGain(), output = A.createGain(), w = A.createGain();
    w.gain.value = wet;
    input.connect(output);
    input.connect(wetPath.input); wetPath.output.connect(w).connect(output);
    return { input, output };
  };
  switch (e.type) {
    case 'compressor': {
      const c = A.createDynamicsCompressor(), ratio = 2 + 8 * a, thr = -12 - 18 * a;
      c.threshold.value = thr; c.ratio.value = Math.min(20, ratio); c.attack.value = .008; c.release.value = .16; c.knee.value = 6;
      return chain([c, gainDB(-thr * (1 - 1 / ratio) * .5)]);
    }
    case 'limiter': {
      const c = A.createDynamicsCompressor();
      c.threshold.value = -1 - 2 * a; c.ratio.value = 20; c.attack.value = .002; c.release.value = .06; c.knee.value = 0;
      return chain([gainDB(2 + 8 * a), c]);
    }
    case 'echo': {
      const d = A.createDelay(3), fb = A.createGain(), input = A.createGain();
      d.delayTime.value = (180 + 520 * a) / 1000; fb.gain.value = .25 + .3 * a;
      input.connect(d); d.connect(fb).connect(d);
      return wetDry({ input, output: d }, .9);
    }
    case 'reverb': {
      const cv = A.createConvolver();
      cv.buffer = impulse(.6 + 1.6 * a);
      return wetDry({ input: cv, output: cv }, .25 + .35 * a);
    }
    case 'lowCut': return chain([biquad('highpass', 60 + 340 * a, { Q: .707 })]);
    case 'highCut': return chain([biquad('lowpass', 14000 - 11500 * a, { Q: .707 })]);
    case 'bassBoost': return chain([biquad('lowshelf', 150, { gain: 3 + 12 * a })]);
    case 'telephone': {
      const lo = 250 + 350 * a, hi = 4200 - 1400 * a;
      return chain([biquad('highpass', lo, { Q: .707 }), biquad('highpass', lo, { Q: .707 }), biquad('lowpass', hi, { Q: .707 }), biquad('lowpass', hi, { Q: .707 }), gainDB(4)]);
    }
    default: return null;  // gate, denoise: heard in the export
  }
}
/** Rebuilds a sound's effect chain when its effects change: source -> effects -> its level -> the master. */
function audioFx(m, effects) {
  const key = JSON.stringify(effects || []);
  if (!m.node || !m.gain || m.fxKey === key) return;
  m.fxKey = key;
  try {
    m.node.disconnect();
    for (const n of m.fxNodes || []) { try { n.output.disconnect(); } catch {} }
    m.fxNodes = (effects || []).map(fxNode).filter(Boolean);
    let at = m.node;
    for (const n of m.fxNodes) { at.connect(n.input); at = n.output; }
    at.connect(m.gain);
  } catch (err) { console.warn('audio effects', err); m.node.connect(m.gain); }
}

function dropMedia(id) {
  const m = media.get(id);
  if (!m) return;
  m.el.pause(); m.el.removeAttribute('src'); m.el.load();
  if (m.tex) gl.deleteTexture(m.tex);
  gains.delete(id);
  media.delete(id);
}

function sync(m, want, speed, playing) {
  const el = m.el;
  if (el.readyState < 1) return;
  const d = el.currentTime - want;
  if (playing) {
    if (Math.abs(el.playbackRate - speed) > 1e-3) el.playbackRate = Math.min(16, Math.max(.0625, speed));
    if (Math.abs(d) > .25 && !el.seeking) el.currentTime = Math.max(0, want);
    if (el.paused) el.play().catch(() => {});
  } else {
    if (!el.paused) el.pause();
    if (Math.abs(d) > .5 / fps() && !el.seeking) el.currentTime = Math.max(0, want);
  }
}

// ------------------------------------------------------------- Drawing and playing

function draw(t) {
  if (!gl || !P()) return;
  const W = canvas.width, H = canvas.height;
  gl.viewport(0, 0, W, H);
  gl.clearColor(0, 0, 0, 1);
  gl.clear(gl.COLOR_BUFFER_BIT);
  const used = new Set();
  let waiting = '';
  for (const c of layersAt(t)) {
    const a = asset(c.assetID);
    let tex = null, isSolid = false, textInfo = null;
    if (c.kind === 'video') {
      const m = mediaFor(c, 'video');
      if (!m) { waiting = `Making a browser copy of ${a?.name || 'a clip'}…`; continue; }
      used.add(c.id);
      const want = c.freeze ? c.sourceStart : c.reversed ? (a.duration - sourceTime(c, t)) : sourceTime(c, t);
      sync(m, want, c.freeze || c.reversed ? 1 : speedAt(c, t), S.playing && !c.freeze && !c.reversed);
      if (m.el.readyState >= 2) {
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, m.tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, m.el);
        tex = m.tex;
      }
    } else if (c.kind === 'image') {
      if (!a) continue;
      tex = imageTex(a);
    } else if (c.kind === 'text') {
      textInfo = textTex(c);
      tex = textInfo?.tex || null;
    } else if (c.kind === 'solid') {
      isSolid = true;
    }
    if (!tex && !isSolid) continue;
    const alpha = alphaOf(c, t);
    if (alpha <= 0.001) continue;
    gl.activeTexture(gl.TEXTURE0); if (tex) gl.bindTexture(gl.TEXTURE_2D, tex);
    const lt = (c.kind === 'video' || c.kind === 'image' || c.kind === 'solid') ? lutFor(c.grade) : null;
    gl.activeTexture(gl.TEXTURE1); if (lt) gl.bindTexture(gl.TEXTURE_2D, lt);
    gl.uniform1f(loc.hasLut, lt ? 1 : 0);
    gl.uniform1f(loc.alpha, alpha);
    const tr = c.transitionIn, li = leadIn(c), tp = transitionProgress(c, t);
    gl.uniform1f(loc.tmode, li > 0 && MASKS[tr?.kind] && !c.transform?.to ? MASKS[tr.kind] : 0);
    gl.uniform1f(loc.tprog, tp);
    gl.uniform1f(loc.time, t);
    // Effects on video and pictures (up to four at once here; the export takes any number).
    const fx = (c.kind === 'video' || c.kind === 'image') ? (c.effects || []).filter(e => EFFECTS.includes(e.type)).slice(0, 4) : [];
    gl.uniform4f(loc.fxT, ...[0, 1, 2, 3].map(i => fx[i] ? EFFECTS.indexOf(fx[i].type) + 1 : 0));
    gl.uniform4f(loc.fxA, ...[0, 1, 2, 3].map(i => fx[i] ? Math.max(0, Math.min(1, fx[i].amount ?? .5)) : 0));
    const duo = fx.find(e => e.type === 'duotone')?.colors || ['#1B1464', '#FF6B9D'];
    gl.uniform3f(loc.duoA, ...rgb(duo[0])); gl.uniform3f(loc.duoB, ...rgb(duo[duo.length - 1]));
    gl.uniform1f(loc.isSolid, isSolid ? 1 : 0);
    const col = c.color || { r: 0, g: 0, b: 0, a: 1 };
    gl.uniform4f(loc.solid, col.r, col.g, col.b, col.a ?? 1);
    const flat = c.kind === 'text' || c.kind === 'solid';
    let r = flat ? [0, 0, 1, 1] : rectOf(c, a, P().width, P().height, t);
    if (textInfo) {
      // Where the server put the text, then its animation (growing and sliding about its centre).
      const W = canvas.width, H = canvas.height, [s, dx, dy] = textAnim(c.text?.animation, t - c.start, c.duration);
      const cx = (textInfo.left + textInfo.w / 2) / W + dx, cy = (textInfo.top + textInfo.h / 2) / H + dy;
      const w = textInfo.w / W * s, h = textInfo.h / H * s;
      r = [cx - w / 2, cy - h / 2, w, h];
    }
    // Transitions that move the incoming clip: slides from a side, zooms about its centre.
    if (li > 0 && SLIDES[tr?.kind]) { const [dx, dy] = SLIDES[tr.kind], k = 1 - ease(tp); r = [r[0] + dx * k, r[1] + dy * k, r[2], r[3]]; }
    if (li > 0 && ZOOMS[tr?.kind] && !c.transform?.to) {
      const z = ZOOMS[tr.kind] + (1 - ZOOMS[tr.kind]) * ease(tp), cx = r[0] + r[2] / 2, cy = r[1] + r[3] / 2;
      r = [cx - r[2] * z / 2, cy - r[3] * z / 2, r[2] * z, r[3] * z];
    }
    gl.uniform1f(loc.aspect, Math.max(.01, (r[2] * P().width) / Math.max(1e-6, r[3] * P().height)));
    gl.uniform4f(loc.r, ...r);
    gl.uniform4f(loc.src, ...(flat ? [0, 0, 1, 1] : cropOf(c)));
    gl.uniform4f(loc.crop, ...(flat ? [0, 0, 1, 1] : cropOf(c)));
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  // Through white (a dip or a flash): a white layer that peaks at the cut (it starts before the next clip does).
  for (const c of P().clips) {
    const tr = c.transitionIn;
    if (!tr || (tr.kind !== 'dipToWhite' && tr.kind !== 'flash') || c.kind === 'audio') continue;
    const dd = tr.kind === 'dipToWhite' ? (tr.duration || .5) : Math.min(.45, tr.duration || .5);
    const up = tr.kind === 'dipToWhite' ? dd / 2 : dd * .2, k = t - (c.start - up);
    const wa = k < 0 || k > dd ? 0 : k < up ? k / up : 1 - (k - up) / (dd - up);
    if (wa <= .001) continue;
    gl.uniform1f(loc.isSolid, 1); gl.uniform4f(loc.solid, 1, 1, 1, 1); gl.uniform1f(loc.alpha, wa); gl.uniform1f(loc.tmode, 0);
    gl.uniform4f(loc.fxT, 0, 0, 0, 0); gl.uniform1f(loc.hasLut, 0); gl.uniform4f(loc.r, 0, 0, 1, 1);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  note.textContent = waiting;
  // Sound: every audio clip under the playhead, at its level and fades.
  const solo = P().audioTracks.some(x => x.solo);
  for (const c of P().clips) {
    if (c.kind !== 'audio') continue;
    const tr = track(c.trackID);
    const on = t >= c.start && t < c.start + c.duration;
    const soon = c.start > t && c.start - t < 1.5;
    if (!on && !(soon && S.playing)) continue;
    const m = mediaFor(c, 'audio');
    if (!m) continue;
    used.add(c.id);
    if (!on) { if (m.el.readyState >= 1 && Math.abs(m.el.currentTime - c.sourceStart) > .3) m.el.currentTime = c.sourceStart; continue; }
    const heard = tr && !tr.muted && (!solo || tr.solo);
    const db = (c.gainDB || 0) + (tr?.gainDB || 0);
    const g = heard ? Math.pow(10, (db + volumeDB(c, t - c.start)) / 20) * fadeGain(c, t) : 0;
    const node = gains.get(c.id);
    if (node) node.gain.value = g; else m.el.volume = Math.min(1, g);
    audioFx(m, c.audioEffects);
    const a = asset(c.assetID);
    const want = c.reversed && a ? a.duration - sourceTime(c, t) : sourceTime(c, t);
    sync(m, want, speedAt(c, t), S.playing && !c.reversed);
  }
  for (const [id, m] of media) if (!used.has(id)) {
    if (!m.el.paused) m.el.pause();
    if (performance.now() - m.lastUsed > 15000) dropMedia(id);
  }
  // Pictures coming up in the next few seconds start loading now, so they don't pop in late.
  for (const c of P().clips) if (c.kind === 'image' && c.start > t && c.start - t < 3) { const a = asset(c.assetID); if (a) imageTex(a); }
  dropOldImages();
}

let clock = null;
export function play() {
  if (S.playing) return pause();
  if (!actx) {
    try { actx = new AudioContext(); for (const [id, m] of media) if (m.kind === 'audio') hookAudio(id, m); } catch {}
  }
  actx?.resume?.();
  const range = playRange();
  if (S.playhead >= range[1] - 1e-3) S.playhead = range[0];
  S.playing = true;
  clock = { t0: S.playhead, p0: performance.now() };
  emit('playing', true);
}
export function pause() {
  S.playing = false;
  S.playhead = Math.round(S.playhead * fps()) / fps();
  for (const m of media.values()) m.el.pause();
  emit('playing', false);
  needsDraw = true;
}
function playRange() {
  const p = P();
  const end = duration();
  if (p.inPoint != null || p.outPoint != null) {
    const a = p.inPoint ?? 0, b = p.outPoint ?? end;
    if (Math.abs(b - a) >= 1 / fps()) return [Math.min(a, b), Math.max(a, b)];
  }
  return [0, end];
}

export function seek(t) {
  S.playhead = Math.max(0, t);
  if (S.playing) clock = { t0: S.playhead, p0: performance.now() };
  needsDraw = true;
  emit('playhead');
}

function tick() {
  if (P()) {
    if (S.playing) {
      let t = clock.t0 + (performance.now() - clock.p0) / 1000;
      const [a, b] = playRange();
      if (t >= b) {
        if (S.loop) { t = a; clock = { t0: a, p0: performance.now() }; }
        else { t = b; S.playhead = t; pause(); }
      }
      S.playhead = t;
      emit('playhead');
      draw(t);
    } else if (needsDraw) {
      needsDraw = false;
      draw(S.playhead);
    }
  }
  requestAnimationFrame(tick);
}

export function redraw() { needsDraw = true; }
export function setQuality(q) { quality = q; resize(); }

/** The current frame as a JPEG (for agents and thumbnails). */
export function snapshot() { draw(S.playhead); return canvas.toDataURL('image/jpeg', .85); }

export function init() {
  initGL();
  new ResizeObserver(resize).observe(canvas.parentElement);
  on('change', () => { needsDraw = true; });
  on('project', () => {
    for (const id of [...media.keys()]) dropMedia(id);
    images.clear(); texts.clear();
    resize();
  });
  requestAnimationFrame(tick);
}
