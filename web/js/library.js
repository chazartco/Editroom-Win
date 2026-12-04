// The media library: thumbnails (sized to taste, scrubbed by hovering), what's still being studied, search by what's in a
// clip or what's said, import, and a preview player with in and out marks (Premiere's source monitor).
import { S, P, on, emit, asset, placeAsset, duration, mmss, mutate, targetTrack } from './state.js';
import { api, el, toast } from './api.js';
import { seek } from './viewer.js';
import { mediaMenu } from './menus.js';
import * as E from './edit.js';

const grid = document.getElementById('mediaGrid');
const search = document.getElementById('search');
let results = null; // search hits by asset id

const JOBS = { proxy: 'copy', transcript: 'speech', tags: 'tags', analysis: 'shots', beats: 'beat' };

function chips(a) {
  const out = [];
  for (const [k, label] of Object.entries(JOBS)) {
    const s = a.status?.[k];
    if (s === 'waiting' || s === 'working') out.push(el('span', { class: 'chip work', title: `${label}: ${s}` }, label + (s === 'working' ? '…' : '')));
    else if (s === 'failed') out.push(el('span', { class: 'chip fail', title: `${label} failed` }, label + ' ✕'));
  }
  return out;
}

export function render() {
  const p = P();
  if (!p) return;
  grid.innerHTML = '';
  let list = p.assets;
  if (results) list = list.filter(a => results.has(a.id));
  if (!list.length) {
    grid.append(el('div', { class: 'dim', style: { gridColumn: '1 / -1', lineHeight: 1.6, padding: '8px 2px' } },
      results ? 'Nothing matches.' : 'No media yet. Import a folder (⇩), upload files (⇪), or drop files here.'));
    return;
  }
  for (const a of list) {
    const thumb = el('div', { class: `thumb ${a.kind === 'audio' ? 'audio' : ''}` });
    const poster = a.status?.poster === 'ready' || a.kind === 'image' ? `url(/api/media/${S.pid}/${a.id}/poster)` : '';
    if (a.kind === 'audio') thumb.textContent = '♫';
    else if (poster) thumb.style.backgroundImage = poster;
    if (a.kind !== 'image') thumb.append(el('span', { class: 'dur' }, mmss(a.duration)));
    thumb.append(el('div', { class: 'chips' }, chips(a)));
    const m = S.sourceMarks.get(a.id);
    if (m && a.duration > 0 && a.kind !== 'image') {
      const i = (m.in ?? 0) / a.duration, o = (m.out ?? a.duration) / a.duration;
      thumb.append(el('div', { class: 'marks', title: 'Marked: only this part goes on the timeline' }, el('i', { style: { left: `${i * 100}%`, width: `${Math.max(1, (o - i) * 100)}%` } })));
    }
    // Hovering a video's thumbnail scrubs through it (its filmstrip).
    if (a.kind === 'video' && a.status?.strip === 'ready') {
      const strip = `url(/api/media/${S.pid}/${a.id}/strip)`;
      thumb.addEventListener('mousemove', e => {
        const b = thumb.getBoundingClientRect(), k = Math.max(0, Math.min(39, Math.floor((e.clientX - b.left) / b.width * 40)));
        thumb.style.backgroundImage = strip; thumb.style.backgroundSize = '4000% 100%'; thumb.style.backgroundPosition = `${k / 39 * 100}% 0`;
      });
      thumb.addEventListener('mouseleave', () => { thumb.style.backgroundImage = poster; thumb.style.backgroundSize = ''; thumb.style.backgroundPosition = ''; });
    }
    const hit = results?.get(a.id);
    const why = hit ? (hit.by === 'said' && hit.said?.[0] ? `“${hit.said[0].context}”` : hit.by === 'shows' ? 'shows ' + (hit.shows || []).slice(0, 3).join(', ') : '') : '';
    const card = el('div', {
      class: `asset ${S.selectedAsset === a.id ? 'sel' : ''} ${a.missing ? 'missing' : ''} ${cur === a.id ? 'previewing' : ''}`, draggable: 'true',
      title: `${a.name}\n${a.kind} ${a.width ? `${a.width}×${a.height}` : ''} ${a.fps ? a.fps + ' fps' : ''}\nClick to preview · double-click to add at the playhead · right-click for more`,
      ondragstart: e => { window.__dragAsset = a.id; e.dataTransfer.setData('text/plain', a.name); e.dataTransfer.effectAllowed = 'copy'; },
      ondragend: () => { setTimeout(() => { window.__dragAsset = null; }, 50); },
      onclick: () => { S.selectedAsset = a.id; S.selection.clear(); emit('select'); openPreview(a.id); render(); },
      ondblclick: () => addAtPlayhead(a, hit),
      oncontextmenu: e => { e.preventDefault(); S.selectedAsset = a.id; S.selection.clear(); emit('select'); render(); mediaMenu(e, a); },
    }, thumb, el('div', { class: 'name' }, a.name), why ? el('div', { class: 'why' }, why) : null);
    grid.append(card);
  }
}

