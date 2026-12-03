// The right panel, in tabs. Project: the project's settings. Media: the selected clip's timing, picture, sound,
// effects, transition and grade, or a library item's tags, transcript and best moments. Effects and Transitions: cards
// to drag onto the timeline, with the picked one on top (fxpanel.js).
import { S, P, on, emit, mutate, changed, asset, clip, clipName, linked, clampFades, placeAsset, fps, tc, mmss, uuid,
  sourceTime, setRamp, clearRamp, setSpeed, replaceProject, duration, targetTrack } from './state.js';
import { api, el, toast } from './api.js';
import { seek, redraw } from './viewer.js';
import { live, commit, row, select, section, isLive } from './controls.js';
import { renderEffects, renderTransitions, effectControls } from './fxpanel.js';
import { CAT, AUDIO_ICONS } from './catalog.js';
import * as E from './edit.js';

const box = document.getElementById('inspBody');
const tabs = document.getElementById('inspTabs');
const TABS = ['project', 'media', 'effects', 'transitions'];
let looks = ['Warm film', 'Golden hour', 'Film print', 'Teal and orange', 'Pastel', 'Bleach bypass', 'Mono', 'Cool night'];
let gradeClipboard = null;
// Fonts, text presets and animations, from the server (the same ones the export and thumbnails use).
let textStyles = { fonts: ['Montserrat'], presets: { plain: {} }, animations: ['none'] };
api.get('/api/textfx/catalogue').then(c => { textStyles = c; if (P()) render(); }).catch(() => {});
const fxCatalogue = CAT;  // transitions, video effects and audio effects (server/fx.py)

const CURVES = [['linear', 'Linear'], ['easeIn', 'Exponential'], ['easeOut', 'Logarithmic'], ['smooth', 'S-Curve']];

function forAll(c, f) {
  // Changes to timing and sound apply to the clip and its linked partner.
  return () => { for (const id of linked(new Set([c.id]))) { const k = clip(id); if (k) f(k); } };
}

