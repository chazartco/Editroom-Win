// Making things: voiceovers and music (ElevenLabs) onto a track, and the thumbnail designer with a live preview.
import { S, P, emit, replaceProject, changed, duration } from './state.js';
import { api, el, toast } from './api.js';

const modal = document.getElementById('modal');
const sheet = document.getElementById('sheet');
const close = () => { modal.classList.add('hidden'); sheet.classList.remove('wide'); };
const field = (label, input) => [el('span', {}, label), input];
const sel = (options, value) => el('select', {}, options.map(([v, t]) => el('option', { value: v, selected: String(v) === String(value) }, t)));
const range = (min, max, step, value) => el('input', { type: 'range', min, max, step, value });
const trackName = id => {
  const i = P().audioTracks.findIndex(t => t.id === id);
  return i >= 0 ? `A${i + 1}` : 'a free audio track';
};
function open(title, ...kids) {
  sheet.classList.remove('wide');
  sheet.replaceChildren(el('h2', {}, title), ...kids);
  modal.classList.remove('hidden');
}
function notSetUp(error) {
  open('ElevenLabs', el('p', { class: 'note' }, error || 'ElevenLabs isn\'t set up yet.'),
    el('p', { class: 'note' }, 'Open Settings (⚙ at the top right) and paste your ElevenLabs API key under ELEVENLABS. You can find it at elevenlabs.io › Developers › API keys.'),
    el('div', { class: 'foot' }, el('button', { onclick: close }, 'Close')));
}
function landed(r, what) {
  replaceProject(r.project, what);
  emit('project-shape');
  S.selection = new Set([r.clip.id]);
  emit('select');
  toast(`${what} added on ${trackName(r.clip.trackID)}: ${r.clip.duration.toFixed(1)} s. Move, trim, split or change its speed like any clip.`, 6000);
}

// ------------------------------------------------------------- Voiceover

export async function voiceoverDialog(trackId = null) {
  const v = await api.get('/api/eleven/voices').catch(e => ({ error: e.message }));
  if (!v.configured || v.error && !v.voices?.length) return notSetUp(v.error);
  const text = el('textarea', { rows: 5, style: { width: '100%' }, placeholder: 'What the voice says…' });
  const voice = sel(v.voices.map(x => [x.id, `${x.name}${Object.values(x.labels || {}).length ? ' · ' + Object.values(x.labels).slice(0, 3).join(', ') : ''}`]), v.voices[0]?.id);
  const hear = el('button', { onclick: () => { const x = v.voices.find(q => q.id === voice.value); if (x?.preview_url) new Audio(x.preview_url).play(); } }, '▶ Hear it');
  const speed = range(.7, 1.2, .01, 1), stab = range(0, 1, .01, .5), style = range(0, 1, .01, 0);
  const start = el('input', { type: 'number', step: .1, min: 0, value: S.playhead.toFixed(2), style: { width: '100px' } });
  const duck = el('input', { type: 'checkbox', checked: true });
  const status = el('div', { class: 'note' });
  const go = el('button', { class: 'pill primary', onclick: async () => {
    if (!text.value.trim()) return toast('Type what the voice should say');
    go.disabled = true; status.textContent = 'Recording with ElevenLabs…';
    try {
      const r = await api.post(`/api/projects/${S.pid}/generate/voiceover`, { project: P(), text: text.value.trim(), voice: voice.value,
        speed: +speed.value, stability: +stab.value, style: +style.value, start: +start.value || 0, track_id: trackId, duck: duck.checked });
      close(); landed(r, 'Voiceover');
    } catch (e) { status.textContent = e.message; go.disabled = false; }
  } }, 'Generate voiceover');
  open(`Voiceover on ${trackId ? trackName(trackId) : 'a free audio track'}`,
    text,
    el('div', { class: 'grid', style: { marginTop: '10px' } },
      field('Voice', el('div', { style: { display: 'flex', gap: '6px' } }, voice, hear)),
      field('Speed', speed), field('Stability', stab), field('Style', style),
      field('Start at (s)', start), field('Music', el('label', {}, duck, ' dip the music under it'))),
    el('p', { class: 'note' }, 'Lower stability is more expressive; more style is more dramatic. After it\'s made it\'s a normal clip: drag it, trim it, split it (S) or change its speed in the inspector.'),
    status, el('div', { class: 'foot' }, el('button', { onclick: close }, 'Cancel'), go));
  text.focus();
}

