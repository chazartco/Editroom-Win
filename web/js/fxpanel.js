// The Effects and Transitions tabs: cards to drag onto clips (effects) and cuts (transitions), grouped and collapsible,
// with whatever is picked shown on top to adjust. Transition cards show the move from a blue shot to a green one.
import { S, P, emit, mutate, clip, clipName, tc } from './state.js';
import { el, toast } from './api.js';
import { row, section } from './controls.js';
import { CAT, effectImg, effectLabel, audioLabel, transitionLabel, AUDIO_ICONS, EXPORT_ONLY } from './catalog.js';
import * as E from './edit.js';

const GROUPS_KEY = 'editroom.fxgroups';
let closed = new Set();
try { closed = new Set(JSON.parse(localStorage.getItem(GROUPS_KEY) || '[]')); } catch {}
const keepGroups = () => { try { localStorage.setItem(GROUPS_KEY, JSON.stringify([...closed])); } catch {} };
let query = { effects: '', transitions: '' };

const pictured = c => c && (c.kind === 'video' || c.kind === 'image');
const visual = c => pictured(c) || (c && (c.kind === 'text' || c.kind === 'solid'));
const selectedClip = () => { const id = [...S.selection][0]; return id ? clip(id) : null; };

function group(id, title, count, cards) {
  const g = el('div', { class: `group ${closed.has(id) ? 'closed' : ''}` },
    el('div', { class: 'ghead', onclick: () => {
      g.classList.toggle('closed');
      if (g.classList.contains('closed')) closed.add(id); else closed.delete(id);
      keepGroups();
    } }, el('span', { class: 'tw' }, '▾'), `${title} (${count})`),
    el('div', { class: 'cards' }, cards));
  return g;
}

function dragCard(card, payload) {
  card.draggable = true;
  card.addEventListener('dragstart', e => {
    window.__dragFx = payload;
    e.dataTransfer.setData('text/plain', payload.name);
    e.dataTransfer.effectAllowed = 'copy';
    card.classList.add('dragging');
  });
  card.addEventListener('dragend', () => { card.classList.remove('dragging'); setTimeout(() => { window.__dragFx = null; }, 60); });
}

// ------------------------------------------------------------- Effect settings (also used by the Media tab)

/** One effect's settings: how strong, its colours (duotone), order, copy and remove. */
export function effectControls(cid, list, i) {
  const c = clip(cid), e = c?.[list]?.[i];
  if (!e) return null;
  const audio = list === 'audioEffects';
  const picked = S.selectedEffect?.clip === cid && S.selectedEffect.list === list && S.selectedEffect.index === i;
  const pick = () => { S.selectedEffect = { clip: cid, list, index: i }; emit('select'); };
  const kids = [
    el('div', { class: 'fxname', title: 'Pick this effect', onclick: pick },
      audio ? '♪ ' + audioLabel(e.type) : effectLabel(e.type),
      audio && EXPORT_ONLY.has(e.type) ? el('small', {}, '· heard in the export, not the preview') : null),
    row('Amount', e.amount ?? .5, { min: 0, max: 1, step: .01, fmt: v => (+v).toFixed(2), apply: v => { clip(cid)[list][i].amount = v; } }),
  ];
  if (e.type === 'duotone') {
    const cols = e.colors || ['#1B1464', '#FF6B9D'];
    kids.push(el('div', { class: 'row two' }, el('span', { class: 'dim' }, 'Colours'), el('div', { class: 'btnrow' },
      ...[0, 1].map(k => el('input', { type: 'color', value: cols[k], onchange: ev => mutate(() => { const cc = [...cols]; cc[k] = ev.target.value; clip(cid)[list][i].colors = cc; }) })))));
  }
  const move = d => {
    mutate(() => { const L = clip(cid)[list]; const [x] = L.splice(i, 1); L.splice(i + d, 0, x); }, 'Effect order');
    if (picked) S.selectedEffect = { clip: cid, list, index: i + d };
    emit('select');
  };
  kids.push(el('div', { class: 'row two' }, el('span', {}), el('div', { class: 'btnrow' },
    i > 0 ? el('button', { title: 'Earlier in the chain', onclick: () => move(-1) }, '↑') : null,
    i < c[list].length - 1 ? el('button', { title: 'Later in the chain', onclick: () => move(1) }, '↓') : null,
    el('button', { onclick: () => E.copyOneEffect(cid, list, i) }, 'Copy'),
    el('button', { onclick: () => E.removeEffect(cid, list, i) }, 'Remove'))));
  return el('div', { class: `fxrow ${picked ? 'on' : ''}`, 'data-list': list, 'data-i': i }, ...kids);
}