function wheel(name, getPt, setPt) {
  const size = 84;
  const cv = el('canvas', { width: size * 2, height: size * 2, style: { width: `${size}px`, height: `${size}px` } });
  const g = cv.getContext('2d');
  const paint = () => {
    g.clearRect(0, 0, size * 2, size * 2);
    const r = size - 4;
    for (let a = 0; a < 360; a += 2) {
      g.strokeStyle = `hsl(${a},55%,45%)`; g.lineWidth = 6;
      g.beginPath(); g.arc(size, size, r, (a - 1) * Math.PI / 180, (a + 2) * Math.PI / 180); g.stroke();
    }
    g.fillStyle = '#161616'; g.beginPath(); g.arc(size, size, r - 4, 0, Math.PI * 2); g.fill();
    const p = getPt() || { x: 0, y: 0 };
    g.fillStyle = '#fff'; g.beginPath(); g.arc(size + p.x * (r - 8), size + p.y * (r - 8), 6, 0, Math.PI * 2); g.fill();
  };
  const at = e => {
    const b = cv.getBoundingClientRect();
    let x = (e.clientX - b.left - b.width / 2) / (b.width / 2 - 4), y = (e.clientY - b.top - b.height / 2) / (b.height / 2 - 4);
    const m = Math.hypot(x, y); if (m > 1) { x /= m; y /= m; }
    return { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100 };
  };
  cv.addEventListener('mousedown', e => {
    const move = ev => { live(() => setPt(at(ev))); paint(); };
    const up = ev => { commit(() => setPt(at(ev))); paint(); window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
    window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
    move(e);
  });
  cv.addEventListener('dblclick', () => { commit(() => setPt({ x: 0, y: 0 })); paint(); });
  paint();
  return el('div', { class: 'wheel' }, cv, name);
}

/** Video effects on the clip, in order: each with how strong it is (duotone with its two colours). */
function effectsSection(c) {
  const rows = (c.effects || []).map((e, i) => effectControls(c.id, 'effects', i));
  const add = el('select', { onchange: e => { const v = e.target.value; if (v) { const at = E.addEffect(c.id, 'video', v); if (at) { S.selectedEffect = at; emit('select'); } } } },
    el('option', { value: '' }, '+ Add a video effect…'), fxCatalogue.effects.map(x => el('option', { value: x.name, title: x.about }, `${x.label} — ${x.about}`)));
  const s = section('VIDEO EFFECTS', ...rows, el('div', { class: 'row two' }, el('span', {}), add));
  s.dataset.sec = 'effects';
  return s;
}

/** Audio effects on a sound clip, in order (compressor, reverb, EQ…). */
function audioEffectsSection(ac) {
  const rows = (ac.audioEffects || []).map((e, i) => effectControls(ac.id, 'audioEffects', i));
  const add = el('select', { onchange: e => { const v = e.target.value; if (v) { const at = E.addEffect(ac.id, 'audio', v); if (at) { S.selectedEffect = at; emit('select'); } } } },
    el('option', { value: '' }, '+ Add an audio effect…'), fxCatalogue.audioEffects.map(x => el('option', { value: x.name, title: x.about }, `${AUDIO_ICONS[x.name] || '♪'}  ${x.label} — ${x.about}`)));
  const s = section('AUDIO EFFECTS', ...rows, el('div', { class: 'row two' }, el('span', {}), add));
  s.dataset.sec = 'audioEffects';
  return s;
}

function gradeSection(c) {
  const G = () => c.grade || (c.grade = { look: null, lookIntensity: 1, exposure: 0, contrast: 0, saturation: 0, temperature: 0, tint: 0 });
  const g = c.grade || {};
  return section('GRADE',
    el('div', { class: 'row two' }, el('span', {}, 'Look'),
      el('select', { onchange: e => mutate(() => { G().look = e.target.value || null; }) },
        el('option', { value: '' }, 'None'), looks.map(l => el('option', { value: l, selected: g.look === l }, l.startsWith('lut:') ? 'LUT: ' + l.slice(4) : l)),
        g.look && !looks.includes(g.look) ? el('option', { value: g.look, selected: true }, g.look.split(/[\\/]/).pop()) : null)),
    el('div', { class: 'row two' }, el('span', {}, ''), el('label', { class: 'filebtn', title: 'Use a .cube LUT file as this clip\'s look' }, 'Load .cube LUT…',
      el('input', { type: 'file', accept: '.cube', hidden: true, onchange: async e => {
        const f = e.target.files[0]; e.target.value = '';
        if (!f) return;
        try {
          const r = await api.upload('/api/luts', [f]);
          looks = r.looks;
          mutate(() => { G().look = r.look; G().lookIntensity = G().lookIntensity ?? 1; });
          toast(`Loaded ${r.look.slice(4)}: it's in the Look list for every clip now`);
        } catch (err) { toast(err.message, 6000); }
      } }))),
    g.look ? row('Strength', g.lookIntensity ?? 1, { min: 0, max: 1, step: .01, fmt: v => v.toFixed(2), apply: v => { G().lookIntensity = v; } }) : null,
    el('div', { class: 'wheels' },
      wheel('Shadows', () => c.grade?.shadows, v => { G().shadows = v; }),
      wheel('Midtones', () => c.grade?.midtones, v => { G().midtones = v; }),
      wheel('Highlights', () => c.grade?.highlights, v => { G().highlights = v; })),
    row('Exposure', g.exposure || 0, { min: -2, max: 2, step: .01, fmt: v => v.toFixed(2), apply: v => { G().exposure = v; } }),
    row('Contrast', g.contrast || 0, { min: -50, max: 50, step: 1, apply: v => { G().contrast = v; } }),
    row('Saturate', g.saturation || 0, { min: -100, max: 100, step: 1, apply: v => { G().saturation = v; } }),
    row('Temp', g.temperature || 0, { min: -50, max: 50, step: 1, apply: v => { G().temperature = v; } }),
    row('Tint', g.tint || 0, { min: -50, max: 50, step: 1, apply: v => { G().tint = v; } }),
    el('div', { class: 'row two' }, el('span', {}),
      el('div', { style: { display: 'flex', gap: '6px' } },
        el('button', { onclick: () => { gradeClipboard = JSON.parse(JSON.stringify(c.grade || null)); toast('Grade copied'); } }, 'Copy'),
        el('button', { onclick: () => pasteGrade() }, 'Paste'),
        el('button', { onclick: () => mutate(() => { c.grade = null; }) }, 'Reset'))));
}

export function pasteGrade() {
  if (gradeClipboard === null && !gradeClipboard) return toast('Copy a grade first');
  mutate(p => { for (const c of p.clips) if (S.selection.has(c.id) && c.kind !== 'audio' && c.kind !== 'text') c.grade = JSON.parse(JSON.stringify(gradeClipboard)); });
}
export function copyGrade() {
  const c = clip([...S.selection][0]);
  if (c) { gradeClipboard = JSON.parse(JSON.stringify(c.grade || null)); toast('Grade copied'); }
}

function clipView(c) {
  const a = asset(c.assetID);
  const visual = c.kind === 'video' || c.kind === 'image' || c.kind === 'solid';
  const sourced = (c.kind === 'video' || c.kind === 'audio') && !c.freeze;
  const out = [el('h3', {}, el('span', { class: 'swatch', style: { background: { video: '#3a5a80', image: '#3a5a80', audio: '#2f6a47', text: '#664675', solid: '#7a6428' }[c.kind] } }), clipName(c))];
  const timing = [
    el('div', { class: 'kv' }, el('span', {}, 'Start'), el('span', {}, tc(c.start)), el('span', {}, 'Length'), el('span', {}, tc(c.duration)),
      sourced ? [el('span', {}, 'In file'), el('span', {}, `${c.sourceStart.toFixed(2)}s – ${sourceTime(c, c.start + c.duration).toFixed(2)}s`)] : null),
  ];
  if (sourced) {
    timing.push(row('Speed', Math.round((c.speed || 1) * 100), { min: 5, max: 1000, step: 1, unit: ' %', apply: v => {
      for (const id of linked(new Set([c.id]))) {
        const k = clip(id); if (!k) continue;
        const sp = v / 100;
        if (k.ramp) { setSpeed(k, sp); clampFades(k); continue; }  // a ramp keeps its shape around the new speed
        const old = k.speed || 1;
        let d = k.duration * old / sp;
        if (a) d = Math.min(d, (a.duration - k.sourceStart) / sp);
        k.speed = sp; k.duration = Math.max(1 / fps(), d); clampFades(k);
      }
    } }));
    // Speed ramp: from a start speed, easing into the clip's speed, then out to an end speed (with its linked sound).
    if (!c.freeze && !c.reversed) {
      const r = c.ramp, s0 = c.sourceStart, s1 = sourceTime(c, c.start + c.duration), L = Math.max(1e-6, s1 - s0), mid = c.speed || 1;
      const cur = { start: r ? r.startSpeed : mid, end: r ? r.endSpeed : mid, ein: r ? (r.inTo - r.inFrom) / L : .3, eout: r ? (r.outTo - r.outFrom) / L : .3 };
      const apply = () => forAll(c, k => setRamp(k, cur.start, cur.end, Math.max(.01, cur.ein), Math.max(.01, cur.eout)));
      timing.push(row('Ramp from', Math.round(cur.start * 100), { min: 10, max: 1000, step: 1, unit: ' %', apply: v => { cur.start = v / 100; apply()(); } }));
      timing.push(row('Ramp to', Math.round(cur.end * 100), { min: 10, max: 1000, step: 1, unit: ' %', apply: v => { cur.end = v / 100; apply()(); } }));
      if (r) {
        timing.push(row('Ease in', +cur.ein.toFixed(2), { min: .01, max: .95, step: .01, fmt: v => (+v).toFixed(2), apply: v => { cur.ein = v; apply()(); } }));
        timing.push(row('Ease out', +cur.eout.toFixed(2), { min: .01, max: .95, step: .01, fmt: v => (+v).toFixed(2), apply: v => { cur.eout = v; apply()(); } }));
      }
      timing.push(el('div', { class: 'row two' }, el('span', { class: 'dim' }, r ? 'Ramped' : 'Steady'), el('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap' } },
        el('button', { title: 'Speed up into the next cut', onclick: () => mutate(forAll(c, k => setRamp(k, mid, 4, .01, .4))) }, 'Speed up out'),
        el('button', { title: 'Fast, then slow motion', onclick: () => mutate(forAll(c, k => setRamp(k, 3, .4, .35, .35))) }, 'Fast → slow-mo'),
        r ? el('button', { onclick: () => mutate(forAll(c, k => clearRamp(k))) }, 'Remove ramp') : null)));
    }
    timing.push(el('div', { class: 'row two' }, el('span', {}, ''), el('div', { style: { display: 'flex', gap: '12px' } },
      el('label', {}, el('input', { type: 'checkbox', checked: !!c.reversed, onchange: e => mutate(forAll(c, k => { k.reversed = e.target.checked || null; })) }), ' Reverse'),
      c.kind === 'video' ? el('label', {}, el('input', { type: 'checkbox', checked: !!c.freeze, onchange: e => mutate(() => { c.freeze = e.target.checked || null; }) }), ' Freeze frame') : null)));
  }
  out.push(section('TIMING', ...timing));
  if (c.kind === 'text') {
    const t = c.text;
    const hex = col => '#' + [col.r, col.g, col.b].map(v => Math.round(v * 255).toString(16).padStart(2, '0')).join('');
    const ta = el('textarea', { class: 'textedit', id: 'textEdit' }, t.string);
    ta.addEventListener('input', () => live(() => { t.string = ta.value; }));
    ta.addEventListener('change', () => commit(() => { t.string = ta.value; }));
    // Effects live in t.fx (a preset plus anything changed here); see server/textfx.py.
    const fx = () => t.fx || (t.fx = {});
    const eff = Object.assign({}, textStyles.presets[t.fx?.preset || 'plain'] || {}, t.fx || {});
    const hexOf = v => typeof v === 'string' ? v.slice(0, 7) : hex(v || { r: 1, g: 1, b: 1 });
    const pick = (label, value, opts, apply) => select(label, value, opts.map(o => Array.isArray(o) ? o : [o, o]), apply);
    const toggle = (label, key, on) => el('label', {}, el('input', { type: 'checkbox', checked: !!eff[key],
      onchange: e => mutate(() => { if (e.target.checked) fx()[key] = on; else fx()[key] = null; }) }), ' ' + label);
    const colour = (value, apply) => el('input', { type: 'color', value: hexOf(value), onchange: e => mutate(() => apply(e.target.value.toUpperCase())) });
    out.push(section('TEXT', ta,
      row('Size', t.size, { min: 10, max: 400, step: 1, apply: v => { t.size = v; } }),
      row('Across', t.x, { min: 0, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { t.x = v; } }),
      row('Down', t.y, { min: 0, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { t.y = v; } }),
      pick('Style', t.fx?.preset || 'plain', Object.keys(textStyles.presets), v => { t.fx = { preset: v }; }),
      pick('Font', eff.font || 'Montserrat', textStyles.fonts, v => { fx().font = v; }),
      pick('Animation', t.animation || 'none', textStyles.animations, v => { t.animation = v === 'none' ? null : v; }),
      el('div', { class: 'row two' }, el('span', {}, 'Colour'), el('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } },
        colour(eff.color, v => { fx().color = v; }),
        el('label', {}, el('input', { type: 'checkbox', checked: !!eff.uppercase, onchange: e => mutate(() => { fx().uppercase = e.target.checked; }) }), ' CAPS'))),
      row('Outline', eff.stroke?.width || 0, { min: 0, max: 30, step: .5, apply: v => { fx().stroke = { color: eff.stroke?.color || '#000000', width: v }; } }),
      el('div', { class: 'row two' }, el('span', {}, 'Effects'), el('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' } },
        colour(eff.stroke?.color || '#000000', v => { fx().stroke = { width: eff.stroke?.width || 6, color: v }; }),
        toggle('Shadow', 'shadow', { x: 0, y: 6, blur: 8, color: '#000000B0' }),
        toggle('Glow', 'glow', { radius: 18, color: '#00E5FF' }),
        toggle('Box', 'box', { color: '#E62117', padding: 16, radius: 10 }),
        eff.box ? colour(eff.box.color, v => { fx().box = { ...eff.box, color: v }; }) : null,
        eff.glow ? colour(eff.glow.color, v => { fx().glow = { ...eff.glow, color: v }; }) : null)),
      row('Tilt', eff.rotate || 0, { min: -30, max: 30, step: .5, unit: '°', apply: v => { fx().rotate = v; } }),
      el('div', { class: 'row two' }, el('span', {}, 'Highlight'), el('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } },
        el('input', { type: 'text', placeholder: 'words to colour', value: (eff.highlight?.words || []).join(' '), style: { width: '120px' },
          onchange: e => mutate(() => { fx().highlight = { color: eff.highlight?.color || '#FFE600', words: e.target.value.split(/\s+/).filter(Boolean) }; }) }),
        colour(eff.highlight?.color || '#FFE600', v => { fx().highlight = { words: eff.highlight?.words || [], color: v }; })))));
  }
  if (c.kind === 'solid') {
    const col = c.color;
    const hex = '#' + [col.r, col.g, col.b].map(v => Math.round(v * 255).toString(16).padStart(2, '0')).join('');
    out.push(section('COLOUR', el('input', { type: 'color', value: hex, onchange: e => mutate(() => { const v = e.target.value; c.color = { r: parseInt(v.slice(1, 3), 16) / 255, g: parseInt(v.slice(3, 5), 16) / 255, b: parseInt(v.slice(5, 7), 16) / 255, a: 1 }; }) })));
  }
  if (c.kind === 'video' || c.kind === 'image') {
    const tr = () => c.transform || (c.transform = { scale: 1, x: 0, y: 0 });
    const t = c.transform || { scale: 1, x: 0, y: 0 };
    out.push(section('FRAME',
      row('Scale', t.scale, { min: .05, max: 10, step: .01, fmt: v => v.toFixed(2), apply: v => { tr().scale = v; } }),
      row('Across', t.x, { min: -1, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { tr().x = v; } }),
      row('Down', t.y, { min: -1, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { tr().y = v; } }),
      // Crop: the fraction cut off each side of the source; what's left is fitted, then scaled and placed as above.
      ...[['l', 'Crop left'], ['r', 'Crop right'], ['t', 'Crop top'], ['b', 'Crop bottom']].map(([k, label]) =>
        row(label, t.crop?.[k] || 0, { min: 0, max: .45, step: .005, fmt: v => v.toFixed(3), apply: v => {
          const x = tr(); x.crop = Object.assign({ l: 0, t: 0, r: 0, b: 0 }, x.crop, { [k]: v });
          if (!['l', 't', 'r', 'b'].some(q => x.crop[q] > 1e-4)) delete x.crop;
        } })),
      el('div', { class: 'row two' }, el('span', {}), el('div', { style: { display: 'flex', gap: '6px' } },
        el('button', { onclick: () => mutate(() => {
          const p = P(); if (!a?.width) return;
          const fit = Math.min(p.width / a.width, p.height / a.height), fill = Math.max(p.width / a.width, p.height / a.height);
          c.transform = { scale: +(fill / fit).toFixed(4), x: 0, y: 0 };
        }) }, 'Fill frame'),
        el('button', { onclick: () => mutate(() => { c.transform = null; }) }, 'Fit')))));
    // A move across the clip (zoom/pan to an end frame), and a crop (split-screen cells use one).
    const mv = t.to;
    out.push(section('MOVE',
      mv ? row('End scale', mv.scale ?? t.scale, { min: .05, max: 10, step: .01, fmt: v => v.toFixed(2), apply: v => { tr().to.scale = v; } }) : null,
      mv ? row('End across', mv.x ?? t.x, { min: -1, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { tr().to.x = v; } }) : null,
      mv ? row('End down', mv.y ?? t.y, { min: -1, max: 1, step: .005, fmt: v => v.toFixed(3), apply: v => { tr().to.y = v; } }) : null,
      el('div', { class: 'row two' }, el('span', { class: 'dim' }, mv ? 'Zooms across the clip' : 'Still'), el('div', { style: { display: 'flex', gap: '6px' } },
        mv ? null : el('button', { onclick: () => mutate(() => { const k = tr(); k.to = { scale: +((k.scale ?? 1) * 1.15).toFixed(4), x: k.x || 0, y: k.y || 0 }; }) }, 'Slow zoom in'),
        mv ? el('button', { onclick: () => mutate(() => { delete tr().to; }) }, 'Remove move') : null,
        t.crop ? el('button', { onclick: () => mutate(() => { delete tr().crop; }) }, 'Uncrop') : null))));
  }
  if (c.kind !== 'audio') {
    out.push(section('VIDEO FADE',
      row('Fade In', c.fadeIn, { min: 0, max: Math.min(10, c.duration), step: .01, fmt: v => v.toFixed(2), unit: '', apply: v => { c.fadeIn = v; clampFades(c); } }),
      select('Curve in', c.fadeInCurve || 'linear', CURVES, v => { c.fadeInCurve = v; }),
      row('Fade Out', c.fadeOut, { min: 0, max: Math.min(10, c.duration), step: .01, fmt: v => v.toFixed(2), apply: v => { c.fadeOut = v; clampFades(c); } }),
      select('Curve out', c.fadeOutCurve || 'linear', CURVES, v => { c.fadeOutCurve = v; })));
    const t = c.transitionIn;
    const ts = section('TRANSITION IN',
      select('Kind', t?.kind || '', [['', 'None (cut)'], ...fxCatalogue.transitions.map(x => [x.name, x.label])],
        v => { c.transitionIn = v ? { kind: v, duration: t?.duration || .5 } : null; }),
      t ? row('Length', t.duration, { min: .1, max: 3, step: .05, fmt: v => v.toFixed(2), apply: v => { c.transitionIn.duration = v; } }) : null,
      t ? el('div', { class: 'row two' }, el('span', {}), el('button', { onclick: () => { S.selectedTransition = c.id; S.tab = 'transitions'; emit('select'); } }, 'Open in Transitions')) : null);
    ts.dataset.sec = 'transition';
    out.push(ts);
  }
  const audioClip = c.kind === 'audio' ? c : P().clips.find(k => k.kind === 'audio' && c.linkID && k.linkID === c.linkID);
  if (audioClip) {
    const ac = audioClip;
    out.push(section('SOUND',
      row('Level', ac.gainDB || 0, { min: -40, max: 20, step: .1, unit: ' dB', fmt: v => v.toFixed(1), apply: v => { ac.gainDB = v; } }),
      row('Fade In', ac.fadeIn, { min: 0, max: Math.min(10, ac.duration), step: .01, fmt: v => v.toFixed(2), apply: v => { ac.fadeIn = v; clampFades(ac); } }),
      select('Curve in', ac.fadeInCurve || 'linear', CURVES, v => { ac.fadeInCurve = v; }),
      row('Fade Out', ac.fadeOut, { min: 0, max: Math.min(10, ac.duration), step: .01, fmt: v => v.toFixed(2), apply: v => { ac.fadeOut = v; clampFades(ac); } }),
      select('Curve out', ac.fadeOutCurve || 'linear', CURVES, v => { ac.fadeOutCurve = v; }),
      ac.volume?.length ? el('div', { class: 'row two' }, el('span', { class: 'dim' }, `Volume curve: ${ac.volume.length} points`),
        el('button', { onclick: () => mutate(() => { ac.volume = null; }) }, 'Clear curve')) : null,
      el('div', { class: 'row two' }, el('span', {}, 'Ducking'), el('button', { title: 'Draw a volume curve that dips this clip wherever someone talks or a voiceover plays', onclick: async () => {
        try {
          const r = await api.post(`/api/projects/${S.pid}/duck`, { project: P(), clip_id: ac.id, depth: -12 });
          replaceProject(r.project, 'Duck');
          toast(r.dips ? `Dipped it ${r.dips} time${r.dips > 1 ? 's' : ''} under the talking (12 dB). Drag the yellow line's points with Claude or redo it.` : 'No talking found under it');
        } catch (e) { toast(e.message, 6000); }
      } }, 'Duck under talking'))));
    out.push(audioEffectsSection(ac));
  }
  if (c.kind === 'video' || c.kind === 'image') out.push(effectsSection(c));
  if (visual) out.push(gradeSection(c));
  return out;
}

