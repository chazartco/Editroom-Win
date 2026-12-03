// Editing by hand, as in Premiere: copy, cut and paste (clips, a transition, or effects), duplicate, speed, reverse,
// effects and transitions on clips, nudging, ripple trims, insert and overwrite from the media preview, link and unlink.
// The right-click menus, the keys and drag-and-drop all come through here.
import { S, P, emit, mutate, asset, clip, linked, clearRange, clampFades, uuid, snapFrame, fps, duration, isLocked,
  trackKind, targetTrack, setSpeed, placeAsset, deleteClips, minClip, sourceRange, insertSpace } from './state.js';
import { seek } from './viewer.js';
import { toast } from './api.js';
import { CAT, effectLabel, audioLabel, transitionLabel } from './catalog.js';

let clipboard = null;   // { type: 'clips' | 'transition' | 'effects', ... }
export const clipboardType = () => clipboard?.type || null;

const visual = c => c && (c.kind === 'video' || c.kind === 'image' || c.kind === 'text' || c.kind === 'solid');
const pictured = c => c && (c.kind === 'video' || c.kind === 'image');
const copyOf = x => JSON.parse(JSON.stringify(x));

/** A clip's sound: itself, or the audio linked to a video clip. */
export function soundOf(c) {
  if (!c) return null;
  if (c.kind === 'audio') return c;
  return c.linkID ? P().clips.find(k => k.kind === 'audio' && k.linkID === c.linkID) || null : null;
}

export function select(ids, { tab } = {}) {
  S.selection = new Set(ids);
  S.selectedAsset = null;
  if (tab) S.tab = tab;
  emit('select');
}

// ------------------------------------------------------------- Clipboard

export function copy(ids = S.selection) {
  if (S.selectedTransition && !ids.size) return copyTransition(S.selectedTransition);
  const all = linked(new Set(ids));
  const p = P();
  const list = p.clips.filter(c => all.has(c.id));
  if (!list.length) return toast('Select a clip to copy');
  const where = c => {
    const v = p.videoTracks.findIndex(t => t.id === c.trackID);
    return v >= 0 ? ['video', v] : ['audio', p.audioTracks.findIndex(t => t.id === c.trackID)];
  };
  clipboard = { type: 'clips', t0: Math.min(...list.map(c => c.start)),
    clips: list.map(c => { const [kind, idx] = where(c); return { ...copyOf(c), _kind: kind, _idx: idx }; }) };
  toast(`Copied ${list.length} clip${list.length > 1 ? 's' : ''}. Paste goes to the playhead on the targeted track.`);
}

export function cut(ids = S.selection) {
  if (!ids.size) return toast('Select a clip to cut');
  copy(ids);
  deleteClips(new Set(ids), S.ripple);
  S.selection.clear();
  emit('select');
}

export function copyTransition(cid) {
  const c = clip(cid);
  if (!c?.transitionIn) return toast('That clip has no transition');
  clipboard = { type: 'transition', t: copyOf(c.transitionIn) };
  toast(`Copied ${transitionLabel(c.transitionIn.kind)}. Paste puts it on the selected clips.`);
}

export function copyEffects(cid) {
  const c = clip(cid), snd = soundOf(c);
  const fx = pictured(c) ? copyOf(c.effects || []) : [], afx = copyOf(snd?.audioEffects || []);
  if (!fx.length && !afx.length) return toast('That clip has no effects');
  clipboard = { type: 'effects', effects: fx, audioEffects: afx };
  toast(`Copied ${fx.length + afx.length} effect${fx.length + afx.length > 1 ? 's' : ''}. Paste puts them on the selected clips.`);
}

export function copyOneEffect(cid, list, i) {
  const e = clip(cid)?.[list]?.[i];
  if (!e) return;
  clipboard = { type: 'effects', effects: list === 'effects' ? [copyOf(e)] : [], audioEffects: list === 'audioEffects' ? [copyOf(e)] : [] };
  toast(`Copied ${list === 'effects' ? effectLabel(e.type) : audioLabel(e.type)}`);
}

