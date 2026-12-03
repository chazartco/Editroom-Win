// What a right-click offers: on a clip, an empty part of a track, the ruler, a transition, a track's header, a media item.
import { S, P, emit, mutate, asset, clip, clipName, linked, splitAt, deleteClips, closeGap, addTrack, removeEmptyTrack,
  track, trackKind, uuid, fps, tc, newClip, snapFrame, clampFades } from './state.js';
import { showMenu, pickList } from './menu.js';
import * as E from './edit.js';
import { CAT, effectImg, effectLabel, audioLabel, transitionLabel, AUDIO_ICONS, EXPORT_ONLY } from './catalog.js';
import { seek } from './viewer.js';
import { toast } from './api.js';
import { copyGrade, pasteGrade } from './inspector.js';

const SPEEDS = [25, 50, 75, 100, 125, 150, 200, 300, 400];
const pictured = c => c.kind === 'video' || c.kind === 'image';
const visual = c => pictured(c) || c.kind === 'text' || c.kind === 'solid';
const showTab = (tab, sel) => { if (sel) { S.selection = new Set(sel); S.selectedAsset = null; } S.tab = tab; emit('select'); };

/** The effects to add, as a searchable slide-out list. */
function effectPicker(cid, group) {
  const list = group === 'audio' ? CAT.audioEffects : CAT.effects;
  return () => pickList(list.map(x => ({
    label: x.label + (group === 'audio' && EXPORT_ONLY.has(x.name) ? ' (heard in export)' : ''), about: x.about,
    img: group === 'audio' ? null : effectImg(x.name), icon: group === 'audio' ? (AUDIO_ICONS[x.name] || '♪') : null,
    run: () => E.addEffectAndShow(cid, group, x.name),
  })), group === 'audio' ? 'Search audio effects…' : 'Search video effects…');
}

function transitionItems(c, pick) {
  const cur = c?.transitionIn?.kind;
  return [{ label: 'None (cut)', checked: !cur, run: () => pick(null) }, '-',
    ...CAT.transitions.map(t => ({ label: t.label, note: t.about, checked: cur === t.name, run: () => pick(t.name) }))];
}

function effectsMenu(c) {
  const snd = E.soundOf(c);
  const applied = [];
  if (pictured(c)) (c.effects || []).forEach((e, i) => applied.push({ cid: c.id, list: 'effects', i, label: effectLabel(e.type), e }));
  if (snd) (snd.audioEffects || []).forEach((e, i) => applied.push({ cid: snd.id, list: 'audioEffects', i, label: '♪ ' + audioLabel(e.type), e }));
  const items = [];
  if (applied.length) {
    items.push({ title: 'ON THIS CLIP' });
    for (const x of applied) items.push({ label: `${x.label}  ${Math.round((x.e.amount ?? .5) * 100)}%`, items: [
      { label: 'Edit settings', run: () => { S.selectedEffect = { clip: x.cid, list: x.list, index: x.i }; showTab('media', [c.id]); emit('focusSection', x.list, x.i); } },
      { label: 'Amount', items: [15, 30, 50, 70, 85, 100].map(v => ({ label: `${v}%`, checked: Math.round((x.e.amount ?? .5) * 100) === v,
        run: () => mutate(() => { clip(x.cid)[x.list][x.i].amount = v / 100; }, 'Effect amount') })) },
      { label: 'Copy', run: () => E.copyOneEffect(x.cid, x.list, x.i) },
      { label: 'Remove', danger: true, run: () => E.removeEffect(x.cid, x.list, x.i) },
    ] });
    items.push('-');
  }
  items.push({ label: 'Add video effect', disabled: !pictured(c), panel: effectPicker(c.id, 'video') });
  items.push({ label: 'Add audio effect', disabled: !snd, panel: effectPicker(c.id, 'audio') });
  items.push('-');
  items.push({ label: 'Copy effects', disabled: !applied.length, run: () => E.copyEffects(c.id) });
  items.push({ label: 'Paste effects', disabled: E.clipboardType() !== 'effects', run: () => E.paste() });
  items.push({ label: 'Remove all effects', danger: true, disabled: !applied.length, run: () => E.clearEffects(c.id) });
  return items;
}

