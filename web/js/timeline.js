// The timeline: tracks (each its own height), clips with filmstrips and waveforms, transitions you can pick, the playhead,
// editing by mouse, effects and transitions dropped from the right panel, and right-click menus.
import { S, P, on, emit, mutate, changed, asset, clip, track, trackKind, clipName, linked, clearRange, trimHead, trimTail,
  snapFrame, minClip, duration, splitAt, placeAsset, addTrack, isLocked, tc, fps, volumeDB, sourceTime, sourceRange, targetTrack } from './state.js';
import { seek, leadIn } from './viewer.js';
import { el } from './api.js';
import { voiceoverDialog, musicDialog } from './studio.js';
import { transitionLabel } from './catalog.js';
import * as E from './edit.js';
import * as M from './menus.js';

const cv = document.getElementById('tl');
const heads = document.getElementById('trackHeads');
const vbar = document.getElementById('tlVScroll');
const g = cv.getContext('2d');
const RULER = 26, ADD = 22, VH = 62, AH = 52, EDGE = 7, MINH = 30, MAXH = 300;
const COLORS = { video: '#3a5a80', image: '#3a5a80', audio: '#2f6a47', text: '#664675', solid: '#7a6428' };
const DIPS = new Set(['dipToBlack', 'dipToWhite', 'flash']);
const strips = new Map(), waves = new Map();
let W = 0, H = 0, dpr = 1;
let rows = [];      // { id, kind, y, h, label }
let drag = null, snapLine = null, dropGhost = null, fxTarget = null;

const X = t => (t - S.scroll) * S.zoom;
const T = x => x / S.zoom + S.scroll;
const heightOf = (t, kind) => Math.max(MINH, Math.min(MAXH, t.height || (kind === 'video' ? VH : AH)));

function layout() {
  const p = P();
  rows = [];
  let y = RULER + ADD - S.vscroll;
  const vt = [...p.videoTracks].map((t, i) => ({ t, i })).reverse();
  for (const { t, i } of vt) { const h = heightOf(t, 'video'); rows.push({ id: t.id, kind: 'video', y, h, label: t.name || (t.captions ? 'CC' : `V${i + 1}`) }); y += h; }
  for (const [i, t] of p.audioTracks.entries()) { const h = heightOf(t, 'audio'); rows.push({ id: t.id, kind: 'audio', y, h, label: t.name || `A${i + 1}` }); y += h; }
  return y + ADD + S.vscroll;
}

const rowOf = id => rows.find(r => r.id === id);
const rowAt = y => rows.find(r => y >= r.y && y < r.y + r.h);

export function resize() {
  const r = cv.parentElement.getBoundingClientRect();
  dpr = window.devicePixelRatio || 1;
  W = r.width; H = r.height;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  draw();
}

function stripFor(a) {
  if (!a || a.kind !== 'video') return null;
  let s = strips.get(a.id);
  if (s === undefined && a.status?.strip === 'ready') {
    s = new Image();
    s.onload = () => draw();
    s.src = `/api/media/${S.pid}/${a.id}/strip`;
    strips.set(a.id, s);
  }
  return s && s.complete && s.naturalWidth ? s : null;
}
function posterFor(a) {
  if (!a || a.kind === 'audio') return null;
  let s = strips.get('p' + a.id);
  if (s === undefined && (a.status?.poster === 'ready' || a.kind === 'image')) {
    s = new Image();
    s.onload = () => draw();
    s.src = `/api/media/${S.pid}/${a.id}/poster`;
    strips.set('p' + a.id, s);
  }
  return s && s.complete && s.naturalWidth ? s : null;
}
function waveFor(a) {
  if (!a || !a.hasAudio) return null;
  let w = waves.get(a.id);
  if (w === undefined && a.status?.wave === 'ready') {
    waves.set(a.id, null);
    fetch(`/api/media/${S.pid}/${a.id}/wave`).then(r => r.ok ? r.arrayBuffer() : null).then(b => { if (b) { waves.set(a.id, new Uint8Array(b)); draw(); } });
  }
  return w || null;
}
export function refreshAsset(aid) { strips.delete(aid); strips.delete('p' + aid); waves.delete(aid); draw(); }

function rr(x, y, w, h, r) {
  g.beginPath();
  g.roundRect ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h);
}

