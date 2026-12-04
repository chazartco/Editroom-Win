// The open project, the playhead and selection, undo, saving, and the edits themselves (as Project.swift).
import { api } from './api.js';

const listeners = new Map();
export function on(name, fn) { (listeners.get(name) || listeners.set(name, []).get(name)).push(fn); }
export function emit(name, ...args) { for (const fn of listeners.get(name) || []) fn(...args); }

export const S = {
  project: null, pid: null, playhead: 0, playing: false, loop: false,
  selection: new Set(), selectedAsset: null,
  zoom: 80, scroll: 0, vscroll: 0, snap: true, ripple: false, tool: 'select',
  undo: [], redo: [], dirty: false, saving: false,
  // Premiere-style editing: the tracks paste and insert go to, a transition or effect picked for editing,
  // in and out marks set in the media preview (asset id -> { in, out } in seconds of the file), the right panel's tab.
  target: { video: null, audio: null }, selectedTransition: null, selectedEffect: null, sourceMarks: new Map(), tab: 'project',
};

export const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
  const r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3 | 8)).toString(16);
})).toUpperCase();

export const P = () => S.project;
export const fps = () => S.project?.fps || 30;
export const snapFrame = t => Math.round(t * fps()) / fps();
export const duration = () => Math.max(0, ...(S.project?.clips || []).map(c => c.start + c.duration));
export const asset = id => S.project?.assets.find(a => a.id === id);
export const clip = id => S.project?.clips.find(c => c.id === id);
export const track = id => [...S.project.videoTracks, ...S.project.audioTracks].find(t => t.id === id);
export const trackKind = id => S.project.videoTracks.some(t => t.id === id) ? 'video' : 'audio';
export const minClip = () => Math.max(1 / 60, 1 / fps());
/** The targeted track of a kind (paste, insert and overwrite go there): the one picked, or the first. */
export function targetTrack(kind) {
  const list = kind === 'audio' ? S.project.audioTracks : S.project.videoTracks;
  return list.find(t => t.id === S.target[kind]) || list[0];
}
/** The part of a file to use: the media preview's in and out marks, or all of it (a picture: 5 seconds). */
export function sourceRange(a) {
  const m = S.sourceMarks.get(a.id) || {};
  if (a.kind === 'image') return [0, m.out != null && m.in != null ? Math.max(.2, m.out - m.in) : 5];
  const i = Math.max(0, Math.min(a.duration - .05, m.in ?? 0));
  const o = Math.max(i + .05, Math.min(a.duration, m.out ?? a.duration));
  return [i, o - i];
}

export function clipName(c) {
  if (c.kind === 'text') return (c.text?.string || 'Text').replace(/\n/g, ' ');
  if (c.kind === 'solid') return 'Solid';
  return asset(c.assetID)?.name || 'Missing';
}

export function newClip(trackID, kind, start, dur, extra = {}) {
  return Object.assign({
    id: uuid(), trackID, kind, assetID: null, start, duration: dur, sourceStart: 0, speed: 1, fadeIn: 0, fadeOut: 0,
    gainDB: 0, linkID: null, color: { r: .16, g: .16, b: .2, a: 1 },
    text: { string: 'Text', fontName: '', bold: true, size: 110, color: { r: 1, g: 1, b: 1, a: 1 }, x: .5, y: .5 },
    grade: null, transform: null, transitionIn: null, freeze: null, reversed: null,
  }, extra);
}

// ------------------------------------------------------------- Undo and saving

let saveTimer = null;
export function mutate(fn, label = '') {
  const before = JSON.stringify(S.project);
  fn(S.project);
  const after = JSON.stringify(S.project);
  if (before === after) return false;
  S.undo.push(before);
  if (S.undo.length > 200) S.undo.shift();
  S.redo = [];
  changed();
  return true;
}

export function replaceProject(p, label) {
  S.undo.push(JSON.stringify(S.project));
  S.redo = [];
  // Keep what the browser knows about each file (status) when the server sends a project back.
  const status = new Map(S.project.assets.map(a => [a.id, a.status]));
  for (const a of p.assets) if (!a.status && status.has(a.id)) a.status = status.get(a.id);
  S.project = p;
  S.selection = new Set([...S.selection].filter(id => clip(id)));
  changed();
}

