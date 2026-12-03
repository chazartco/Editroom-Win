// Wiring: opening a project, the top bar, transport, keys, and live updates from the server.
import { S, P, on, emit, mutate, undo, redo, save, duration, tc, fps, snapFrame, splitAt, deleteClips, linked, newClip,
  asset, placeAsset, uuid, clip } from './state.js';
import { api, events, toast, el } from './api.js';
import * as viewer from './viewer.js';
import * as timeline from './timeline.js';
import * as library from './library.js';
import * as inspector from './inspector.js';
import * as magic from './magic.js';
import * as keys from './keys.js';
import * as layout from './layout.js';
import { exportDialog, exportEvent, settingsDialog, projectsDialog, describe, setupLine, setupEvent } from './dialogs.js';
import * as E from './edit.js';
import { closeMenus } from './menu.js';
import './catalog.js';

const $ = id => document.getElementById(id);

async function open(pid) {
  await save();
  const p = await api.get(`/api/projects/${pid}`);
  S.project = p; S.pid = pid;
  S.undo = []; S.redo = []; S.selection = new Set(); S.selectedAsset = null; S.playhead = 0; S.scroll = 0; S.vscroll = 0;
  S.target = { video: null, audio: null }; S.selectedTransition = null; S.selectedEffect = null; S.sourceMarks = new Map();
  localStorage.setItem('editroom.project', pid);
  $('projectName').textContent = p.name;
  emit('project');
  library.render();
  inspector.render();
  timeline.resize();
  timeline.zoomToFit();
  updateTime();
}

async function boot() {
  viewer.init(); timeline.init(); library.init(); magic.init();
  await inspector.init();
  let pid = localStorage.getItem('editroom.project');
  const list = await api.get('/api/projects');
  if (!pid || !list.some(p => p.id === pid)) pid = list[0]?.id;
  if (!pid) pid = (await api.post('/api/projects', { name: 'My first edit' })).id;
  await open(pid);
  gpuBadge();
  events(onEvent);
}

let sysInfo = null;
async function gpuBadge() {
  const b = $('gpuBadge');
  try { sysInfo = await api.get('/api/system'); } catch { b.textContent = 'server?'; return; }
  paintBadge(sysInfo.setup);
  b.onclick = settingsDialog;
}

function paintBadge(st) {
  const b = $('gpuBadge');
  if (!sysInfo) return;
  const gpu = sysInfo.gpus[0]?.name?.replace('NVIDIA ', '').replace('GeForce ', '');
  const hw = gpu ? `${gpu}${sysInfo.nvenc ? ' · NVENC' : ''}` : 'CPU only';
  const busy = st && ['searching', 'pulling', 'warming'].includes(st.step);
  b.textContent = busy ? `${hw} · ${setupLine(st)}` : st?.step === 'ready' ? `${hw} · ${st.model}` : st?.step === 'none' ? `${hw} · no Ollama yet` : hw;
  b.classList.toggle('gpu', !!gpu);
  b.classList.toggle('busy', !!busy);
  b.title = describe(sysInfo) + (st ? '\n' + setupLine(st) : '');
}

function onEvent(m) {
  if (m.type === 'job') {
    if (library.updateStatus(m.path, m.job, m.state)) {
      if (m.state === 'ready') {
        const a = P().assets.find(x => x.path === m.path);
        if (a) {
          if (['strip', 'wave', 'poster'].includes(m.job)) timeline.refreshAsset(a.id);
          if (m.job === 'proxy') viewer.redraw();
          if (S.selectedAsset === a.id && ['transcript', 'tags', 'analysis', 'beats'].includes(m.job)) inspector.render();
        }
      }
    }
  } else if (m.type === 'export') exportEvent(m);
  else if (m.type === 'setup') {
    if (sysInfo) sysInfo.setup = m;
    paintBadge(m);
    setupEvent(m);
    emit('setup', m);
    if (m.step === 'ready') api.get('/api/system').then(s => { sysInfo = s; paintBadge(s.setup); }).catch(() => {});
  }
  else if (m.type === 'magic' && m.project === S.pid) emit('magicStatus', m.status);
  else if (m.type === 'project' && m.project === S.pid) {
    // An agent (Claude over MCP) changed the project: load it as one undo step.
    api.get(`/api/projects/${S.pid}`).then(p => {
      S.undo.push(JSON.stringify(P())); S.redo = [];
      S.project = p;
      emit('change'); library.render();
      if (m.said) toast(`Claude: ${m.said}`, 6000);
    });
  }
}