/** Where a clip's transition shows: [left, right] in pixels (a dip sits across the cut, the others before it). */
function transSpan(c) {
  const li = leadIn(c) || (c.transitionIn.duration || .5) / 2;
  const a0 = X(c.start - li), a1 = X(c.start + (DIPS.has(c.transitionIn.kind) ? li : 0));
  // Zoomed out, a short one still gets a handle wide enough to grab.
  if (a1 - a0 < 16) { const m = (a0 + a1) / 2; return [m - 8, m + 8]; }
  return [a0, a1];
}

function drawClip(c, r) {
  const x0 = X(c.start), x1 = X(c.start + c.duration);
  if (x1 < -10 && !c.transitionIn || x0 > W + 10) return;
  const y = r.y + 3, h = r.h - 6, w = Math.max(2, x1 - x0);
  const band = Math.min(16, h);
  const a = asset(c.assetID);
  const sel = S.selection.has(c.id);
  g.save();
  rr(x0 + .5, y, w - 1, h, 6);
  g.fillStyle = a && a.missing ? '#5a1f1f' : '#1e1e1e';
  if (c.kind === 'audio') g.fillStyle = '#151515';
  g.fill();
  g.clip();
  // Picture: filmstrip tiles (or the poster) along the clip.
  if ((c.kind === 'video' || c.kind === 'image') && h > band + 6) {
    const strip = stripFor(a), poster = posterFor(a);
    const th = h - band, tw = th * 16 / 9;
    if (strip || poster) {
      for (let x = Math.max(x0, x0 + Math.floor((-x0) / tw) * tw); x < Math.min(x1, W); x += tw) {
        if (strip && a.duration > 0) {
          const st = c.freeze ? c.sourceStart : sourceTime(c, T(x + tw / 2));
          const k = Math.max(0, Math.min(39, Math.floor(st / a.duration * 40)));
          g.drawImage(strip, k * 160, 0, 160, 90, x, y + band, tw, th);
        } else g.drawImage(poster, x, y + band, tw, th);
      }
      g.fillStyle = 'rgba(0,0,0,.25)'; g.fillRect(x0, y + band, w, th);
    }
  } else if (c.kind === 'text' || c.kind === 'solid') {
    g.fillStyle = c.kind === 'solid' ? `rgb(${c.color.r * 255},${c.color.g * 255},${c.color.b * 255})` : '#2a2130';
    g.fillRect(x0, y + band, w, h - band);
  }
  // Sound: the waveform at the clip's level.
  if (c.kind === 'audio' && h > band + 4) {
    const wv = waveFor(a);
    const mid = y + band + (h - band) / 2, amp = (h - band - 4) / 2;
    const gain = Math.pow(10, (c.gainDB || 0) / 20);
    g.fillStyle = '#4f9a6c';
    if (wv) {
      for (let x = Math.max(0, Math.floor(x0)); x < Math.min(W, x1); x++) {
        const s0 = sourceTime(c, T(x)), s1 = sourceTime(c, T(x + 1));
        let m = 0;
        for (let i = Math.floor(s0 * 100); i <= Math.ceil(s1 * 100) && i < wv.length; i++) if (i >= 0 && wv[i] > m) m = wv[i];
        const v = Math.min(1, m / 255 * gain * Math.pow(10, volumeDB(c, T(x) - c.start) / 20)) * amp;
        g.fillRect(x, mid - v, 1, Math.max(1, v * 2));
      }
    } else { g.fillStyle = '#23382b'; g.fillRect(x0, mid - 1, w, 2); }
  }
  // Label band.
  g.fillStyle = COLORS[c.kind] + 'dd';
  g.fillRect(x0, y, w, band);
  g.fillStyle = '#fff';
  g.font = '600 11px "Segoe UI", system-ui, sans-serif';
  let label = clipName(c);
  if ((c.speed || 1) !== 1) label += `  ${Math.round((c.speed || 1) * 100)}%`;
  if (c.ramp) label += `  ↗ ${Math.round(c.ramp.startSpeed * 100)}→${Math.round(c.ramp.endSpeed * 100)}%`;
  if (c.gainDB) label += `  ${c.gainDB > 0 ? '+' : ''}${(+c.gainDB).toFixed(1)} dB`;
  if (c.grade && (c.grade.look || c.grade.exposure)) label += `  ● ${c.grade.look || 'Graded'}`;
  if (c.effects?.length) label += `  fx${c.effects.length}`;
  if (c.audioEffects?.length) label += `  ♪fx${c.audioEffects.length}`;
  if (c.reversed) label += '  ⟲';
  if (c.freeze) label += '  ❄';
  if (c.transform?.to) label += '  ⤢';
  if (c.transform?.crop) label += '  ▣';
  if (band >= 12) g.fillText(label, Math.max(x0, 0) + 6, y + Math.min(12, band - 2));
  // Fades.
  g.strokeStyle = 'rgba(255,255,255,.75)'; g.lineWidth = 1;
  if (c.fadeIn > 0) { g.beginPath(); g.moveTo(x0, y + h); g.lineTo(X(c.start + c.fadeIn), y + band); g.stroke(); }
  if (c.fadeOut > 0) { g.beginPath(); g.moveTo(X(c.start + c.duration - c.fadeOut), y + band); g.lineTo(x1, y + h); g.stroke(); }
  // Volume curve: a yellow line (top of the clip is +6 dB, the bottom −40 dB) with its points.
  if (c.kind === 'audio' && c.volume?.length) {
    const top = y + band + 2, bot = y + h - 2, Y = db => top + (6 - Math.max(-40, Math.min(6, db))) / 46 * (bot - top);
    g.strokeStyle = '#f2c94c'; g.fillStyle = '#f2c94c'; g.lineWidth = 1.5;
    g.beginPath();
    for (let x = Math.max(0, Math.floor(x0)); x <= Math.min(W, x1); x += 2) {
      const yy = Y(volumeDB(c, T(x) - c.start));
      x === Math.max(0, Math.floor(x0)) ? g.moveTo(x, yy) : g.lineTo(x, yy);
    }
    g.stroke();
    for (const pt of c.volume) {
      const px = X(c.start + pt.t);
      if (px >= x0 - 3 && px <= x1 + 3) g.fillRect(px - 2.5, Y(pt.db) - 2.5, 5, 5);
    }
  }
  g.restore();
  // Transition into it: shading over the overlap, and a handle along the bottom to pick it by.
  if (c.transitionIn) {
    const [a0, a1] = transSpan(c);
    const picked = S.selectedTransition === c.id;
    g.fillStyle = 'rgba(255,255,255,.14)';
    g.beginPath(); g.moveTo(a0, y); g.lineTo(a1 + 6, y); g.lineTo(a0, y + h); g.closePath(); g.fill();
    const hh = Math.min(16, h / 2), hy = y + h - hh;
    rr(a0, hy, a1 - a0, hh, 4);
    g.fillStyle = picked ? 'rgba(255,74,28,.85)' : 'rgba(40,40,46,.92)';
    g.fill();
    g.strokeStyle = picked ? '#fff' : 'rgba(255,255,255,.55)'; g.lineWidth = 1; g.stroke();
    if (a1 - a0 > 26 && hh >= 12) {
      g.save(); g.beginPath(); g.rect(a0, hy, a1 - a0, hh); g.clip();
      g.fillStyle = '#fff'; g.font = '10px system-ui'; g.fillText(transitionLabel(c.transitionIn.kind), a0 + 4, hy + hh - 4);
      g.restore();
    }
  }
  rr(x0 + .5, y, w - 1, h, 6);
  g.strokeStyle = sel ? '#fff' : (a && a.missing ? '#a33' : '#2c2c2c');
  g.lineWidth = sel ? 2 : 1;
  g.stroke();
}