// ------------------------------------------------------------- Music

export async function musicDialog(trackId = null) {
  const v = await api.get('/api/eleven/voices').catch(e => ({ error: e.message }));
  if (!v.configured) return notSetUp(v.error);
  const prompt = el('textarea', { rows: 4, style: { width: '100%' }, placeholder: 'Genre, mood, tempo, instruments… e.g. chill lo-fi hip hop, warm Rhodes and vinyl crackle, 85 BPM, relaxed' });
  const status = el('div', { class: 'note' });
  const write = el('button', { onclick: async () => {
    write.disabled = true; status.textContent = 'Writing a prompt from what\'s in the video…';
    try { prompt.value = (await api.post(`/api/projects/${S.pid}/music_brief`, { project: P() })).prompt; status.textContent = ''; }
    catch (e) { status.textContent = e.message; }
    write.disabled = false;
  } }, '✦ Write one for me');
  const startAt = Math.max(0, S.playhead >= duration() - .5 ? 0 : S.playhead);
  const start = el('input', { type: 'number', step: .1, min: 0, value: startAt.toFixed(2), style: { width: '100px' } });
  const secs = el('input', { type: 'number', step: 1, min: 3, max: 600, value: Math.round(Math.max(10, duration() - startAt + 1.5) || 30), style: { width: '100px' } });
  const inst = el('input', { type: 'checkbox', checked: true }), duck = el('input', { type: 'checkbox', checked: true });
  const repl = el('input', { type: 'checkbox', checked: false });
  const level = el('input', { type: 'number', step: 1, value: -6, style: { width: '80px' } });
  const go = el('button', { class: 'pill primary', onclick: async () => {
    if (!prompt.value.trim()) return toast('Describe the music, or click Write one for me');
    go.disabled = true; status.textContent = 'Composing with ElevenLabs (up to a minute or two)…';
    try {
      const r = await api.post(`/api/projects/${S.pid}/generate/music`, { project: P(), prompt: prompt.value.trim(), seconds: +secs.value,
        start: +start.value || 0, track_id: trackId, instrumental: inst.checked, duck: duck.checked, replace: repl.checked, gain_db: +level.value });
      close(); landed(r, 'Music');
    } catch (e) { status.textContent = e.message; go.disabled = false; }
  } }, 'Generate music');
  open(`Music on ${trackId ? trackName(trackId) : 'a free audio track'}`, prompt, el('div', { style: { margin: '6px 0' } }, write),
    el('div', { class: 'grid' }, field('Start at (s)', start), field('Length (s)', secs), field('Level (dB)', level),
      field('Options', el('div', { style: { display: 'flex', gap: '12px', flexWrap: 'wrap' } },
        el('label', {}, inst, ' instrumental'), el('label', {}, duck, ' dip under talking'), el('label', {}, repl, ' replace the other music')))),
    status, el('div', { class: 'foot' }, el('button', { onclick: close }, 'Cancel'), go));
}

// ------------------------------------------------------------- Thumbnail designer

let catalogue = null;
const LAYOUTS = [['', 'Auto (fits the frames)'], ['single', 'One frame'], ['side_by_side', 'Side by side'], ['stacked', 'Stacked'],
  ['grid', 'Grid (2×2)'], ['three_across', 'Three across'], ['three_stacked', 'Three stacked'], ['pip', 'Picture in picture'], ['corners', 'Corners over a main frame']];