export function undo() {
  if (!S.undo.length) return;
  S.redo.push(JSON.stringify(S.project));
  restore(S.undo.pop());
}
export function redo() {
  if (!S.redo.length) return;
  S.undo.push(JSON.stringify(S.project));
  restore(S.redo.pop());
}
function restore(json) {
  const status = new Map(S.project.assets.map(a => [a.id, a.status]));
  S.project = JSON.parse(json);
  for (const a of S.project.assets) a.status = status.get(a.id) || a.status;
  S.selection = new Set([...S.selection].filter(id => clip(id)));
  changed();
}

export function changed() {
  S.dirty = true;
  emit('change');
  emit('saveState', 'Edited');
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 700);
}

export async function save() {
  if (!S.project || !S.dirty) return;
  S.dirty = false;
  emit('saveState', 'Saving…');
  try {
    const r = await api.put(`/api/projects/${S.pid}`, S.project);
    // The server keeps media imported since this copy was loaded (an agent's upload, say): take it in, and remember
    // which version this now is, so a later save can tell new media from media removed here.
    if (r?.kept?.length) { for (const a of r.kept) if (!S.project.assets.some(x => x.id === a.id)) S.project.assets.push(a); emit('assets'); }
    if (r?.modified) S.project.modified = r.modified;
    emit('saveState', 'Saved');
  } catch (e) {
    S.dirty = true;
    emit('saveState', 'Not saved: ' + e.message);
  }
}

// ------------------------------------------------------------- Timeline edits

export function linked(ids) {
  const links = new Set(S.project.clips.filter(c => ids.has(c.id) && c.linkID).map(c => c.linkID));
  if (!links.size) return new Set(ids);
  return new Set([...ids, ...S.project.clips.filter(c => c.linkID && links.has(c.linkID)).map(c => c.id)]);
}

export const isLocked = trackID => !!track(trackID)?.locked;

/** Where a clip's own picture/sound is in its file at timeline time t. */
export function sourceTime(c, t) {
  if (ramped(c)) return rampSource(c.ramp, c.sourceStart, t - c.start, c.speed || 1);
  return c.sourceStart + (t - c.start) * (c.speed || 1);
}

// ------------------------------------------------------------- Speed ramps (server/ramps.py, the Mac app's SpeedRamp)
// ramp: { inFrom, inTo, outFrom, outTo, startSpeed, endSpeed } in seconds of the source file.