export function draw() {
  if (!P() || !W) return;
  let total = layout();
  // Keep the scroll inside the tracks (they may have been made smaller or taken away).
  const maxV = Math.max(0, total - H);
  if (S.vscroll > maxV) { S.vscroll = maxV; total = layout(); }
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  // Lanes.
  for (const [i, r] of rows.entries()) {
    g.fillStyle = i % 2 ? '#0d0d0d' : '#0b0b0b';
    if (track(r.id)?.locked) g.fillStyle = '#151010';
    g.fillRect(0, r.y, W, r.h);
    g.fillStyle = 'rgba(255,255,255,.05)'; g.fillRect(0, r.y + r.h - 1, W, 1);
  }
  // In/out range.
  const p = P();
  if (p.inPoint != null || p.outPoint != null) {
    const a = X(p.inPoint ?? 0), b = X(p.outPoint ?? duration());
    g.fillStyle = 'rgba(255,255,255,.04)'; g.fillRect(Math.min(a, b), RULER, Math.abs(b - a), H);
  }
  for (const c of p.clips) { const r = rowOf(c.trackID); if (r && r.y + r.h > RULER && r.y < H) drawClip(c, r); }
  if (dropGhost) {
    const r = rowOf(dropGhost.track);
    if (r) { g.fillStyle = 'rgba(255,255,255,.15)'; g.fillRect(X(dropGhost.t), r.y + 3, dropGhost.len * S.zoom, r.h - 6); }
  }
  // Where a dragged effect or transition would land.
  if (fxTarget) {
    const c = fxTarget.clip, r = rowOf(c.trackID);
    if (r) {
      g.strokeStyle = '#f2c14e'; g.lineWidth = 2;
      if (fxTarget.kind === 'transition') {
        const x = X(c.start);
        g.fillStyle = 'rgba(242,193,78,.25)'; g.fillRect(x - 14, r.y + 2, 28, r.h - 4);
        g.fillStyle = '#f2c14e'; g.fillRect(x - 1, r.y + 2, 2, r.h - 4);
      } else { rr(X(c.start) + 1, r.y + 2, Math.max(4, c.duration * S.zoom - 2), r.h - 4, 6); g.stroke(); }
    }
  }
  // Ruler.
  g.fillStyle = '#111'; g.fillRect(0, 0, W, RULER);
  g.font = '11px system-ui';
  const steps = [1 / fps(), 5 / fps(), .5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
  const step = steps.find(s => s * S.zoom >= 70) || 600;
  g.fillStyle = '#5c5c59'; g.strokeStyle = '#3a3a3a'; g.lineWidth = 1;
  for (let t = Math.floor(S.scroll / step) * step; X(t) < W; t += step) {
    const x = Math.round(X(t)) + .5;
    g.beginPath(); g.moveTo(x, RULER - 8); g.lineTo(x, RULER); g.stroke();
    g.fillText(step < 1 ? tc(t).slice(3) : tc(t).slice(3, 8), x + 3, 12);
    for (let k = 1; k < 5; k++) { const xx = Math.round(X(t + step * k / 5)) + .5; g.beginPath(); g.moveTo(xx, RULER - 4); g.lineTo(xx, RULER); g.stroke(); }
  }
  for (const m of p.markers || []) {
    const x = X(m.time);
    g.fillStyle = '#f2b33d'; g.beginPath(); g.moveTo(x - 5, 14); g.lineTo(x + 5, 14); g.lineTo(x, 22); g.fill();
    if (m.name) { g.fillStyle = '#c9c9c5'; g.fillText(m.name, x + 7, 22); }
  }
  if (snapLine != null) { g.fillStyle = '#f2c14e'; g.fillRect(X(snapLine), RULER, 1, H); }
  // Playhead.
  const px = Math.round(X(S.playhead)) + .5;
  g.fillStyle = '#ff4a1c';
  g.fillRect(px - .5, 0, 1.5, H);
  g.beginPath(); g.moveTo(px - 6, 0); g.lineTo(px + 6, 0); g.lineTo(px + 6, 8); g.lineTo(px, 14); g.lineTo(px - 6, 8); g.fill();
  drawHeads();
  syncScrollbar(total);
}

// ------------------------------------------------------------- Track headers and the scrollbar

let headsKey = '';
function drawHeads() {
  const p = P();
  const tv = targetTrack('video').id, ta = targetTrack('audio').id;
  // Built again only when something they show changes: rebuilding them on every frame while playing swallowed
  // clicks (M and S did nothing until playback stopped).
  const key = JSON.stringify([rows.map(r => [r.id, r.y, r.h, r.label]), [...p.videoTracks, ...p.audioTracks]
    .map(t => [t.hidden, t.locked, t.muted, t.solo, t.gainDB]), tv, ta, S.vscroll]);
  if (key === headsKey) return;
  headsKey = key;
  heads.replaceChildren();
  heads.append(el('div', { class: 'thead add', style: { top: `${RULER - S.vscroll}px`, height: `${ADD}px` }, onclick: () => addTrack('video') }, '+ Video'));
  for (const r of rows) {
    const t = track(r.id);
    const btn = (txt, key, cls = '', tip = key) => el('button', { class: `${cls} ${t[key] ? 'on' : ''}`, title: tip,
      onmousedown: e => e.stopPropagation(), onclick: () => mutate(() => { t[key] = !t[key]; }) }, txt);
    const targeted = r.id === (r.kind === 'video' ? tv : ta);
    const name = el('b', { class: targeted ? 'target' : '', title: `${targeted ? 'Targeted: paste, insert and overwrite go here' : 'Click to target this track'} (right-click for more)`,
      onclick: () => { S.target[r.kind] = r.id; draw(); } }, r.label);
    const h = el('div', { class: `thead ${r.kind} ${r.h < 44 ? 'small' : ''}`, 'data-track': r.id, style: { top: `${r.y}px`, height: `${r.h}px` },
      oncontextmenu: e => { e.preventDefault(); M.trackMenu(e, r.id); } }, name);
    if (r.kind === 'video') h.append(btn(t.hidden ? '◌' : '◉', 'hidden', '', 'Hide'), btn('🔒', 'locked', '', 'Lock'));
    else {
      const gain = el('input', { class: 'gain', type: 'text', value: (t.gainDB || 0).toFixed(1), title: 'Track level, dB',
        onchange: e => mutate(() => { t.gainDB = Math.max(-60, Math.min(12, parseFloat(e.target.value) || 0)); }) });
      h.append(btn('M', 'muted', 'mute', 'Mute'), btn('S', 'solo', 'solo', 'Solo'), btn('🔒', 'locked', '', 'Lock'), gain,
        el('button', { class: 'gen', title: 'Generate a voiceover on this track (ElevenLabs)', onclick: () => voiceoverDialog(t.id) }, '🎙'),
        el('button', { class: 'gen', title: 'Generate music on this track (ElevenLabs)', onclick: () => musicDialog(t.id) }, '♫'));
    }
    // Drag the bottom edge to make the track taller or shorter (double-click: back to normal).
    const grip = el('div', { class: 'rs', title: 'Drag to resize the track (double-click to reset)' });
    grip.addEventListener('mousedown', e => {
      e.preventDefault(); e.stopPropagation();
      const y0 = e.clientY, h0 = r.h;
      document.body.classList.add('resizing-row');
      const move = ev => { t.height = Math.round(Math.max(MINH, Math.min(MAXH, h0 + ev.clientY - y0))); draw(); };
      const up = () => { removeEventListener('mousemove', move); removeEventListener('mouseup', up); document.body.classList.remove('resizing-row'); changed(); };
      addEventListener('mousemove', move); addEventListener('mouseup', up);
    });
    grip.addEventListener('dblclick', () => { delete t.height; changed(); });
    h.append(grip);
    heads.append(h);
  }
  const last = rows[rows.length - 1];
  if (last) heads.append(el('div', { class: 'thead add', style: { top: `${last.y + last.h}px`, height: `${ADD}px` }, onclick: () => addTrack('audio') }, '+ Audio'));
}

function syncScrollbar(total) {
  if (!vbar) return;
  vbar.firstElementChild.style.height = `${Math.max(0, total - RULER)}px`;
  vbar.classList.toggle('none', total <= H + 1);
  if (Math.abs(vbar.scrollTop - S.vscroll) > .5) vbar.scrollTop = S.vscroll;
}
vbar?.addEventListener('scroll', () => {
  if (Math.abs(vbar.scrollTop - S.vscroll) < 1) return;
  S.vscroll = vbar.scrollTop;
  draw();
});

function scrollRows(dy) {
  const total = layout();
  S.vscroll = Math.max(0, Math.min(Math.max(0, total - H), S.vscroll + dy));
  draw();
}
heads.addEventListener('wheel', e => {
  e.preventDefault();
  const r = rowAt(e.clientY - heads.getBoundingClientRect().top);
  if (e.altKey && r) {
    // Alt+wheel over a header: that track's height.
    const t = track(r.id);
    t.height = Math.round(Math.max(MINH, Math.min(MAXH, r.h - Math.sign(e.deltaY) * 8)));
    draw(); changed();
    return;
  }
  scrollRows(e.deltaY);
}, { passive: false });

// ------------------------------------------------------------- Hit testing and snapping

function clipAt(x, y) {
  const r = rowAt(y);
  if (!r) return null;
  const t = T(x);
  const hits = P().clips.filter(c => c.trackID === r.id && t >= c.start && t <= c.start + c.duration);
  if (!hits.length) return null;
  const c = hits[hits.length - 1];
  const edge = Math.abs(x - X(c.start)) <= EDGE ? 'left' : Math.abs(x - X(c.start + c.duration)) <= EDGE ? 'right' : null;
  return { c, r, edge };
}

/** A transition's handle under the mouse (the band along the bottom of the track). */
function transitionAt(x, y) {
  const r = rowAt(y);
  if (!r || r.kind !== 'video' || y < r.y + r.h - 3 - Math.min(16, (r.h - 6) / 2)) return null;
  for (const c of P().clips) if (c.trackID === r.id && c.transitionIn) {
    const [a0, a1] = transSpan(c);
    if (x >= a0 - 2 && x <= a1 + 2) return c;
  }
  return null;
}

function snapTargets(except) {
  const out = [0, S.playhead, ...(P().markers || []).map(m => m.time)];
  for (const c of P().clips) if (!except.has(c.id)) out.push(c.start, c.start + c.duration);
  if (P().inPoint != null) out.push(P().inPoint);
  if (P().outPoint != null) out.push(P().outPoint);
  return out;
}

function snap(t, targets) {
  if (!S.snap) return { t: snapFrame(t), line: null };
  let best = null;
  for (const s of targets) if (Math.abs(s - t) * S.zoom < 8 && (best == null || Math.abs(s - t) < Math.abs(best - t))) best = s;
  return best == null ? { t: snapFrame(t), line: null } : { t: best, line: best };
}

// ------------------------------------------------------------- Mouse

function local(e) { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }

function pickTransition(c) {
  S.selectedTransition = c.id;
  S.selection = new Set();
  S.selectedAsset = null;
  S.tab = 'transitions';
  emit('select');
}

cv.addEventListener('mousedown', e => {
  if (!P() || e.button !== 0) return;
  const [x, y] = local(e);
  if (y < RULER) {
    drag = { kind: 'scrub' };
    seek(Math.max(0, snapFrame(T(x))));
    return;
  }
  const hit = clipAt(x, y);
  // A transition's handle (the band along the bottom at a cut) wins over trimming there; trim from higher up.
  const tr = transitionAt(x, y);
  if (tr && S.tool !== 'blade') { pickTransition(tr); draw(); return; }
  if (!hit) {
    if (!e.shiftKey) { S.selection.clear(); S.selectedTransition = null; emit('select'); }
    drag = { kind: 'scrub-lane' };
    seek(Math.max(0, snapFrame(T(x))));
    draw();
    return;
  }
  const { c } = hit;
  if (S.tool === 'blade') {
    if (!isLocked(c.trackID)) splitAt(linked(new Set([c.id])), snapFrame(T(x)));
    return;
  }
  if (e.shiftKey || e.ctrlKey || e.metaKey) {
    if (S.selection.has(c.id)) S.selection.delete(c.id); else S.selection.add(c.id);
  } else if (!S.selection.has(c.id)) {
    S.selection = new Set([c.id]);
  }
  S.selectedTransition = null;
  S.target[trackKind(c.trackID)] = c.trackID;  // clicking a clip targets its track
  emit('select');
  if (isLocked(c.trackID)) { draw(); return; }
  const moving = e.altKey ? new Set(S.selection) : linked(S.selection);
  drag = {
    kind: hit.edge ? `trim-${hit.edge}` : 'move', c, x0: x, y0: y, before: JSON.stringify(P()), moved: false,
    ids: hit.edge ? (e.altKey ? new Set([c.id]) : linked(new Set([c.id]))) : moving,
    orig: new Map(P().clips.map(k => [k.id, { start: k.start, duration: k.duration, sourceStart: k.sourceStart, trackID: k.trackID }])),
  };
  draw();
});

cv.addEventListener('contextmenu', e => {
  e.preventDefault();
  if (!P()) return;
  drag = null;
  const [x, y] = local(e);
  if (y < RULER) return M.rulerMenu(e, Math.max(0, T(x)));
  const hit = clipAt(x, y);
  const tr = transitionAt(x, y);
  if (tr) return M.transitionMenu(e, tr);
  if (hit) return M.clipMenu(e, hit.c);
  const r = rowAt(y);
  if (r) return M.laneMenu(e, r.id, Math.max(0, snapFrame(T(x))));
});

window.addEventListener('mousemove', e => {
  if (!P()) return;
  const [x, y] = local(e);
  if (!drag) {
    if (e.target !== cv) return;
    const hit = x >= 0 && y >= RULER && x <= W && y <= H ? clipAt(x, y) : null;
    const tr = y >= RULER ? transitionAt(x, y) : null;
    cv.style.cursor = tr ? 'pointer' : S.tool === 'blade' && hit ? 'crosshair' : hit?.edge ? 'ew-resize' : hit ? 'grab' : 'default';
    cv.title = tr ? `${transitionLabel(tr.transitionIn.kind)} (${(tr.transitionIn.duration || .5).toFixed(2)} s): click to adjust, right-click for more` : '';
    return;
  }
  if (drag.kind === 'scrub' || drag.kind === 'scrub-lane') { seek(Math.max(0, snapFrame(T(x)))); return; }
  const p = P();
  const dt = (x - drag.x0) / S.zoom;
  if (Math.abs(x - drag.x0) > 2 || Math.abs(y - drag.y0) > 2) drag.moved = true;
  if (!drag.moved) return;
  const o = drag.orig;
  if (drag.kind === 'move') {
    // Time: the grabbed clip snaps by its start or its end.
    const gc = o.get(drag.c.id);
    const tg = snapTargets(drag.ids);
    let s = snap(gc.start + dt, tg), en = snap(gc.start + gc.duration + dt, tg);
    let shift = (s.line != null || en.line == null) ? s.t - gc.start : en.t - (gc.start + gc.duration);
    snapLine = s.line ?? en.line;
    const minStart = Math.min(...[...drag.ids].map(id => o.get(id).start));
    if (minStart + shift < 0) shift = -minStart;
    // Track: the grabbed clip's row moves to the one under the mouse, if it's the same kind.
    const r = rowAt(y);
    const from = rows.findIndex(rw => rw.id === gc.trackID);
    let dRow = 0;
    if (r && r.kind === trackKind(gc.trackID) && !isLocked(r.id)) dRow = rows.indexOf(r) - from;
    for (const id of drag.ids) {
      const k = clip(id), ok = o.get(id);
      if (!k) continue;
      k.start = Math.max(0, ok.start + shift);
      if (id === drag.c.id || (S.selection.has(id) && trackKind(ok.trackID) === trackKind(gc.trackID))) {
        const i = rows.findIndex(rw => rw.id === ok.trackID) + dRow;
        const target = rows[i];
        k.trackID = target && target.kind === trackKind(ok.trackID) ? target.id : ok.trackID;
      }
    }
  } else {
    const c = drag.c, oc = o.get(c.id);
    const left = drag.kind === 'trim-left';
    const a = asset(c.assetID);
    const others = p.clips.filter(k => k.trackID === c.trackID && !drag.ids.has(k.id));
    const sp = c.speed || 1;
    const sourced = (c.kind === 'video' || c.kind === 'audio') && !c.freeze;
    const tg = snapTargets(drag.ids);
    if (left) {
      const prevEnd = Math.max(0, ...others.filter(k => k.start + k.duration <= oc.start + 1e-6).map(k => k.start + k.duration));
      let lo = prevEnd - oc.start;
      if (sourced) lo = Math.max(lo, -oc.sourceStart / sp);
      const hi = oc.duration - minClip();
      const s = snap(oc.start + dt, tg); snapLine = s.line;
      const d = Math.min(hi, Math.max(lo, s.t - oc.start));
      for (const id of drag.ids) {
        const k = clip(id), ok = o.get(id);
        Object.assign(k, { start: ok.start, duration: ok.duration, sourceStart: ok.sourceStart });
        trimHead(k, ok.start + d);
      }
    } else {
      const nextStart = Math.min(Infinity, ...others.filter(k => k.start >= oc.start + oc.duration - 1e-6).map(k => k.start));
      let hi = nextStart - (oc.start + oc.duration);
      if (sourced && a) hi = Math.min(hi, (a.duration - oc.sourceStart) / sp - oc.duration);
      if (c.kind === 'image' || c.kind === 'text' || c.kind === 'solid' || c.freeze) hi = Math.min(hi, 3600);
      const lo = -(oc.duration - minClip());
      const s = snap(oc.start + oc.duration + dt, tg); snapLine = s.line;
      const d = Math.min(hi, Math.max(lo, s.t - (oc.start + oc.duration)));
      for (const id of drag.ids) {
        const k = clip(id), ok = o.get(id);
        Object.assign(k, { start: ok.start, duration: ok.duration, sourceStart: ok.sourceStart });
        trimTail(k, ok.start + ok.duration + d);
      }
    }
  }
  draw();
  emit('preview');
});

window.addEventListener('mouseup', () => {
  if (!drag) return;
  const d = drag;
  drag = null;
  snapLine = null;
  if ((d.kind === 'move' || d.kind.startsWith('trim')) && d.moved) {
    // Commit as one undo step: put things back, then apply the final positions through mutate (with overwrite on moves).
    const final = new Map(P().clips.filter(k => d.ids.has(k.id)).map(k => [k.id, { start: k.start, duration: k.duration, sourceStart: k.sourceStart, trackID: k.trackID }]));
    S.project = JSON.parse(d.before);
    mutate(p => {
      for (const k of p.clips) if (final.has(k.id)) Object.assign(k, final.get(k.id));
      if (d.kind === 'move') for (const id of d.ids) {
        const k = p.clips.find(c => c.id === id);
        if (k) clearRange(p, k.trackID, k.start, k.start + k.duration, d.ids);
      }
    }, d.kind === 'move' ? 'Move' : 'Trim');
  }
  draw();
});

cv.addEventListener('dblclick', e => {
  const [x, y] = local(e);
  const hit = clipAt(x, y);
  if (hit) { S.tab = 'media'; emit('focusInspector', hit.c); }
});

cv.addEventListener('wheel', e => {
  e.preventDefault();
  const [x] = local(e);
  if (e.ctrlKey || e.metaKey || e.altKey) {
    const t = T(x);
    S.zoom = Math.min(2000, Math.max(2, S.zoom * Math.exp(-e.deltaY * .002)));
    S.scroll = Math.max(0, t - x / S.zoom);
  } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
    S.scroll = Math.max(0, S.scroll + (e.deltaX || e.deltaY) / S.zoom);
  } else {
    const total = layout();
    if (total > H) S.vscroll = Math.max(0, Math.min(total - H, S.vscroll + e.deltaY));
    else S.scroll = Math.max(0, S.scroll + e.deltaY / S.zoom);
  }
  draw();
}, { passive: false });