function updateTime() {
  $('timecode').textContent = tc(S.playhead);
  $('duration').textContent = '/ ' + tc(duration());
}

// ------------------------------------------------------------- Transport and tools

$('playBtn').onclick = () => viewer.play();
$('toStart').onclick = () => viewer.seek(0);
$('toEnd').onclick = () => viewer.seek(duration());
$('stepBack').onclick = () => viewer.seek(Math.max(0, snapFrame(S.playhead - 1 / fps())));
$('stepFwd').onclick = () => viewer.seek(snapFrame(S.playhead + 1 / fps()));
$('loopBtn').onclick = e => { S.loop = !S.loop; e.currentTarget.classList.toggle('on', S.loop); };
$('previewQuality').onchange = e => viewer.setQuality(+e.target.value);
$('fullBtn').onclick = () => $('viewer').requestFullscreen?.();
$('undoBtn').onclick = undo;
$('redoBtn').onclick = redo;
$('exportBtn').onclick = exportDialog;
$('settingsBtn').onclick = settingsDialog;
$('projectsBtn').onclick = () => projectsDialog(open);
$('selectTool').onclick = () => setTool('select');
$('bladeTool').onclick = () => setTool('blade');
$('splitBtn').onclick = split;
$('deleteBtn').onclick = () => del(false);
$('markerBtn').onclick = marker;
$('snapBtn').onclick = e => { S.snap = !S.snap; e.currentTarget.classList.toggle('on', S.snap); };
$('rippleBtn').onclick = e => { S.ripple = !S.ripple; e.currentTarget.classList.toggle('on', S.ripple); };
$('zoomFit').onclick = timeline.zoomToFit;
$('addTextBtn').onclick = () => addGenerated('text');
$('addSolidBtn').onclick = () => addGenerated('solid');
$('projectName').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); } e.stopPropagation(); });
$('projectName').addEventListener('blur', e => { const n = e.target.textContent.trim() || 'Untitled'; mutate(p => { p.name = n; }); });

function setTool(t) {
  S.tool = t;
  $('selectTool').classList.toggle('on', t === 'select');
  $('bladeTool').classList.toggle('on', t === 'blade');
}

function split() {
  // The selected clips, or everything under the playhead when nothing is selected.
  const t = S.playhead;
  let ids = S.selection.size ? linked(S.selection) : new Set(P().clips.filter(c => t > c.start && t < c.start + c.duration).map(c => c.id));
  splitAt(ids, t);
}

function del(ripple) {
  // A picked transition (and no clips): take the transition out.
  if (!S.selection.size && S.selectedTransition) { E.setTransition(S.selectedTransition, null); return; }
  if (!S.selection.size) return;
  deleteClips(S.selection, ripple || S.ripple);
  S.selection.clear();
  emit('select');
}

function marker() {
  mutate(p => {
    p.markers = p.markers || [];
    const near = p.markers.find(m => Math.abs(m.time - S.playhead) < .5 / fps());
    if (near) p.markers = p.markers.filter(m => m !== near);
    else p.markers.push({ id: uuid(), time: S.playhead, name: '', tint: 'yellow' });
  });
}

function addGenerated(kind) {
  const p = P();
  const tid = p.videoTracks[Math.min(1, p.videoTracks.length - 1)].id;
  const c = newClip(tid, kind, snapFrame(S.playhead), 3);
  if (kind === 'solid') c.color = { r: .1, g: .1, b: .12, a: 1 };
  if (kind === 'text') { c.fadeIn = .3; c.fadeOut = .3; }
  mutate(q => q.clips.push(c));
  S.selection = new Set([c.id]);
  emit('select');
  if (kind === 'text') emit('focusInspector', c);
}

// J/K/L: back, stop, forward (repeat L for faster).
let shuttle = 0, shuttleTimer = null;
function jkl(dir) {
  if (dir === 0) { shuttle = 0; clearInterval(shuttleTimer); if (S.playing) viewer.pause(); return; }
  if (dir > 0 && shuttle <= 0 && !S.playing) { shuttle = 1; viewer.play(); return; }
  shuttle = dir > 0 ? Math.min(8, Math.max(1, shuttle) * 2) : Math.max(-8, Math.min(-1, shuttle) * 2);
  if (S.playing) viewer.pause();
  clearInterval(shuttleTimer);
  shuttleTimer = setInterval(() => {
    const t = S.playhead + shuttle / 30;
    if (t <= 0 || t >= duration()) { jkl(0); return; }
    viewer.seek(t);
  }, 1000 / 30);
}