// ------------------------------------------------------------- Effects tab

function appliedOf(c) {
  const out = [];
  if (pictured(c)) (c.effects || []).forEach((e, i) => out.push({ cid: c.id, list: 'effects', i, e }));
  const s = E.soundOf(c);
  if (s) (s.audioEffects || []).forEach((e, i) => out.push({ cid: s.id, list: 'audioEffects', i, e }));
  return out;
}

function pickedEffects() {
  const c = selectedClip();
  const box = el('div', { class: 'picked' });
  if (!c) {
    box.append(el('h4', {}, 'Effects'), el('div', { class: 'hint' },
      'Drag a card onto a clip to add it. Select a clip to adjust its effects here (or double-click a card to add it to the selected clips). Right-click a clip for its effects too.'));
    return box;
  }
  const applied = appliedOf(c);
  box.append(el('h4', {}, el('span', {}, clipName(c)), el('small', {}, applied.length ? `${applied.length} effect${applied.length > 1 ? 's' : ''}` : 'no effects yet')));
  if (!applied.length) {
    box.append(el('div', { class: 'hint' }, pictured(c) || E.soundOf(c) ? 'Drag a card onto this clip, or double-click one.' : 'Effects go on video, picture and sound clips.'));
    return box;
  }
  let sel = S.selectedEffect;
  if (!sel || !applied.some(x => x.cid === sel.clip && x.list === sel.list && x.i === sel.index)) {
    sel = S.selectedEffect = { clip: applied[0].cid, list: applied[0].list, index: applied[0].i };
  }
  box.append(el('div', { class: 'chips2' }, applied.map(x => el('button', {
    class: x.cid === sel.clip && x.list === sel.list && x.i === sel.index ? 'on' : '',
    onclick: () => { S.selectedEffect = { clip: x.cid, list: x.list, index: x.i }; emit('select'); },
  }, (x.list === 'audioEffects' ? '♪ ' + audioLabel(x.e.type) : effectLabel(x.e.type)) + ` ${Math.round((x.e.amount ?? .5) * 100)}%`))));
  box.append(effectControls(sel.clip, sel.list, sel.index));
  box.append(el('div', { class: 'btnrow', style: { marginTop: '6px' } },
    el('button', { onclick: () => E.copyEffects(c.id) }, 'Copy all'),
    el('button', { onclick: () => E.paste(), disabled: E.clipboardType() !== 'effects' }, 'Paste'),
    el('button', { onclick: () => E.clearEffects(c.id) }, 'Remove all')));
  return box;
}

function applyToSelection(group, name) {
  const list = P().clips.filter(c => S.selection.has(c.id));
  if (!list.length) return toast('Drag it onto a clip, or select clips first');
  let last = null;
  for (const c of list) {
    const at = E.addEffect(c.id, group, name);
    if (at) last = at;
  }
  if (last) { S.selectedEffect = last; emit('select'); }
}