async function assetView(a) {
  const out = [el('h3', {}, a.name)];
  out.push(el('div', { class: 'kv' },
    el('span', {}, 'Kind'), el('span', {}, a.kind + (a.codec ? ` · ${a.codec}` : '')),
    a.width ? [el('span', {}, 'Size'), el('span', {}, `${a.width}×${a.height}${a.fps ? ` · ${a.fps} fps` : ''}`)] : null,
    el('span', {}, 'Length'), el('span', {}, a.kind === 'image' ? 'photo' : mmss(a.duration)),
    el('span', {}, 'File'), el('span', { style: { wordBreak: 'break-all', userSelect: 'text' } }, a.path)));
  const m = S.sourceMarks.get(a.id);
  out.push(el('div', { class: 'btnrow', style: { margin: '8px 0 2px' } },
    el('button', { onclick: () => emit('preview-asset', a.id) }, '▶ Preview'),
    el('button', { title: 'At the playhead on the targeted tracks (.)', onclick: () => E.editFromMedia(a.id, 'overwrite') }, 'Overwrite'),
    el('button', { title: 'At the playhead, pushing later clips along (,)', onclick: () => E.editFromMedia(a.id, 'insert') }, 'Insert'),
    el('button', { title: 'After the last clip (E)', onclick: () => E.appendMedia(a.id) }, 'Add to end')),
    m ? el('div', { class: 'hint' }, `Marked ${mmss(m.in ?? 0)} – ${m.out != null ? mmss(m.out) : 'end'}: only that part goes on the timeline.`) : null);
  box.replaceChildren(...out, el('div', { class: 'dim' }, 'Loading…'));
  let info;
  try { info = await api.get(`/api/media/${S.pid}/${a.id}/info`); } catch (e) { box.replaceChildren(...out, el('div', { class: 'bad' }, e.message)); return; }
  if (S.selectedAsset !== a.id || S.tab !== 'media' || S.selection.size) return;
  const st = info.status || {};
  out.push(section('STUDIED ON THIS SERVER', el('div', { class: 'kv' },
    ...Object.entries({ proxy: 'Browser copy', transcript: 'Transcript', tags: 'Scene tags', analysis: 'Shot analysis', beats: 'Beats', wave: 'Waveform' })
      .filter(([k]) => st[k]).flatMap(([k, n]) => [el('span', {}, n), el('span', { class: st[k] === 'ready' ? 'ok' : st[k] === 'failed' ? 'bad' : 'warn' }, st[k])])),
    el('button', { onclick: async () => { await api.post(`/api/media/${S.pid}/${a.id}/study`); toast('Queued again'); } }, 'Study again')));
  if (info.tags?.tags?.length) out.push(section('WHAT IT SHOWS', el('div', { class: 'tagcloud' },
    info.tags.tags.slice(0, 30).map(t => el('span', { title: `${Math.round(t.confidence * 100)}% · at ${t.times.slice(0, 6).join('s, ')}s` }, t.name)))));
  if (info.music) out.push(section('MUSIC', el('div', { class: 'kv' }, el('span', {}, 'Tempo'), el('span', {}, `${info.music.bpm.toFixed(1)} BPM`),
    el('span', {}, 'Beats'), el('span', {}, `${info.music.beats.length}`))));
  if (info.analysis?.moments?.length) out.push(section('BEST MOMENTS', el('div', { class: 'sentences' },
    info.analysis.moments.map(m => el('div', { title: 'Add this moment at the playhead', onclick: () => addFrom(a, m.start, m.end) },
      el('i', {}, `${m.start.toFixed(1)}–${m.end.toFixed(1)}s`), `score ${m.score.toFixed(2)}${m.faces ? ` · ${m.faces} face${m.faces > 1 ? 's' : ''}` : ''}`)))));
  if (info.transcript) {
    const ss = info.transcript.sentences;
    out.push(section(`WHAT'S SAID${info.transcript.language ? ` (${info.transcript.language})` : ''}`, ss.length ? el('div', { class: 'sentences' },
      ss.map(s => el('div', { title: 'Add this sentence at the playhead', onclick: () => addFrom(a, s.start, s.end) }, el('i', {}, mmss(s.start)), s.text))) : el('div', { class: 'dim' }, 'Nothing said.')));
  }
  box.replaceChildren(...out);
}