// ------------------------------------------------------------- Dropping media, effects and transitions

const pictured = c => c.kind === 'video' || c.kind === 'image';
const visual = c => pictured(c) || c.kind === 'text' || c.kind === 'solid';

/** Where a dragged effect or transition card would go: a clip (effects) or the cut into a clip (transitions). */
function fxDropAt(fxd, x, y) {
  if (fxd.group === 'transition') {
    const r = rowAt(y);
    if (!r || r.kind !== 'video') return null;
    let best = null, bd = Infinity;
    for (const c of P().clips) {
      if (c.trackID !== r.id || !visual(c)) continue;
      const d = Math.abs(X(c.start) - x);
      const inside = x >= X(c.start) && x <= X(c.start) + Math.min(c.duration * S.zoom * .5, 120);
      if ((d < 48 || inside) && d < bd) { best = c; bd = d; }
    }
    return best ? { kind: 'transition', clip: best } : null;
  }
  const hit = clipAt(x, y);
  if (!hit) return null;
  const ok = fxd.group === 'audio' ? !!E.soundOf(hit.c) : pictured(hit.c);
  return ok ? { kind: 'effect', clip: hit.c } : null;
}

cv.addEventListener('dragover', e => {
  const fxd = window.__dragFx;
  if (fxd) {
    const [x, y] = local(e);
    fxTarget = fxDropAt(fxd, x, y);
    if (fxTarget) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; }
    draw();
    return;
  }
  const id = window.__dragAsset;
  if (!id) return;
  e.preventDefault();
  const [x, y] = local(e);
  const r = rowAt(y), a = asset(id);
  if (!r || !a) { dropGhost = null; draw(); return; }
  const kindOK = (a.kind === 'audio') === (r.kind === 'audio');
  const len = sourceRange(a)[1];
  const s = snap(T(x), snapTargets(new Set()));
  dropGhost = { track: kindOK ? r.id : (a.kind === 'audio' ? targetTrack('audio').id : targetTrack('video').id), t: Math.max(0, s.t), len };
  draw();
});
cv.addEventListener('dragleave', () => { dropGhost = null; fxTarget = null; draw(); });
cv.addEventListener('drop', e => {
  e.preventDefault();
  const fxd = window.__dragFx;
  if (fxd) {
    const at = fxTarget;
    fxTarget = null;
    window.__dragFx = null;
    if (at?.kind === 'transition') {
      E.setTransition(at.clip.id, fxd.name);
      S.selection = new Set([at.clip.id]);
      S.selectedAsset = null;
      S.selectedTransition = at.clip.id;
      S.tab = 'transitions';
      emit('select');
    } else if (at) E.addEffectAndShow(at.clip.id, fxd.group, fxd.name);
    draw();
    return;
  }
  const id = window.__dragAsset;
  if (id && dropGhost) placeAsset(asset(id), dropGhost.track, dropGhost.t, { audioTrackID: targetTrack('audio').id });
  dropGhost = null;
  window.__dragAsset = null;
  draw();
});

export function zoomToFit() {
  const d = Math.max(5, duration());
  S.zoom = Math.max(2, (W - 40) / d);
  S.scroll = 0;
  draw();
}

export function keepPlayheadInView() {
  const x = X(S.playhead);
  if (x > W - 40) S.scroll = S.playhead - (W * .25) / S.zoom;
  else if (x < 0) S.scroll = Math.max(0, S.playhead - 20 / S.zoom);
}

export function init() {
  new ResizeObserver(resize).observe(cv.parentElement);
  on('change', draw);
  on('select', draw);
  on('zoomFit', zoomToFit);
  on('playhead', () => { if (S.playing) keepPlayheadInView(); draw(); });
  on('catalogue', draw);
}