/** Paste: clips at the playhead (or at `at`) on the targeted tracks; a transition or effects onto the selected clips. */
export function paste(at = S.playhead) {
  if (!clipboard) return toast('Nothing copied yet: right-click a clip, transition or effect to copy it');
  if (clipboard.type === 'transition') return pasteTransition();
  if (clipboard.type === 'effects') return pasteEffects();
  const p = P();
  const by = kind => clipboard.clips.filter(c => c._kind === kind);
  const lists = { video: p.videoTracks, audio: p.audioTracks };
  const base = {}, shift = {};
  for (const kind of ['video', 'audio']) {
    const mine = by(kind);
    if (!mine.length) continue;
    base[kind] = Math.min(...mine.map(c => c._idx));
    shift[kind] = lists[kind].indexOf(targetTrack(kind)) - base[kind];
  }
  const links = new Map();
  at = Math.max(0, snapFrame(at));
  const made = clipboard.clips.map(c => {
    const k = copyOf(c);
    delete k._kind; delete k._idx;
    const list = lists[c._kind];
    k.trackID = list[Math.max(0, Math.min(list.length - 1, c._idx + shift[c._kind]))].id;
    k.id = uuid();
    if (k.linkID) { if (!links.has(k.linkID)) links.set(k.linkID, uuid()); k.linkID = links.get(k.linkID); }
    k.start = +(at + (c.start - clipboard.t0)).toFixed(5);
    return k;
  });
  if (made.some(k => isLocked(k.trackID))) return toast('That track is locked');
  mutate(q => {
    for (const k of made) clearRange(q, k.trackID, k.start, k.start + k.duration);
    q.clips.push(...made);
  }, 'Paste');
  select(made.map(k => k.id));
  seek(Math.max(...made.map(k => k.start + k.duration)));
}

function targets(filter) {
  const sel = P().clips.filter(c => S.selection.has(c.id) && filter(c));
  if (sel.length) return sel;
  // Nothing selected: the clip under the playhead on the targeted video track.
  const tv = targetTrack('video').id, t = S.playhead;
  return P().clips.filter(c => c.trackID === tv && t >= c.start && t < c.start + c.duration && filter(c)).slice(0, 1);
}

function pasteTransition() {
  const list = targets(visual);
  if (!list.length) return toast('Select the clips to put the transition on');
  mutate(() => { for (const c of list) c.transitionIn = { ...copyOf(clipboard.t), duration: Math.min(clipboard.t.duration || .5, Math.max(.1, c.duration)) }; }, 'Paste transition');
  S.selectedTransition = list[0].id;
  emit('select');
  toast(`${transitionLabel(clipboard.t.kind)} on ${list.length} clip${list.length > 1 ? 's' : ''}`);
}

function pasteEffects() {
  const list = targets(c => pictured(c) || !!soundOf(c));
  if (!list.length) return toast('Select the clips to put the effects on');
  let n = 0;
  mutate(() => {
    const add = (k, key, items) => {
      const have = k[key] || [];
      for (const e of items) {
        const same = have.findIndex(x => x.type === e.type);
        if (same >= 0) have[same] = copyOf(e); else have.push(copyOf(e));
        n++;
      }
      k[key] = have.length ? have : null;
    };
    const sounds = new Set();
    for (const c of list) {
      if (pictured(c) && clipboard.effects.length) add(c, 'effects', clipboard.effects);
      const s = soundOf(c);
      if (s && clipboard.audioEffects.length && !sounds.has(s.id)) { sounds.add(s.id); add(s, 'audioEffects', clipboard.audioEffects); }
    }
  }, 'Paste effects');
  toast(n ? `Pasted effects onto ${list.length} clip${list.length > 1 ? 's' : ''}` : 'Those effects don’t fit those clips');
}

/** A copy of the clips (with their linked partners) right after them on the same tracks. */
export function duplicate(ids = S.selection) {
  const all = linked(new Set(ids));
  const list = P().clips.filter(c => all.has(c.id));
  if (!list.length) return;
  const t0 = Math.min(...list.map(c => c.start)), t1 = Math.max(...list.map(c => c.start + c.duration));
  const links = new Map();
  const made = list.map(c => {
    const k = copyOf(c);
    k.id = uuid();
    if (k.linkID) { if (!links.has(k.linkID)) links.set(k.linkID, uuid()); k.linkID = links.get(k.linkID); }
    k.start = +(t1 + (c.start - t0)).toFixed(5);
    return k;
  });
  mutate(q => { for (const k of made) clearRange(q, k.trackID, k.start, k.start + k.duration); q.clips.push(...made); }, 'Duplicate');
  select(made.map(k => k.id));
}

// ------------------------------------------------------------- Speed, reverse, nudge, trims

/** A new speed for the clips and their linked partners; later clips on those tracks move to make room (or close up). */
export function setClipSpeed(ids, sp) {
  const all = linked(new Set(ids));
  mutate(p => {
    for (const k of p.clips.filter(c => all.has(c.id) && (c.kind === 'video' || c.kind === 'audio') && !c.freeze)) {
      const oldEnd = k.start + k.duration;
      if (k.ramp) setSpeed(k, sp);
      else {
        const a = asset(k.assetID), old = k.speed || 1;
        let d = k.duration * old / sp;
        if (a && !k.reversed) d = Math.min(d, (a.duration - k.sourceStart) / sp);
        k.speed = sp; k.duration = Math.max(1 / fps(), +d.toFixed(5));
      }
      clampFades(k);
      const delta = k.start + k.duration - oldEnd;
      if (Math.abs(delta) > 1e-6) for (const o of p.clips) if (o.trackID === k.trackID && o !== k && !all.has(o.id) && o.start >= oldEnd - 1e-6) o.start = Math.max(0, o.start + delta);
    }
  }, 'Speed');
}