function addFrom(a, s, e) {
  const p = P();
  const made = placeAsset(a, a.kind === 'audio' ? p.audioTracks[0].id : p.videoTracks[0].id, S.playhead);
  mutate(() => { for (const c of made) { c.sourceStart = Math.max(0, s - .1); c.duration = Math.max(.3, e - s + .2); } });
  seek(S.playhead);
}

function projectView() {
  const p = P();
  const d = E.defaultTransition();
  const used = new Set(p.clips.map(c => c.assetID).filter(Boolean));
  const presets = [['1920x1080', '1920×1080 (16:9)'], ['3840x2160', '3840×2160 (4K)'], ['1280x720', '1280×720'], ['1080x1920', '1080×1920 (vertical)'],
    ['1080x1080', '1080×1080 (square)'], ['1080x1350', '1080×1350 (portrait)']];
  const cur = `${p.width}x${p.height}`;
  return [el('h3', {}, 'Project'),
    section('SEQUENCE',
      select('Frame', cur, presets.some(x => x[0] === cur) ? presets : [[cur, cur.replace('x', '×')], ...presets], v => { const [w, h] = v.split('x').map(Number); p.width = w; p.height = h; }),
      select('Frame rate', String(p.fps), [['23.976', '23.976'], ['24', '24'], ['25', '25'], ['29.97', '29.97'], ['30', '30'], ['50', '50'], ['60', '60']], v => { p.fps = +v; }),
      el('div', { class: 'kv' },
        el('span', {}, 'Length'), el('span', {}, tc(duration())),
        el('span', {}, 'Clips'), el('span', {}, `${p.clips.length}`),
        el('span', {}, 'Tracks'), el('span', {}, `${p.videoTracks.length} video · ${p.audioTracks.length} audio`),
        el('span', {}, 'Media'), el('span', {}, `${p.assets.length} files (${used.size} on the timeline)`),
        el('span', {}, 'In / out'), el('span', {}, p.inPoint != null || p.outPoint != null ? `${tc(p.inPoint ?? 0)} – ${tc(p.outPoint ?? duration())}` : 'not set'),
        el('span', {}, 'Targeted'), el('span', {}, `${trackName(targetTrack('video').id)} and ${trackName(targetTrack('audio').id)}`))),
    section('EDITING',
      select('Transition', d.kind, fxCatalogue.transitions.map(x => [x.name, x.label]), v => { p.defaultTransition = { kind: v, duration: d.duration }; }),
      row('Its length', d.duration, { min: .1, max: 3, step: .05, fmt: v => (+v).toFixed(2), unit: ' s', apply: v => { P().defaultTransition = { kind: E.defaultTransition().kind, duration: v }; } }),
      el('div', { class: 'hint' }, 'The default transition: Ctrl+D puts it into the selected clips. Paste, insert and overwrite go to the targeted tracks: click a track name (V1, A1…) to target it.')),
    (p.markers || []).length ? section('MARKERS', el('div', { class: 'sentences' }, p.markers.slice().sort((a, b) => a.time - b.time).map(m =>
      el('div', { onclick: () => seek(m.time) }, el('i', {}, tc(m.time)), m.name || 'Marker')))) : null,
    section('KEYS', el('div', { class: 'empty-insp' },
      'Space play · J/K/L shuttle · ←/→ frame · S split · B blade · A select · Del delete · Shift+Del ripple delete · ',
      'Ctrl+C / X / V copy, cut, paste · Ctrl+D default transition · Alt+←/→ nudge a frame · Q / W ripple trim to the playhead · ',
      'X mark the clip · I / O in and out (over the media preview: its marks) · , insert · . overwrite · M marker · E append selected media · ',
      'Ctrl+Z undo · Ctrl+Shift+Z redo · Ctrl+Alt+C / V copy and paste grade · Ctrl+wheel zoom · Shift+Z fit · ',
      'Right-click clips, tracks, the ruler, transitions and media for more. Settings › Keyboard shortcuts changes them.')),
  ];
}