function fillFrame(c) {
  const a = asset(c.assetID), p = P();
  if (!a?.width) return;
  const fit = Math.min(p.width / a.width, p.height / a.height), fill = Math.max(p.width / a.width, p.height / a.height);
  mutate(() => { c.transform = { scale: +(fill / fit).toFixed(4), x: 0, y: 0 }; }, 'Fill frame');
}

export function clipMenu(e, c) {
  if (!S.selection.has(c.id)) { S.selection = new Set([c.id]); S.selectedTransition = null; emit('select'); }
  const ids = new Set(S.selection);
  const timed = c.kind === 'video' || c.kind === 'audio';
  const sp = Math.round((c.speed || 1) * 100);
  const under = S.playhead > c.start + 1e-3 && S.playhead < c.start + c.duration - 1e-3;
  const a = asset(c.assetID);
  const many = ids.size > 1;
  const linkedTo = c.linkID && P().clips.some(k => k.id !== c.id && k.linkID === c.linkID);
  showMenu(e, [
    { title: many ? `${ids.size} CLIPS` : clipName(c).toUpperCase().slice(0, 40) },
    { label: 'Cut', key: 'Ctrl+X', run: () => E.cut(ids) },
    { label: 'Copy', key: 'Ctrl+C', run: () => E.copy(ids) },
    { label: 'Paste at playhead', key: 'Ctrl+V', disabled: !E.clipboardType(), run: () => E.paste() },
    { label: 'Duplicate', note: 'A copy right after it', run: () => E.duplicate(ids) },
    '-',
    { label: 'Split at playhead', key: 'S', disabled: !under, run: () => splitAt(linked(ids), S.playhead) },
    { label: 'Delete', key: 'Del', run: () => { deleteClips(ids, false); S.selection.clear(); emit('select'); } },
    { label: 'Ripple delete', key: 'Shift+Del', note: 'Delete and close the gap', run: () => { deleteClips(ids, true); S.selection.clear(); emit('select'); } },
    '-',
    { label: `Speed (${sp}%)`, disabled: !timed || !!c.freeze, items: [
      ...SPEEDS.map(v => ({ label: v === 100 ? 'Normal (100%)' : v < 100 ? `Slow motion ${v}%` : `Faster ${v}%`, checked: sp === v, run: () => E.setClipSpeed(ids, v / 100) })),
      '-', { label: 'Custom…', run: () => { const v = parseFloat(prompt('Speed in percent (5 to 1000)', sp)); if (v >= 5 && v <= 1000) E.setClipSpeed(ids, v / 100); } },
    ] },
    { label: 'Reverse', checked: !!c.reversed, disabled: !timed, run: () => E.toggleReverse(ids) },
    c.kind === 'video' ? { label: 'Freeze frame', checked: !!c.freeze, run: () => E.toggleFreeze(c.id) } : null,
    '-',
    { label: 'Effects', items: () => effectsMenu(c) },
    visual(c) ? { label: `Transition in${c.transitionIn ? ` (${transitionLabel(c.transitionIn.kind)})` : ''}`, items: () => [
      ...transitionItems(c, k => { E.setTransition(c.id, k); if (k) showTab('transitions'); }),
      '-', { label: 'Copy transition', disabled: !c.transitionIn, run: () => E.copyTransition(c.id) },
      { label: 'Paste transition', disabled: E.clipboardType() !== 'transition', run: () => E.paste() },
    ] } : null,
    { label: 'Fades', items: [
      { label: 'Fade in ½ s', run: () => mutate(() => { for (const k of P().clips.filter(x => linked(ids).has(x.id))) { k.fadeIn = .5; clampFades(k); } }, 'Fade') },
      { label: 'Fade in 1 s', run: () => mutate(() => { for (const k of P().clips.filter(x => linked(ids).has(x.id))) { k.fadeIn = 1; clampFades(k); } }, 'Fade') },
      { label: 'Fade out ½ s', run: () => mutate(() => { for (const k of P().clips.filter(x => linked(ids).has(x.id))) { k.fadeOut = .5; clampFades(k); } }, 'Fade') },
      { label: 'Fade out 1 s', run: () => mutate(() => { for (const k of P().clips.filter(x => linked(ids).has(x.id))) { k.fadeOut = 1; clampFades(k); } }, 'Fade') },
      { label: 'No fades', run: () => mutate(() => { for (const k of P().clips.filter(x => linked(ids).has(x.id))) { k.fadeIn = 0; k.fadeOut = 0; } }, 'Fade') },
    ] },
    pictured(c) ? { label: 'Frame', items: [
      { label: 'Fit (whole picture)', run: () => mutate(() => { c.transform = null; }, 'Fit') },
      { label: 'Fill the frame', run: () => fillFrame(c) },
      { label: 'Slow zoom in', run: () => mutate(() => { const t = c.transform || (c.transform = { scale: 1, x: 0, y: 0 }); t.to = { scale: +((t.scale ?? 1) * 1.15).toFixed(4), x: t.x || 0, y: t.y || 0 }; }, 'Zoom') },
      { label: 'Remove move and crop', disabled: !c.transform?.to && !c.transform?.crop, run: () => mutate(() => { if (c.transform) { delete c.transform.to; delete c.transform.crop; } }, 'Frame') },
    ] } : null,
    visual(c) && c.kind !== 'text' ? { label: 'Grade', items: [
      { label: 'Copy grade', key: 'Ctrl+Alt+C', run: () => copyGrade() },
      { label: 'Paste grade', key: 'Ctrl+Alt+V', run: () => pasteGrade() },
      { label: 'Reset grade', disabled: !c.grade, run: () => mutate(() => { c.grade = null; }, 'Grade') },
    ] } : null,
    '-',
    linkedTo ? { label: 'Unlink sound and picture', run: () => E.unlink(ids) } : { label: 'Link selected clips', disabled: ids.size < 2, run: () => E.link(ids) },
    a ? { label: 'Show in Media', run: () => { S.selectedAsset = a.id; S.selection.clear(); S.tab = 'media'; emit('select'); emit('assets'); emit('preview-asset', a.id); } } : null,
    { label: 'Properties', key: 'dbl-click', run: () => showTab('media', [c.id]) },
  ]);
}