export const ramped = c => !!c.ramp && !c.freeze && !c.reversed;
const blend = (a, b, u) => { const e = u * u * (3 - 2 * u); return Math.exp(Math.log(a) + (Math.log(b) - Math.log(a)) * e); };
export function rampSpeedAt(r, s, mid) {
  if (s < r.inTo) return s <= r.inFrom ? r.startSpeed : blend(r.startSpeed, mid, (s - r.inFrom) / Math.max(1e-9, r.inTo - r.inFrom));
  if (s > r.outFrom) return s >= r.outTo ? r.endSpeed : blend(mid, r.endSpeed, (s - r.outFrom) / Math.max(1e-9, r.outTo - r.outFrom));
  return mid;
}
function rampPiece(r, a, b, mid) {
  if (b <= a) return 0;
  const va = rampSpeedAt(r, a, mid), vb = rampSpeedAt(r, b, mid), vm = rampSpeedAt(r, (a + b) / 2, mid);
  if (Math.abs(va - vb) < 1e-12 && Math.abs(va - vm) < 1e-12) return (b - a) / va;
  const n = 24, h = (b - a) / n;
  let sum = 1 / va + 1 / vb;
  for (let i = 1; i < n; i++) sum += (i % 2 ? 4 : 2) / rampSpeedAt(r, a + i * h, mid);
  return sum * h / 3;
}
export function rampSpan(r, s0, s1, mid) {
  if (s1 < s0) return -rampSpan(r, s1, s0, mid);
  let total = 0, a = s0;
  for (const m of [r.inFrom, r.inTo, r.outFrom, r.outTo].sort((x, y) => x - y).concat([s1])) {
    if (m <= a) continue;
    const b = Math.min(m, s1);
    total += rampPiece(r, a, b, mid);
    a = b;
    if (a >= s1) break;
  }
  return total;
}
export function rampSource(r, s0, dt, mid) {
  if (dt <= 1e-12) return s0;
  let left = dt, a = s0;
  for (const m of [r.inFrom, r.inTo, r.outFrom, r.outTo].filter(x => x > s0).sort((x, y) => x - y)) {
    const t = rampSpan(r, a, m, mid);
    if (t >= left) {
      let lo = 0, hi = 1;
      for (let i = 0; i < 30; i++) { const x = (lo + hi) / 2; if (rampSpan(r, a, a + (m - a) * x, mid) < left) lo = x; else hi = x; }
      return a + (m - a) * (lo + hi) / 2;
    }
    left -= t; a = m;
  }
  return a + left * rampSpeedAt(r, a + 1e-9, mid);
}
/** How fast a clip plays at timeline time t (for the players). */
export function speedAt(c, t) { return ramped(c) ? rampSpeedAt(c.ramp, sourceTime(c, t), c.speed || 1) : (c.speed || 1); }
/** A ramp across the clip's footage as it is now; its length changes, the footage stays. */
export function setRamp(c, start, end, easeIn, easeOut) {
  const s0 = c.sourceStart, s1 = sourceTime(c, c.start + c.duration), mid = c.speed || 1, L = s1 - s0;
  const ei = Math.abs(start - mid) > 1e-3 ? easeIn : 0, eo = Math.abs(end - mid) > 1e-3 ? easeOut : 0;
  if ((ei < .001 && eo < .001) || L <= 0) return clearRamp(c);
  const at = f => +(s0 + L * Math.min(1, Math.max(0, f))).toFixed(5);
  const inTo = ei > .001 ? at(ei) : s0;
  c.ramp = { inFrom: s0, inTo, outFrom: eo > .001 ? Math.max(inTo, at(1 - eo)) : s1, outTo: eo > .001 ? s1 : s1,
    startSpeed: ei > .001 ? start : mid, endSpeed: eo > .001 ? end : mid };
  c.duration = +rampSpan(c.ramp, s0, s1, mid).toFixed(4);
}
export function clearRamp(c) {
  if (!c.ramp) return;
  const s0 = c.sourceStart, s1 = sourceTime(c, c.start + c.duration);
  c.ramp = null;
  c.duration = +((s1 - s0) / (c.speed || 1)).toFixed(4);
}
/** A new middle speed, keeping the footage shown (and a ramp's shape). */
export function setSpeed(c, speed) {
  const s0 = c.sourceStart, s1 = sourceTime(c, c.start + c.duration);
  c.speed = speed;
  c.duration = +(ramped(c) ? rampSpan(c.ramp, s0, s1, speed) : (s1 - s0) / speed).toFixed(4);
}

/** Clears a span on a track for something new, as the Mac app's overwrite: cuts, trims or removes what's there. */
export function clearRange(p, trackID, a, b, except = new Set()) {
  const out = [];
  for (const c of p.clips) {
    if (c.trackID !== trackID || except.has(c.id)) { out.push(c); continue; }
    const s = c.start, e = c.start + c.duration;
    if (e <= a + 1e-6 || s >= b - 1e-6) { out.push(c); continue; }
    if (s < a && e > b) {
      const tail = JSON.parse(JSON.stringify(c));
      tail.id = uuid();
      tail.linkID = null;
      trimHead(tail, b);
      tail.transitionIn = null;
      trimTail(c, a);
      out.push(c, tail);
    } else if (s < a) { trimTail(c, a); out.push(c); }
    else if (e > b) { trimHead(c, b); c.transitionIn = null; out.push(c); }
    // fully covered: dropped
  }
  p.clips = out;
}

export function trimHead(c, t) {
  const d = t - c.start;
  if (c.kind === 'video' || c.kind === 'audio') if (!c.freeze) c.sourceStart = Math.max(0, ramped(c) ? sourceTime(c, t) : c.sourceStart + d * (c.speed || 1));
  // A volume curve is timed from the clip's start: it stays where it was in the sound.
  if (c.volume?.length) c.volume = c.volume.map(p => ({ t: +(p.t - d).toFixed(4), db: p.db }));
  const old = [c.start, c.duration];
  c.start = t;
  c.duration -= d;
  retimeMove(c, ...old);
  clampFades(c);
}
export function trimTail(c, t) { const old = [c.start, c.duration]; c.duration = t - c.start; retimeMove(c, ...old); clampFades(c); }