function trackName(id) {
  const p = P();
  const v = p.videoTracks.findIndex(t => t.id === id), a = p.audioTracks.findIndex(t => t.id === id);
  const t = v >= 0 ? p.videoTracks[v] : p.audioTracks[a];
  return t?.name || (v >= 0 ? `V${v + 1}` : `A${a + 1}`);
}

function mediaView() {
  const id = [...S.selection][0];
  const c = id && clip(id);
  if (c) { box.replaceChildren(...clipView(c).filter(Boolean)); return; }
  if (S.selectedAsset && asset(S.selectedAsset)) { assetView(asset(S.selectedAsset)); return; }
  box.replaceChildren(el('h3', {}, 'Media'), el('div', { class: 'hint' },
    'Select a clip on the timeline (video, sound, text or colour) to adjust it here, or a file in MEDIA to see what it shows and what is said in it.'));
}

let shown = null;
export async function render() {
  if (!P()) return;
  if (!TABS.includes(S.tab)) S.tab = 'project';
  for (const b of tabs.querySelectorAll('button')) b.classList.toggle('on', b.dataset.tab === S.tab);
  const keep = shown === S.tab ? box.scrollTop : 0;
  shown = S.tab;
  if (S.tab === 'media') mediaView();
  else if (S.tab === 'effects') renderEffects(box);
  else if (S.tab === 'transitions') renderTransitions(box);
  else box.replaceChildren(...projectView().filter(Boolean));
  box.scrollTop = keep;
}