export function renderEffects(box) {
  const q = query.effects.toLowerCase();
  const match = x => !q || `${x.label} ${x.about}`.toLowerCase().includes(q);
  const card = (group, x) => {
    const pic = group === 'audio'
      ? el('div', { class: 'pic audio' }, AUDIO_ICONS[x.name] || '♪')
      : el('div', { class: 'pic', style: { backgroundImage: `url(${effectImg(x.name)})` } });
    const c = el('div', { class: 'card', title: `${x.label}: ${x.about}\nDrag onto a clip, or double-click to add to the selected clips`,
      ondblclick: () => applyToSelection(group, x.name) },
      pic, el('div', { class: 'nm' }, x.label), group === 'audio' && EXPORT_ONLY.has(x.name) ? el('span', { class: 'tag', title: 'Heard in the export (the preview plays it without)' }, 'export') : null);
    dragCard(c, { group, name: x.name });
    return c;
  };
  const vids = CAT.effects.filter(match), auds = CAT.audioEffects.filter(match);
  const search = el('input', { type: 'search', class: 'fxsearch', placeholder: 'Search effects', value: query.effects });
  const groups = el('div', {},
    group('video', 'VIDEO EFFECTS', vids.length, vids.map(x => card('video', x))),
    group('audio', 'AUDIO EFFECTS', auds.length, auds.map(x => card('audio', x))));
  search.addEventListener('input', () => { query.effects = search.value; const keep = search.selectionStart; renderEffects(box); const s = box.querySelector('.fxsearch'); s.focus(); s.setSelectionRange(keep, keep); });
  box.replaceChildren(pickedEffects(), search, groups);
}

// ------------------------------------------------------------- Transitions tab

const SLIDES = { slideLeft: [1, 0], slideRight: [-1, 0], slideUp: [0, 1], slideDown: [0, -1] };
const ZOOMS = { zoomIn: .6, zoomOut: 1.5 };
const MASKS = {
  wipe: (x, y, p) => x < p,
  wipeLeft: (x, y, p) => x > 1 - p,
  wipeUp: (x, y, p) => y > 1 - p,
  wipeDown: (x, y, p) => y < p,
  wipeDiagonal: (x, y, p) => (x + y) / 2 < p,
  softWipe: (x, y, p) => Math.min(1, Math.max(0, (p * 1.3 - x) / .3)),
  circleOpen: (x, y, p, a) => Math.hypot((x - .5) * a, y - .5) < p * Math.hypot(.5 * a, .5),
  circleClose: (x, y, p, a) => Math.hypot((x - .5) * a, y - .5) > (1 - p) * Math.hypot(.5 * a, .5),
  diamond: (x, y, p) => Math.abs(x - .5) + Math.abs(y - .5) < p,
  boxOpen: (x, y, p) => Math.max(Math.abs(x - .5), Math.abs(y - .5)) < p / 2,
  clockWipe: (x, y, p, a) => ((Math.atan2((x - .5) * a, -(y - .5)) + Math.PI * 2) % (Math.PI * 2)) / (Math.PI * 2) < p,
  blinds: (x, y, p) => (y * 10) % 1 < p,
  bars: (x, y, p) => (x * 10) % 1 < p,
  checker: (x, y, p) => ((Math.floor(x * 12) * 7 + Math.floor(y * 12) * 13) % 23) / 23 < p,
};
const ease = k => 1 - Math.pow(1 - Math.min(1, Math.max(0, k)), 3);
const scenes = new Map();

/** The two shots a transition card moves between: blue "A" and green "B". */
function scene(w, h) {
  const key = `${w}x${h}`;
  let s = scenes.get(key);
  if (s) return s;
  const make = (bg, stripe, letter) => {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const g = c.getContext('2d');
    g.fillStyle = bg; g.fillRect(0, 0, w, h);
    g.fillStyle = stripe;
    for (let x = -h; x < w; x += w / 6) { g.beginPath(); g.moveTo(x, h); g.lineTo(x + h * .5, 0); g.lineTo(x + h * .5 + w / 24, 0); g.lineTo(x + w / 24, h); g.fill(); }
    g.fillStyle = 'rgba(255,255,255,.92)'; g.font = `700 ${Math.round(h * .5)}px "Segoe UI", system-ui, sans-serif`;
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(letter, w / 2, h / 2 + h * .03);
    return c;
  };
  const ca = make('#2b63d9', 'rgba(255,255,255,.08)', 'A'), cb = make('#1f9e57', 'rgba(255,255,255,.08)', 'B');
  s = { ca, cb, a: ca.getContext('2d').getImageData(0, 0, w, h).data, b: cb.getContext('2d').getImageData(0, 0, w, h).data };
  scenes.set(key, s);
  return s;
}