/** After a cut or trim, a moving frame carries on where it was instead of replaying the whole move in each piece. */
function retimeMove(c, oldStart, oldDur) {
  const tr = c.transform;
  if (!tr?.to || oldDur <= 1e-6) return;
  const at = t => frameAt({ ...c, start: oldStart, duration: oldDur }, t);
  const [s0, x0, y0] = at(c.start), [s1, x1, y1] = at(c.start + c.duration);
  const r = v => +v.toFixed(4);
  Object.assign(tr, { scale: r(s0), x: r(x0), y: r(y0), to: { scale: r(s1), x: r(x1), y: r(y1) } });
}
export function clampFades(c) {
  c.fadeIn = Math.min(Math.max(0, c.fadeIn || 0), c.duration);
  c.fadeOut = Math.min(Math.max(0, c.fadeOut || 0), c.duration - c.fadeIn);
}

export function splitAt(ids, t) {
  return mutate(p => {
    const made = [];
    for (const id of ids) {
      const c = p.clips.find(x => x.id === id);
      if (!c || isLocked(c.trackID)) continue;
      if (t <= c.start + minClip() || t >= c.start + c.duration - minClip()) continue;
      const tail = JSON.parse(JSON.stringify(c));
      tail.id = uuid();
      trimHead(tail, t);
      tail.fadeIn = 0; tail.transitionIn = null;
      trimTail(c, t);
      c.fadeOut = 0;
      made.push([c, tail]);
    }
    // Split partners stay linked to each other: heads with heads, tails with tails.
    const newLinks = new Map();
    for (const [, tail] of made) if (tail.linkID) {
      if (!newLinks.has(tail.linkID)) newLinks.set(tail.linkID, uuid());
      tail.linkID = newLinks.get(tail.linkID);
    }
    p.clips.push(...made.map(m => m[1]));
  }, 'Split');
}

export function deleteClips(ids, ripple = false) {
  const all = linked(ids);
  return mutate(p => {
    const gone = p.clips.filter(c => all.has(c.id) && !isLocked(c.trackID));
    p.clips = p.clips.filter(c => !gone.includes(c));
    if (ripple) for (const g of gone) {
      // Close the gap on its track (and move later clips on every unlocked track that share the gap).
      const len = g.duration;
      for (const c of p.clips) if (c.trackID === g.trackID && c.start >= g.start + len - 1e-6) c.start -= len;
    }
  }, 'Delete');
}

export function closeGap(trackID, t) {
  return mutate(p => {
    const on = p.clips.filter(c => c.trackID === trackID).sort((a, b) => a.start - b.start);
    const before = on.filter(c => c.start + c.duration <= t + 1e-6).map(c => c.start + c.duration);
    const after = on.filter(c => c.start >= t - 1e-6);
    if (!after.length) return;
    const gapStart = before.length ? Math.max(...before) : 0;
    const shift = after[0].start - gapStart;
    if (shift <= 1e-6) return;
    const moved = linked(new Set(after.map(c => c.id)));
    for (const c of p.clips) if (moved.has(c.id)) c.start -= shift;
  }, 'Close gap');
}

/** A library item onto the timeline: video with sound as a linked pair (picture on V, sound on A). */
export function placeAsset(a, trackID, start, { overwrite = true, insert = false, audioTrackID = null } = {}) {
  const p = S.project;
  const kind = trackKind(trackID);
  const [from, len] = sourceRange(a);
  start = Math.max(0, snapFrame(start));
  const made = [];
  if (a.kind === 'audio') {
    const tid = kind === 'audio' ? trackID : (audioTrackID || p.audioTracks[0].id);
    made.push(newClip(tid, 'audio', start, len, { assetID: a.id, sourceStart: a.kind === 'image' ? 0 : from }));
  } else {
    const tid = kind === 'video' ? trackID : p.videoTracks[0].id;
    const link = a.kind === 'video' && a.hasAudio ? uuid() : null;
    made.push(newClip(tid, a.kind, start, len, { assetID: a.id, linkID: link, sourceStart: a.kind === 'image' ? 0 : from }));
    if (link) {
      const ai = kind === 'audio' ? trackID : (audioTrackID || p.audioTracks[0].id);
      made.push(newClip(ai, 'audio', start, len, { assetID: a.id, linkID: link, sourceStart: from }));
    }
  }
  mutate(p => {
    if (insert) insertSpace(p, new Set(made.map(c => c.trackID)), start, len);
    else if (overwrite) for (const c of made) clearRange(p, c.trackID, c.start, c.start + c.duration);
    p.clips.push(...made);
  }, 'Add clip');
  S.selection = new Set([made[0].id]);
  emit('select');
  return made;
}