export async function thumbnailDesigner() {
  catalogue = catalogue || await api.get('/api/textfx/catalogue');
  const p = P();
  const vids = p.assets.filter(a => a.kind === 'video' || a.kind === 'image');
  if (!vids.length) return toast('Import some video first');
  // The design is kept with the project, so it's there next time.
  const th = p.thumbnail ? JSON.parse(JSON.stringify(p.thumbnail)) : {
    size: '', layout: '', frames: [], punch: true, vignette: true, name: `${p.name || 'Editroom'} thumbnail`,
    texts: [{ string: (p.name || 'YOUR TITLE').toUpperCase(), x: .5, y: p.height > p.width ? .78 : .8, size: p.height > p.width ? 150 : 170, fit: true, fx: { preset: 'clickbait' } }],
  };
  const keep = () => { P().thumbnail = JSON.parse(JSON.stringify(th)); changed(); };

  const img = el('img', { style: { width: '100%', borderRadius: '8px', background: '#000', display: 'block' } });
  const info = el('div', { class: 'note' });
  let seq = 0, timer = null;
  const options = extra => ({ size: th.size || null, layout: th.layout || null, frames: th.frames.length ? th.frames : null,
    count: Math.max(1, th.frames.length || 1), punch: th.punch, vignette: th.vignette, texts: th.texts, name: th.name, ...extra });
  const refresh = (now = false) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++seq;
      info.textContent = 'Updating the preview…';
      try {
        const r = await api.post(`/api/projects/${S.pid}/thumbnail`, { project: P(), options: options({ preview: true }) });
        if (mine !== seq) return;
        img.src = r.preview;
        if (!th.frames.length && r.frames?.length) { th.frames = r.frames; drawFrames(); }
        const shrunk = th.texts.map((t, i) => r.sizes?.[i] != null && r.sizes[i] < t.size - .5 ? `text ${i + 1} shrunk to ${r.sizes[i]} pt to fit` : '').filter(Boolean);
        info.textContent = `${r.width}×${r.height}` + (shrunk.length ? ` · ${shrunk.join(', ')}` : '');
        keep();
      } catch (e) { if (mine === seq) info.textContent = e.message; }
    }, now ? 0 : 350);
  };

  // Frames
  const framesBox = el('div', {});
  function drawFrames() {
    framesBox.replaceChildren(...th.frames.map((f, i) => {
      const a = vids.find(x => x.id === f.asset_id) || vids[0];
      const which = sel(vids.map(x => [x.id, x.name]), a.id);
      const t = range(0, Math.max(.1, (a.duration || 5) - .1), .05, f.time || 0);
      const num = el('input', { type: 'number', step: .05, value: (+f.time || 0).toFixed(2), style: { width: '70px' } });
      which.onchange = () => { f.asset_id = which.value; drawFrames(); refresh(); };
      t.oninput = () => { f.time = +t.value; num.value = (+t.value).toFixed(2); refresh(); };
      num.onchange = () => { f.time = +num.value; t.value = num.value; refresh(); };
      return el('div', { class: 'thframe' }, el('b', {}, `${i + 1}`), which, t, num,
        el('button', { title: 'Remove', onclick: () => { th.frames.splice(i, 1); drawFrames(); refresh(); } }, '✕'));
    }));
  }
  const addFrame = el('button', { onclick: () => { th.frames.push({ asset_id: vids[th.frames.length % vids.length].id, time: 1 }); drawFrames(); refresh(); } }, '+ Frame');
  const bestCount = sel([[1, '1'], [2, '2'], [3, '3'], [4, '4']], Math.max(1, th.frames.length || 1));
  const best = el('button', { onclick: async () => {
    info.textContent = 'Picking the best frames…';
    const r = await api.post(`/api/projects/${S.pid}/thumbnail`, { project: P(), options: options({ preview: true, frames: null, count: +bestCount.value }) });
    th.frames = r.frames; drawFrames(); refresh(true);
  } }, 'Pick the best');

  // Text layers
  const textsBox = el('div', {});
  function drawTexts() {
    textsBox.replaceChildren(...th.texts.map((t, i) => {
      t.fx = t.fx || { preset: 'clickbait' };
      const eff = Object.assign({}, catalogue.presets[t.fx.preset || 'plain'] || {}, t.fx);
      const hex = v => typeof v === 'string' ? v.slice(0, 7) : '#FFFFFF';
      const on = (input, ev, fn) => { input.addEventListener(ev, () => { fn(input); refresh(); }); return input; };
      const row = (label, input) => el('div', { class: 'row two' }, el('span', {}, label), input);
      const slider = (label, min, max, step, value, fn) => {
        const r = range(min, max, step, value), n = el('span', { class: 'dim', style: { width: '44px', textAlign: 'right' } }, String(value));
        r.addEventListener('input', () => { n.textContent = (+r.value).toFixed(step < 1 ? 2 : 0); fn(+r.value); refresh(); });
        return el('div', { class: 'row two' }, el('span', {}, label), el('div', { style: { display: 'flex', gap: '6px', alignItems: 'center' } }, r, n));
      };
      const str = on(el('textarea', { rows: 2, style: { width: '100%' } }, t.string || ''), 'input', x => { t.string = x.value; });
      const preset = on(sel(Object.keys(catalogue.presets).map(k => [k, k]), t.fx.preset || 'plain'), 'change', x => { t.fx = { preset: x.value }; drawTexts(); });
      const font = on(sel(catalogue.fonts.map(f => [f, f]), eff.font || 'Montserrat'), 'change', x => { t.fx.font = x.value; });
      const colour = on(el('input', { type: 'color', value: hex(eff.color) }), 'change', x => { t.fx.color = x.value.toUpperCase(); delete t.fx.gradient; });
      const caps = on(el('input', { type: 'checkbox', checked: !!eff.uppercase }), 'change', x => { t.fx.uppercase = x.checked; });
      const fit = on(el('input', { type: 'checkbox', checked: t.fit !== false }), 'change', x => { t.fit = x.checked; });
      const toggle = (label, key, value) => el('label', {}, on(el('input', { type: 'checkbox', checked: !!eff[key] }), 'change', x => { t.fx[key] = x.checked ? value : null; }), ' ' + label);
      const strokeCol = on(el('input', { type: 'color', value: hex(eff.stroke?.color || '#000000') }), 'change', x => { t.fx.stroke = { width: eff.stroke?.width ?? 8, color: x.value }; });
      const hiWords = on(el('input', { type: 'text', value: (eff.highlight?.words || []).join(' '), placeholder: 'words in another colour', style: { width: '100%' } }), 'change',
        x => { t.fx.highlight = { color: eff.highlight?.color || '#FFFFFF', words: x.value.split(/\s+/).filter(Boolean) }; });
      const hiCol = on(el('input', { type: 'color', value: hex(eff.highlight?.color || '#FFFFFF') }), 'change', x => { t.fx.highlight = { words: eff.highlight?.words || [], color: x.value }; });
      return el('div', { class: 'section thtext' },
        el('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' } }, el('span', { class: 'label' }, `TEXT ${i + 1}`),
          el('button', { onclick: () => { th.texts.splice(i, 1); drawTexts(); refresh(); } }, 'Remove')),
        str,
        row('Style', preset), row('Font', font),
        row('Colour', el('div', { style: { display: 'flex', gap: '10px', alignItems: 'center' } }, colour, el('label', {}, caps, ' CAPS'))),
        slider('Size', 20, 400, 1, t.size || 140, v => { t.size = v; }),
        slider('Across', 0, 1, .01, t.x ?? .5, v => { t.x = v; }),
        slider('Down', 0, 1, .01, t.y ?? .5, v => { t.y = v; }),
        slider('Line width', .3, 1, .01, eff.wrap ?? .9, v => { t.fx.wrap = v; }),
        slider('Outline', 0, 30, .5, eff.stroke?.width ?? 0, v => { t.fx.stroke = { color: eff.stroke?.color || '#000000', width: v }; }),
        row('Outline colour', strokeCol),
        slider('Tilt', -30, 30, .5, eff.rotate || 0, v => { t.fx.rotate = v; }),
        row('Effects', el('div', { style: { display: 'flex', gap: '10px', flexWrap: 'wrap' } },
          toggle('Shadow', 'shadow', { x: 0, y: 8, blur: 6, color: '#000000B0' }), toggle('Glow', 'glow', { radius: 18, color: '#00E5FF' }),
          toggle('Box', 'box', { color: '#E62117', padding: 16, radius: 10 }))),
        row('Highlight', el('div', { style: { display: 'flex', gap: '6px', alignItems: 'center', width: '100%' } }, hiWords, hiCol)),
        row('Keep inside', el('label', {}, fit, ' shrink to fit the frame')));
    }));
  }
  const addText = el('button', { onclick: () => { th.texts.push({ string: 'MORE TEXT', x: .5, y: .2, size: 110, fit: true, fx: { preset: 'youtube' } }); drawTexts(); refresh(); } }, '+ Text');

  const size = sel([['', 'Fit the video'], ['youtube', 'YouTube 1280×720'], ['vertical', 'Vertical 1080×1920'], ['square', 'Square 1080×1080'], ['project', 'Same as the project']], th.size);
  size.onchange = () => { th.size = size.value; refresh(); };
  const layout = sel(LAYOUTS, th.layout);
  layout.onchange = () => { th.layout = layout.value; refresh(); };
  const punch = el('input', { type: 'checkbox', checked: th.punch !== false });
  punch.onchange = () => { th.punch = punch.checked; refresh(); };
  const vig = el('input', { type: 'checkbox', checked: th.vignette !== false });
  vig.onchange = () => { th.vignette = vig.checked; refresh(); };
  const name = el('input', { type: 'text', value: th.name, style: { flex: 1 } });
  name.onchange = () => { th.name = name.value; keep(); };
  const out = el('div', { class: 'note' });
  const saveBtn = el('button', { class: 'pill primary', onclick: async () => {
    saveBtn.disabled = true; out.textContent = 'Saving…';
    try {
      const r = await api.post(`/api/projects/${S.pid}/thumbnail`, { project: P(), options: options({ name: th.name }) });
      out.replaceChildren(el('a', { href: r.url + '?download=true', download: '' }, `Download ${r.file}`), ' · saved in the exports folder');
    } catch (e) { out.textContent = e.message; }
    saveBtn.disabled = false;
  } }, 'Save thumbnail');

  drawFrames(); drawTexts();
  sheet.classList.add('wide');
  sheet.replaceChildren(el('h2', {}, 'Thumbnail'),
    el('div', { class: 'thdesign' },
      el('div', { class: 'thcontrols' },
        el('div', { class: 'section' }, el('span', { class: 'label' }, 'PICTURE'),
          el('div', { class: 'grid' }, field('Size', size), field('Layout', layout),
            field('Look', el('div', { style: { display: 'flex', gap: '12px' } }, el('label', {}, punch, ' punchier colour'), el('label', {}, vig, ' dark edges'))))),
        el('div', { class: 'section' }, el('span', { class: 'label' }, 'FRAMES'), framesBox,
          el('div', { style: { display: 'flex', gap: '6px', marginTop: '6px', alignItems: 'center' } }, addFrame, el('span', { class: 'dim' }, 'or'), best, bestCount)),
        textsBox, el('div', { style: { margin: '8px 0' } }, addText)),
      el('div', { class: 'thpreview' }, img, info,
        el('div', { style: { display: 'flex', gap: '8px', marginTop: '10px', alignItems: 'center' } }, name, saveBtn), out)),
    el('div', { class: 'foot' }, el('button', { onclick: close }, 'Close')));
  modal.classList.remove('hidden');
  refresh(true);
}