/** Draws a transition at p (0: all A, 1: all B) the way the viewer and export do it. */
export function drawTransition(cv, kind, p) {
  const g = cv.getContext('2d'), w = cv.width, h = cv.height, sc = scene(w, h);
  const k = CAT.transitions.find(t => t.name === kind)?.kind || (MASKS[kind] ? 'mask' : 'fade');
  g.globalAlpha = 1;
  if (k === 'mask' && MASKS[kind]) {
    const img = g.createImageData(w, h), o = img.data, f = MASKS[kind], asp = w / h;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const m = +f((x + .5) / w, (y + .5) / h, p, asp), i = (y * w + x) * 4;
      o[i] = sc.a[i] + (sc.b[i] - sc.a[i]) * m; o[i + 1] = sc.a[i + 1] + (sc.b[i + 1] - sc.a[i + 1]) * m;
      o[i + 2] = sc.a[i + 2] + (sc.b[i + 2] - sc.a[i + 2]) * m; o[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
  } else if (k === 'slide' && SLIDES[kind]) {
    const [dx, dy] = SLIDES[kind], e = 1 - ease(p);
    g.drawImage(sc.ca, 0, 0); g.drawImage(sc.cb, dx * e * w, dy * e * h);
  } else if (k === 'zoom' && ZOOMS[kind]) {
    const z = ZOOMS[kind] + (1 - ZOOMS[kind]) * ease(p);
    g.drawImage(sc.ca, 0, 0); g.globalAlpha = Math.min(1, p * 1.4); g.drawImage(sc.cb, w / 2 - w * z / 2, h / 2 - h * z / 2, w * z, h * z);
  } else if (k === 'dip') {
    g.drawImage(p < .5 ? sc.ca : sc.cb, 0, 0);
    if (kind === 'flash') { g.globalAlpha = Math.max(0, 1 - Math.abs(p - .5) / .22); g.fillStyle = '#fff'; }
    else { g.globalAlpha = 1 - Math.abs(p - .5) * 2; g.fillStyle = kind === 'dipToWhite' ? '#fff' : '#000'; }
    g.fillRect(0, 0, w, h);
  } else {
    g.drawImage(sc.ca, 0, 0); g.globalAlpha = p; g.drawImage(sc.cb, 0, 0);
  }
  g.globalAlpha = 1;
}

// Cards show the middle of the move; hovering one (and the picked one, always) plays it on a loop.
const playing = new Set();
let loop = 0;
function animate(now) {
  loop = 0;
  for (const cv of [...playing]) {
    if (!cv.isConnected) { playing.delete(cv); continue; }
    const cyc = 2.2, u = ((now / 1000) % cyc) / cyc;
    const p = u < .15 ? 0 : u > .8 ? 1 : (u - .15) / .65;
    drawTransition(cv, cv.dataset.kind, p);
  }
  if (playing.size) loop = requestAnimationFrame(animate);
}
// At rest a card shows its move part way through (a dip or flash on its way in, not a blank frame at its middle).
const rest = kind => ['dipToBlack', 'dipToWhite'].includes(kind) ? .3 : kind === 'flash' ? .38 : .5;
function play(cv, on) {
  if (on) playing.add(cv); else { playing.delete(cv); drawTransition(cv, cv.dataset.kind, rest(cv.dataset.kind)); }
  if (playing.size && !loop) loop = requestAnimationFrame(animate);
}
function transitionCanvas(kind, w = 112, h = 63, always = false) {
  const cv = el('canvas', { width: w, height: h, 'data-kind': kind });
  drawTransition(cv, kind, rest(kind));
  if (always) play(cv, true);
  return cv;
}

function pickedTransition() {
  const box = el('div', { class: 'picked' });
  const d = E.defaultTransition();
  const footer = el('div', { class: 'hint' }, `Default (Ctrl+D): ${transitionLabel(d.kind)}, ${d.duration} s. Right-click a transition on the timeline to change the default.`);
  const c = S.selectedTransition && clip(S.selectedTransition);
  if (c?.transitionIn) {
    const t = c.transitionIn;
    box.append(el('h4', {}, el('span', {}, transitionLabel(t.kind)), el('small', {}, `into ${clipName(c)} at ${tc(c.start)}`)),
      transitionCanvas(t.kind, 224, 126, true),
      el('div', { class: 'row two', style: { marginTop: '8px' } }, el('span', {}, 'Kind'),
        el('select', { onchange: e => E.setTransition(c.id, e.target.value) }, CAT.transitions.map(x => el('option', { value: x.name, selected: x.name === t.kind }, x.label)))),
      row('Length', t.duration || .5, { min: .1, max: Math.max(.2, Math.min(3, c.duration)), step: .05, fmt: v => (+v).toFixed(2), unit: ' s',
        apply: v => { clip(c.id).transitionIn.duration = v; } }),
      el('div', { class: 'btnrow', style: { marginTop: '6px' } },
        el('button', { onclick: () => E.copyTransition(c.id) }, 'Copy'),
        el('button', { title: 'The same transition at every cut on this track', onclick: () => E.transitionEveryCut(c.trackID, t.kind, t.duration || .5) }, 'Every cut'),
        el('button', { title: 'Ctrl+D puts this one in', onclick: () => mutate(q => { q.defaultTransition = { kind: t.kind, duration: t.duration || .5 }; }, 'Default transition') }, 'Make default'),
        el('button', { onclick: () => E.setTransition(c.id, null) }, 'Remove')),
      footer);
    return box;
  }
  const sel = selectedClip();
  if (visual(sel)) {
    box.append(el('h4', {}, el('span', {}, clipName(sel)), el('small', {}, 'no transition in')),
      el('div', { class: 'hint' }, 'Click a card to put it into this clip (from the shot before it), or drag one onto any cut.'), footer);
    return box;
  }
  box.append(el('h4', {}, 'Transitions'), el('div', { class: 'hint' },
    'Drag a card onto the cut between two clips. Click a transition on the timeline (the tab at the bottom of the cut) to adjust it here.'), footer);
  return box;
}

function useTransition(kind) {
  const c = S.selectedTransition && clip(S.selectedTransition);
  if (c?.transitionIn) return E.setTransition(c.id, kind);
  const list = P().clips.filter(k => S.selection.has(k.id) && visual(k));
  if (!list.length) return toast('Drag it onto a cut between two clips, or select clips first');
  mutate(() => { for (const k of list) k.transitionIn = { kind, duration: Math.min(k.transitionIn?.duration || E.defaultTransition().duration, k.duration) }; }, 'Transition');
  S.selectedTransition = list[0].id;
  emit('select');
}

const KINDS = [['fade', 'DISSOLVES AND DIPS', ['fade', 'dip']], ['mask', 'WIPES AND SHAPES', ['mask']], ['slide', 'SLIDES', ['slide']], ['zoom', 'ZOOMS', ['zoom']]];

export function renderTransitions(box) {
  const q = query.transitions.toLowerCase();
  const cur = (S.selectedTransition && clip(S.selectedTransition)?.transitionIn?.kind) || null;
  const card = x => {
    const cv = transitionCanvas(x.name);
    const c = el('div', { class: `card ${cur === x.name ? 'on' : ''}`, title: `${x.label}: ${x.about}\nDrag onto a cut; click to use it on the picked transition or the selected clips`,
      onclick: () => useTransition(x.name), onmouseenter: () => play(cv, true), onmouseleave: () => play(cv, false) },
      cv, el('div', { class: 'nm' }, x.label));
    dragCard(c, { group: 'transition', name: x.name });
    return c;
  };
  const search = el('input', { type: 'search', class: 'fxsearch', placeholder: 'Search transitions', value: query.transitions });
  search.addEventListener('input', () => { query.transitions = search.value; const keep = search.selectionStart; renderTransitions(box); const s = box.querySelector('.fxsearch'); s.focus(); s.setSelectionRange(keep, keep); });
  const groups = KINDS.map(([id, title, kinds]) => {
    const list = CAT.transitions.filter(x => kinds.includes(x.kind || 'fade') && (!q || `${x.label} ${x.about}`.toLowerCase().includes(q)));
    return list.length ? group('t-' + id, title, list.length, list.map(card)) : null;
  }).filter(Boolean);
  box.replaceChildren(pickedTransition(), search, ...groups);
}

export { section };