function addGeneratedAt(kind, trackID, t) {
  const c = newClip(trackID, kind, snapFrame(t), 3);
  if (kind === 'solid') c.color = { r: .1, g: .1, b: .12, a: 1 };
  if (kind === 'text') { c.fadeIn = .3; c.fadeOut = .3; }
  mutate(q => q.clips.push(c), kind === 'text' ? 'Add text' : 'Add solid');
  S.selection = new Set([c.id]); S.tab = 'media';
  emit('select');
  if (kind === 'text') emit('focusInspector', c);
}

export function laneMenu(e, trackID, t) {
  const kind = trackKind(trackID);
  const p = P();
  const list = kind === 'video' ? p.videoTracks : p.audioTracks;
  const empty = !p.clips.some(c => c.trackID === trackID);
  const after = (all) => p.clips.filter(c => (all || c.trackID === trackID) && c.start >= t - 1e-6).map(c => c.id);
  showMenu(e, [
    { title: `${kind === 'video' ? 'V' : 'A'}${list.findIndex(x => x.id === trackID) + 1} AT ${tc(t)}` },
    { label: 'Paste here', key: 'Ctrl+V', disabled: E.clipboardType() !== 'clips', run: () => { S.target[kind] = trackID; E.paste(t); } },
    { label: 'Close this gap', run: () => closeGap(trackID, t) },
    '-',
    kind === 'video' ? { label: 'Add text here', run: () => addGeneratedAt('text', trackID, t) } : null,
    kind === 'video' ? { label: 'Add colour here', run: () => addGeneratedAt('solid', trackID, t) } : null,
    { label: 'Add marker here', run: () => mutate(q => { (q.markers = q.markers || []).push({ id: uuid(), time: snapFrame(t), name: '', tint: 'yellow' }); }, 'Marker') },
    '-',
    { label: 'Select everything after here on this track', run: () => { S.selection = new Set(after(false)); emit('select'); } },
    { label: 'Select everything after here', run: () => { S.selection = new Set(after(true)); emit('select'); } },
    '-',
    { label: 'Target this track', checked: S.target[kind] === trackID || (!S.target[kind] && list[0].id === trackID), run: () => { S.target[kind] = trackID; emit('change'); } },
    { label: 'Add video track', run: () => addTrack('video') },
    { label: 'Add audio track', run: () => addTrack('audio') },
    { label: 'Delete this track', danger: true, disabled: !empty || list.length < 2, note: 'Only an empty track', run: () => removeEmptyTrack(trackID) },
  ]);
}