function addAtPlayhead(a, hit) {
  const track = a.kind === 'audio' ? targetTrack('audio').id : targetTrack('video').id;
  const made = placeAsset(a, track, S.playhead, { audioTrackID: targetTrack('audio').id });
  // From a search for something said or shown: start the clip there.
  const t = hit?.times?.[0];
  if (t != null && a.kind === 'video') {
    mutate(() => {
      for (const c of made) {
        c.sourceStart = Math.max(0, Math.min(a.duration - 1, t - .5));
        c.duration = Math.min(c.duration, a.duration - c.sourceStart);
      }
    });
  }
}

let timer = null;
search.addEventListener('input', () => {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const q = search.value.trim();
    if (!q) { results = null; render(); return; }
    try {
      const hits = await api.get(`/api/projects/${S.pid}/search?q=${encodeURIComponent(q)}`);
      results = new Map(hits.map(h => [h.id, h]));
    } catch { results = new Map(); }
    render();
  }, 180);
});

export function updateStatus(path, job, state) {
  const p = P();
  if (!p) return false;
  let hit = false;
  for (const a of p.assets) if (a.path === path) {
    a.status = a.status || {};
    a.status[job] = state;
    hit = true;
  }
  if (hit) render();
  return hit;
}

// ------------------------------------------------------------- Import

export async function importDialog() {
  const sheet = document.getElementById('sheet');
  const modal = document.getElementById('modal');
  let cur = null, picked = new Set();
  const list = el('div', { class: 'browser' });
  const crumbs = el('div', { class: 'crumbs' });
  const go = async path => {
    try {
      const d = await api.get('/api/browse' + (path ? `?path=${encodeURIComponent(path)}` : ''));
      cur = d.path; picked = new Set();
      crumbs.textContent = d.path || 'Media folders (set them in Settings)';
      list.innerHTML = '';
      if (d.path) list.append(el('div', { onclick: () => go(d.parent) }, '⬑  Up'));
      for (const x of d.dirs) list.append(el('div', { ondblclick: () => go(x.path), onclick: () => go(x.path) }, '📁  ' + x.name));
      for (const f of d.files) {
        const row = el('div', { class: 'file', onclick: () => { row.classList.toggle('on'); row.classList.contains('on') ? picked.add(f.path) : picked.delete(f.path); } },
          el('span', {}, (f.kind === 'video' ? '🎞  ' : f.kind === 'audio' ? '♫  ' : '🖼  ') + f.name), el('span', {}, (f.size / 1e6).toFixed(1) + ' MB'));
        list.append(row);
      }
    } catch (e) { toast(e.message); }
  };
  const close = () => modal.classList.add('hidden');
  const doImport = async all => {
    if (!cur) return toast('Open a folder first');
    const body = all ? { folder: cur } : { paths: [...picked] };
    if (!all && !picked.size) return toast('Pick files, or import the whole folder');
    close();
    toast('Importing…');
    const r = await api.post(`/api/projects/${S.pid}/import`, body);
    added(r);
  };
  sheet.innerHTML = '';
  sheet.append(el('h2', {}, 'Import media'),
    el('p', { class: 'note' }, 'Files stay where they are; the server reads them in place. Folders on another machine? Run the server there (see README), or upload instead.'),
    crumbs, list,
    el('div', { class: 'foot' }, el('button', { onclick: close }, 'Cancel'),
      el('button', { onclick: () => doImport(true) }, 'Import whole folder'),
      el('button', { class: 'pill primary', onclick: () => doImport(false) }, 'Import selected')));
  modal.classList.remove('hidden');
  go(null);
}

export function added(r) {
  const p = P();
  for (const a of r.added || []) if (!p.assets.some(x => x.id === a.id)) p.assets.push(a);
  if (r.modified) p.modified = r.modified;  // this copy now includes them (see save)
  if (r.errors?.length) toast(r.errors.join(' · '), 6000);
  else if (r.added?.length) toast(`Added ${r.added.length} file${r.added.length > 1 ? 's' : ''}. Transcripts, tags and shot analysis run in the background.`);
  render();
  emit('assets');
}

export async function upload(files) {
  if (!files.length) return;
  toast(`Uploading ${files.length} file(s)…`, 60000);
  try {
    const r = await api.upload(`/api/projects/${S.pid}/upload`, files, f => toast(`Uploading… ${Math.round(f * 100)}%`, 60000));
    added(r);
  } catch (e) { toast('Upload failed: ' + e.message, 6000); }
}