/** Scrolls the Media tab to a section (effects, audio effects, transition) and lights it up. */
function focusSection(sec, index) {
  if (S.tab !== 'media') { S.tab = 'media'; render(); }
  setTimeout(() => {
    const s = box.querySelector(`[data-sec="${sec}"]`);
    if (!s) return;
    const r = index != null ? s.querySelector(`.fxrow[data-i="${index}"]`) : null;
    (r || s).scrollIntoView({ block: 'center', behavior: 'smooth' });
    s.classList.remove('flash'); void s.offsetWidth; s.classList.add('flash');
  }, 40);
}

export async function init() {
  try { looks = await api.get('/api/looks'); } catch {}
  for (const b of tabs.querySelectorAll('button')) b.addEventListener('click', () => { S.tab = b.dataset.tab; render(); });
  on('select', () => {
    // Picking a clip or a file from the Project tab shows it in Media; the Effects and Transitions tabs stay
    // (they show what is picked at their top).
    if (S.tab === 'project' && (S.selection.size || S.selectedAsset)) S.tab = 'media';
    render();
  });
  on('catalogue', () => { if (S.tab !== 'media') render(); });
  on('change', () => {
    const f = document.activeElement;
    const typing = f?.closest?.('#inspector') && (f.tagName === 'TEXTAREA' || (f.tagName === 'INPUT' && ['text', 'number', 'search'].includes(f.type)));
    if (!isLive() && !typing) render();
  });
  on('focusSection', focusSection);
  on('focusInspector', c => { S.selection = new Set([c.id]); S.selectedAsset = null; S.tab = 'media'; render(); setTimeout(() => document.getElementById('textEdit')?.focus(), 30); });
}