export function rulerMenu(e, t) {
  const p = P();
  const near = (p.markers || []).find(m => Math.abs(m.time - t) * S.zoom < 6);
  const io = p.inPoint != null && p.outPoint != null && Math.abs(p.outPoint - p.inPoint) > 1e-3;
  const a = Math.min(p.inPoint ?? 0, p.outPoint ?? 0), b = Math.max(p.inPoint ?? 0, p.outPoint ?? 0);
  showMenu(e, [
    { title: tc(t) },
    { label: 'Move the playhead here', run: () => seek(snapFrame(t)) },
    near ? { label: 'Rename marker…', run: () => { const n = prompt('Marker name', near.name || ''); if (n != null) mutate(() => { near.name = n; }, 'Marker'); } } : null,
    near ? { label: 'Remove marker', danger: true, run: () => mutate(q => { q.markers = q.markers.filter(m => m !== near); }, 'Marker') }
      : { label: 'Add marker here', key: 'M', run: () => mutate(q => { (q.markers = q.markers || []).push({ id: uuid(), time: snapFrame(t), name: '', tint: 'yellow' }); }, 'Marker') },
    '-',
    { label: 'Set in point here', key: 'I', run: () => mutate(q => { q.inPoint = snapFrame(t); }, 'In') },
    { label: 'Set out point here', key: 'O', run: () => mutate(q => { q.outPoint = snapFrame(t); }, 'Out') },
    { label: 'Clear in and out', key: 'Alt+X', disabled: p.inPoint == null && p.outPoint == null, run: () => mutate(q => { q.inPoint = null; q.outPoint = null; }, 'In/out') },
    '-',
    { label: 'Lift in to out', note: 'Clear it, leave the gap', disabled: !io, run: () => E.lift(a, b) },
    { label: 'Extract in to out', note: 'Take it out and close up', disabled: !io, run: () => E.rippleDelete(a, b) },
    '-',
    { label: 'Zoom to fit', key: 'Shift+Z', run: () => emit('zoomFit') },
  ]);
}

export function transitionMenu(e, c) {
  S.selectedTransition = c.id; S.tab = 'transitions';
  emit('select');
  const t = c.transitionIn;
  showMenu(e, [
    { title: transitionLabel(t.kind).toUpperCase() },
    { label: 'Change to', items: () => transitionItems(c, k => E.setTransition(c.id, k)) },
    { label: `Length (${(t.duration || .5).toFixed(2)} s)`, items: [.25, .5, .75, 1, 1.5, 2].map(d => ({ label: `${d} s`, checked: Math.abs((t.duration || .5) - d) < 1e-3,
      run: () => E.setTransition(c.id, t.kind, d) })) },
    '-',
    { label: 'Copy', key: 'Ctrl+C', run: () => E.copyTransition(c.id) },
    { label: 'Paste over it', disabled: E.clipboardType() !== 'transition', run: () => { S.selection = new Set([c.id]); E.paste(); } },
    { label: 'Use at every cut on this track', run: () => E.transitionEveryCut(c.trackID, t.kind, t.duration || .5) },
    { label: 'Make it the default (Ctrl+D)', run: () => mutate(q => { q.defaultTransition = { kind: t.kind, duration: t.duration || .5 }; }, 'Default transition') },
    '-',
    { label: 'Remove', key: 'Del', danger: true, run: () => E.setTransition(c.id, null) },
  ]);
}