export function toggleReverse(ids) {
  const all = linked(new Set(ids));
  const on = !P().clips.find(c => all.has(c.id))?.reversed;
  mutate(p => { for (const k of p.clips) if (all.has(k.id) && (k.kind === 'video' || k.kind === 'audio')) k.reversed = on || null; }, 'Reverse');
}

export function toggleFreeze(id) {
  mutate(() => { const c = clip(id); if (c?.kind === 'video') c.freeze = c.freeze ? null : true; }, 'Freeze');
}

/** Moves the selected clips by whole frames (Alt+← / Alt+→). */
export function nudge(frames) {
  if (!S.selection.size) return;
  const all = linked(S.selection);
  mutate(p => {
    const list = p.clips.filter(c => all.has(c.id) && !isLocked(c.trackID));
    const d = frames / fps();
    const lo = Math.min(...list.map(c => c.start));
    const shift = Math.max(-lo, d);
    for (const c of list) c.start = +(c.start + shift).toFixed(5);
    for (const c of list) clearRange(p, c.trackID, c.start, c.start + c.duration, all);
  }, 'Nudge');
}

/** Takes a span out of every unlocked track and closes it up (ripple delete of a time range; extract). */
export function rippleDelete(a, b) {
  if (b - a < 1e-4) return;
  mutate(p => {
    for (const t of [...p.videoTracks, ...p.audioTracks]) {
      if (t.locked) continue;
      clearRange(p, t.id, a, b);
      for (const c of p.clips) if (c.trackID === t.id && c.start >= b - 1e-6) c.start = +(c.start - (b - a)).toFixed(5);
    }
  }, 'Ripple delete');
}

/** Lift: clears a span on every unlocked track, leaving the gap. */
export function lift(a, b) {
  if (b - a < 1e-4) return;
  mutate(p => { for (const t of [...p.videoTracks, ...p.audioTracks]) if (!t.locked) clearRange(p, t.id, a, b); }, 'Lift');
}

function clipAtPlayhead() {
  const t = S.playhead, p = P();
  const order = [targetTrack('video').id, ...p.videoTracks.map(x => x.id), targetTrack('audio').id, ...p.audioTracks.map(x => x.id)];
  for (const id of order) {
    const c = p.clips.find(k => k.trackID === id && t > k.start + 1e-6 && t < k.start + k.duration - 1e-6);
    if (c) return c;
  }
  return null;
}

/** Q: trims the start of the shot under the playhead to the playhead and closes the gap; W: trims its end. */
export function rippleTrim(which) {
  const c = clipAtPlayhead();
  if (!c) return toast('Put the playhead over a clip first');
  const t = snapFrame(S.playhead);
  if (which === 'head') { rippleDelete(c.start, t); seek(c.start); }
  else rippleDelete(t, c.start + c.duration);
}

/** X: in and out around the clip under the playhead. */
export function markClip() {
  const c = clipAtPlayhead();
  if (!c) return;
  mutate(p => { p.inPoint = c.start; p.outPoint = c.start + c.duration; }, 'Mark clip');
}

export function unlink(ids) {
  const all = linked(new Set(ids));
  mutate(p => { for (const c of p.clips) if (all.has(c.id)) c.linkID = null; }, 'Unlink');
}
export function link(ids) {
  const list = P().clips.filter(c => ids.has(c.id));
  if (list.length < 2) return toast('Select a video clip and an audio clip to link');
  const id = uuid();
  mutate(p => { for (const c of p.clips) if (ids.has(c.id)) c.linkID = id; }, 'Link');
}

// ------------------------------------------------------------- Effects and transitions

/** Puts an effect on a clip (video effects on pictures, audio effects on the sound); returns where it went. */
export function addEffect(cid, group, name, amount = .5) {
  const c = clip(cid);
  const target = group === 'audio' ? soundOf(c) : (pictured(c) ? c : null);
  if (!target) {
    toast(group === 'audio' ? 'Audio effects go on clips with sound' : 'Video effects go on video and picture clips');
    return null;
  }
  const key = group === 'audio' ? 'audioEffects' : 'effects';
  let index = -1;
  mutate(() => {
    const have = target[key] || [];
    index = have.findIndex(e => e.type === name);
    if (index < 0) { have.push({ type: name, amount }); index = have.length - 1; }
    target[key] = have;
  }, 'Add effect');
  return { clip: target.id, list: key, index };
}