/** Opens a gap of len at t on these tracks: clips across t are cut there, and everything from t on moves later. */
export function insertSpace(p, trackIDs, t, len) {
  for (const id of trackIDs) {
    for (const c of [...p.clips]) {
      if (c.trackID !== id || isLocked(id)) continue;
      if (c.start < t - 1e-6 && c.start + c.duration > t + 1e-6) {
        const tail = JSON.parse(JSON.stringify(c));
        tail.id = uuid(); tail.linkID = null;
        trimHead(tail, t); tail.transitionIn = null; tail.fadeIn = 0;
        trimTail(c, t); c.fadeOut = 0;
        p.clips.push(tail);
      }
    }
    for (const c of p.clips) if (c.trackID === id && !isLocked(id) && c.start >= t - 1e-6) c.start += len;
  }
}

export function addTrack(kind) {
  mutate(p => {
    const t = { id: uuid(), kind, hidden: false, muted: false, gainDB: 0, solo: false, locked: false };
    if (kind === 'video') p.videoTracks.push(t); else p.audioTracks.push(t);
  }, 'Add track');
}

export function removeEmptyTrack(id) {
  mutate(p => {
    if (p.clips.some(c => c.trackID === id)) return;
    if (p.videoTracks.length > 1) p.videoTracks = p.videoTracks.filter(t => t.id !== id);
    if (p.audioTracks.length > 1) p.audioTracks = p.audioTracks.filter(t => t.id !== id);
  });
}

/** Fade gain (0..1) at timeline time t, with the Mac app's curves. */
const CURVE = {
  linear: x => x, easeIn: x => x * x * x, easeOut: x => 1 - Math.pow(1 - x, 3), smooth: x => x * x * (3 - 2 * x),
};
export function fadeGain(c, t) {
  let g = 1;
  const k = v => Math.min(1, Math.max(0, v));
  if (c.fadeIn > 0) g = Math.min(g, CURVE[c.fadeInCurve || 'linear'](k((t - c.start) / c.fadeIn)));
  if (c.fadeOut > 0) g = Math.min(g, CURVE[c.fadeOutCurve || 'linear'](k((c.start + c.duration - t) / c.fadeOut)));
  return k(g);
}

/** A volume curve's change in dB at t seconds from the clip's start: straight lines between points, flat beyond them. */
export function volumeDB(c, t) {
  const v = c.volume;
  if (!v?.length) return 0;
  if (t <= v[0].t) return v[0].db;
  for (let i = 1; i < v.length; i++) if (t < v[i].t) {
    const a = v[i - 1], b = v[i], span = b.t - a.t;
    return span <= 1e-9 ? a.db : a.db + (b.db - a.db) * (t - a.t) / span;
  }
  return v[v.length - 1].db;
}

/** A clip's [scale, x, y] at timeline time t: its transform, moving toward transform.to across the clip. */
export function frameAt(c, t) {
  const tr = c.transform || {};
  const s = tr.scale ?? 1, x = tr.x || 0, y = tr.y || 0;
  if (!tr.to) return [s, x, y];
  const k = Math.min(1, Math.max(0, (t - c.start) / Math.max(1e-6, c.duration)));
  return [s + ((tr.to.scale ?? s) - s) * k, x + ((tr.to.x ?? x) - x) * k, y + ((tr.to.y ?? y) - y) * k];
}

export const tc = (t, f = fps()) => {
  t = Math.max(0, t);
  const fr = Math.round(t * f);
  const ff = Math.round(f);
  const frames = fr % ff, s = Math.floor(fr / ff);
  const pad = n => String(n).padStart(2, '0');
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}:${pad(frames)}`;
};
export const mmss = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