// ------------------------------------------------------------- The preview player (source monitor)

const $ = id => document.getElementById(id);
const mon = $('srcMon'), vid = $('srcVideo'), img = $('srcImage'), aud = $('srcAudio'), bar = $('srcBar');
let cur = null, overMon = false;

function fmt(t) { t = Math.max(0, t || 0); return `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`; }
const marks = () => S.sourceMarks.get(cur) || {};

export function openPreview(aid) {
  const a = asset(aid);
  if (!a) return;
  const same = cur === aid;
  cur = aid;
  mon.classList.remove('hidden');
  $('srcName').textContent = a.name;
  const url = `/api/media/${S.pid}/${a.id}/file`;
  img.hidden = a.kind !== 'image'; vid.hidden = a.kind !== 'video'; aud.hidden = a.kind !== 'audio';
  if (a.kind === 'image') { vid.pause(); vid.removeAttribute('src'); img.src = url; }
  else if (a.needsProxy && a.status?.proxy !== 'ready') {
    vid.pause(); vid.removeAttribute('src'); vid.hidden = true; aud.hidden = false; aud.textContent = 'Making a browser copy…';
  } else {
    aud.textContent = '♫';
    if (!same || !vid.getAttribute('src')) { vid.src = url; vid.currentTime = marks().in ?? 0; }
  }
  for (const b of ['srcPlay', 'srcIn', 'srcOut', 'srcClear']) $(b).disabled = a.kind === 'image';
  paintBar();
  render();
}

function closePreview() {
  vid.pause(); vid.removeAttribute('src'); vid.load();
  cur = null;
  mon.classList.add('hidden');
  render();
}

function paintBar() {
  const a = asset(cur);
  if (!a || mon.classList.contains('hidden')) return;
  const dpr = devicePixelRatio || 1, W = Math.max(10, bar.clientWidth), H = 22;
  bar.width = W * dpr; bar.height = H * dpr;
  const g = bar.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = '#1a1a1a'; g.fillRect(0, 0, W, H);
  const d = a.kind === 'image' ? 1 : Math.max(.01, a.duration), m = marks();
  const i = (m.in ?? 0) / d, o = (m.out ?? d) / d;
  g.fillStyle = m.in != null || m.out != null ? 'rgba(242,193,78,.35)' : 'rgba(255,255,255,.08)';
  g.fillRect(i * W, 4, (o - i) * W, H - 8);
  g.fillStyle = '#f2c14e';
  if (m.in != null) g.fillRect(i * W, 2, 2, H - 4);
  if (m.out != null) g.fillRect(o * W - 2, 2, 2, H - 4);
  if (a.kind !== 'image') {
    const x = (vid.currentTime || 0) / d * W;
    g.fillStyle = '#ff4a1c'; g.fillRect(x - 1, 0, 2, H);
  }
  const [from, len] = E.sourceRange(a);
  $('srcTime').textContent = a.kind === 'image' ? 'photo' : `${fmt(vid.currentTime)} / ${fmt(a.duration)}${m.in != null || m.out != null ? ` · uses ${fmt(len)}` : ''}`;
  $('srcPlay').textContent = vid.paused ? '▶' : '❚❚';
}

function setMark(which) {
  const a = asset(cur);
  if (!a || a.kind === 'image') return;
  const m = { ...marks() }, t = vid.currentTime || 0;
  m[which] = t;
  if (m.in != null && m.out != null && m.out <= m.in) { if (which === 'in') m.out = null; else m.in = null; }
  S.sourceMarks.set(cur, m);
  emit('marks', cur);
}

function seekBar(e) {
  const a = asset(cur);
  if (!a || a.kind === 'image' || !vid.getAttribute('src')) return;
  const b = bar.getBoundingClientRect();
  vid.currentTime = Math.max(0, Math.min(a.duration, (e.clientX - b.left) / b.width * a.duration));
  paintBar();
}