export function trackMenu(e, trackID) {
  const t = track(trackID), kind = trackKind(trackID), p = P();
  const list = kind === 'video' ? p.videoTracks : p.audioTracks;
  const empty = !p.clips.some(c => c.trackID === trackID);
  const H = [['Small', 36], ['Medium', null], ['Large', 100], ['Extra large', 160]];
  const setH = (ids, h) => { for (const id of ids) { const x = track(id); if (h == null) delete x.height; else x.height = h; } emit('change'); S.dirty = true; emit('saveState', 'Edited'); };
  showMenu(e, [
    { title: (t.name || `${kind === 'video' ? 'V' : 'A'}${list.indexOf(t) + 1}`).toUpperCase() },
    { label: 'Target this track', note: 'Paste, insert and overwrite go here', checked: S.target[kind] === trackID || (!S.target[kind] && list[0] === t),
      run: () => { S.target[kind] = trackID; emit('change'); } },
    { label: 'Rename…', run: () => { const n = prompt('Track name', t.name || ''); if (n != null) mutate(() => { t.name = n.trim() || null; }, 'Rename track'); } },
    kind === 'video' ? { label: 'Hide', checked: !!t.hidden, run: () => mutate(() => { t.hidden = !t.hidden; }) } : null,
    kind === 'audio' ? { label: 'Mute', checked: !!t.muted, run: () => mutate(() => { t.muted = !t.muted; }) } : null,
    kind === 'audio' ? { label: 'Solo', checked: !!t.solo, run: () => mutate(() => { t.solo = !t.solo; }) } : null,
    { label: 'Lock', checked: !!t.locked, run: () => mutate(() => { t.locked = !t.locked; }) },
    '-',
    { label: 'Height', items: H.map(([n, h]) => ({ label: n, checked: (t.height ?? null) === h, run: () => setH([trackID], h) })) },
    { label: `Height of every ${kind} track`, items: H.map(([n, h]) => ({ label: n, run: () => setH(list.map(x => x.id), h) })) },
    '-',
    { label: 'Add video track', run: () => addTrack('video') },
    { label: 'Add audio track', run: () => addTrack('audio') },
    { label: 'Delete this track', danger: true, disabled: !empty || list.length < 2, note: 'Only an empty track', run: () => removeEmptyTrack(trackID) },
  ]);
}

export function mediaMenu(e, a) {
  const marks = S.sourceMarks.get(a.id);
  showMenu(e, [
    { title: a.name.toUpperCase().slice(0, 40) },
    { label: 'Preview', run: () => emit('preview-asset', a.id) },
    { label: 'Overwrite at playhead', key: '.', note: 'On the targeted tracks', run: () => E.editFromMedia(a.id, 'overwrite') },
    { label: 'Insert at playhead', key: ',', note: 'Pushes later clips along', run: () => E.editFromMedia(a.id, 'insert') },
    { label: 'Add to the end', key: 'E', run: () => E.appendMedia(a.id) },
    marks ? { label: 'Clear its in and out marks', run: () => { S.sourceMarks.delete(a.id); emit('marks', a.id); } } : null,
    '-',
    { label: 'Details', run: () => { S.selectedAsset = a.id; S.selection.clear(); S.tab = 'media'; emit('select'); emit('assets'); } },
    { label: 'Study again', note: 'Transcript, tags and shots', run: async () => { try { await fetch(`/api/media/${S.pid}/${a.id}/study`, { method: 'POST' }); toast('Queued again'); } catch (err) { toast(err.message); } } },
    '-',
    { label: 'Remove from project', danger: true, run: () => E.removeAsset(a.id) },
  ]);
}