// Shortcuts: each action with its default key; Settings › Keyboard shortcuts changes them (kept in this browser).
const editPoints = () => [0, duration(), ...P().clips.flatMap(c => [c.start, c.start + c.duration]), ...(P().markers || []).map(m => m.time)]
  .sort((a, b) => a - b);
const appendSelected = () => { if (S.selectedAsset) E.appendMedia(S.selectedAsset); };
// Insert and overwrite take the file in the media preview (or the one selected in MEDIA).
const fromMedia = mode => {
  const id = library.previewing() || S.selectedAsset;
  if (!id) return toast('Pick a file in MEDIA first (its in and out marks are used if set)');
  E.editFromMedia(id, mode);
};
keys.register([
  { id: 'play', label: 'Play / pause', key: 'Space', run: () => viewer.play() },
  { id: 'undo', label: 'Undo', key: 'Ctrl+Z', run: () => undo() },
  { id: 'redo', label: 'Redo', key: 'Ctrl+Shift+Z', run: () => redo() },
  { id: 'redo2', label: 'Redo (second key)', key: 'Ctrl+Y', run: () => redo() },
  { id: 'save', label: 'Save', key: 'Ctrl+S', run: () => save() },
  { id: 'magic', label: 'Magic', key: 'Ctrl+K', run: () => magic.toggle() },
  { id: 'export', label: 'Export', key: 'Ctrl+E', run: () => exportDialog() },
  { id: 'selectAll', label: 'Select all clips', key: 'Ctrl+A', run: () => { S.selection = new Set(P().clips.map(c => c.id)); emit('select'); } },
  { id: 'copyGrade', label: 'Copy grade', key: 'Ctrl+Alt+C', run: () => inspector.copyGrade() },
  { id: 'pasteGrade', label: 'Paste grade', key: 'Ctrl+Alt+V', run: () => inspector.pasteGrade() },
  { id: 'split', label: 'Split at the playhead', key: 'S', run: () => split() },
  { id: 'split2', label: 'Split (second key)', key: 'Ctrl+B', run: () => split() },
  { id: 'delete', label: 'Delete', key: 'Delete', run: () => del(false) },
  { id: 'delete2', label: 'Delete (second key)', key: 'Backspace', run: () => del(false) },
  { id: 'ripple', label: 'Ripple delete (close the gap)', key: 'Shift+Delete', run: () => del(true) },
  { id: 'ripple2', label: 'Ripple delete (second key)', key: 'Shift+Backspace', run: () => del(true) },
  { id: 'blade', label: 'Blade tool', key: 'B', run: () => setTool('blade') },
  { id: 'select', label: 'Select tool', key: 'A', run: () => setTool('select') },
  { id: 'marker', label: 'Marker', key: 'M', run: () => marker() },
  { id: 'snap', label: 'Snap on / off', key: 'N', run: () => $('snapBtn').click() },
  { id: 'in', label: 'Set in point', key: 'I', run: () => mutate(p => { p.inPoint = S.playhead; }) },
  { id: 'out', label: 'Set out point', key: 'O', run: () => mutate(p => { p.outPoint = S.playhead; }) },
  { id: 'clearInOut', label: 'Clear in and out', key: 'Alt+X', run: () => mutate(p => { p.inPoint = null; p.outPoint = null; }) },
  { id: 'back', label: 'Play backwards (J)', key: 'J', run: () => jkl(-1) },
  { id: 'stop', label: 'Stop (K)', key: 'K', run: () => jkl(0) },
  { id: 'forward', label: 'Play forwards, faster each press (L)', key: 'L', run: () => jkl(1) },
  { id: 'frameBack', label: 'Back one frame', key: 'ArrowLeft', run: () => viewer.seek(Math.max(0, snapFrame(S.playhead - 1 / fps()))) },
  { id: 'frameFwd', label: 'Forward one frame', key: 'ArrowRight', run: () => viewer.seek(snapFrame(S.playhead + 1 / fps())) },
  { id: 'secBack', label: 'Back one second', key: 'Shift+ArrowLeft', run: () => viewer.seek(Math.max(0, snapFrame(S.playhead - 1))) },
  { id: 'secFwd', label: 'Forward one second', key: 'Shift+ArrowRight', run: () => viewer.seek(snapFrame(S.playhead + 1)) },
  { id: 'prevEdit', label: 'Previous edit', key: 'ArrowUp', run: () => { const t = [...editPoints()].reverse().find(x => x < S.playhead - 1e-4); if (t != null) viewer.seek(t); } },
  { id: 'nextEdit', label: 'Next edit', key: 'ArrowDown', run: () => { const t = editPoints().find(x => x > S.playhead + 1e-4); if (t != null) viewer.seek(t); } },
  { id: 'home', label: 'Go to the start', key: 'Home', run: () => viewer.seek(0) },
  { id: 'end', label: 'Go to the end', key: 'End', run: () => viewer.seek(duration()) },
  { id: 'append', label: 'Add the selected media at the end', key: 'E', run: () => appendSelected() },
  { id: 'zoomFit', label: 'Zoom the timeline to fit', key: 'Shift+Z', run: () => timeline.zoomToFit() },
  { id: 'zoomIn', label: 'Zoom the timeline in', key: '=', run: () => { S.zoom = Math.min(2000, S.zoom * 1.4); timeline.draw(); } },
  { id: 'zoomIn2', label: 'Zoom in (second key)', key: '+', run: () => { S.zoom = Math.min(2000, S.zoom * 1.4); timeline.draw(); } },
  { id: 'zoomOut', label: 'Zoom the timeline out', key: '-', run: () => { S.zoom = Math.max(2, S.zoom / 1.4); timeline.draw(); } },
  { id: 'copy', label: 'Copy (clips, or the picked transition)', key: 'Ctrl+C', run: () => E.copy() },
  { id: 'cut', label: 'Cut', key: 'Ctrl+X', run: () => E.cut() },
  { id: 'paste', label: 'Paste at the playhead (targeted tracks)', key: 'Ctrl+V', run: () => E.paste() },
  { id: 'duplicate', label: 'Duplicate the selected clips', key: 'Ctrl+Shift+D', run: () => E.duplicate() },
  { id: 'defaultTransition', label: 'Add the default transition', key: 'Ctrl+D', run: () => E.applyDefaultTransition() },
  { id: 'nudgeBack', label: 'Nudge the selection a frame earlier', key: 'Alt+ArrowLeft', run: () => E.nudge(-1) },
  { id: 'nudgeFwd', label: 'Nudge the selection a frame later', key: 'Alt+ArrowRight', run: () => E.nudge(1) },
  { id: 'nudgeBack5', label: 'Nudge five frames earlier', key: 'Alt+Shift+ArrowLeft', run: () => E.nudge(-5) },
  { id: 'nudgeFwd5', label: 'Nudge five frames later', key: 'Alt+Shift+ArrowRight', run: () => E.nudge(5) },
  { id: 'rippleHead', label: 'Ripple trim the start to the playhead (Q)', key: 'Q', run: () => E.rippleTrim('head') },
  { id: 'rippleTail', label: 'Ripple trim the end to the playhead (W)', key: 'W', run: () => E.rippleTrim('tail') },
  { id: 'markClip', label: 'Mark the clip under the playhead (in and out)', key: 'X', run: () => E.markClip() },
  { id: 'insert', label: 'Insert the previewed file at the playhead', key: ',', run: () => fromMedia('insert') },
  { id: 'overwrite', label: 'Overwrite with the previewed file at the playhead', key: '.', run: () => fromMedia('overwrite') },
  { id: 'escape', label: 'Clear the selection / close', key: 'Escape', run: () => { S.selection.clear(); S.selectedTransition = null; emit('select'); closeMenus(); magic.toggle(false); document.getElementById('modal').classList.add('hidden'); } },
]);

document.addEventListener('keydown', e => {
  if (!P() || window.__capturingKey) return;
  const tag = e.target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target.isContentEditable) return;
  const a = keys.lookup(e);
  if (!a) return;
  e.preventDefault();
  a.run(e);
});

on('playhead', updateTime);
on('change', () => { updateTime(); viewer.redraw(); });
on('preview', viewer.redraw);
on('playing', p => { $('playBtn').textContent = p ? '❚❚' : '▶'; });
on('saveState', s => { $('saveState').textContent = s; });
on('project-shape', () => viewer.resize());
on('change', () => {
  const p = P();
  const c = $('screen');
  if (Math.abs(c.width / c.height - p.width / p.height) > .01) viewer.resize();
});
window.addEventListener('beforeunload', () => { if (S.dirty) save(); });

layout.init();
boot().catch(e => { console.error(e); toast('Could not start: ' + e.message, 10000); });