function initPreview() {
  vid.addEventListener('timeupdate', paintBar);
  vid.addEventListener('play', paintBar);
  vid.addEventListener('pause', paintBar);
  vid.addEventListener('loadedmetadata', paintBar);
  // Stop at the out mark, as a source monitor does.
  vid.addEventListener('timeupdate', () => { const m = marks(); if (m.out != null && !vid.paused && vid.currentTime >= m.out) { vid.pause(); vid.currentTime = m.out; } });
  bar.addEventListener('mousedown', e => {
    seekBar(e);
    const move = ev => seekBar(ev);
    const up = () => { removeEventListener('mousemove', move); removeEventListener('mouseup', up); };
    addEventListener('mousemove', move); addEventListener('mouseup', up);
  });
  const toggle = () => {
    if (!vid.getAttribute('src')) return;
    if (vid.paused) {
      const m = marks();
      if (m.out != null && vid.currentTime >= m.out - .05) vid.currentTime = m.in ?? 0;
      vid.play().catch(() => {});
    } else vid.pause();
  };
  $('srcPlay').onclick = toggle;
  vid.onclick = toggle;
  $('srcIn').onclick = () => setMark('in');
  $('srcOut').onclick = () => setMark('out');
  $('srcClear').onclick = () => { S.sourceMarks.delete(cur); emit('marks', cur); };
  $('srcInsert').onclick = () => cur && E.editFromMedia(cur, 'insert');
  $('srcOver').onclick = () => cur && E.editFromMedia(cur, 'overwrite');
  $('srcClose').onclick = closePreview;
  const drag = $('srcDrag');
  drag.addEventListener('dragstart', e => { if (!cur) return e.preventDefault(); window.__dragAsset = cur; e.dataTransfer.setData('text/plain', asset(cur)?.name || ''); e.dataTransfer.effectAllowed = 'copy'; });
  drag.addEventListener('dragend', () => { setTimeout(() => { window.__dragAsset = null; }, 50); });
  mon.addEventListener('mouseenter', () => { overMon = true; });
  mon.addEventListener('mouseleave', () => { overMon = false; });
  // With the mouse over the preview, its keys: Space play, I / O marks, arrows a frame (Shift: a second).
  addEventListener('keydown', e => {
    if (!overMon || !cur || e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = e.target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    const k = e.key.toLowerCase();
    const step = (e.shiftKey ? 1 : 1 / 30) * (k === 'arrowleft' ? -1 : 1);
    const run = { ' ': toggle, i: () => setMark('in'), o: () => setMark('out'),
      arrowleft: () => { vid.currentTime = Math.max(0, vid.currentTime + step); }, arrowright: () => { vid.currentTime = vid.currentTime + step; } }[k];
    if (!run) return;
    e.preventDefault(); e.stopImmediatePropagation();
    run();
  }, true);
  // The preview's height: drag the line under it.
  let h = +(localStorage.getItem('editroom.srcH') || 0);
  if (h) mon.style.setProperty('--srcH', h + 'px');
  const split = $('splitSrc');
  split.addEventListener('mousedown', e => {
    e.preventDefault();
    const y0 = e.clientY, h0 = mon.querySelector('.srcScreen').getBoundingClientRect().height;
    split.classList.add('drag'); document.body.classList.add('resizing-row');
    const move = ev => { h = Math.round(Math.max(80, Math.min(innerHeight * .6, h0 + ev.clientY - y0))); mon.style.setProperty('--srcH', h + 'px'); paintBar(); };
    const up = () => { split.classList.remove('drag'); document.body.classList.remove('resizing-row'); removeEventListener('mousemove', move); removeEventListener('mouseup', up);
      try { localStorage.setItem('editroom.srcH', String(h)); } catch {} };
    addEventListener('mousemove', move); addEventListener('mouseup', up);
  });
  split.addEventListener('dblclick', () => { mon.style.removeProperty('--srcH'); try { localStorage.removeItem('editroom.srcH'); } catch {} paintBar(); });
  new ResizeObserver(paintBar).observe(bar);
  // Thumbnail size.
  const size = $('thumbSize'), media = $('media');
  const setSize = v => { media.style.setProperty('--thumb', v + 'px'); };
  size.value = localStorage.getItem('editroom.thumb') || 120;
  setSize(size.value);
  size.addEventListener('input', () => { setSize(size.value); try { localStorage.setItem('editroom.thumb', size.value); } catch {} });
  on('preview-asset', openPreview);
  on('marks', id => { if (id === cur) paintBar(); render(); });
  on('project', () => { if (cur) closePreview(); });
}

export const previewing = () => cur;
export const overPreview = () => overMon;

export function init() {
  initPreview();
  on('assets', render);
  const panel = document.getElementById('media');
  panel.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); panel.classList.add('drag'); } });
  panel.addEventListener('dragleave', e => { if (!panel.contains(e.relatedTarget)) panel.classList.remove('drag'); });
  panel.addEventListener('drop', e => { e.preventDefault(); panel.classList.remove('drag'); upload([...e.dataTransfer.files]); });
  document.getElementById('uploadInput').addEventListener('change', e => { upload([...e.target.files]); e.target.value = ''; });
  document.getElementById('importBtn').addEventListener('click', importDialog);
}