/** Applies an effect and shows it: the clip selected, the Media tab open on that effect's settings. */
export function addEffectAndShow(cid, group, name) {
  const at = addEffect(cid, group, name);
  if (!at) return;
  S.selectedEffect = at;
  select([cid], { tab: 'media' });
  emit('focusSection', at.list, at.index);
  toast(`${group === 'audio' ? audioLabel(name) : effectLabel(name)} added to the clip`);
}

export function removeEffect(cid, list, i) {
  mutate(() => { const c = clip(cid); if (!c?.[list]) return; c[list].splice(i, 1); if (!c[list].length) c[list] = null; }, 'Remove effect');
  if (S.selectedEffect?.clip === cid && S.selectedEffect.list === list) S.selectedEffect = null;
  emit('select');
}

export function clearEffects(cid) {
  const c = clip(cid), s = soundOf(c);
  mutate(() => { if (c) c.effects = null; if (s) s.audioEffects = null; }, 'Remove effects');
  S.selectedEffect = null;
  emit('select');
}

export const defaultTransition = () => P().defaultTransition || { kind: 'dissolve', duration: .5 };

/** A transition into a clip (from whatever is before it); kind null takes it off. */
export function setTransition(cid, kind, dur) {
  const c = clip(cid);
  if (!visual(c)) return toast('Transitions go on video, picture, text and colour clips');
  mutate(() => {
    if (!kind) { c.transitionIn = null; return; }
    const d = dur ?? c.transitionIn?.duration ?? defaultTransition().duration;
    c.transitionIn = { kind, duration: +Math.max(.1, Math.min(3, d, c.duration)).toFixed(3) };
  }, kind ? 'Transition' : 'Remove transition');
  S.selectedTransition = kind ? cid : null;
  emit('select');
}

/** Ctrl+D: the default transition into the selected clips, or into the shot at the playhead. */
export function applyDefaultTransition() {
  const list = targets(visual);
  if (!list.length) return toast('Select clips, or put the playhead on a shot');
  const d = defaultTransition();
  mutate(() => { for (const c of list) c.transitionIn = { kind: d.kind, duration: Math.min(d.duration, c.duration) }; }, 'Transition');
  S.selectedTransition = list[0].id;
  S.tab = 'transitions';
  emit('select');
  toast(`${transitionLabel(d.kind)} into ${list.length} clip${list.length > 1 ? 's' : ''}`);
}

/** The same transition at every cut on a track (into each clip that follows another). */
export function transitionEveryCut(trackID, kind, dur) {
  const on = P().clips.filter(c => c.trackID === trackID && visual(c)).sort((a, b) => a.start - b.start);
  mutate(() => {
    for (let i = 1; i < on.length; i++) {
      const prev = on[i - 1], c = on[i];
      if (Math.abs(prev.start + prev.duration - c.start) < .05) c.transitionIn = kind ? { kind, duration: Math.min(dur, c.duration) } : null;
    }
  }, 'Transitions');
}

// ------------------------------------------------------------- From the media panel

/** Puts a file (its in/out marks if set) at the playhead on the targeted tracks: insert pushes later clips along. */
export function editFromMedia(aid, mode = 'overwrite', at = S.playhead) {
  const a = asset(aid);
  if (!a) return;
  const tv = targetTrack('video').id, ta = targetTrack('audio').id;
  const made = placeAsset(a, a.kind === 'audio' ? ta : tv, at, { insert: mode === 'insert', audioTrackID: ta });
  seek(Math.max(...made.map(c => c.start + c.duration)));
  return made;
}

export function appendMedia(aid) {
  const a = asset(aid);
  if (!a) return;
  const tv = targetTrack('video').id, ta = targetTrack('audio').id;
  const tracks = a.kind === 'audio' ? [ta] : a.hasAudio ? [tv, ta] : [tv];
  const end = Math.max(0, ...P().clips.filter(c => tracks.includes(c.trackID)).map(c => c.start + c.duration));
  editFromMedia(aid, 'overwrite', end);
}

export function removeAsset(aid) {
  const a = asset(aid);
  if (!a) return;
  const used = P().clips.filter(c => c.assetID === aid).length;
  if (used && !confirm(`${a.name} is used by ${used} clip${used > 1 ? 's' : ''} on the timeline. Remove it and those clips?`)) return;
  mutate(p => { p.clips = p.clips.filter(c => c.assetID !== aid); p.assets = p.assets.filter(x => x.id !== aid); }, 'Remove media');
  if (S.selectedAsset === aid) S.selectedAsset = null;
  S.sourceMarks.delete(aid);
  emit('assets'); emit('select');
}

export { sourceRange, minClip, duration, trackKind, insertSpace, CAT };
